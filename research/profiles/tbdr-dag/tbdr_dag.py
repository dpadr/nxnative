#!/usr/bin/env python3
"""Offline whole-frame TBDR DAG simulator over nxnative passdump logs (game.log).

Parsing, attachment byte sizes and load/store actions come from the sibling
passdump_census.py. This file adds a resource-level dependency DAG and four
cumulative layers: local A-B-A hoist, whole-frame pass/compute scheduling,
cyclic RT lifetime (DontCare / Memoryless) and barrier-split elision.

Every number is a simulation on a logged frame, not a measurement. "strict"
treats bindless pools, unsized buffers, unknown copies and heap textures as
touching anything; "upper" assumes they never touch a transient render target.
"""
from __future__ import annotations

import argparse
import collections
import dataclasses
import heapq
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Set, Tuple

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "passdump-census"))
import passdump_census as census  # noqa: E402

SBUFU_WINDOW = 0x10000  # assumed extent of an unsized storage buffer (upper mode)
WIDE_WINDOW = 17        # rp-hoist-v3 accepts up to 16 intervening passes
OPAQUE_OPS = {census.OP_COPY_B2B, census.OP_COPY_B2T, census.OP_COPY_T2B, 39}  # 39 = OP_CLEAR_BUF
MODES = ("strict", "upper")

RE_HEX = re.compile(r"addr=0x([0-9a-f]+)(?: size=(\d+))?")
RE_SER = re.compile(r"\bser=(\d+)")
RE_TID = re.compile(r"\btid=(\d+)")
RE_VB = re.compile(r"vb=0x([0-9a-f]+)/(\d+)")
RE_HEAP = re.compile(r"heap=(0x[0-9a-f]+)")
RE_T = re.compile(r"src=(\d+) .*?dst=(\d+) ")


@dataclasses.dataclass(eq=False)
class Node:
    kind: str                       # pass | compute | copy | fence
    idx: int
    p: Optional[census.PassInfo] = None
    tr: Set[int] = dataclasses.field(default_factory=set)    # sampled / copy source
    tw: Set[int] = dataclasses.field(default_factory=set)    # image / copy destination
    over: Set[int] = dataclasses.field(default_factory=set)  # fully cleared outside a pass
    br: list = dataclasses.field(default_factory=list)       # buffer read ranges
    bw: list = dataclasses.field(default_factory=list)       # buffer write ranges
    pool: bool = False              # reads textures through a bindless pool / unresolved handle
    unk_r: bool = False             # unsized or global-memory buffer read
    unk_w: bool = False
    opaque: bool = False            # copy / clear whose resources are not logged
    split: str = ""                 # why the host opened this pass: barrier | kernel | feedback | host
    first_draw_fs: Optional[bool] = None  # first draw is an opaque unindexed fullscreen overwrite
    grid: Tuple[int, int, int] = (0, 0, 0)  # compute dispatch (gx, gy, gz)

    def atts(self) -> list:
        return self.p.all_atts() if self.p else []

    def reads(self) -> Set[int]:
        return self.tr | {a.ser for a in self.atts() if a.load_action == "load"}

    def writes(self) -> Set[int]:
        return self.tw | self.over | {a.ser for a in self.atts()}


@dataclasses.dataclass
class Frame:
    nodes: List[Node]
    n_frames: int
    heaps: Dict[int, str]                  # ser -> Metal heap holding it
    texinfo: Dict[int, Tuple[int, int, int]]  # ser -> (fmt, w, h)
    external: Set[int]                     # presented or CPU-read
    barriers: list                         # (bits, pass id, draws before, "split"|"open"|"outside")
    draws: collections.Counter             # logged draws per pass id
    stats: collections.Counter


def merge_ranges(r: list) -> list:
    out: list = []
    for lo, hi in sorted(r):
        if out and lo <= out[-1][1]:
            out[-1][1] = max(out[-1][1], hi)
        else:
            out.append([lo, hi])
    return out


def overlap(a: list, b: list) -> bool:
    if not a or not b or a[-1][1] <= b[0][0] or b[-1][1] <= a[0][0]:
        return False
    i = j = 0
    while i < len(a) and j < len(b):
        if a[i][1] <= b[j][0]:
            i += 1
        elif b[j][1] <= a[i][0]:
            j += 1
        else:
            return True
    return False


def parse(log: Path) -> Frame:
    passes, n_frames = census.parse_passdump_log(log)
    by_pid = {p.pid: p for p in passes}
    nodes: List[Node] = []
    pnode: Dict[int, Node] = {}
    heaps, texinfo, tid_ser, barriers = {}, {}, {}, []
    external: Set[int] = set()
    stats: collections.Counter = collections.Counter()
    handles = []                      # (node, tid) from texa/texd/texu arrays, resolved at the end
    draws: collections.Counter = collections.Counter()
    early = collections.defaultdict(list)  # reads logged before their pass or dispatch exists
    cur: Optional[Node] = None        # latest pass node
    comp: Optional[Node] = None       # latest dispatch
    split, open_pid = "", None

    def add(kind: str, **kw) -> Node:
        node = Node(kind, len(nodes), **kw)
        nodes.append(node)
        return node

    def new_dispatch() -> Node:
        node = add("compute")
        node.br += early.pop("next", [])
        stats["dispatches"] += 1
        return node

    with log.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.startswith("[pass] "):
                continue
            a = line.rstrip("\n").split(None, 3)
            if len(a) < 4:
                continue
            tag, body = a[2], a[3]
            tok = body.split()
            pid = int(tok[0]) if tok and tok[0].isdigit() else None
            if tag == "P" and pid in by_pid:
                if pid not in pnode:
                    cur = pnode[pid] = add("pass", p=by_pid[pid], split=split)
                    cur.br += early.pop("next", [])
                    split, open_pid = "", pid
                for m in RE_SER.finditer(body):
                    wh = re.search(r"fmt=(\d+) (\d+)x(\d+)", body)
                    if wh:
                        texinfo[int(m[1])] = tuple(map(int, wh.groups()))
            elif tag in ("j", "d", "m") and pid is not None:
                if tag == "j":
                    stats["draws"] += 1
                else:
                    draws[pid] += 1
                node = pnode.get(pid)
                ib = re.search(r"\bib=0x([0-9a-f]+)", body)
                ind = re.search(r"indirect=0x([0-9a-f]+)", body)
                vc = re.search(r"\bvc=(\d+)", body)
                for m, n in ((ib, 4 * int(vc[1]) if vc else 4), (ind, 20)):
                    if m and int(m[1], 16):
                        (node.br if node else early["next"]).append((int(m[1], 16), int(m[1], 16) + n))
                if tag == "d" and node is not None and node.first_draw_fs is None:
                    vc_n = int(vc[1]) if vc else 0
                    ib_zero = (not ib) and (" ib=0 " in body or body.endswith(" ib=0"))
                    blend_off = " blend=0 " in body
                    st_off = " st=0 " in body
                    depth_always = (" dt=0 " in body) or (" df=7 " in body)
                    cmask_nonzero = " cmask=0x0 " not in body
                    node.first_draw_fs = (vc_n in (3, 4, 6) and ib_zero and blend_off
                                          and st_off and depth_always and cmask_nonzero)
            elif tag == "v" and pid is not None:
                rng = [(int(x, 16), int(x, 16) + int(n)) for x, n in RE_VB.findall(body)]
                (pnode[pid].br if pid in pnode else early["next"]).extend(rng)
            elif tag == "g":
                comp = comp or new_dispatch()
                stats["g_lines"] += 1
                gm = re.search(r"dispatch\s+\S+\s+(\d+)x(\d+)x(\d+)", body)
                if gm:
                    comp.grid = (int(gm[1]), int(gm[2]), int(gm[3]))
                m = re.search(r"indirect=0x([0-9a-f]+)", body)
                if m:
                    comp.br.append((int(m[1], 16), int(m[1], 16) + 12))
            elif tag == "K":
                stats["encodes"] += 1
                if " st5 " in line:
                    comp = comp or new_dispatch()
            elif tag in ("B", "R", "W") and pid is not None and len(tok) > 2:
                if tok[1] == "st5":
                    comp = comp or new_dispatch()
                node = comp if tok[1] == "st5" else pnode.get(pid)
                if node is None:
                    stats["unattributed_binds"] += 1
                    continue
                kind = tok[2]
                ser = RE_SER.search(body)
                ser = int(ser[1]) if ser else 0
                tid = RE_TID.search(body)
                if ser and tid:
                    tid_ser[int(tid[1])] = ser
                if tag == "R":
                    node.tr.add(ser)
                elif tag == "W":
                    if " real " in body and ser:
                        node.tr.add(ser)
                        node.tw.add(ser)
                elif kind == "tex" and ser:
                    node.tr.add(ser)
                    wh = re.search(r"fmt=(\d+) (\d+)x(\d+)", body)
                    if wh:
                        texinfo.setdefault(ser, tuple(map(int, wh.groups())))
                elif kind in ("cb", "sbufp", "sbufu", "gmem"):
                    m = RE_HEX.search(body)
                    rw = body.endswith(" rw") or " rw " in body
                    if m and int(m[1], 16):
                        lo = int(m[1], 16)
                        rng = (lo, lo + int(m[2] or SBUFU_WINDOW))
                        node.br.append(rng)
                        if rw:
                            node.bw.append(rng)
                    if kind == "sbufu" or kind == "gmem":
                        node.unk_r = True
                        node.unk_w = node.unk_w or rw
                elif kind == "texture" and "pool base" in body:
                    node.pool = True
                elif kind in ("texa", "texd", "texu") and tid:
                    handles.append((node, int(tid[1])))
            elif tag == "T" and len(tok) > 1:
                t, s = RE_TID.search(body), RE_SER.search(body)
                if t and s:
                    tid_ser[int(t[1])] = int(s[1])
            elif tag == "Z" and pid in pnode:
                # `P d` lines carry no level / slice; the store line does (depth arrays: shadow cascades)
                m = census.RE_Z_STORE.match(body)
                att = pnode[pid].p.depth
                if m and att and (m[2], int(m[3])) == (att.kind, att.ser):
                    att.lv, att.sl, att.store_action = int(m[4]), int(m[5]), m[6]
            elif tag == "A" and "heap=" in body:
                heap = RE_HEAP.search(body)
                att = re.search(r"alias: [cds]\d \d+x\d+", body)
                if heap and att and pid in pnode:
                    want = body.split("alias: ")[1][0]
                    for x in pnode[pid].atts():
                        if x.kind == want:
                            heaps.setdefault(x.ser, heap[1])
            elif tag == "I" and pid is not None:
                bits = int(tok[3], 0) if tok[3][-1] != ":" else int(tok[3][:-1], 0)
                state = "split" if "ends the pass" in body else "open" if "render pass open" in body else "outside"
                barriers.append((bits, pid, draws[pid], state))
                if state == "split":
                    split, open_pid = "barrier", None
            elif tag == "M" and "split" in body and "slice-merged" not in body:
                split = ("barrier" if "ordering barrier" in body else
                         "feedback" if "samples an attachment" in body else
                         "feedback" if "not attached" in body else "kernel")
            elif tag == "E":
                if "conditional render" in body:
                    m = RE_HEX.search(body)
                    if m:
                        rng = (int(m[1], 16), int(m[1], 16) + 24)
                        early["next"].append(rng)
                        if open_pid in pnode:
                            pnode[open_pid].br.append(rng)
                elif "pass ends in" in body:
                    open_pid = None
                    stats["pass_end_reasons"] += 1
                    if "pass ends in fb_" in body:
                        split = "feedback"
                    elif "pass_split_try" in body or "mtl_sub_commit" in body:  # deliberate: GPU feed / commit
                        split = "host"
            elif tag == "Q" and tok[0] == "report":
                dst = re.search(r"dst=0x([0-9a-f]+)", body)
                if "type=1 " in body and dst and cur:
                    cur.bw.append((int(dst[1], 16), int(dst[1], 16) + 16))
                elif "type=1 " not in body:
                    add("fence")
            elif tag == "Y" and tok[0] == "signal_event":
                add("fence")
            elif tag == "t":
                m = RE_T.search(body)
                if m:
                    c = add("copy")
                    c.tr.add(int(m[1]))
                    c.tw.add(int(m[2]))
            elif tag == "X":
                m = RE_SER.search(body)
                if m:
                    add("copy").over.add(int(m[1]))
            elif tag == "o":
                comp = None
                m = re.search(r" op=(\d+)", line)
                if m and int(m[1]) == census.OP_DISPATCH:
                    stats["dispatch_ops"] += 1
                if m and int(m[1]) in OPAQUE_OPS:
                    add("copy").opaque = True
                    stats["opaque_copies"] += 1
            elif tag == "U" and tok[0] == "cpu_read":
                external.update(int(x) for x in RE_SER.findall(body))

    for node, tid in handles:
        if tid in tid_ser:
            node.tr.add(tid_ser[tid])
        else:
            node.pool = True
    for node in nodes:
        node.br, node.bw = merge_ranges(node.br), merge_ranges(node.bw)
        if node.kind == "compute" and not stats["g_lines"]:  # indirect arguments were not logged
            node.unk_r = True
        if node.kind == "compute" and not (node.tw or node.bw):  # its output was not logged
            node.opaque = True
            stats["dispatches_without_logged_output"] += 1
    last = [n for n in nodes if n.kind == "pass" and n.p.colors]
    if last:  # the frame's last colour pass draws the window texture
        external.update(c.ser for c in last[-1].p.colors)
    stats["pool_nodes"] = sum(n.pool for n in nodes)
    return Frame(nodes, n_frames, heaps, texinfo, external, barriers, draws, stats)


class Sched:
    """Pass groups over the dependency DAG. A merge contracts two groups."""

    def __init__(self, fr: Frame, strict: bool):
        self.fr, self.strict = fr, strict
        n = len(fr.nodes)
        self.group = {i: [i] for i in range(n)}
        self.rep = list(range(n))
        self.succ: Dict[int, set] = {i: set() for i in range(n)}
        self.pred: Dict[int, set] = {i: set() for i in range(n)}
        self.order = [x.idx for x in fr.nodes if x.kind == "pass"]
        self.pos = {idx: k for k, idx in enumerate(self.order)}
        for j, v in enumerate(fr.nodes):
            for u in fr.nodes[:j]:
                if self.depends(u, v):
                    self.succ[u.idx].add(j)
                    self.pred[j].add(u.idx)

    def heapset(self, sers: set) -> set:
        return {self.fr.heaps[s] for s in sers if s in self.fr.heaps}

    def depends(self, u: Node, v: Node) -> bool:
        """Must u (earlier) stay before v? Fences are one-way: later work may move above them."""
        if v.kind == "fence":
            return True
        if u.kind == "fence":
            return False
        if self.strict and (u.opaque or v.opaque):
            return True
        uw, vw = u.writes(), v.writes()
        if uw & (v.reads() | vw) or vw & u.reads():
            return True
        if overlap(u.bw, v.br) or overlap(u.bw, v.bw) or overlap(u.br, v.bw):
            return True
        if not self.strict:
            return False
        if (u.pool and vw) or (v.pool and uw):
            return True
        hu, hv = self.heapset(uw), self.heapset(vw)
        if hu & (hv | self.heapset(v.reads())) or hv & self.heapset(u.reads()):
            return True
        u_any, v_any = bool(u.br or u.unk_r), bool(v.br or v.unk_r)
        return bool((u.unk_w and (v_any or v.bw)) or (v.unk_w and (u_any or u.bw))
                    or (u.unk_r and v.bw) or (v.unk_r and u.bw))

    def same_pass_hazard(self, u: Node, v: Node) -> bool:
        """Would u and a later v need an encoder boundary between them even when adjacent?"""
        uw = {a.ser for a in u.atts()}
        if uw & (v.tr | v.tw) or u.tw & v.reads():
            return True
        if overlap(u.bw, v.br) or overlap(u.bw, v.bw) or overlap(u.br, v.bw):
            return True
        return self.strict and bool((v.pool and uw) or (u.unk_w and (v.br or v.unk_r))
                                    or (v.unk_w and (u.br or u.unk_r)))

    def long_path(self, a: int, b: int) -> bool:
        stack = [x for x in self.succ[a] if x != b]
        seen = set(stack)
        while stack:
            x = stack.pop()
            if b in self.succ[x]:
                return True
            for y in self.succ[x]:
                if y not in seen and y != b:
                    seen.add(y)
                    stack.append(y)
        return False

    def merge_round(self, window: int = 0, pinned: tuple = (), barrier_elide: bool = False) -> None:
        """Greedy in frame order: join each pass to the latest group with the same targets.

        window > 0 restricts the pass distance to 2..window (A-B-A shape). pinned
        node kinds may not lie between the two. barrier_elide joins only the
        pairs the host split at a game barrier.
        """
        head: Dict[tuple, int] = {}
        nodes = self.fr.nodes
        for idx in self.order:
            sig = nodes[idx].p.rt_sig()
            if not sig:
                continue
            g, h = self.rep[idx], head.get(sig)
            head[sig] = g
            if h is None or h == g:
                continue
            first, last = min(self.group[g]), max(self.group[h])
            v = nodes[first]
            if first < last or any(x.load_action == "clear" for x in v.atts()):
                continue
            dist = self.pos[first] - self.pos[last]
            if window and not 2 <= dist <= window:
                continue
            if any(x.kind in pinned for x in nodes[last + 1:first]):
                continue
            if barrier_elide:
                if v.split != "barrier" or dist != 1:
                    continue
            elif v.split and dist == 1:
                continue
            if not (barrier_elide and not self.strict) and any(
                    self.same_pass_hazard(nodes[i], nodes[j])
                    for i in self.group[h] for j in self.group[g] if i < j):
                continue
            if self.long_path(h, g) or self.long_path(g, h):
                continue
            self.contract(h, g)
            head[sig] = h

    def contract(self, a: int, b: int) -> None:
        for i in self.group.pop(b):
            self.group[a].append(i)
            self.rep[i] = a
        self.group[a].sort()
        for fwd, back in ((self.succ, self.pred), (self.pred, self.succ)):
            for x in fwd.pop(b):
                back[x].discard(b)
                if x != a:
                    fwd[a].add(x)
                    back[x].add(a)
            fwd[a].discard(b)
            fwd[a].discard(a)

    def schedule(self) -> List[List[Node]]:
        deg = {g: len(self.pred[g]) for g in self.group}
        ready = [(self.group[g][0], g) for g, d in deg.items() if not d]
        heapq.heapify(ready)
        out = []
        while ready:
            _, g = heapq.heappop(ready)
            out.append([self.fr.nodes[i] for i in self.group[g]])
            for x in self.succ[g]:
                deg[x] -= 1
                if not deg[x]:
                    heapq.heappush(ready, (self.group[x][0], x))
        assert len(out) == len(self.group), "dependency cycle after merging"
        return out

    def traffic(self) -> Dict[str, float]:
        passes = load = store = 0
        for g in self.group.values():
            first = self.fr.nodes[g[0]]
            if first.kind != "pass":
                continue
            passes += 1
            load += first.p.load_bytes()
            store += self.fr.nodes[g[-1]].p.store_bytes()
        mb = 1e6 * self.fr.n_frames
        return {"passes": round(passes / self.fr.n_frames, 2), "load": load / mb,
                "store": store / mb, "dram": (load + store) / mb}


def lifetimes(sched: Sched) -> dict:
    """Cyclic scan of the scheduled frame for stores nobody reads before the next overwrite."""
    fr, strict = sched.fr, sched.strict
    order = sched.schedule()
    steps = []  # per scheduled group: (sers read, subresources loaded, sers / subresources overwritten, opaque-ish)
    for g in order:
        first, is_pass = g[0], g[0].kind == "pass"
        sampled = set().union(*(n.tr | n.tw for n in g))
        loaded = {a.key()[1:] for a in first.atts() if a.load_action == "load"} if is_pass else set()
        cleared = set()
        if is_pass:
            for a in first.atts():
                if a.load_action != "load":
                    cleared |= {(a.ser, a.lv, a.sl + z) for z in range(first.p.layers)}
        steps.append((sampled, loaded, set().union(*(n.over for n in g)), cleared,
                      any(n.pool or n.opaque for n in g)))
    ever_read = set(fr.external).union(*(s[0] for s in steps))
    ever_read |= {k[0] for s in steps for k in s[1]}
    written = set().union(*(n.writes() for n in fr.nodes)) if fr.nodes else set()
    history = {fr.texinfo[s] for s in ever_read - written if s in fr.texinfo}

    cands, kept_live = [], set()   # (ser, bytes) dead stores; sers that need backing memory
    skipped = collections.Counter()
    for k, g in enumerate(order):
        if g[0].kind != "pass":
            continue
        last = g[-1].p
        for att in last.all_atts():
            if att.store_action != "store":
                continue
            ser, lv, size = att.ser, att.lv, att.nbytes(last.layers)
            subs = {(ser, lv, att.sl + z) for z in range(last.layers)}
            dead, ambiguous = ser not in fr.external, False
            for step in range(1, len(order) + 1):
                if not dead:
                    break
                sampled, loaded, over, cleared, unknown = steps[(k + step) % len(order)]
                if ser in sampled or subs & loaded:
                    dead = False
                elif ser in over or subs <= cleared:
                    break
                else:
                    ambiguous = ambiguous or unknown
            # A colour target nothing in the frame reads, with a same-shaped input nothing writes: history
            if dead and att.kind == "c" and ser not in ever_read and fr.texinfo.get(ser) in history:
                skipped["history"] += size
                dead = False
            if dead and strict and (ambiguous or ser in fr.heaps or (att.kind == "c" and ser not in ever_read)):
                skipped["ambiguous"] += size
                dead = False
            if dead:
                cands.append((ser, size))
            else:
                kept_live.add(ser)

    atts = [(a, n.p.layers) for g in order if g[0].kind == "pass" for n in (g[0],) for a in n.atts()]
    loads = {a.ser for a, _ in atts if a.load_action == "load"}
    attached = {a.ser for a, _ in atts}
    memless = attached - loads - kept_live - ever_read
    memless -= {x for n in fr.nodes for x in n.over | n.tw}
    if strict:
        unknown = any(s[4] for s in steps)
        memless = set() if unknown else memless - set(fr.heaps)
    mb = 1e6 * fr.n_frames
    size = {}
    for a, layers in atts:
        size[a.ser, a.kind, a.lv, a.sl] = a.nbytes(layers)
    return {
        "dontcare": sum(b for s, b in cands if s not in memless) / mb,
        "memoryless": sum(b for s, b in cands if s in memless) / mb,
        "memoryless_textures": len(memless),
        "memoryless_alloc_mb": sum(v for k, v in size.items() if k[0] in memless) / 1e6,
        "history_excluded": skipped["history"] / mb,
        "ambiguous_excluded": skipped["ambiguous"] / mb,
    }


def _is_tile_cs_grid(grid: Tuple[int, int, int], w: int, h: int) -> bool:
    gx, gy, gz = grid
    if gz != 1 or gx <= 1 or gy <= 1 or w <= 0 or h <= 0:
        return False
    for tx in (4, 8, 16, 32):
        if (w + tx - 1) // tx == gx:
            for ty in (4, 8, 16, 32):
                if (h + ty - 1) // ty == gy:
                    return True
    return False


def tbdr_layer5(sched: Sched) -> dict:
    """Layer 5 TBDR co-compilation ceiling (shader + frame compiler together):
    5A: Fullscreen opaque overwrite load->DontCare promotion.
    5B: Pass->Pass same-res subpass fusion ([[color(N)]] + Memoryless, <=8 slots, <=64 B/px).
    5C: Pass->Compute tile-shader fusion (imageblock tile compute at matching 2D screen grid).
    """
    fr, strict = sched.fr, sched.strict
    order = sched.schedule()
    mb = 1e6 * fr.n_frames

    # 5A: Fullscreen opaque overwrite load -> DontCare
    fs_load_bytes = 0
    fs_load_passes = 0
    for g in order:
        if g[0].kind != "pass" or not g[0].first_draw_fs:
            continue
        saved_here = 0
        for a in g[0].p.all_atts():
            if a.kind == "c" and a.load_action == "load":
                saved_here += a.nbytes(g[0].p.layers)
        if saved_here:
            fs_load_bytes += saved_here
            fs_load_passes += 1

    # Build per-group resource summaries in scheduled order
    g_info = []
    for k, g in enumerate(order):
        is_pass = g[0].kind == "pass"
        is_comp = g[0].kind == "compute"
        sampled = set().union(*(n.tr for n in g))
        img_w = set().union(*(n.tw for n in g))
        over = set().union(*(n.over for n in g))
        loaded = {a.ser for a in g[0].atts() if a.load_action == "load"} if is_pass else set()
        cleared = {a.ser for a in g[0].atts() if a.load_action != "load"} if is_pass else set()
        dims = {(a.w, a.h) for a in g[0].atts()} if is_pass else set()
        col_atts = [a for a in g[-1].p.all_atts() if a.kind == "c"] if is_pass else []
        att_bpp = lambda x: (x.nbytes(1) / (x.w * x.h)) if (x.w > 0 and x.h > 0) else 4.0
        bpp = sum(att_bpp(a) for a in col_atts)
        ambig = any(n.pool or n.opaque for n in g)
        grid = g[0].grid if is_comp else (0, 0, 0)
        g_info.append({
            "k": k, "g": g, "rep": sched.rep[g[0].idx], "is_pass": is_pass, "is_comp": is_comp,
            "sampled": sampled, "img_w": img_w, "over": over, "loaded": loaded, "cleared": cleared,
            "dims": dims, "col_sers": {a.ser for a in col_atts}, "bpp": bpp, "ambig": ambig, "grid": grid,
        })

    # 5B (Pass->Pass) and 5C (Pass->Compute tile shader) same-pixel RAW subpass fusion
    pass_store_b = pass_read_b = pass_atts = 0
    cs_store_b = cs_read_b = cs_atts = 0
    pass_pairs, cs_pairs = set(), set()

    for k, gi in enumerate(g_info):
        if not gi["is_pass"]:
            continue
        last_p = gi["g"][-1].p
        for a in last_p.all_atts():
            if a.kind != "c" or a.store_action != "store" or a.ser in fr.external:
                continue
            if strict and a.ser in fr.heaps:
                continue
            ser, w, h, sz = a.ser, a.w, a.h, a.nbytes(last_p.layers)
            if w <= 0 or h <= 0 or sz <= 0:
                continue
            # Walk forward cyclically until next overwrite/clear of `ser`
            consumers = []
            blocked = False
            for step in range(1, len(g_info)):
                cj = g_info[(k + step) % len(g_info)]
                reads_tex = ser in cj["sampled"]
                loads_att = ser in cj["loaded"]
                writes_img = ser in cj["img_w"]
                if loads_att or writes_img:
                    blocked = True
                    break
                if reads_tex:
                    consumers.append(cj)
                if ser in cj["over"] or ser in cj["cleared"] or (cj["is_pass"] and ser in cj["col_sers"]):
                    break
                if strict and cj["ambig"]:
                    blocked = True
                    break
            if blocked or not consumers:
                continue
            # Classify consumers: all same-res render passes (5B) vs includes tile-grid compute (5C)
            all_pass = all(c["is_pass"] and (w, h) in c["dims"] for c in consumers)
            all_tile = all(
                (c["is_pass"] and (w, h) in c["dims"]) or
                (c["is_comp"] and _is_tile_cs_grid(c["grid"], w, h))
                for c in consumers
            )
            if not all_tile:
                continue
            # Check M2 AGX tile-memory budget (<=8 color attachments, <=64 B/px) for Pass->Pass fusions
            if all_pass:
                fits = True
                for c in consumers:
                    union_cols = gi["col_sers"] | c["col_sers"]
                    if len(union_cols) > 8 or (gi["bpp"] + c["bpp"] - att_bpp(a)) > 64:
                        fits = False
                        break
                    if sched.long_path(gi["rep"], c["rep"]):
                        fits = False
                        break
                if fits:
                    pass_store_b += sz
                    pass_read_b += sz * len(consumers)
                    pass_atts += 1
                    for c in consumers:
                        pass_pairs.add((k, c["k"]))
            else:
                # 5C: Pass -> Tile Compute Shader (imageblock)
                cs_store_b += sz
                cs_read_b += sz * len(consumers)
                cs_atts += 1
                for c in consumers:
                    cs_pairs.add((k, c["k"]))

    return {
        "fs_load_dontcare_mb": fs_load_bytes / mb,
        "fs_load_passes": round(fs_load_passes / fr.n_frames, 2),
        "subpass_pass_store_mb": pass_store_b / mb,
        "subpass_pass_read_mb": pass_read_b / mb,
        "subpass_pass_atts": pass_atts,
        "subpass_pass_fusions": len(pass_pairs),
        "subpass_tile_cs_store_mb": cs_store_b / mb,
        "subpass_tile_cs_read_mb": cs_read_b / mb,
        "subpass_tile_cs_atts": cs_atts,
        "subpass_tile_cs_fusions": len(cs_pairs),
        "total_rt_saved_mb": (fs_load_bytes + pass_store_b + cs_store_b) / mb,
        "total_incl_texread_mb": (fs_load_bytes + pass_store_b + pass_read_b + cs_store_b + cs_read_b) / mb,
    }


def analyze(log: Path, hoist_window: int = 2) -> dict:
    fr = parse(log)
    out: dict = {"log": str(log), "frames": fr.n_frames, "modes": {}}
    opened = [b for b in fr.barriers if b[0] == 0x12 and b[3] == "open"]
    splits = [n for n in fr.nodes if n.split == "barrier"]
    per = lambda x: round(x / fr.n_frames, 2)
    out["barriers"] = {
        "total": per(len(fr.barriers)),
        "open_0x12": per(len(opened)),
        "open_0x12_between_draws": per(sum(0 < b[2] < fr.draws[b[1]] for b in opened)),
        "split_0x12": per(sum(b[0] == 0x12 and b[3] == "split" for b in fr.barriers)),
        "split_other_bits": per(sum(b[0] != 0x12 and b[3] == "split" for b in fr.barriers)),
        "barrier_split_passes": per(len(splits)),
    }
    # DM_NVN_PASS_SPLIT / commit splits: a host switch undoes these, so no layer counts them
    order = [n for n in fr.nodes if n.kind == "pass"]
    out["host_split_saved"] = sum(
        census._shared_boundary_bytes(a.p, b.p) for a, b in zip(order, order[1:])
        if b.split == "host" and a.p.rt_sig() == b.p.rt_sig()) / (1e6 * fr.n_frames)
    for mode in MODES:
        strict = mode == "strict"
        layers = {}
        base = Sched(fr, strict)
        layers["baseline"] = base.traffic()
        base.merge_round(window=hoist_window, pinned=("compute", "copy", "fence"))
        layers["l1"] = base.traffic()
        # Sensitivity, not part of the cumulative chain: a hoist as wide as rp-hoist-v3's
        wide = Sched(fr, strict)
        wide.merge_round(window=WIDE_WINDOW, pinned=("compute", "copy", "fence"))
        layers["l1_wide"] = wide.traffic()
        pinned = Sched(fr, strict)
        pinned.merge_round(window=hoist_window, pinned=("compute", "copy", "fence"))
        pinned.merge_round(pinned=("compute",))
        layers["l2_nocompute"] = pinned.traffic()
        base.merge_round(pinned=("compute",))
        base.merge_round()
        layers["l2"] = base.traffic()
        life = lifetimes(base)
        adjacent = sum(  # L2 links between consecutive passes with nothing logged between them
            census._shared_boundary_bytes(fr.nodes[i].p, fr.nodes[j].p)
            for g in base.group.values() if fr.nodes[g[0]].kind == "pass"
            for i, j in zip(g, g[1:]) if j == i + 1) / (1e6 * fr.n_frames)
        base.merge_round(barrier_elide=True)
        layers["l4"] = base.traffic()
        l5 = tbdr_layer5(base)
        d = lambda a, b: layers[a]["dram"] - layers[b]["dram"]
        res = {
            "layers": layers, "l3": life, "l5": l5,
            "l1_saved": d("baseline", "l1"), "wide_hoist_saved": d("baseline", "l1_wide"),
            "l2_saved": d("l1", "l2"), "compute_hoist_saved": d("l2_nocompute", "l2"),
            "l3_saved": life["dontcare"] + life["memoryless"], "l4_saved": d("l2", "l4"),
        }
        res["l2_adjacent_saved"] = adjacent
        res["l2_reorder_saved"] = res["l2_saved"] - adjacent
        res["extra_beyond_l1"] = res["l2_saved"] + res["l3_saved"] + res["l4_saved"]
        res["extra_beyond_wide"] = res["extra_beyond_l1"] - (res["wide_hoist_saved"] - res["l1_saved"])
        out["modes"][mode] = res
    st = fr.stats
    out["stats"] = dict(st)
    out["warnings"] = []
    if st["encodes"] < st["draws"]:
        out["warnings"].append("bindings look first-per-pass only (no PASSDUMP_ALL): dependencies are incomplete")
    if st["dispatches"] and not st["g_lines"]:
        out["warnings"].append("no [pass] g lines: dispatches rebuilt from their bindings; indirect arguments unknown")
    if not st["pass_end_reasons"]:
        out["warnings"].append("no pass-end reasons: host-forced splits cannot be told apart from mergeable ones")
    if st["dispatches"] < st["dispatch_ops"]:
        out["warnings"].append(f"{st['dispatch_ops'] - st['dispatches']} dispatch ops have no node (no g or binding line)")
    if st["unattributed_binds"]:
        out["warnings"].append(f"{st['unattributed_binds']} binding lines had no owning pass or dispatch")
    return out


def label(log: Path) -> str:
    parts = log.resolve().parts
    if "passdumps" in parts:
        i = parts.index("passdumps")
        return f"{parts[i - 1]}/{parts[i + 1]}"
    return log.parent.name


def rows(r: dict) -> List[Tuple[str, str]]:
    out = [("barriers total /f", f"{r['barriers']['total']:g}")]
    for k in ("open_0x12", "open_0x12_between_draws", "split_0x12", "split_other_bits", "barrier_split_passes"):
        out.append((f"barriers {k}", f"{r['barriers'][k]:g}"))
    out.append(("host split (not counted in any layer) MB/f", f"{r['host_split_saved']:.1f}"))
    for mode in MODES:
        m = r["modes"][mode]
        for name, v in m["layers"].items():
            out.append((f"{mode} {name} passes | load | store | DRAM",
                        f"{v['passes']:g} | {v['load']:.1f} | {v['store']:.1f} | {v['dram']:.1f}"))
        for k in ("l1_saved", "wide_hoist_saved", "l2_saved", "l2_adjacent_saved", "l2_reorder_saved",
                  "compute_hoist_saved", "l3_saved", "l4_saved", "extra_beyond_l1", "extra_beyond_wide"):
            out.append((f"{mode} {k} MB/f", f"{m[k]:.1f}"))
        for k, v in m["l3"].items():
            out.append((f"{mode} l3 {k}", f"{v:.1f}" if isinstance(v, float) else str(v)))
        for k, v in m["l5"].items():
            out.append((f"{mode} l5 {k}", f"{v:.1f}" if isinstance(v, float) else str(v)))
    return out


def render(results: List[dict], fmt: str) -> str:
    if fmt == "json":
        return json.dumps(results, indent=2)
    names = [label(Path(r["log"])) for r in results]
    cols = [rows(r) for r in results]
    table = [["metric", *names]] + [[cols[0][i][0], *[c[i][1] for c in cols]] for i in range(len(cols[0]))]
    if fmt == "tsv":
        return "\n".join("\t".join(x) for x in table)
    esc = lambda x: x.replace("|", "\\|")
    md = ["| " + " | ".join(map(esc, table[0])) + " |", "|" + "---|" * len(table[0])]
    md += ["| " + " | ".join(map(esc, x)) + " |" for x in table[1:]]
    md += [f"\nWarning ({n}): {w}" for n, r in zip(names, results) for w in r["warnings"]]
    return "\n".join(md)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("logs", nargs="+", type=Path, help="passdump game.log or its directory")
    ap.add_argument("--format", choices=("md", "tsv", "json"), default="md")
    ap.add_argument("--hoist-window", type=int, default=2, help="Layer 1 pass distance (default 2: A-B-A)")
    args = ap.parse_args(argv)
    logs = [p / "game.log" if p.is_dir() else p for p in args.logs]
    missing = [str(p) for p in logs if not p.is_file()]
    if missing:
        ap.error("no such log: " + ", ".join(missing))
    print(render([analyze(p, args.hoist_window) for p in logs], args.format))
    return 0


if __name__ == "__main__":
    sys.exit(main())
