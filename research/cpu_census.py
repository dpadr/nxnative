#!/usr/bin/env python3
"""Cross-Game CPU Census for nxnative macOS `sample` + `frames.tsv` captures.

Zero-dependency Python 3.9+ stdlib tool. Auto-discovers macOS `sample` text
captures and sibling `frames.tsv` / `game.log` files across run directories,
parses call trees for `NVN queue replay` (`nq_worker`, or legacy synchronous
`mtl_exec` when `nq_worker` is absent), `dm-encode` (`rec_thread`),
`dm-ub-copy` (`ubc_thread`), and game-thread host overhead, and ranks the most
general cross-game CPU hotspots.

Usage:
    python3 research/cpu_census.py --out notes/cpu_census.md
    python3 research/cpu_census.py --json census.json --prefer-baseline
    python3 research/cpu_census.py --sample path/to/sample.txt ...
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import datetime
import json
import math
import os
import re
import statistics
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

DEFAULT_SEARCH_ROOTS: Tuple[str, ...] = (
    "/Users/d/Games/OOT/0400486024DEC000-work/runs",
    "/Volumes/2TB/nxnative-external/t401-captures",
    "/Volumes/2TB/nxnative-external/t366-captures",
    "/Volumes/2TB/nxnative-external/testpacks",
)

# Known Switch / Switch 2 Title IDs -> canonical short game names
TITLE_ID_TO_NAME: Dict[str, str] = {
    "0400486024DEC000": "OoT",
    "040074A01BF12000": "DK Bananza",
    "0400DDB020648000": "CP2077",
    "0100B1A00D8CE000": "DOOM Eternal",
    "0400380020056000": "Splatoon Raiders",
    "0400E88025B1A000": "Star Fox",
    "01004A4010FEA000": "Bayonetta 3",
    "0100DCA0064A6000": "Luigi's Mansion 3",
    "0100B04011742000": "Monster Hunter Rise",
    "0100B7C00933A000": "Pikmin 4",
    "0400FF500E34A001": "XCDE S2",
    "0400C76024710000": "PRAGMATA",
    "0400C3F00006E000": "Mario Kart World",
    "0100F2C0115B6000": "TotK",
    "040032B023CA4000": "Orbitals",
    "040077201BE50000": "Kirby Air Riders",
    "040041E0212AE000": "Fast Fusion",
    "010019A01E2F2000": "Metroid Prime 4",
    "04007EF01F8AE000": "Fire Emblem Fortune's Weave",
    "040000B0196AA000": "Red Dead Redemption",
    "01007EF00011E000": "BotW",
}

DIR_NAME_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"\boot\b|0400486024dec000", "OoT"),
    (r"\bdk\b|\bdkb\b|040074a01bf12000", "DK Bananza"),
    (r"cp2077|cp77|0400ddb020648000", "CP2077"),
    (r"\bdoom\b|0100b1a00d8ce000", "DOOM Eternal"),
    (r"\bsr\b|splatoon|0400380020056000", "Splatoon Raiders"),
    (r"starfox|star-fox|0400e88025b1a000", "Star Fox"),
    (r"bayo3|bayonetta|01004a4010fea000", "Bayonetta 3"),
    (r"\blm3\b|luigi|0100dca0064a6000", "Luigi's Mansion 3"),
    (r"\bmhr\b|monster|0100b04011742000", "Monster Hunter Rise"),
    (r"pikmin4|pikmin|0100b7c00933a000", "Pikmin 4"),
    (r"xcde|xenoblade", "XCDE S2"),
    (r"pragmata", "PRAGMATA"),
    (r"orbitals", "Orbitals"),
    (r"\bmkw\b|mariokart", "Mario Kart World"),
    (r"\btotk\b", "TotK"),
    (r"\bkar\b|kirby", "Kirby Air Riders"),
    (r"\bnier\b", "NieR"),
    (r"\brdr\b", "RDR"),
    (r"fe-fw", "FE Warriors"),
)

# Canonical ordered buckets for NVN queue replay (nq_worker / mtl_exec).
BUCKET_ORDER: Tuple[str, ...] = (
    "encode_args",
    "ub_snap",
    "geo_draw",
    "rp_begin",
    "fb_prepare",
    "mtl_sub_update",
    "ubd_conflict",
    "mtl_sub_commit_begin",
    "ubo_read",
    "ad_draw_pso",
    "nvn_ft_poll",
    "iokit_traps",
    "other_draw_body",
    "other_mtl_exec",
)

# Status annotation against known PRs (#4297, #4305, #4337, #4340) and T-449.
BUCKET_STATUS: Dict[str, str] = {
    "encode_args": "Partial: #4297 (bindless UBO) + #4305 (retired views) landed; #4337 (CP2077 img_pool_elem) open; core encode_args/cbuf_slot open (T-449 touches UBO/vbuf)",
    "ub_snap": "Targeted by T-449 (O(1) page table + Tier 2 ub_snap bypass, active proto)",
    "geo_draw": "OPEN (unaddressed by #4297/#4305/#4337/#4340/T-449)",
    "rp_begin": "OPEN (unaddressed; pass setup / ad_note / attach / rp_end)",
    "fb_prepare": "OPEN (unaddressed; fb_prepare_slow / rt_dims / tex_mtl_resolve)",
    "mtl_sub_update": "Partial: ubd_dirty masks in author/t443-ubd-dirty-mask + T-449; sbw_note/rc_change/pend_add/ua_flush OPEN",
    "ubd_conflict": "Partial: T-449 dirty masks + ub_snap bypass target UBD conflict path; ubd_conflict_slow/sh still major in DOOM",
    "mtl_sub_commit_begin": "OPEN (unaddressed; mtl_sub_begin/commit, pool_gpu, autorelease, shadow_sync, fence waits)",
    "ubo_read": "Addressed by #4297 (landed) + #4340 (open: pend_last wide + pend-cache, -48.5x on DOOM)",
    "ad_draw_pso": "OPEN (unaddressed; ad_draw, pso_get_ref_pm, nvn_hm_get)",
    "nvn_ft_poll": "OPEN (unaddressed; nvn_ft_poll / ft_hot_changed)",
    "iokit_traps": "OPEN (Metal/IOKit kernel traps in submit/commit/wait paths)",
    "other_draw_body": "Mixed (draw_body/dispatch glue, state setup, vertex/index/scissor/blend)",
    "other_mtl_exec": "Mixed (mtl_exec opcode dispatch, copy/clear/barrier/misc opcodes)",
}

# Idle wait symbols (not active CPU work when waiting for next submission / work)
IDLE_WAIT_SYMS: Tuple[str, ...] = (
    "__psynch_cvwait",
    "_pthread_cond_wait",
    "semaphore_wait_trap",
    "__ulock_wait",
    "__ulock_wait2",
    "kevent",
    "kevent_id",
    "mach_msg2_trap",
    "mach_msg_trap",
    "__semwait_signal",
    "usleep",
    "nanosleep",
    "swtch_pri",
)

# Boilerplate/wrapper frames excluded from "Top 5 raw symbol hotspots"
WRAPPER_SYMS: Set[str] = {
    "thread_start",
    "_pthread_start",
    "nq_worker",
    "mtl_exec",
    "draw_body",
    "draw",
    "draw_",
    "dispatch",
    "dispatch_",
    "start",
    "main",
    "???",
    "<deduplicated_symbol>",
    "DYLD-STUB$$objc_msgSend",
}

RE_THREAD = re.compile(r"^    (\d+)\s+(Thread_\S+.*?)\s*$")
RE_FRAME = re.compile(
    r"^([ +!:|]+)(\d+)\s+(.+?)\s+\(in ([^)]+)\)(?:\s+\+\s+[^\[]+)?(?:\s+\[[^\]]+\])?(?:\s+(.*))?$"
)
RE_FRAME_NOMOD = re.compile(r"^([ +!:|]+)(\d+)\s+(.+?)\s*$")


@dataclasses.dataclass
class TreeNode:
    symbol: str
    module: str
    count: int
    indent: int
    source: str = ""
    children: List["TreeNode"] = dataclasses.field(default_factory=list)
    parent: Optional["TreeNode"] = dataclasses.field(default=None, repr=False)

    @property
    def self_count(self) -> int:
        child_sum = sum(c.count for c in self.children)
        return max(0, self.count - child_sum)


@dataclasses.dataclass
class ThreadTree:
    name: str
    total_samples: int
    root: TreeNode


@dataclasses.dataclass
class FrameMetrics:
    source: str = "none"  # "frames.tsv" | "game.log" | "none"
    n_frames: int = 0
    frame_ms: Optional[float] = None
    gpu_ms: Optional[float] = None
    sub_cpu_ms: Optional[float] = None
    sub_instr: Optional[float] = None
    ginst_per_s: Optional[float] = None
    draws: Optional[float] = None


@dataclasses.dataclass
class CaptureRecord:
    game: str
    title_id: str
    sample_path: str
    run_dir: str
    date_str: str
    binary_name: str
    commit: str
    host_commits: str
    host_sha256: str
    chain: str
    enc_thread: Optional[bool]
    replay_mode: str  # "nq_worker" | "sync_mtl_exec" | "none"
    settings: Dict[str, object]
    staleness_flags: List[str]
    frames: FrameMetrics
    opmode: str = "unknown"  # "handheld" | "docked" | "unknown"
    device: str = "unknown"  # e.g. "Apple M2", "Apple M2 (16 GB)", "Mac14,2", or "unknown"
    # Replay thread stats
    nq_total: int = 0
    nq_idle: int = 0
    nq_active: int = 0
    nq_thread_count: int = 0
    # Bucket stats: bucket -> sample count
    bucket_incl: Dict[str, int] = dataclasses.field(default_factory=dict)
    bucket_excl: Dict[str, int] = dataclasses.field(default_factory=dict)
    # Auxiliary host threads
    dm_encode_total: int = 0
    dm_encode_active: int = 0
    dm_ub_copy_total: int = 0
    dm_ub_copy_active: int = 0
    # Game-thread host overhead (samples across all game threads)
    game_thread_total_max: int = 0
    game_host_overhead: Dict[str, int] = dataclasses.field(default_factory=dict)
    # Raw top symbols in active replay: list of (sym, incl_cnt, excl_cnt)
    top_raw_incl: List[Tuple[str, int, int]] = dataclasses.field(default_factory=list)
    top_raw_excl: List[Tuple[str, int, int]] = dataclasses.field(default_factory=list)


def clean_symbol(sym: str) -> str:
    """Normalize symbol name (strip trailing offset artifacts if any)."""
    s = sym.strip()
    # Strip Objective-C / C++ extra whitespace
    return re.sub(r"\s+", " ", s)


def is_idle_symbol(sym: str) -> bool:
    for w in IDLE_WAIT_SYMS:
        if sym == w or sym.startswith(w + "."):
            return True
    return False


def match_specific_bucket(node: TreeNode, ancestors: Sequence[TreeNode]) -> Optional[str]:
    """Return canonical specific bucket for a node (excluding fallback buckets).

    Uses ancestor context for shared helpers like `tex_mtl` and `nvn_hm_get`
    so they are not misattributed across unrelated subsystems.
    """
    s = node.symbol
    sl = s.lower()
    anc_syms = [a.symbol for a in ancestors]

    # 1. IOKit traps (kernel / Metal driver traps inside replay)
    if (
        "iokit_user_client_trap" in sl
        or sl.startswith("ioconnectcall")
        or "iogpu" in sl
    ):
        return "iokit_traps"

    # 2. nvn_ft_poll
    if s.startswith("nvn_ft_poll") or s.startswith("ft_hot_changed") or s.startswith("ft_poll"):
        return "nvn_ft_poll"

    # 3. ubo_read
    if (
        s.startswith("ubo_read")
        or s.startswith("pend_last")
        or s.startswith("pc_get")
        or s.startswith("pend_find")
    ):
        return "ubo_read"

    # 4. ubd_conflict
    if s.startswith("ubd_conflict"):
        return "ubd_conflict"
    if s.startswith("draw_body.cold.1") and not s.startswith("draw_body.cold.10") and not s.startswith("draw_body.cold.11") and not s.startswith("draw_body.cold.12") and not s.startswith("draw_body.cold.13") and not s.startswith("draw_body.cold.14") and not s.startswith("draw_body.cold.15") and not s.startswith("draw_body.cold.16") and not s.startswith("draw_body.cold.17") and not s.startswith("draw_body.cold.18") and not s.startswith("draw_body.cold.19"):
        # Confirm it actually routes to ubd_conflict (or has no contradicting child)
        if any(c.symbol.startswith("ubd_conflict") for c in node.children):
            return "ubd_conflict"

    # 5. ub_snap
    if (
        s.startswith("ub_snap")
        or s.startswith("gw_live")
        or s.startswith("sbw_hits")
        or s.startswith("ubp_get")
        or s.startswith("ubwp_mark")
        or s.startswith("ubp_")
        or s.startswith("ub_pool")
    ):
        return "ub_snap"

    # 6. encode_args
    if (
        s.startswith("encode_args")
        or s.startswith("cbuf_slot")
        or s.startswith("img_pool_elem")
        or s.startswith("tex_by_id")
        or s.startswith("treg_tex")
        or s.startswith("treg_sparse")
        or s.startswith("arg_buf")
        or s.startswith("bindless_")
    ):
        return "encode_args"

    # 7. geo_draw
    if (
        s.startswith("geo_draw")
        or s.startswith("geo_mesh_encode")
        or s.startswith("geo_raster")
        or s.startswith("geo_tess")
        or s.startswith("geo_idx")
        or s.startswith("geo_buf")
    ):
        return "geo_draw"

    # 8. fb_prepare
    if (
        s.startswith("fb_prepare")
        or s.startswith("rt_dims")
        or s.startswith("tex_mtl_resolve")
        or s.startswith("rt_mirror")
        or s.startswith("alias_resolve")
    ):
        return "fb_prepare"

    # tex_mtl depends on caller: under encode_args/img_pool_elem -> encode_args; else fb_prepare
    if s.startswith("tex_mtl"):
        if any(
            a.startswith(("encode_args", "img_pool_elem", "tex_by_id"))
            for a in anc_syms
        ):
            return "encode_args"
        return "fb_prepare"

    # 9. rp_begin
    if (
        s.startswith("rp_begin")
        or s.startswith("rp_end")
        or s.startswith("ad_note")
        or s.startswith("attach")
        or s.startswith("draw_samples_rt")
        or s.startswith("rp_clear")
        or s.startswith("rp_attach")
        or s.startswith("rt_attach")
    ):
        return "rp_begin"

    # 10. mtl_sub_update
    if (
        s.startswith("mtl_sub_update")
        or s.startswith("ubd_dirty")
        or s.startswith("pend_add")
        or s.startswith("sbw_note")
        or s.startswith("rc_change")
        or s.startswith("ua_flush")
        or s.startswith("ubd_flush")
    ):
        return "mtl_sub_update"

    # pool_gpu depends on caller: under encode_args -> encode_args; else mtl_sub_commit_begin
    if s.startswith("pool_gpu"):
        if any(
            a.startswith(("encode_args", "img_pool_elem", "tex_by_id"))
            for a in anc_syms
        ):
            return "encode_args"
        return "mtl_sub_commit_begin"

    # 11. mtl_sub_commit_begin
    if (
        s.startswith("mtl_sub_commit")
        or s.startswith("mtl_sub_begin")
        or s.startswith("objc_autorelease")
        or s.startswith("nvn_shadow_sync")
        or s.startswith("mtl_gpu_write_wait")
        or s.startswith("residency_")
        or s.startswith("commit_seg")
        or s.startswith("mtl_commit")
        or "autoreleasepool" in sl
    ):
        return "mtl_sub_commit_begin"

    # 12. ad_draw_pso
    if (
        s.startswith("ad_draw")
        or s.startswith("pso_get")
        or s.startswith("pso_bind")
        or s.startswith("pso_compile")
        or s.startswith("pso_lookup")
    ):
        return "ad_draw_pso"

    if s.startswith("nvn_hm_get"):
        # Only attribute standalone/PSO hash-map lookups to ad_draw_pso;
        # calls inside sbw_note / encode_args / fb_prepare / etc. stay with their caller.
        if not any(
            a.startswith(
                (
                    "encode_args",
                    "img_pool_elem",
                    "ub_snap",
                    "geo_",
                    "rp_begin",
                    "fb_prepare",
                    "mtl_sub_update",
                    "sbw_note",
                    "rc_change",
                    "ubd_conflict",
                    "ubo_read",
                    "mtl_sub_commit",
                    "mtl_sub_begin",
                )
            )
            for a in anc_syms
        ):
            return "ad_draw_pso"

    return None


def parse_sample_file(path: str) -> Tuple[Dict[str, str], List[ThreadTree]]:
    """Parse a macOS `sample` output file into header metadata and thread call trees."""
    meta: Dict[str, str] = {}
    threads: List[ThreadTree] = []
    in_cg = False
    cur_thread: Optional[ThreadTree] = None
    stack: List[TreeNode] = []

    with open(path, "r", errors="replace") as f:
        for line in f:
            if not in_cg:
                if line.startswith("Call graph:"):
                    in_cg = True
                    continue
                if ":" in line:
                    k, v = line.split(":", 1)
                    k = k.strip()
                    if k in ("Process", "Path", "Date/Time", "Identifier", "Version", "Hardware Model"):
                        meta[k] = v.strip()
                continue

            if line.startswith("Total number in stack") or line.startswith("Sort by top of stack"):
                break

            tm = RE_THREAD.match(line)
            if tm:
                cnt = int(tm.group(1))
                tname = tm.group(2).strip()
                root = TreeNode(symbol=tname, module="", count=cnt, indent=-1)
                cur_thread = ThreadTree(name=tname, total_samples=cnt, root=root)
                threads.append(cur_thread)
                stack = [root]
                continue

            if cur_thread is None:
                continue

            fm = RE_FRAME.match(line)
            if fm:
                prefix, cnt_s, sym, mod, src = (
                    fm.group(1),
                    fm.group(2),
                    clean_symbol(fm.group(3)),
                    fm.group(4).strip(),
                    (fm.group(5) or "").strip(),
                )
                indent = len(prefix)
                cnt = int(cnt_s)
            else:
                fm2 = RE_FRAME_NOMOD.match(line)
                if not fm2:
                    continue
                prefix, cnt_s, sym = fm2.group(1), fm2.group(2), clean_symbol(fm2.group(3))
                indent = len(prefix)
                cnt = int(cnt_s)
                mod = ""
                src = ""

            while len(stack) > 1 and stack[-1].indent >= indent:
                stack.pop()
            parent = stack[-1]
            node = TreeNode(
                symbol=sym,
                module=mod,
                count=cnt,
                indent=indent,
                source=src,
                parent=parent,
            )
            parent.children.append(node)
            stack.append(node)

    return meta, threads


def find_nodes_by_pred(root: TreeNode, pred) -> List[TreeNode]:
    """Find top-most nodes matching pred (do not descend into already-matched subtrees)."""
    out: List[TreeNode] = []
    stack = [root]
    while stack:
        n = stack.pop()
        if pred(n):
            out.append(n)
            continue
        for c in reversed(n.children):
            stack.append(c)
    return out


def sum_idle_wait_samples(node: TreeNode, direct_only: bool = False) -> int:
    """Sum samples spent in idle waits under `node`.

    When `direct_only=True`, only counts waits not inside `mtl_exec` / `mtl_sub_*`
    (i.e. `nq_worker` sleeping in `_pthread_cond_wait` waiting for work).
    """
    total = 0
    stack = [node]
    while stack:
        cur = stack.pop()
        if direct_only and cur is not node:
            if cur.symbol.startswith(("mtl_exec", "mtl_sub_", "draw_body", "dispatch")):
                continue
        if is_idle_symbol(cur.symbol):
            total += cur.count
            continue
        for c in cur.children:
            stack.append(c)
    return total


def analyze_replay_roots(
    roots: List[TreeNode],
    direct_idle_filter: bool,
) -> Tuple[int, int, int, Dict[str, int], Dict[str, int], List[Tuple[str, int, int]], List[Tuple[str, int, int]]]:
    """Aggregate active samples, inclusive/exclusive buckets, and top raw symbols."""
    total = sum(r.count for r in roots)

    # Precompute active sample count for every node (excluding skipped idle wait subtrees)
    # so inclusive counts never exceed total active samples (<= 100%).
    active_map: Dict[int, int] = {}

    def compute_active(node: TreeNode, inside_work: bool) -> int:
        if direct_idle_filter and not inside_work and is_idle_symbol(node.symbol):
            active_map[id(node)] = 0
            return 0
        if not direct_idle_filter and is_idle_symbol(node.symbol):
            active_map[id(node)] = 0
            return 0
        now_inside = inside_work or node.symbol.startswith(
            ("mtl_exec", "mtl_sub_", "draw_body", "dispatch")
        )
        act = node.self_count
        for ch in node.children:
            act += compute_active(ch, now_inside)
        active_map[id(node)] = act
        return act

    active = sum(compute_active(r, not direct_idle_filter) for r in roots)
    idle = max(0, total - active)

    bucket_incl: Dict[str, int] = {b: 0 for b in BUCKET_ORDER}
    bucket_excl: Dict[str, int] = {b: 0 for b in BUCKET_ORDER}
    raw_incl: collections.Counter[str] = collections.Counter()
    raw_excl: collections.Counter[str] = collections.Counter()

    def walk(
        node: TreeNode,
        ancestors: List[TreeNode],
        active_buckets: Set[str],
        active_syms: Set[str],
        deepest_bucket: Optional[str],
        in_draw_body: bool,
        inside_work: bool,
    ) -> None:
        node_act = active_map.get(id(node), 0)
        if node_act <= 0:
            return

        now_inside_work = inside_work or node.symbol.startswith(
            ("mtl_exec", "mtl_sub_", "draw_body", "dispatch")
        )
        now_in_draw = in_draw_body or node.symbol.startswith(
            ("draw_body", "draw", "dispatch")
        )

        # Match specific bucket
        spec = match_specific_bucket(node, ancestors)
        new_active_buckets = active_buckets
        new_deepest = deepest_bucket
        if spec is not None:
            if spec not in active_buckets:
                bucket_incl[spec] += node_act
                new_active_buckets = active_buckets | {spec}
            new_deepest = spec

        # Track raw symbols (non-double-counted active inclusive)
        sym = node.symbol
        new_active_syms = active_syms
        if sym not in active_syms:
            raw_incl[sym] += node_act
            new_active_syms = active_syms | {sym}

        # Self count attribution
        sc = node.self_count
        if sc > 0:
            raw_excl[sym] += sc
            if new_deepest is not None:
                bucket_excl[new_deepest] += sc
            elif now_in_draw:
                bucket_excl["other_draw_body"] += sc
            else:
                bucket_excl["other_mtl_exec"] += sc

        ancestors.append(node)
        for ch in node.children:
            walk(
                ch,
                ancestors,
                new_active_buckets,
                new_active_syms,
                new_deepest,
                now_in_draw,
                now_inside_work,
            )
        ancestors.pop()

    for r in roots:
        # For top-level roots, walk their children or the root itself
        walk(
            r,
            [],
            set(),
            set(),
            None,
            r.symbol.startswith(("draw_body", "draw", "dispatch")),
            not direct_idle_filter,
        )

    # Also compute inclusive for fallback buckets as their exclusive share (since they are residuals)
    bucket_incl["other_draw_body"] = bucket_excl["other_draw_body"]
    bucket_incl["other_mtl_exec"] = bucket_excl["other_mtl_exec"]

    # Build top raw symbols (filtering wrappers & idle wait symbols)
    def keep_raw(sym: str) -> bool:
        if sym in WRAPPER_SYMS or is_idle_symbol(sym):
            return False
        if sym.startswith(("mtl_exec.cold.", "draw_body.cold.", "_pthread_mutex", "objc_msgSend", "0x")):
            return False
        return True

    top_incl = [
        (s, raw_incl[s], raw_excl[s])
        for s, _ in raw_incl.most_common()
        if keep_raw(s)
    ][:8]
    top_excl = [
        (s, raw_incl[s], raw_excl[s])
        for s, _ in raw_excl.most_common()
        if keep_raw(s)
    ][:8]

    return total, idle, active, bucket_incl, bucket_excl, top_incl, top_excl


def parse_frames_tsv(path: str) -> FrameMetrics:
    """Stream `frames.tsv` and compute gameplay-window medians."""
    wanted = {"@frame_ms", "@gpu_ms", "@sub_cpu_ms", "@sub_instr", "@draws"}
    per_frame: Dict[int, Dict[str, float]] = collections.defaultdict(dict)
    draw_calls: Dict[int, float] = collections.defaultdict(float)

    with open(path, "r", errors="replace") as f:
        for line in f:
            if not line or line[0] == "#":
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 3 or parts[0] == "frame":
                continue
            try:
                fr = int(parts[0])
                name = parts[1]
                if name in wanted:
                    per_frame[fr][name] = float(parts[2])
                elif name.startswith("nvnCommandBufferDraw"):
                    draw_calls[fr] += float(parts[2])
            except ValueError:
                continue

    if not per_frame:
        return FrameMetrics()

    # Prefer gameplay frames: filter out title/menu/loading frames using draw count (>= 50% of p90 draws)
    all_frames = sorted(per_frame.keys())
    valid_frames = [
        fr
        for fr in all_frames
        if "@frame_ms" in per_frame[fr] and per_frame[fr]["@frame_ms"] > 0.1
    ]
    if not valid_frames:
        valid_frames = all_frames

    def get_draws(fr: int) -> float:
        return per_frame[fr].get("@draws", draw_calls.get(fr, 0.0))

    draw_vals = sorted(get_draws(fr) for fr in valid_frames if get_draws(fr) > 0)
    if len(draw_vals) >= 20:
        p90_draws = draw_vals[min(len(draw_vals) - 1, (len(draw_vals) * 9) // 10)]
        gp_thresh = max(10.0, 0.5 * p90_draws)
        gp_frames = [fr for fr in valid_frames if get_draws(fr) >= gp_thresh]
        if len(gp_frames) >= 20:
            valid_frames = gp_frames
        else:
            valid_frames = [fr for fr in valid_frames if get_draws(fr) > 0]
    if len(valid_frames) >= 50:
        lo = len(valid_frames) // 10
        hi = max(lo + 10, (len(valid_frames) * 95) // 100)
        window = valid_frames[lo:hi]
    else:
        window = valid_frames

    def med(key: str) -> Optional[float]:
        vals = [per_frame[fr][key] for fr in window if key in per_frame[fr]]
        return statistics.median(vals) if vals else None

    draws_vals = [
        per_frame[fr]["@draws"] if "@draws" in per_frame[fr] else draw_calls[fr]
        for fr in window
        if "@draws" in per_frame[fr] or fr in draw_calls
    ]
    ginst_vals = []
    for fr in window:
        d = per_frame[fr]
        if "@sub_instr" in d and "@sub_cpu_ms" in d and d["@sub_cpu_ms"] > 0.05:
            # @sub_instr is raw instruction count; / (ms * 1e6) = Ginst/s
            ginst_vals.append(d["@sub_instr"] / (d["@sub_cpu_ms"] * 1e6))

    return FrameMetrics(
        source="frames.tsv",
        n_frames=len(window),
        frame_ms=med("@frame_ms"),
        gpu_ms=med("@gpu_ms"),
        sub_cpu_ms=med("@sub_cpu_ms"),
        sub_instr=med("@sub_instr"),
        ginst_per_s=statistics.median(ginst_vals) if ginst_vals else None,
        draws=statistics.median(draws_vals) if draws_vals else None,
    )


def parse_run_metadata(run_dir: str) -> Dict[str, object]:
    """Parse sibling run metadata / env files (`run.env`, `env.txt`, `result.json`, `meta.json`, `README.md`)."""
    meta: Dict[str, object] = {
        "commit": "",
        "commits": "",
        "host_sha256": "",
        "chain": "",
        "dm_env": {},
    }
    dm_env: Dict[str, str] = {}
    search_dirs = [run_dir]
    if os.path.basename(run_dir).lower().startswith("sample"):
        search_dirs.append(os.path.dirname(run_dir))

    for d in search_dirs:
        # 1. TSV / KEY=VAL files: run.env, env.txt, settings.env
        for fname in ("run.env", "env.txt", "settings.env"):
            fp = os.path.join(d, fname)
            if not os.path.isfile(fp):
                continue
            with open(fp, "r", errors="replace") as f:
                for line in f:
                    s = line.strip()
                    if not s or s.startswith("#"):
                        continue
                    if "\t" in s:
                        k, v = s.split("\t", 1)
                    elif "=" in s:
                        k, v = s.split("=", 1)
                    else:
                        continue
                    k = k.strip()
                    v = v.strip().strip('"').strip("'")
                    kl = k.lower()
                    if kl in ("commit", "worktree_head", "git_sha", "host_commit") and not meta["commit"]:
                        meta["commit"] = v
                    elif kl == "commits" and not meta["commits"]:
                        meta["commits"] = v
                    elif kl in ("host_sha256", "bin_sha256") and not meta["host_sha256"]:
                        meta["host_sha256"] = v
                    elif kl == "chain" and not meta["chain"]:
                        meta["chain"] = v
                    elif k.startswith("DM_"):
                        dm_env[k] = v

        # 2. JSON metadata: result.json, meta.json
        for fname in ("result.json", "meta.json"):
            fp = os.path.join(d, fname)
            if not os.path.isfile(fp):
                continue
            try:
                obj = json.load(open(fp, "r", encoding="utf-8"))
            except Exception:
                continue
            if isinstance(obj, dict):
                for ck in ("commit", "git_sha", "host_commit", "worktree_head"):
                    if obj.get(ck) and not meta["commit"]:
                        meta["commit"] = str(obj[ck])
                if obj.get("chain") and not meta["chain"]:
                    meta["chain"] = str(obj["chain"])
                env_obj = obj.get("env") or obj.get("settings")
                if isinstance(env_obj, dict):
                    for k, v in env_obj.items():
                        if str(k).startswith("DM_"):
                            dm_env[str(k)] = str(v)

        # 3. README.md commit/env hints
        readme = os.path.join(d, "README.md")
        if os.path.isfile(readme):
            with open(readme, "r", errors="replace") as f:
                txt = f.read(4096)
            if not meta["commit"]:
                mc = re.search(r"\b(?:commit|sha|rev)[:=\s]+`?([0-9a-f]{7,12})`?", txt, re.I)
                if mc and re.search(r"[a-f]", mc.group(1)):
                    meta["commit"] = mc.group(1)
            for m in re.finditer(r"\b(DM_[A-Z0-9_]+)=([^\s,`'\"]+)", txt):
                dm_env.setdefault(m.group(1), m.group(2))

    meta["dm_env"] = dm_env
    return meta


def parse_game_log_info(log_path: str) -> Dict[str, object]:
    """Extract build commit, shader chain, title_id, key run settings, and fallback timing."""
    settings: Dict[str, object] = {}
    extra_dm: Dict[str, str] = {}
    info: Dict[str, object] = {
        "title_id": "",
        "commit": "",
        "chain": "",
        "enc_thread": None,
        "flags": [],
        "settings": settings,
        "log_frame_ms": None,
    }
    if not log_path or not os.path.exists(log_path):
        return info

    re_build = re.compile(
        r"build:\s*commit\s+([^,]+),\s*shader chain\s+([0-9a-fA-F]+),\s*profile\s+([0-9a-fA-F]{16})"
    )
    re_timing = re.compile(r"frame time p50\s+([0-9.]+)\s*/")
    re_dm_kv = re.compile(r"\b(DM_[A-Z0-9_]+)=([^\s,;)\]]+)")
    re_win_init = re.compile(r"WindowInitialize swap chain.*?interval\s+(\d+),\s+first\s+(\d+x\d+)")
    re_win_crop = re.compile(r"WindowCrop\s+\d+,\d+\s+(\d+x\d+)")
    re_drawable = re.compile(r"front end:\s+drawable\s+(\d+x\d+)")
    re_cut = re.compile(r"segmented submission:.*?every\s+(\d+)\s+draws")
    re_fps_cap = re.compile(r"(?:(?:capped at|→|->)\s*(\d+)\s*fps|\((\d+)\s*fps\))")
    flags: List[str] = []
    timings: List[float] = []
    win_init_res = ""
    win_crop_res = ""

    with open(log_path, "r", errors="replace") as f:
        for i, line in enumerate(f):
            if i < 400:
                mb = re_build.search(line)
                if mb:
                    c = mb.group(1).strip()
                    info["commit"] = "" if "not recorded" in c else c
                    info["chain"] = mb.group(2).strip()
                    info["title_id"] = mb.group(3).strip().upper()

                # Generic DM_*=VAL parsing (skip help hints like "(DM_NVN_ENC_THREAD=0 turns it off)" or "0 = off")
                if "turns it off" not in line and "turns them on" not in line and "overrides" not in line:
                    for mk in re_dm_kv.finditer(line):
                        k, v = mk.group(1), mk.group(2).rstrip(":.")
                        if v.startswith("<") or "/" in v:
                            continue
                        extra_dm[k] = v

                # Launcher lines often list explicit settings
                if "launcher:" in line:
                    for mk in re_dm_kv.finditer(line):
                        extra_dm[mk.group(1)] = mk.group(2).rstrip(":.")
                    if "handheld" in line.lower() and "opmode" not in settings:
                        settings["opmode"] = "handheld"
                    elif "docked" in line.lower() and "opmode" not in settings:
                        settings["opmode"] = "docked"

                # Encoding thread
                if "Metal encoding runs on its own thread" in line:
                    info["enc_thread"] = True
                    settings["enc_thread"] = 1
                elif "DM_NVN_ENC_THREAD=0" in line and "turns it off" not in line:
                    info["enc_thread"] = False
                    settings["enc_thread"] = 0
                elif "ENC_THREAD=0" in line:
                    info["enc_thread"] = False
                    settings["enc_thread"] = 0

                # MTLQ2
                if "DM_NVN_MTLQ2:" in line:
                    if "(on;" in line:
                        flags.append("MTLQ2")
                        settings["mtlq2"] = 1
                    elif "(off" in line:
                        settings["mtlq2"] = 0

                # QoS map
                if "DM_QOS_MAP=1" in line:
                    settings["qos_map"] = 1
                elif "DM_QOS_MAP=0" in line:
                    settings["qos_map"] = 0

                # Segmented submission / cut
                mc = re_cut.search(line)
                if mc:
                    settings["cut"] = int(mc.group(1))
                elif "segmented submission: off" in line.lower():
                    settings["cut"] = 0

                # TBDR
                if "TBDR optimizations off" in line:
                    settings["tbdr"] = 0
                elif "TBDR optimizations on" in line:
                    settings["tbdr"] = 1

                # Upscaler
                if "present upscaling (DM_PRESENT_UPSCALE):" in line:
                    up = line.split("):", 1)[1].strip()
                    settings["upscaler"] = "off" if up.startswith("off") else up.split(",")[0].strip()
                elif "MetalFX" in line and "upscaler" not in settings:
                    settings["upscaler"] = "metalfx"

                # Windowed vs headless & drawable
                if "windowless play" in line:
                    settings["window"] = "headless"
                elif "front end: window visible" in line:
                    settings["window"] = "windowed"
                mdr = re_drawable.search(line)
                if mdr:
                    settings["drawable"] = mdr.group(1)

                # Resolution & swap interval
                mwi = re_win_init.search(line)
                if mwi and not win_init_res:
                    settings["swap_interval"] = int(mwi.group(1))
                    win_init_res = mwi.group(2)
                mwc = re_win_crop.search(line)
                if mwc and not win_crop_res:
                    win_crop_res = mwc.group(1)

                # FPS target / cap
                if "DM_FPS_TARGET" in line:
                    if "not applied" in line:
                        settings.setdefault("fps", "game-default")
                    else:
                        mf = re_fps_cap.search(line)
                        if mf:
                            settings["fps"] = int(mf.group(1) or mf.group(2))
                        elif "SyncInterval" in line and "→ 1" in line:
                            settings["fps"] = 60

                # Experimental / special flags
                if "DM_NVN_ARG_UBSNAP_FAST" in line and "=0" not in line and "turns it" not in line:
                    flags.append("ARG_UBSNAP_FAST")
                if "DM_NVN_UMA_ENC" in line and "=0" not in line and "turns it" not in line:
                    flags.append("UMA_ENC")
                if "DM_NVN_SLICE_MERGE" in line and "=0" not in line:
                    settings["slice_merge"] = 1
                if "DM_NVN_COALESCE_EVENTS=1" in line:
                    settings["coalesce_events"] = 1
                if "DM_NVN_BLIT_BARRIER_SCOPE=1" in line:
                    settings["blit_barrier_scope"] = 1

            if "frame time p50" in line:
                mt = re_timing.search(line)
                if mt:
                    try:
                        timings.append(float(mt.group(1)))
                    except ValueError:
                        pass

    if win_crop_res:
        settings["res"] = win_crop_res
        if win_init_res and win_init_res != win_crop_res:
            settings["swapchain_res"] = win_init_res
    elif win_init_res:
        settings["res"] = win_init_res

    # Promote explicit DM_* env keys into structured settings fields
    dm_map = {
        "DM_OPMODE": ("opmode", lambda v: "handheld" if v == "0" else ("docked" if v == "1" else v)),
        "DM_FPS_TARGET": ("fps", lambda v: int(v) if v.isdigit() else v),
        "DM_NVN_ENC_THREAD": ("enc_thread", lambda v: int(v) if v.isdigit() else v),
        "DM_QOS_MAP": ("qos_map", lambda v: int(v) if v.isdigit() else v),
        "DM_NVN_SUB_MERGE": ("sub_merge", lambda v: int(v) if v.isdigit() else v),
        "DM_NVN_UMA_MODE": ("uma_mode", lambda v: int(v) if v.isdigit() else v),
        "DM_NVN_UMA_ENC": ("uma_enc", lambda v: int(v) if v.isdigit() else v),
        "DM_NVN_MTLQ2": ("mtlq2", lambda v: int(v) if v.isdigit() else v),
        "DM_NVN_CUT": ("cut", lambda v: int(v) if v.isdigit() else v),
        "DM_NVN_PASS_SPLIT": ("pass_split", lambda v: int(v) if v.isdigit() else v),
        "DM_DYNAMIC_RESOLUTION": ("dr", lambda v: int(v) if v.isdigit() else v),
        "DM_FRAMEGEN": ("framegen", lambda v: int(v) if v.isdigit() else v),
        "DM_UPSCALER": ("upscaler", lambda v: v),
    }
    for k, (sk, conv) in dm_map.items():
        if k in extra_dm:
            settings[sk] = conv(extra_dm[k])
    if extra_dm:
        settings["dm_env"] = extra_dm

    info["flags"] = sorted(set(flags))
    if timings:
        half = timings[len(timings) // 2 :]
        info["log_frame_ms"] = statistics.median(half)
    return info


def format_settings_compact(settings: Dict[str, object]) -> str:
    """Render a compact, readable Settings cell for the Per-Game Inventory table."""
    parts: List[str] = []
    if "opmode" in settings:
        parts.append(str(settings["opmode"]))
    if "res" in settings:
        parts.append(str(settings["res"]))
    if "fps" in settings:
        fv = settings["fps"]
        parts.append(f"fps={fv}" if not isinstance(fv, int) else f"{fv}fps")
    if "enc_thread" in settings:
        parts.append(f"enc={settings['enc_thread']}")
    if "qos_map" in settings:
        parts.append(f"qos={settings['qos_map']}")
    if "mtlq2" in settings:
        parts.append(f"mtlq2={settings['mtlq2']}")
    if "sub_merge" in settings:
        parts.append(f"subm={settings['sub_merge']}")
    if "uma_mode" in settings:
        parts.append(f"uma={settings['uma_mode']}")
    if "uma_enc" in settings:
        parts.append(f"uma_enc={settings['uma_enc']}")
    if "cut" in settings:
        parts.append(f"cut={settings['cut']}")
    if "pass_split" in settings:
        parts.append(f"psplit={settings['pass_split']}")
    if "dr" in settings:
        parts.append(f"dr={settings['dr']}")
    if "framegen" in settings:
        parts.append(f"fg={settings['framegen']}")
    if "upscaler" in settings and settings["upscaler"] != "off":
        parts.append(f"up={settings['upscaler']}")
    if "tbdr" in settings:
        parts.append(f"tbdr={settings['tbdr']}")
    if "window" in settings:
        parts.append(str(settings["window"]))
    return ", ".join(parts) if parts else "unknown (no log/env)"


def infer_game_name(title_id: str, sample_path: str) -> str:
    if title_id and title_id.upper() in TITLE_ID_TO_NAME:
        return TITLE_ID_TO_NAME[title_id.upper()]
    # Match ONLY against leaf run directory name(s), never ancestor workspace paths like /Games/OOT/...
    p = Path(sample_path)
    dir_name = p.parent.name
    if dir_name.lower().startswith("sample"):
        dir_name = f"{p.parent.parent.name}/{dir_name}"
    low = dir_name.lower()
    for pat, name in DIR_NAME_PATTERNS:
        if re.search(pat, low):
            return name
    return dir_name


def detect_binary_name(threads: List[ThreadTree], meta: Dict[str, str]) -> str:
    # Prefer actual dmhost* module name inside call graph
    for t in threads:
        stack = [t.root]
        while stack:
            n = stack.pop()
            if n.module and "dmhost" in n.module.lower():
                return n.module
            for c in n.children:
                stack.append(c)
    proc = meta.get("Process", "")
    return proc.split()[0] if proc else "unknown"


def detect_opmode(
    capture_dir: Optional[str] = None,
    log_path: Optional[str] = None,
    settings: Optional[Dict[str, object]] = None,
) -> str:
    """Detect Switch operation mode ('handheld' | 'docked' | 'unknown')."""
    if settings and "opmode" in settings:
        v = str(settings["opmode"]).lower()
        if "docked" in v or v in ("1", "console"):
            return "docked"
        if "handheld" in v or v == "0":
            return "handheld"

    dirs: List[str] = []
    if capture_dir:
        dirs.append(capture_dir)
        if os.path.basename(capture_dir).lower().startswith("sample"):
            dirs.append(os.path.dirname(capture_dir))
    elif log_path:
        dirs.append(os.path.dirname(log_path))

    re_opmode = re.compile(r"\bDM_OPMODE\s*[=\t]\s*[\"']?([01])\b")
    re_docked = re.compile(r"\bDM_DOCKED\s*[=\t]\s*[\"']?([01])\b")
    re_op_txt = re.compile(r"operation mode\s*[:=]\s*(docked|console|handheld)\b", re.IGNORECASE)

    for d in dirs:
        for fname in ("launch.txt", "run.env", "env.txt", "settings.env"):
            fp = os.path.join(d, fname)
            if not os.path.isfile(fp):
                continue
            try:
                with open(fp, "r", errors="replace") as f:
                    txt = f.read(8192)
            except OSError:
                continue
            m = re_opmode.search(txt)
            if m:
                return "docked" if m.group(1) == "1" else "handheld"
            m = re_docked.search(txt)
            if m:
                return "docked" if m.group(1) == "1" else "handheld"
            m = re_op_txt.search(txt)
            if m:
                return "handheld" if m.group(1).lower() == "handheld" else "docked"
            if re.search(r"\bDocked\b", txt):
                return "docked"
            if re.search(r"\bHandheld\b", txt):
                return "handheld"

    if log_path and os.path.isfile(log_path):
        try:
            with open(log_path, "r", errors="replace") as f:
                for i, line in enumerate(f):
                    if i >= 400:
                        break
                    if (
                        "turns it off" in line
                        or "turns them on" in line
                        or "overrides" in line
                        or "hid supported controller" in line
                    ):
                        continue
                    m = re_opmode.search(line)
                    if m:
                        return "docked" if m.group(1) == "1" else "handheld"
                    m = re_docked.search(line)
                    if m:
                        return "docked" if m.group(1) == "1" else "handheld"
                    m = re_op_txt.search(line)
                    if m:
                        return "handheld" if m.group(1).lower() == "handheld" else "docked"
                    if "launcher:" in line:
                        low = line.lower()
                        if "docked" in low:
                            return "docked"
                        if "handheld" in low:
                            return "handheld"
                    if "player 1 (npad handheld)" in line:
                        return "handheld"
                    if "player 1 (npad No1)" in line or "player 1 (npad 1)" in line:
                        return "docked"
                    if re.search(r"\bDocked\b", line):
                        return "docked"
                    if re.search(r"\bHandheld\b", line):
                        return "handheld"
        except OSError:
            pass

    for d in dirs:
        low = os.path.basename(d).lower()
        if "docked" in low:
            return "docked"
        if "handheld" in low:
            return "handheld"
    return "unknown"


def _normalize_device_str(raw: str) -> str:
    s = re.sub(r"\s+", " ", raw.strip())
    if not s or s.lower() in ("-", "—", "?", "none", "null", "unknown"):
        return "unknown"
    return s


def _format_mem_gb(raw_val: str) -> Optional[str]:
    v = raw_val.strip()
    m_gb = re.match(r"^(\d+(?:\.\d+)?)\s*GB$", v, re.IGNORECASE)
    if m_gb:
        num = float(m_gb.group(1))
        return f"{int(round(num))} GB" if abs(num - round(num)) < 0.05 else f"{num:.1f} GB"
    if v.isdigit():
        n = int(v)
        if n >= 1024 ** 3:
            return f"{int(round(n / (1024 ** 3)))} GB"
        if 1 <= n <= 4096:
            return f"{n} GB"
    return None


def detect_device(
    capture_dir: Optional[str] = None,
    log_path: Optional[str] = None,
    sample_meta: Optional[Dict[str, str]] = None,
) -> str:
    """Detect host device (e.g. 'Apple M2', 'Apple M2 (16 GB)', 'Mac14,2', or 'unknown')."""
    dirs: List[str] = []
    if capture_dir:
        dirs.append(capture_dir)
        if os.path.basename(capture_dir).lower().startswith("sample"):
            dirs.append(os.path.dirname(capture_dir))
    elif log_path:
        dirs.append(os.path.dirname(log_path))

    re_dev_kv = re.compile(r"^(?:device|host_device|DM_DEVICE)\s*[:=\t]\s*(.+)$", re.IGNORECASE | re.MULTILINE)
    re_brand = re.compile(r"^(?:machdep\.cpu\.brand_string|chip|cpu)\s*[:=\t]\s*(.+)$", re.IGNORECASE | re.MULTILINE)
    re_model = re.compile(r"^(?:hw\.model|hardware\s+model)\s*[:=\t]\s*(.+)$", re.IGNORECASE | re.MULTILINE)
    re_mem = re.compile(r"^(?:hw\.memsize|memsize|ram|mem)\s*[:=\t]\s*([^\s,;]+(?:\s*GB)?)", re.IGNORECASE | re.MULTILINE)

    chip: Optional[str] = None
    model: Optional[str] = None
    mem_gb: Optional[str] = None

    for d in dirs:
        for fname in ("launch.txt", "run.env", "env.txt", "settings.env"):
            fp = os.path.join(d, fname)
            if not os.path.isfile(fp):
                continue
            try:
                with open(fp, "r", errors="replace") as f:
                    txt = f.read(8192)
            except OSError:
                continue
            m = re_dev_kv.search(txt)
            if m:
                cand = _normalize_device_str(m.group(1).strip("\"'"))
                if cand != "unknown":
                    return cand
            if not chip:
                mb = re_brand.search(txt)
                if mb:
                    cand = _normalize_device_str(mb.group(1).strip("\"'"))
                    if cand != "unknown":
                        chip = cand
            if not model:
                mm = re_model.search(txt)
                if mm:
                    cand = _normalize_device_str(mm.group(1).strip("\"'"))
                    if cand != "unknown":
                        model = cand
            if not mem_gb:
                mr = re_mem.search(txt)
                if mr:
                    mem_gb = _format_mem_gb(mr.group(1).strip("\"'"))

    if not chip and log_path and os.path.isfile(log_path):
        re_mtl_dev = re.compile(r"\[nvn-mtl\]\s+(?:Metal device|device:)\s+(.+)$")
        try:
            with open(log_path, "r", errors="replace") as f:
                for i, line in enumerate(f):
                    if i >= 2000:
                        break
                    m = re_mtl_dev.search(line)
                    if m:
                        cand = _normalize_device_str(m.group(1))
                        if cand != "unknown":
                            chip = cand
                            break
        except OSError:
            pass

    if not chip and not model and sample_meta and sample_meta.get("Hardware Model"):
        cand = _normalize_device_str(sample_meta["Hardware Model"])
        if cand != "unknown":
            model = cand

    base = chip or model
    if not base:
        return "unknown"
    if mem_gb and f"({mem_gb})" not in base:
        return f"{base} ({mem_gb})"
    return base


def analyze_capture(sample_path: str) -> Optional[CaptureRecord]:
    meta, threads = parse_sample_file(sample_path)
    if not threads:
        return None

    dp = os.path.dirname(sample_path)
    parent_dp = os.path.dirname(dp)

    # Locate sibling game.log & frames.tsv (also check parent dir for e.g. sample-ct/)
    log_path = ""
    for d in (dp, parent_dp):
        cand = os.path.join(d, "game.log")
        if os.path.exists(cand):
            log_path = cand
            break
    frames_path = ""
    for d in (dp, parent_dp):
        cand = os.path.join(d, "frames.tsv")
        if os.path.exists(cand):
            frames_path = cand
            break

    log_info = parse_game_log_info(log_path)
    run_meta = parse_run_metadata(dp)
    title_id = str(log_info["title_id"] or "")
    game = infer_game_name(title_id, sample_path)
    binary_name = detect_binary_name(threads, meta)

    # Merge settings from game.log + sibling env/meta files
    settings: Dict[str, object] = dict(log_info.get("settings") or {})  # type: ignore[arg-type]
    meta_dm: Dict[str, str] = dict(run_meta.get("dm_env") or {})  # type: ignore[arg-type]
    if meta_dm:
        merged_dm = dict(settings.get("dm_env") or {})  # type: ignore[arg-type]
        merged_dm.update(meta_dm)
        settings["dm_env"] = merged_dm
        dm_map = {
            "DM_OPMODE": ("opmode", lambda v: "handheld" if v == "0" else ("docked" if v == "1" else v)),
            "DM_FPS_TARGET": ("fps", lambda v: int(v) if v.isdigit() else v),
            "DM_NVN_ENC_THREAD": ("enc_thread", lambda v: int(v) if v.isdigit() else v),
            "DM_QOS_MAP": ("qos_map", lambda v: int(v) if v.isdigit() else v),
            "DM_NVN_SUB_MERGE": ("sub_merge", lambda v: int(v) if v.isdigit() else v),
            "DM_NVN_UMA_MODE": ("uma_mode", lambda v: int(v) if v.isdigit() else v),
            "DM_NVN_UMA_ENC": ("uma_enc", lambda v: int(v) if v.isdigit() else v),
            "DM_NVN_MTLQ2": ("mtlq2", lambda v: int(v) if v.isdigit() else v),
            "DM_NVN_CUT": ("cut", lambda v: int(v) if v.isdigit() else v),
            "DM_NVN_PASS_SPLIT": ("pass_split", lambda v: int(v) if v.isdigit() else v),
            "DM_DYNAMIC_RESOLUTION": ("dr", lambda v: int(v) if v.isdigit() else v),
            "DM_FRAMEGEN": ("framegen", lambda v: int(v) if v.isdigit() else v),
            "DM_UPSCALER": ("upscaler", lambda v: v),
        }
        for k, (sk, conv) in dm_map.items():
            if k in meta_dm:
                settings[sk] = conv(meta_dm[k])

    # Infer opmode & device from launch/env/log/dir/sample
    opmode = detect_opmode(capture_dir=dp, log_path=log_path, settings=settings)
    if "opmode" not in settings and opmode != "unknown":
        settings["opmode"] = opmode
    device = detect_device(capture_dir=dp, log_path=log_path, sample_meta=meta)

    # Host git SHA: game.log startup banner -> run.env/meta -> binary name -> dir name (never YYYYMMDD or chain)
    chain = str(log_info["chain"] or run_meta["chain"] or "")
    commit = str(log_info["commit"] or run_meta["commit"] or "")
    host_commits = str(run_meta["commits"] or "")
    host_sha256 = str(run_meta["host_sha256"] or "")
    if not commit:
        def extract_sha(text: str) -> str:
            for m_hex in re.finditer(r"-([0-9a-f]{7,12})(?=[-_./]|$)", text):
                cand = m_hex.group(1)
                if re.match(r"^202\d{5}$", cand):
                    continue
                if chain and (cand == chain[: len(cand)] or chain.startswith(cand)):
                    continue
                if re.search(r"[a-f]", cand):
                    return cand
            return ""

        commit = extract_sha(binary_name) or extract_sha(os.path.basename(dp))
    date_raw = meta.get("Date/Time", "")
    date_str = date_raw[:16] if len(date_raw) >= 16 else date_raw
    if not date_str:
        date_str = datetime.datetime.fromtimestamp(os.path.getmtime(sample_path)).strftime(
            "%Y-%m-%d %H:%M"
        )

    # Identify replay thread(s), dm-encode, dm-ub-copy, and game threads
    nq_threads: List[ThreadTree] = []
    enc_threads: List[ThreadTree] = []
    ubc_threads: List[ThreadTree] = []
    host_worker_ids: Set[int] = set()

    for idx, t in enumerate(threads):
        tl = t.name.lower()
        has_nq = bool(find_nodes_by_pred(t.root, lambda n: n.symbol.startswith("nq_worker")))
        has_rec = bool(find_nodes_by_pred(t.root, lambda n: n.symbol.startswith("rec_thread")))
        has_ubc = bool(find_nodes_by_pred(t.root, lambda n: n.symbol.startswith("ubc_thread")))
        if "nvn queue replay" in tl or has_nq:
            nq_threads.append(t)
            host_worker_ids.add(idx)
        elif "dm-encode" in tl or has_rec:
            enc_threads.append(t)
            host_worker_ids.add(idx)
        elif "dm-ub-copy" in tl or has_ubc:
            ubc_threads.append(t)
            host_worker_ids.add(idx)
        elif any(k in tl for k in ("nvn-present", "dm-watchdog", "dispatchqueue_")):
            host_worker_ids.add(idx)

    enc_thread: Optional[bool] = log_info["enc_thread"]  # type: ignore[assignment]
    if enc_threads:
        enc_thread = True
    elif enc_thread is None:
        enc_thread = False
    settings.setdefault("enc_thread", 1 if enc_thread else 0)

    # Replay root selection: modern nq_worker preferred; fallback to sync mtl_exec
    replay_mode = "none"
    replay_roots: List[TreeNode] = []
    direct_idle = True
    if nq_threads:
        replay_mode = "nq_worker"
        for t in nq_threads:
            roots = find_nodes_by_pred(t.root, lambda n: n.symbol.startswith("nq_worker"))
            if roots:
                replay_roots.extend(roots)
            else:
                replay_roots.append(t.root)
        direct_idle = True
    else:
        # Legacy pre-nq_worker host (e.g. dmhost-t274): mtl_exec runs synchronously on game render thread
        for idx, t in enumerate(threads):
            if idx in host_worker_ids:
                continue
            roots = find_nodes_by_pred(
                t.root,
                lambda n: n.symbol.startswith(("mtl_exec", "mtl_sub_commit", "mtl_sub_begin")),
            )
            if roots:
                replay_roots.extend(roots)
        if replay_roots:
            replay_mode = "sync_mtl_exec"
            direct_idle = False

    if replay_roots:
        (
            nq_total,
            nq_idle,
            nq_active,
            bucket_incl,
            bucket_excl,
            top_incl,
            top_excl,
        ) = analyze_replay_roots(replay_roots, direct_idle_filter=direct_idle)
    else:
        nq_total = nq_idle = nq_active = 0
        bucket_incl = {b: 0 for b in BUCKET_ORDER}
        bucket_excl = {b: 0 for b in BUCKET_ORDER}
        top_incl = []
        top_excl = []

    # dm-encode & dm-ub-copy active %
    dm_enc_tot = sum(t.total_samples for t in enc_threads)
    dm_enc_act = sum(
        max(0, t.total_samples - sum_idle_wait_samples(t.root, direct_only=False))
        for t in enc_threads
    )
    dm_ubc_tot = sum(t.total_samples for t in ubc_threads)
    dm_ubc_act = sum(
        max(0, t.total_samples - sum_idle_wait_samples(t.root, direct_only=False))
        for t in ubc_threads
    )

    # Game-thread host overhead
    game_overhead: Dict[str, int] = {
        "nvn_queue_submit": 0,
        "nvn_queue_submit_mutex": 0,
        "nvn_sync_wait": 0,
        "nvn_present": 0,
        "dm_gate": 0,
        "other_nvn_host": 0,
    }
    game_max_samples = 0
    for idx, t in enumerate(threads):
        if idx in host_worker_ids:
            continue
        if t.total_samples > game_max_samples:
            game_max_samples = t.total_samples

        # Find non-overlapping host entry points on game threads
        def walk_game(n: TreeNode) -> None:
            s = n.symbol
            sl = s.lower()
            if s.startswith(("nvn_queue_submit", "nvnQueueSubmit", "h_nvnQueueSubmit")):
                game_overhead["nvn_queue_submit"] += n.count
                mtx = sum(
                    c.count
                    for c in find_nodes_by_pred(
                        n, lambda x: "__psynch_mutexwait" in x.symbol or "mutex_firstfit_lock_wait" in x.symbol
                    )
                )
                game_overhead["nvn_queue_submit_mutex"] += mtx
                return
            if s.startswith(("nvn_sync_wait", "nvnSyncWait", "h_nvnSyncWait", "sync_wait")):
                game_overhead["nvn_sync_wait"] += n.count
                return
            if s.startswith(("nvn_present", "nvnQueuePresent", "h_nvnQueuePresent")):
                game_overhead["nvn_present"] += n.count
                return
            if s.startswith("dm_gate") or "gate_wait" in sl:
                # Count active CPU work inside dm_gate (exclude sleeping/idle guest threads)
                idle_g = sum_idle_wait_samples(n, direct_only=False)
                game_overhead["dm_gate"] += max(0, n.count - idle_g)
                return
            if s.startswith(("nvn_", "h_nvn", "nvnCommand", "nvnQueue", "nvnDevice", "nvnTexture", "nvnBuffer")):
                game_overhead["other_nvn_host"] += n.count
                return
            for c in n.children:
                walk_game(c)

        walk_game(t.root)

    # Frame metrics
    if frames_path:
        frames = parse_frames_tsv(frames_path)
    elif log_info["log_frame_ms"] is not None:
        frames = FrameMetrics(
            source="game.log",
            frame_ms=float(log_info["log_frame_ms"]),  # type: ignore[arg-type]
        )
    else:
        frames = FrameMetrics()

    # Staleness / patch flags
    staleness: List[str] = []
    rel_name = (os.path.basename(dp) + "/" + os.path.basename(sample_path)).lower()
    if replay_mode == "sync_mtl_exec":
        staleness.append("STALE:pre-nq_worker(sync)")
    if not enc_thread:
        staleness.append("ENC_THREAD=0")
    if "perfmega" in rel_name or "perfmega" in binary_name.lower():
        staleness.append("EXP:perfmega-w1")
    if "post4337" in rel_name:
        staleness.append("POST:#4337")
    if "ubo-read-after" in rel_name:
        staleness.append("POST:#4340(c1+c2)")
    elif "pend-after" in rel_name:
        staleness.append("POST:#4340(c1)")
    if "ubd-mask" in rel_name:
        staleness.append("EXP:ubd-dirty-mask")
    if "throttled" in rel_name:
        staleness.append("THROTTLED")
    if "cold" in rel_name or "f100" in rel_name:
        staleness.append("COLD/EARLY")
    if not log_path:
        staleness.append("NO_LOG")
    if frames.source != "frames.tsv":
        staleness.append("NO_FRAMES_TSV")
    if date_str and date_str < "2026-12-20":
        staleness.append(f"OLD({date_str[:10]})")
    for fl in log_info["flags"]:  # type: ignore[union-attr]
        staleness.append(str(fl))

    return CaptureRecord(
        game=game,
        title_id=title_id,
        sample_path=sample_path,
        run_dir=dp,
        date_str=date_str,
        binary_name=binary_name,
        commit=commit or "unknown",
        host_commits=host_commits,
        host_sha256=host_sha256,
        chain=chain or "unknown",
        enc_thread=enc_thread,
        replay_mode=replay_mode,
        settings=settings,
        staleness_flags=staleness,
        frames=frames,
        opmode=opmode,
        device=device,
        nq_total=nq_total,
        nq_idle=nq_idle,
        nq_active=nq_active,
        nq_thread_count=len(nq_threads) if nq_threads else (1 if replay_roots else 0),
        bucket_incl=bucket_incl,
        bucket_excl=bucket_excl,
        dm_encode_total=dm_enc_tot,
        dm_encode_active=dm_enc_act,
        dm_ub_copy_total=dm_ubc_tot,
        dm_ub_copy_active=dm_ubc_act,
        game_thread_total_max=game_max_samples,
        game_host_overhead=game_overhead,
        top_raw_incl=top_incl,
        top_raw_excl=top_excl,
    )


def discover_sample_files(roots: Sequence[str], max_depth: int = 4) -> List[str]:
    """Find candidate gameplay macOS `sample` text files under `roots`."""
    skip_dirs = {"cb", "pso_archive", "save", "save-backups", "save.work", "temp", "obsolete", ".git"}
    skip_name_tokens = ("stall", "frameguard", "stuck", "hang", "slow", "sampler.txt", "spindump")
    found: List[str] = []
    seen: Set[str] = set()

    for root in roots:
        if not os.path.isdir(root):
            continue
        root_norm = os.path.abspath(root)
        for dp, dns, fns in os.walk(root_norm):
            depth = dp[len(root_norm) :].count(os.sep)
            if depth >= max_depth:
                dns[:] = []
            else:
                dns[:] = [d for d in dns if d not in skip_dirs]
            for fn in fns:
                fl = fn.lower()
                if "sample" not in fl or not fl.endswith(".txt"):
                    continue
                if any(tok in fl for tok in skip_name_tokens):
                    continue
                full = os.path.join(dp, fn)
                if full not in seen and os.path.getsize(full) > 20_000:
                    seen.add(full)
                    found.append(full)
    found.sort()
    return found


def candidate_score(rec: CaptureRecord, prefer_baseline: bool) -> Tuple:
    """Rank candidates for the same game (higher tuple = preferred)."""
    is_throttled = "THROTTLED" in rec.staleness_flags
    is_cold = "COLD/EARLY" in rec.staleness_flags
    is_exp = any(f.startswith(("EXP:", "POST:")) for f in rec.staleness_flags)
    has_nq = rec.replay_mode == "nq_worker"
    has_enc = bool(rec.enc_thread)
    has_frames = rec.frames.source == "frames.tsv"
    has_active = rec.nq_active >= 100

    if prefer_baseline:
        return (
            not is_throttled,
            not is_cold,
            has_active,
            has_nq,
            has_enc,
            not is_exp,
            has_frames,
            rec.date_str,
            rec.nq_active,
        )
    # Default: newest, cleanest gameplay (preferring nq_worker, ENC_THREAD=1, frames.tsv)
    return (
        not is_throttled,
        not is_cold,
        has_active,
        has_nq,
        has_enc,
        has_frames,
        rec.date_str,
        not is_exp,
        rec.nq_active,
    )


def pct(num: int, den: int) -> float:
    return (100.0 * num / den) if den > 0 else 0.0


def fmt_opt(val: Optional[float], fmt: str = "{:.2f}") -> str:
    return fmt.format(val) if val is not None else "-"


def compute_rankings(
    records: Sequence[CaptureRecord],
) -> List[Dict[str, object]]:
    """Rank canonical buckets across games by generality (# games >= 3% active)."""
    rows: List[Dict[str, object]] = []
    valid = [r for r in records if r.nq_active > 0]
    n_games = len(valid)

    for b in BUCKET_ORDER:
        incl_pcts: List[Tuple[str, float]] = []
        excl_pcts: List[Tuple[str, float]] = []
        excl_ms: List[float] = []
        incl_ms: List[float] = []
        for r in valid:
            ip = pct(r.bucket_incl.get(b, 0), r.nq_active)
            ep = pct(r.bucket_excl.get(b, 0), r.nq_active)
            incl_pcts.append((r.game, ip))
            excl_pcts.append((r.game, ep))
            if r.frames.sub_cpu_ms is not None:
                excl_ms.append(ep / 100.0 * r.frames.sub_cpu_ms)
                incl_ms.append(ip / 100.0 * r.frames.sub_cpu_ms)

        ge3_incl = sum(1 for _, v in incl_pcts if v >= 3.0)
        ge3_excl = sum(1 for _, v in excl_pcts if v >= 3.0)
        mean_incl = statistics.mean(v for _, v in incl_pcts) if incl_pcts else 0.0
        mean_excl = statistics.mean(v for _, v in excl_pcts) if excl_pcts else 0.0
        max_incl_g, max_incl_v = max(incl_pcts, key=lambda x: x[1]) if incl_pcts else ("-", 0.0)
        max_excl_g, max_excl_v = max(excl_pcts, key=lambda x: x[1]) if excl_pcts else ("-", 0.0)
        mean_incl_ms = statistics.mean(incl_ms) if incl_ms else None
        mean_excl_ms = statistics.mean(excl_ms) if excl_ms else None

        rows.append(
            {
                "bucket": b,
                "n_games": n_games,
                "ge3_incl": ge3_incl,
                "ge3_excl": ge3_excl,
                "mean_incl_pct": mean_incl,
                "mean_excl_pct": mean_excl,
                "max_incl_pct": max_incl_v,
                "max_incl_game": max_incl_g,
                "max_excl_pct": max_excl_v,
                "max_excl_game": max_excl_g,
                "mean_incl_ms": mean_incl_ms,
                "mean_excl_ms": mean_excl_ms,
                "status": BUCKET_STATUS.get(b, ""),
                "is_residual": b in ("other_draw_body", "other_mtl_exec"),
            }
        )

    # Sort actionable buckets first by (ge3_incl, mean_incl_pct, mean_excl_pct);
    # keep residuals listed cleanly at the bottom of the ranking table.
    rows.sort(
        key=lambda x: (
            not bool(x["is_residual"]),
            int(x["ge3_incl"]),
            float(x["mean_incl_pct"]),
            float(x["mean_excl_pct"]),
        ),
        reverse=True,
    )
    return rows


def render_markdown(
    selected: Sequence[CaptureRecord],
    all_records: Sequence[CaptureRecord],
    roots: Sequence[str],
) -> str:
    now = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    nq_only = [r for r in selected if r.replay_mode == "nq_worker"]
    sync_only = [r for r in selected if r.replay_mode == "sync_mtl_exec"]

    rank_all = compute_rankings(selected)
    rank_nq = compute_rankings(nq_only)

    lines: List[str] = []
    lines.append("# Cross-Game CPU Census (`nq_worker` / Replay & Host Threads)")
    lines.append("")
    lines.append(
        f"*Generated {now} by `nxnative-toolkit/research/cpu_census.py` across {len(selected)} games "
        f"({len(nq_only)} modern `nq_worker` + {len(sync_only)} legacy `sync mtl_exec` from `t401-captures`).*"
    )
    lines.append("")

    # 1. Games Covered & Provenance / Staleness
    lines.append("## 1. Games Covered & Capture Provenance (Host SHA, Chain, Settings & Staleness)")
    lines.append("")
    lines.append(
        "| Game | Title ID | Date | Opmode | Device | Mode | Host Git SHA / Binary | `DMSH_CHAIN` | Settings | `@frame_ms` | `@gpu_ms` | `@sub_cpu_ms` | `@sub_instr` (M) | Ginst/s | Draws | Active / Total Replay | Flags / Staleness |"
    )
    lines.append(
        "|---|---|---|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|"
    )
    for r in selected:
        f = r.frames
        fms = fmt_opt(f.frame_ms, "{:.2f}") + (" (log)" if f.source == "game.log" and f.frame_ms else "")
        sub_m = fmt_opt(f.sub_instr / 1e6 if f.sub_instr is not None else None, "{:.1f}")
        act_str = f"{r.nq_active}/{r.nq_total} ({pct(r.nq_active, r.nq_total):.0f}%)"
        flags = ", ".join(r.staleness_flags) if r.staleness_flags else "clean"
        sha_part = f"`{r.commit[:9]}`" if r.commit != "unknown" else "`unknown`"
        if r.host_commits:
            sha_part += f" (`{r.host_commits}`)"
        host_col = f"{sha_part} / `{r.binary_name}`"
        chain_col = f"`{r.chain[:12]}`" if r.chain != "unknown" else "`unknown`"
        set_col = format_settings_compact(r.settings)
        lines.append(
            f"| **{r.game}** | `{r.title_id or '-'}` | {r.date_str} | `{r.opmode}` | {r.device} | `{r.replay_mode}` | {host_col} | {chain_col} | {set_col} | "
            f"{fms} | {fmt_opt(f.gpu_ms)} | {fmt_opt(f.sub_cpu_ms)} | {sub_m} | "
            f"{fmt_opt(f.ginst_per_s)} | {fmt_opt(f.draws, '{:.0f}')} | {act_str} | {flags} |"
        )
    lines.append("")
    lines.append("**Capture paths:**")
    for r in selected:
        lines.append(f"- **{r.game}**: `{r.sample_path}` (`{r.binary_name}`)")
    lines.append("")

    # 2. Cross-Game Hotspot Matrix (Inclusive % / Exclusive % of active replay)
    lines.append("## 2. Cross-Game Hotspot Matrix (% of Active Replay Thread)")
    lines.append("")
    lines.append(
        "Cells show **`incl% / excl%`** of active replay samples (and `~ms/f` from `incl% * @sub_cpu_ms` where `frames.tsv` exists). "
        "**Inclusive %** counts non-overlapping subtrees (buckets can overlap, e.g. `geo_draw` calling `encode_args`); "
        "**Exclusive %** partitions every active sample into its deepest matching bucket (columns sum to 100%)."
    )
    lines.append("")
    hdr = "| Bucket | " + " | ".join(r.game for r in selected) + " |"
    sep = "|---|" + "|".join("---:" for _ in selected) + "|"
    lines.append(hdr)
    lines.append(sep)
    for b in BUCKET_ORDER:
        cells = []
        for r in selected:
            ip = pct(r.bucket_incl.get(b, 0), r.nq_active)
            ep = pct(r.bucket_excl.get(b, 0), r.nq_active)
            if r.frames.sub_cpu_ms is not None and ip >= 0.5:
                ms = ip / 100.0 * r.frames.sub_cpu_ms
                cells.append(f"{ip:.1f} / {ep:.1f} ({ms:.2f}ms)")
            else:
                cells.append(f"{ip:.1f} / {ep:.1f}")
        lines.append(f"| `{b}` | " + " | ".join(cells) + " |")
    lines.append("")

    # 3. Ranked Most General Cross-Game CPU Targets
    lines.append("## 3. Cross-Game Hotspot Ranking (Most General Replay Targets)")
    lines.append("")
    lines.append(
        "Ranked by breadth (**# games >= 3% inclusive active replay**), then mean inclusive %, across **all "
        f"{len(selected)} games** (with modern `nq_worker`-only `{len(nq_only)}`-game sub-stats shown alongside so stale `dmhost-t274` sync runs cannot skew priorities)."
    )
    lines.append("")
    lines.append(
        "| Rank | Bucket | Games >=3% (All / nq) | Mean Incl% (All / nq) | Mean Excl% (All / nq) | Max Incl% (Game) | Mean Est ms/f (incl/excl) | PR / Task Status |"
    )
    lines.append("|---:|---|---:|---:|---:|---|---:|---|")
    nq_map = {str(x["bucket"]): x for x in rank_nq}
    rank_idx = 0
    for row in rank_all:
        b = str(row["bucket"])
        nq_row = nq_map.get(b, row)
        if not row["is_residual"]:
            rank_idx += 1
            rlabel = str(rank_idx)
        else:
            rlabel = "-"
        ms_s = (
            f"{fmt_opt(row['mean_incl_ms'])} / {fmt_opt(row['mean_excl_ms'])}"  # type: ignore[arg-type]
        )
        lines.append(
            f"| {rlabel} | `{b}` | {row['ge3_incl']}/{row['n_games']} ({nq_row['ge3_incl']}/{nq_row['n_games']}) | "
            f"{row['mean_incl_pct']:.1f}% ({nq_row['mean_incl_pct']:.1f}%) | "
            f"{row['mean_excl_pct']:.1f}% ({nq_row['mean_excl_pct']:.1f}%) | "
            f"{row['max_incl_pct']:.1f}% ({row['max_incl_game']}) | {ms_s} | {row['status']} |"
        )
    lines.append("")

    # Top 8 callout (explicit actionable targets)
    actionable = [r for r in rank_all if not r["is_residual"]][:8]
    lines.append("### Top 8 Most General Cross-Game CPU Targets")
    lines.append("")
    for i, row in enumerate(actionable, 1):
        b = str(row["bucket"])
        nq_row = nq_map.get(b, row)
        lines.append(
            f"{i}. **`{b}`** — >=3% in **{row['ge3_incl']}/{row['n_games']}** games "
            f"(**{nq_row['ge3_incl']}/{nq_row['n_games']}** modern `nq_worker`), "
            f"mean **{row['mean_incl_pct']:.1f}%** incl / **{row['mean_excl_pct']:.1f}%** excl "
            f"(nq: {nq_row['mean_incl_pct']:.1f}%/{nq_row['mean_excl_pct']:.1f}%), "
            f"max **{row['max_incl_pct']:.1f}%** ({row['max_incl_game']}). "
            f"Status: {row['status']}."
        )
    lines.append("")

    # 4. Auxiliary Host Threads & Game-Thread Host Overhead
    lines.append("## 4. Auxiliary Host Threads (`dm-encode`, `dm-ub-copy`) & Game-Thread Host Overhead")
    lines.append("")
    lines.append(
        "| Game | `dm-encode` Active | `dm-ub-copy` Active | Game `nvn_queue_submit` (mutex) | `nvn_sync_wait` | `nvn_present` | `dm_gate` | Other `nvn_*` |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|")
    for r in selected:
        enc_s = (
            f"{pct(r.dm_encode_active, r.dm_encode_total):.1f}% ({r.dm_encode_active}/{r.dm_encode_total})"
            if r.dm_encode_total > 0
            else "-"
        )
        ubc_s = (
            f"{pct(r.dm_ub_copy_active, r.dm_ub_copy_total):.1f}% ({r.dm_ub_copy_active}/{r.dm_ub_copy_total})"
            if r.dm_ub_copy_total > 0
            else "-"
        )
        go = r.game_host_overhead
        den = max(1, r.game_thread_total_max)
        sub_s = f"{go['nvn_queue_submit']} ({pct(go['nvn_queue_submit'], den):.1f}% / mtx {go['nvn_queue_submit_mutex']})"
        sw_s = f"{go['nvn_sync_wait']} ({pct(go['nvn_sync_wait'], den):.1f}%)"
        pr_s = f"{go['nvn_present']} ({pct(go['nvn_present'], den):.1f}%)"
        gt_s = f"{go['dm_gate']} ({pct(go['dm_gate'], den):.1f}%)"
        on_s = f"{go['other_nvn_host']} ({pct(go['other_nvn_host'], den):.1f}%)"
        lines.append(f"| **{r.game}** | {enc_s} | {ubc_s} | {sub_s} | {sw_s} | {pr_s} | {gt_s} | {on_s} |")
    lines.append("")
    lines.append(
        "*Game-thread host percentages are normalized to single-thread sample count (`game_thread_total_max`), "
        "so multi-threaded command recording can sum above 100% across threads.*"
    )
    lines.append("")

    # 5. Top 5 Raw Symbol Hotspots per Game
    lines.append("## 5. Top 5 Raw Symbol Hotspots per Game (Unbucketed Sanity Check)")
    lines.append("")
    lines.append(
        "Excludes trivial wrappers (`nq_worker`, `mtl_exec`, `draw_body`, `draw`, `dispatch`, `*.cold.*`). "
        "Shows `symbol (incl% / self%)` of active replay samples."
    )
    lines.append("")
    for r in selected:
        top5_i = ", ".join(
            f"`{sym}` ({pct(ic, r.nq_active):.1f}%/{pct(ec, r.nq_active):.1f}%)"
            for sym, ic, ec in r.top_raw_incl[:5]
        )
        top5_e = ", ".join(
            f"`{sym}` ({pct(ec, r.nq_active):.1f}% self)"
            for sym, ic, ec in r.top_raw_excl[:5]
        )
        lines.append(f"- **{r.game}** (`{r.replay_mode}`, active={r.nq_active}):")
        lines.append(f"  - Top incl: {top5_i or '-'}")
        lines.append(f"  - Top self: {top5_e or '-'}")
    lines.append("")

    # 6. Before/After PR & Alternate Capture Notes (when multiple captures exist for a game)
    by_game: Dict[str, List[CaptureRecord]] = collections.defaultdict(list)
    for r in all_records:
        by_game[r.game].append(r)
    multi = [(g, lst) for g, lst in sorted(by_game.items()) if len(lst) > 1]
    if multi:
        lines.append("## 6. Multi-Capture Comparison (Baseline vs Post-PR / Variants)")
        lines.append("")
        lines.append(
            "| Game | Capture Dir / File | Date | Mode | `@sub_cpu_ms` | Active | Top 3 Inclusive Buckets | Flags |"
        )
        lines.append("|---|---|---|---|---:|---:|---|---|")
        for g, lst in multi:
            for r in sorted(lst, key=lambda x: x.date_str):
                rel = os.path.basename(r.run_dir) + "/" + os.path.basename(r.sample_path)
                top3 = sorted(
                    ((b, pct(r.bucket_incl.get(b, 0), r.nq_active)) for b in BUCKET_ORDER if b not in ("other_draw_body", "other_mtl_exec")),
                    key=lambda x: x[1],
                    reverse=True,
                )[:3]
                t3s = ", ".join(f"`{b}` {v:.1f}%" for b, v in top3)
                fl = ", ".join(r.staleness_flags) if r.staleness_flags else "clean"
                lines.append(
                    f"| {g} | `{rel}` | {r.date_str} | `{r.replay_mode}` | {fmt_opt(r.frames.sub_cpu_ms)} | "
                    f"{r.nq_active}/{r.nq_total} | {t3s} | {fl} |"
                )
        lines.append("")

    return "\n".join(lines)


def record_to_json(rec: CaptureRecord) -> Dict[str, object]:
    return {
        "game": rec.game,
        "title_id": rec.title_id,
        "sample_path": rec.sample_path,
        "date": rec.date_str,
        "binary": rec.binary_name,
        "host_git_sha": rec.commit,
        "host_commits": rec.host_commits or None,
        "host_sha256": rec.host_sha256 or None,
        "dmsh_chain": rec.chain,
        "enc_thread": rec.enc_thread,
        "opmode": rec.opmode,
        "device": rec.device,
        "replay_mode": rec.replay_mode,
        "settings": rec.settings,
        "settings_summary": format_settings_compact(rec.settings),
        "staleness_flags": rec.staleness_flags,
        "frames": dataclasses.asdict(rec.frames),
        "nq_total": rec.nq_total,
        "nq_idle": rec.nq_idle,
        "nq_active": rec.nq_active,
        "bucket_incl_pct": {
            b: round(pct(rec.bucket_incl.get(b, 0), rec.nq_active), 2) for b in BUCKET_ORDER
        },
        "bucket_excl_pct": {
            b: round(pct(rec.bucket_excl.get(b, 0), rec.nq_active), 2) for b in BUCKET_ORDER
        },
        "dm_encode_active_pct": round(pct(rec.dm_encode_active, rec.dm_encode_total), 2)
        if rec.dm_encode_total
        else None,
        "dm_ub_copy_active_pct": round(pct(rec.dm_ub_copy_active, rec.dm_ub_copy_total), 2)
        if rec.dm_ub_copy_total
        else None,
        "game_host_overhead": rec.game_host_overhead,
        "top_raw_incl": [
            {
                "symbol": s,
                "incl_samples": ic,
                "excl_samples": ec,
                "incl_pct": round(pct(ic, rec.nq_active), 2),
                "excl_pct": round(pct(ec, rec.nq_active), 2),
            }
            for s, ic, ec in rec.top_raw_incl[:5]
        ],
    }


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(
        description="Cross-Game CPU Census over nxnative macOS `sample.txt` + `frames.tsv` captures."
    )
    ap.add_argument(
        "--roots",
        nargs="+",
        default=list(DEFAULT_SEARCH_ROOTS),
        help="Directories to auto-discover sample*.txt captures (default: standard OoT runs & 2TB captures).",
    )
    ap.add_argument(
        "--sample",
        nargs="+",
        default=[],
        help="Explicit sample.txt paths to analyze (if given without --roots override, skips auto-discovery unless --also-discover is set).",
    )
    ap.add_argument(
        "--also-discover",
        action="store_true",
        help="When --sample is passed, also run auto-discovery on --roots.",
    )
    ap.add_argument(
        "--all",
        action="store_true",
        help="Include all discovered captures in the main matrix instead of picking 1 newest cleanest capture per game.",
    )
    ap.add_argument(
        "--prefer-baseline",
        action="store_true",
        help="Prefer clean baseline captures over post-PR / experimental branch captures when selecting 1 per game.",
    )
    ap.add_argument(
        "--min-samples",
        type=int,
        default=100,
        help="Minimum active replay samples required to include a capture (default: 100).",
    )
    ap.add_argument(
        "--out",
        default="",
        help="Write Markdown report to this path (default: stdout).",
    )
    ap.add_argument(
        "--json",
        dest="json_out",
        default="",
        help="Optional path to write structured JSON census output.",
    )
    args = ap.parse_args(argv)

    paths: List[str] = []
    if args.sample:
        paths.extend(os.path.abspath(p) for p in args.sample)
        if args.also_discover:
            paths.extend(discover_sample_files(args.roots))
    else:
        paths = discover_sample_files(args.roots)

    # Deduplicate preserving order
    seen: Set[str] = set()
    uniq_paths: List[str] = []
    for p in paths:
        if p not in seen and os.path.exists(p):
            seen.add(p)
            uniq_paths.append(p)

    all_records: List[CaptureRecord] = []
    for p in uniq_paths:
        rec = analyze_capture(p)
        if rec is None:
            continue
        if rec.nq_active < args.min_samples:
            continue
        all_records.append(rec)

    if not all_records:
        sys.stderr.write("cpu_census: no valid sample captures found.\n")
        return 1

    if args.all:
        selected = sorted(all_records, key=lambda r: (r.game, r.date_str))
    else:
        by_game: Dict[str, List[CaptureRecord]] = collections.defaultdict(list)
        for r in all_records:
            by_game[r.game].append(r)
        selected = []
        for g in sorted(by_game.keys()):
            best = max(by_game[g], key=lambda r: candidate_score(r, args.prefer_baseline))
            selected.append(best)
        # Sort selected: modern nq_worker first (descending active samples), then legacy sync
        selected.sort(
            key=lambda r: (r.replay_mode != "nq_worker", -(r.frames.sub_cpu_ms or 0.0), r.game)
        )

    md = render_markdown(selected, all_records, args.roots)
    if args.out:
        os.makedirs(os.path.dirname(os.path.abspath(args.out)), exist_ok=True)
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(md)
        sys.stderr.write(
            f"cpu_census: wrote {args.out} ({len(selected)} games selected from {len(all_records)} captures)\n"
        )
    else:
        sys.stdout.write(md)

    if args.json_out:
        payload = {
            "generated_at": datetime.datetime.now().isoformat(timespec="seconds"),
            "selected": [record_to_json(r) for r in selected],
            "rankings_all": compute_rankings(selected),
            "rankings_nq_worker": compute_rankings(
                [r for r in selected if r.replay_mode == "nq_worker"]
            ),
        }
        os.makedirs(os.path.dirname(os.path.abspath(args.json_out)), exist_ok=True)
        with open(args.json_out, "w", encoding="utf-8") as f:
            json.dump(payload, f, indent=2)
        sys.stderr.write(f"cpu_census: wrote JSON to {args.json_out}\n")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
