#!/usr/bin/env python3
"""Offline render-pass census over nxnative passdump logs (game.log).

Zero-dependency Python 3.9+ stdlib tool. Reads `[pass]` lines from one or more
passdump directories (or auto-discovers `<root>/*/passdumps/*/` via `--root`)
and summarizes render-pass split / load-store traffic opportunities (MB/frame)
for active host rules, parked/conditional directions, and remaining unexplained
pass-close reasons.
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import glob
import json
import os
import re
import sys
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

# Accurate bytes-per-pixel for standard Metal render-target pixel formats
# (MTLPixelFormat enum values from Metal/MTLPixelFormat.h).
MTL_BPP: Dict[int, int] = {
    # 1-byte formats
    1: 1, 10: 1, 11: 1, 12: 1, 13: 1, 14: 1, 253: 1,
    # 2-byte formats
    20: 2, 22: 2, 23: 2, 24: 2, 25: 2, 30: 2, 31: 2, 32: 2, 33: 2, 34: 2,
    40: 2, 41: 2, 42: 2, 43: 2, 250: 2,
    # 4-byte formats
    53: 4, 54: 4, 55: 4, 60: 4, 62: 4, 63: 4, 64: 4, 65: 4,
    70: 4, 71: 4, 72: 4, 73: 4, 74: 4, 80: 4, 81: 4,
    90: 4, 91: 4, 92: 4, 93: 4, 94: 4, 252: 4, 255: 4,
    # 5-byte depth32f + stencil8 (4B depth + 1B stencil)
    260: 5,
    # 8-byte formats
    103: 8, 104: 8, 105: 8, 110: 8, 112: 8, 113: 8, 114: 8, 115: 8,
    # 16-byte formats
    123: 16, 124: 16, 125: 16,
}

# NVN host command opcodes (dm/gfx/nvn/nvn_obj.h)
OP_END = 0
OP_REPORT_COUNTER = 5
OP_COPY_B2B = 6
OP_UPDATE_UB = 7
OP_DISPATCH = 27
OP_BARRIER = 28
OP_COPY_B2T = 31
OP_COPY_T2B = 34
OP_COPY_T2T = 36
COPY_OPS = frozenset({OP_COPY_B2B, OP_COPY_B2T, OP_COPY_T2B, OP_COPY_T2T})

RE_PASS_LINE = re.compile(r"^\[pass\]\s+F(\d+)\s+(\S+)\s+(.*)$")
RE_P_COLOR = re.compile(
    r"^(\d+)\s+c(\d+)\s+ser=(\d+)\s+fmt=(\d+)\s+(\d+)x(\d+)\s+ms(\d+)\s+lv(\d+)\s+sl(\d+)\s+(\S+)"
)
RE_P_DS = re.compile(
    r"^(\d+)\s+([ds])\s+ser=(\d+)\s+fmt=(\d+)\s+(\d+)x(\d+)\s+(\S+)"
)
RE_P_ATTLESS = re.compile(r"^(\d+)\s+attachment-less\s+(\d+)x(\d+)")
RE_L_LAYERED = re.compile(r"^(\d+)\s+layered pass:\s+(\d+)\s+layers")
RE_L_SLICE = re.compile(r"^(\d+)\s+slice-merged pass:\s+layers\s+(\d+)-(\d+)")
RE_Z_STORE = re.compile(r"^(\d+)\s+([cds])\s+ser=(\d+)\s+lv(\d+)\s+sl(\d+)\s+(\S+)\s+why=(\d+)")
RE_U_STATE = re.compile(r"^(\d+)\s+([cds])\s+ser=(\d+)\s+lv(\d+)\s+sl(\d+)\s+runtime=(\S+).*?\bload=(\d+)")
RE_D_STATE = re.compile(r"^(\d+)\s+.*\bwm=(0x[0-9a-fA-F]+|\d+)\b.*\bdt=(\d+)\s+dw=(\d+)")
RE_d_DEPTH = re.compile(r"^(\d+)\s+.*\bdt=(\d+)\s+dw=(\d+)")
RE_R_READ = re.compile(r"^(\d+)\s+st(\d+)\s+ser=(\d+)")
RE_W_BIND = re.compile(r"^(\d+)\s+st(\d+)\s+reg\d+\s+tid=\d+\s+(\S+)\s+ser=(\d+).*target=(\d+)")
RE_T_COPY = re.compile(r"^src=(\d+)\s+lv\d+\s+sl\d+.*dst=(\d+)")
RE_O_OP = re.compile(r"^cmd=\S+\s+pass=(\d+)\s+op=(\d+)")
RE_C_CLR = re.compile(r"^(\d+)\s+.*ser=(\d+)")
RE_E_REASON = re.compile(r"^(\d+)\s+(.*)$")


@dataclasses.dataclass
class Attachment:
    kind: str  # "c", "d", "s"
    slot: int
    ser: int
    fmt: int
    w: int
    h: int
    ms: int = 1
    lv: int = 0
    sl: int = 0
    load_action: str = "load"
    store_action: str = "store"
    written: bool = True
    u_unwritten_load: bool = False

    def key(self) -> Tuple[str, int, int, int]:
        return (self.kind, self.ser, self.lv, self.sl)

    def nbytes(self, layers: int = 1) -> int:
        bpp = MTL_BPP.get(self.fmt, 4)
        return bpp * self.w * self.h * max(1, self.ms) * max(1, layers)


@dataclasses.dataclass
class PassInfo:
    pid: int
    frame: int
    colors: List[Attachment] = dataclasses.field(default_factory=list)
    depth: Optional[Attachment] = None
    layers: int = 1
    draws: int = 0
    dispatches: int = 0
    reads: Set[Tuple[int, int]] = dataclasses.field(default_factory=set)  # (stage, ser)
    texu_unknown: bool = False
    barriers: int = 0
    close_reason: str = ""
    close_tag: str = ""
    ops_after: List[int] = dataclasses.field(default_factory=list)
    copies_after: List[Tuple[int, int]] = dataclasses.field(default_factory=list)  # (src_ser, dst_ser)
    clears_after: Set[int] = dataclasses.field(default_factory=set)
    reports_after: int = 0
    dispatches_after: int = 0
    reads_after: Set[Tuple[int, int]] = dataclasses.field(default_factory=set)
    texu_after: bool = False
    has_rast_discard: bool = False
    has_sbufp_rw: bool = False
    wm_or: int = 0
    any_dt_dw: bool = False
    has_fbfetch: bool = False

    def all_atts(self) -> List[Attachment]:
        return self.colors + ([self.depth] if self.depth else [])

    def rt_sig(self) -> Tuple[Tuple[str, int, int, int], ...]:
        return tuple(a.key() for a in self.all_atts())

    def color_sig(self) -> Tuple[Tuple[str, int, int, int], ...]:
        return tuple(a.key() for a in self.colors)

    def att_sers(self) -> Set[int]:
        return {a.ser for a in self.all_atts()}

    def written_sers(self) -> Set[int]:
        return {a.ser for a in self.all_atts() if a.store_action == "store"}

    def load_bytes(self) -> int:
        return sum(a.nbytes(self.layers) for a in self.all_atts() if a.load_action == "load")

    def store_bytes(self) -> int:
        return sum(a.nbytes(self.layers) for a in self.all_atts() if a.store_action == "store")

    def traffic_bytes(self) -> int:
        return self.load_bytes() + self.store_bytes()


def normalize_reason(tag: str, text: str) -> str:
    s = re.sub(r":\d+", "", text.strip())
    s = re.sub(r"addr=0x[0-9a-fA-F]+.*", "addr=...", s)
    s = re.sub(r"layer \d+", "layer N", s)
    return f"{tag}: {s}"


def parse_passdump_log(log_path: Path) -> Tuple[List[PassInfo], int]:
    """Parse `[pass]` lines from a passdump game.log into ordered PassInfo objects."""
    passes: List[PassInfo] = []
    by_pid: Dict[int, PassInfo] = {}
    cur: Optional[PassInfo] = None
    in_pass = False
    rast_discard_on = False
    frames_with_p: Set[int] = set()

    def get_pass(pid: int, frame: int) -> PassInfo:
        p = by_pid.get(pid)
        if p is None:
            p = PassInfo(pid=pid, frame=frame)
            by_pid[pid] = p
            passes.append(p)
        return p

    with log_path.open("r", encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.startswith("[pass] "):
                continue
            m = RE_PASS_LINE.match(line)
            if not m:
                continue
            frame = int(m.group(1))
            tag = m.group(2)
            body = m.group(3)

            if tag == "P":
                mc = RE_P_COLOR.match(body)
                if mc:
                    pid = int(mc.group(1))
                    cur = get_pass(pid, frame)
                    in_pass = True
                    frames_with_p.add(frame)
                    if rast_discard_on:
                        cur.has_rast_discard = True
                    cur.colors.append(Attachment(
                        kind="c", slot=int(mc.group(2)), ser=int(mc.group(3)),
                        fmt=int(mc.group(4)), w=int(mc.group(5)), h=int(mc.group(6)),
                        ms=int(mc.group(7)), lv=int(mc.group(8)), sl=int(mc.group(9)),
                        load_action=mc.group(10),
                    ))
                    continue
                md = RE_P_DS.match(body)
                if md:
                    pid = int(md.group(1))
                    cur = get_pass(pid, frame)
                    in_pass = True
                    frames_with_p.add(frame)
                    if rast_discard_on:
                        cur.has_rast_discard = True
                    cur.depth = Attachment(
                        kind=md.group(2), slot=0, ser=int(md.group(3)),
                        fmt=int(md.group(4)), w=int(md.group(5)), h=int(md.group(6)),
                        load_action=md.group(7),
                    )
                    continue
                ma = RE_P_ATTLESS.match(body)
                if ma:
                    pid = int(ma.group(1))
                    cur = get_pass(pid, frame)
                    in_pass = True
                    frames_with_p.add(frame)
                    if rast_discard_on:
                        cur.has_rast_discard = True
                    continue

            elif tag == "L":
                ml = RE_L_LAYERED.match(body)
                if ml:
                    p = by_pid.get(int(ml.group(1)))
                    if p:
                        p.layers = max(p.layers, int(ml.group(2)))
                    continue
                ms = RE_L_SLICE.match(body)
                if ms:
                    p = by_pid.get(int(ms.group(1)))
                    if p:
                        p.layers = max(p.layers, int(ms.group(3)) - int(ms.group(2)) + 1)

            elif tag in ("d", "m"):
                tok = body.split(None, 1)[0]
                if tok.isdigit():
                    p = by_pid.get(int(tok))
                    if p:
                        p.draws += 1
                        if tag == "d":
                            md2 = RE_d_DEPTH.match(body)
                            if md2 and (md2.group(2) == "1" or md2.group(3) == "1"):
                                p.any_dt_dw = True

            elif tag == "D":
                mD = RE_D_STATE.match(body)
                if mD:
                    p = by_pid.get(int(mD.group(1)))
                    if p:
                        p.wm_or |= int(mD.group(2), 0)
                        if mD.group(3) == "1" or mD.group(4) == "1":
                            p.any_dt_dw = True

            elif tag == "N":
                tok = body.split(None, 1)[0]
                if tok.isdigit() and ("from the tile" in body or "feedback" in body or "fbfetch" in body):
                    p = by_pid.get(int(tok))
                    if p:
                        p.has_fbfetch = True

            elif tag == "g":
                tok = body.split(None, 1)[0]
                if tok.isdigit():
                    p = by_pid.get(int(tok))
                    if p and in_pass and p is cur:
                        p.dispatches += 1
                    elif cur:
                        cur.dispatches_after += 1

            elif tag == "R":
                mr = RE_R_READ.match(body)
                if mr:
                    pid, st, ser = int(mr.group(1)), int(mr.group(2)), int(mr.group(3))
                    p = by_pid.get(pid)
                    if p and in_pass and p is cur:
                        p.reads.add((st, ser))
                    elif cur:
                        cur.reads_after.add((st, ser))

            elif tag == "W":
                mw = RE_W_BIND.match(body)
                if mw:
                    kind_tok, target = mw.group(3), int(mw.group(5))
                    if target == 9 or kind_tok != "real":
                        if in_pass and cur:
                            cur.texu_unknown = True
                        elif cur:
                            cur.texu_after = True

            elif tag == "I":
                if cur:
                    if in_pass:
                        cur.barriers += 1
                    else:
                        cur.ops_after.append(OP_BARRIER)
                    if "ends the pass" in body:
                        cur.close_tag = "I"
                        cur.close_reason = normalize_reason("I", body.split(None, 1)[1] if " " in body else body)
                        in_pass = False

            elif tag in ("E", "M"):
                me = RE_E_REASON.match(body)
                if not me:
                    continue
                pid, reason_txt = int(me.group(1)), me.group(2)
                if reason_txt.startswith(("conditional render", "render enable", "same-target continuation", "set_rt ", "no slice merge")):
                    continue
                p = by_pid.get(pid)
                if p:
                    if not p.close_reason or tag == "M":
                        p.close_tag = tag
                        p.close_reason = normalize_reason(tag, reason_txt)
                    if p is cur:
                        in_pass = False

            elif tag == "Z":
                mz = RE_Z_STORE.match(body)
                if mz:
                    pid, kind, ser, lv, sl, action = (
                        int(mz.group(1)), mz.group(2), int(mz.group(3)),
                        int(mz.group(4)), int(mz.group(5)), mz.group(6),
                    )
                    p = by_pid.get(pid)
                    if p:
                        for a in p.all_atts():
                            if a.kind == kind and a.ser == ser and a.lv == lv and a.sl == sl:
                                a.store_action = action
                        if p is cur:
                            in_pass = False

            elif tag == "U":
                mu = RE_U_STATE.match(body)
                if mu:
                    pid, kind, ser, lv, sl, rt, uload = (
                        int(mu.group(1)), mu.group(2), int(mu.group(3)),
                        int(mu.group(4)), int(mu.group(5)), mu.group(6), int(mu.group(7)),
                    )
                    p = by_pid.get(pid)
                    if p:
                        for a in p.all_atts():
                            if a.kind == kind and a.ser == ser and a.lv == lv and a.sl == sl:
                                a.written = (rt == "written")
                                if rt == "unwritten" and uload == 1:
                                    a.u_unwritten_load = True

            elif tag == "o":
                mo = RE_O_OP.match(body)
                if mo and cur and not in_pass:
                    cur.ops_after.append(int(mo.group(2)))

            elif tag == "t":
                mt = RE_T_COPY.match(body)
                if mt and cur:
                    cur.copies_after.append((int(mt.group(1)), int(mt.group(2))))

            elif tag == "c":
                mc2 = RE_C_CLR.match(body)
                if mc2 and cur and "recorded" in body:
                    cur.clears_after.add(int(mc2.group(2)))

            elif tag == "Q":
                if cur and (body.startswith("report ") or body.startswith("report_value ")):
                    cur.reports_after += 1

            elif tag == "Y":
                if "rasterizer discard 1" in body or "rast_discard=1" in body:
                    rast_discard_on = True
                    if in_pass and cur:
                        cur.has_rast_discard = True
                elif "rasterizer discard 0" in body or "rast_discard=0" in body:
                    rast_discard_on = False

            elif tag == "j":
                tok = body.split(None, 1)[0]
                p = by_pid.get(int(tok)) if tok.isdigit() else None
                if " discard=1" in body or " rast_discard=1" in body:
                    if p:
                        p.has_rast_discard = True
                    else:
                        rast_discard_on = True
                if " feedback=1" in body and p:
                    p.has_fbfetch = True

            elif tag == "B":
                if " sbufp " in body and (" rw " in body or body.endswith(" rw")):
                    tok = body.split(None, 1)[0]
                    p = by_pid.get(int(tok)) if tok.isdigit() else None
                    if p:
                        p.has_sbufp_rw = True
                    elif cur:
                        cur.has_sbufp_rw = True

    return passes, max(1, len(frames_with_p))


def _shared_boundary_bytes(a1: PassInfo, a2: PassInfo) -> int:
    """Bytes saved if a1 and a2 merge on their shared attachments (store of a1 + load of a2)."""
    m1 = {a.key(): a for a in a1.all_atts()}
    total = 0
    for a2_att in a2.all_atts():
        a1_att = m1.get(a2_att.key())
        if a1_att is not None:
            if a1_att.store_action == "store":
                total += a1_att.nbytes(a1.layers)
            if a2_att.load_action == "load":
                total += a2_att.nbytes(a2.layers)
    return total


def analyze_passes(passes: Sequence[PassInfo], n_frames: int, top_unexplained: int = 5) -> dict:
    """Compute census metrics for one passdump."""
    mb = lambda b: round(b / (1_000_000.0 * n_frames), 3)
    per_f = lambda n: round(n / n_frames, 2)

    total_traffic = sum(p.traffic_bytes() for p in passes)
    explained_idx: Set[int] = set()

    # 1. A->B->A Hoist (DM_NVN_RP_HOIST)
    hoist = {
        "phase1_cnt": 0, "phase1_bytes": 0,
        "phase3_cnt": 0, "phase3_bytes": 0,
        "phase4_cnt": 0, "phase4_bytes": 0,
        "hazard_cnt": 0, "hazard_bytes": 0,
        "other_blocked_cnt": 0, "other_blocked_bytes": 0,
    }
    hoist_blockers: Dict[str, int] = collections.Counter()
    hoist_blocker_bytes: Dict[str, int] = collections.Counter()

    n = len(passes)
    for i in range(n):
        sig = passes[i].rt_sig()
        if not sig:
            continue
        # Find next pass with identical RT signature
        nxt = -1
        for k in range(i + 1, n):
            if passes[k].rt_sig() == sig:
                nxt = k
                break
        if nxt <= i + 1:
            continue
        mid = passes[i + 1 : nxt]
        ns = len(mid)
        saved = _shared_boundary_bytes(passes[i], passes[nxt])
        if saved == 0:
            continue

        a1_written = passes[i].written_sers()
        a1_reads = {s for _, s in passes[i].reads}
        mid_written = set().union(*(m.written_sers() for m in mid))
        mid_reads = set().union(*({s for _, s in m.reads} | {s for _, s in m.reads_after} for m in mid))
        mid_reads |= {s for _, s in passes[i].reads_after}
        for p in [passes[i], *mid]:
            for src, dst in p.copies_after:
                mid_reads.add(src)
                mid_written.add(dst)
        a2_reads = {s for _, s in passes[nxt].reads}
        a2_written = passes[nxt].written_sers()

        # Algebraic hazard check:
        # - Hoisting B before A1 (B -> A1+A2) swaps (A1, B); B still executes before A2,
        #   so A2 reading B is preserved! Only (A1 <-> B) hazards block hoist-before-A1.
        # - Sinking B after A2 (A1+A2 -> B) swaps (B, A2); B still executes after A1,
        #   so B reading A1 is preserved! Only (B <-> A2) hazards block sink-after-A2.
        a1_ssbo = passes[i].has_rast_discard or passes[i].has_sbufp_rw
        mid_ssbo = any(m.has_rast_discard or m.has_sbufp_rw for m in mid)
        a2_ssbo = passes[nxt].has_rast_discard or passes[nxt].has_sbufp_rw
        hoist_tex_haz = bool((mid_reads & a1_written) or (mid_written & a1_reads) or (mid_written & passes[i].att_sers()))
        sink_tex_haz = bool((a2_reads & mid_written) or (a2_written & mid_reads) or (mid_written & passes[nxt].att_sers()))
        hoist_haz = hoist_tex_haz or a1_ssbo or mid_ssbo
        sink_haz = sink_tex_haz or mid_ssbo or a2_ssbo
        if hoist_haz and sink_haz:
            hoist["hazard_cnt"] += 1
            hoist["hazard_bytes"] += saved
            explained_idx.add(i)
            continue

        inter_ops: Set[int] = set()
        has_copy = False
        has_disp = False
        for p in [passes[i], *mid]:
            inter_ops.update(p.ops_after)
            if p.copies_after or (COPY_OPS & set(p.ops_after)):
                has_copy = True
            if p.dispatches or p.dispatches_after or (OP_DISPATCH in p.ops_after):
                has_disp = True
        has_zero_draw = any(m.draws == 0 for m in mid)
        has_op_end = (OP_END in inter_ops) or any("mtl_sub_commit" in p.close_reason for p in [passes[i], *mid])
        has_update_ub = OP_UPDATE_UB in inter_ops
        has_barrier = (OP_BARRIER in inter_ops) or any(m.barriers > 0 for m in mid)

        blockers: List[str] = []
        if ns > 8:
            blockers.append("nS>8")
        if has_zero_draw:
            blockers.append("0draw")
        if has_op_end:
            blockers.append("OP_END")
        if has_copy:
            blockers.append("COPY")
        if has_disp:
            blockers.append("DISP")
        if has_update_ub:
            blockers.append("UPDATE_UB")

        for b in blockers:
            hoist_blockers[b] += 1
            hoist_blocker_bytes[b] += saved

        if has_op_end:
            hoist["phase4_cnt"] += 1
            hoist["phase4_bytes"] += saved
        elif has_copy or has_disp or has_barrier:
            hoist["phase3_cnt"] += 1
            hoist["phase3_bytes"] += saved
        elif not blockers:
            hoist["phase1_cnt"] += 1
            hoist["phase1_bytes"] += saved
        else:
            hoist["other_blocked_cnt"] += 1
            hoist["other_blocked_bytes"] += saved
        explained_idx.add(i)

    # 2. RT_TEXU (DM_NVN_RT_TEXU) + OP_END direct A->OP_END->A + mdx_mask + pass_split
    rt_texu_clean_cnt = rt_texu_clean_bytes = 0
    rt_texu_unk_cnt = rt_texu_unk_bytes = 0
    op_end_direct_cnt = op_end_direct_bytes = 0
    mdx_cnt = mdx_bytes = mdx_with_report = 0
    pass_split_cnt = pass_split_bytes = 0

    for i in range(n - 1):
        p1, p2 = passes[i], passes[i + 1]
        if "multi-draw masking" in p1.close_reason or "mdx_mask" in p1.close_reason:
            b = _shared_boundary_bytes(p1, p2) if p1.rt_sig() == p2.rt_sig() else p1.store_bytes()
            mdx_cnt += 1
            mdx_bytes += b
            if p1.reports_after > 0 or (OP_REPORT_COUNTER in p1.ops_after):
                mdx_with_report += 1
            explained_idx.add(i)
        if "pass_split_try" in p1.close_reason:
            b = _shared_boundary_bytes(p1, p2) if p1.rt_sig() == p2.rt_sig() else p1.store_bytes()
            pass_split_cnt += 1
            pass_split_bytes += b
            explained_idx.add(i)

        if p1.rt_sig() and p1.rt_sig() == p2.rt_sig():
            saved = _shared_boundary_bytes(p1, p2)
            if saved == 0:
                continue
            is_op_end = (OP_END in p1.ops_after) or ("mtl_sub_commit" in p1.close_reason)
            if is_op_end:
                op_end_direct_cnt += 1
                op_end_direct_bytes += saved
                explained_idx.add(i)
                continue
            has_unk = p1.texu_unknown or p1.texu_after or p2.texu_unknown
            is_texu_reason = ("bindless-buffer" in p1.close_reason) or ("samples an attachment" in p1.close_reason)
            if not (has_unk or is_texu_reason):
                continue
            inter_reads = {s for _, s in p1.reads_after} | {src for src, _ in p1.copies_after}
            if has_unk:
                rt_texu_unk_cnt += 1
                rt_texu_unk_bytes += saved
                explained_idx.add(i)
            elif not (inter_reads & p1.written_sers()):
                rt_texu_clean_cnt += 1
                rt_texu_clean_bytes += saved
                explained_idx.add(i)

    # 3. [C]<->[C,D] Depth Continuation (DM_NVN_RT_SUB_DEPTH)
    sub_depth = {
        "preattach_clean_cnt": 0, "preattach_clean_bytes": 0,
        "drop_clean_cnt": 0, "drop_clean_bytes": 0,
        "blocked_cnt": 0, "blocked_bytes": 0,
    }
    for i in range(n - 1):
        p1, p2 = passes[i], passes[i + 1]
        if not p1.colors or p1.color_sig() != p2.color_sig():
            continue
        if (p1.depth is None) == (p2.depth is None):
            continue
        is_preattach = (p1.depth is None) and (p2.depth is not None) and (p2.depth.load_action == "load")
        is_drop = (p1.depth is not None) and (p2.depth is None)
        if not (is_preattach or is_drop):
            continue
        saved = _shared_boundary_bytes(p1, p2)
        if saved == 0:
            continue
        blocked = bool(
            (COPY_OPS & set(p1.ops_after))
            or p1.copies_after
            or p1.dispatches_after
            or (OP_DISPATCH in p1.ops_after)
            or (OP_END in p1.ops_after)
            or (OP_BARRIER in p1.ops_after)
            or "mtl_sub_commit" in p1.close_reason
        )
        if blocked:
            sub_depth["blocked_cnt"] += 1
            sub_depth["blocked_bytes"] += saved
        elif is_preattach:
            sub_depth["preattach_clean_cnt"] += 1
            sub_depth["preattach_clean_bytes"] += saved
        else:
            sub_depth["drop_clean_cnt"] += 1
            sub_depth["drop_clean_bytes"] += saved
        explained_idx.add(i)

    # 4. Dead Stores (DM_NVN_DEAD_STORE): DdClr and DdEOFd
    dd_clr_cnt = dd_clr_bytes = 0
    dd_eofd_cnt = dd_eofd_bytes = 0
    for i, p in enumerate(passes):
        for att in p.all_atts():
            if att.store_action != "store":
                continue
            ser = att.ser
            read_before_clr = False
            cleared_before_read = False
            ever_read = False
            # Check ops immediately after pass i
            if any(s == ser for _, s in p.reads_after) or any(src == ser for src, _ in p.copies_after):
                read_before_clr = True
                ever_read = True
            elif ser in p.clears_after:
                cleared_before_read = True
            if not ever_read and not cleared_before_read:
                for k in range(i + 1, n):
                    pk = passes[k]
                    # Read as shader texture or attachment load?
                    att_match = [a for a in pk.all_atts() if a.ser == ser]
                    if any(a.load_action == "load" for a in att_match) or any(s == ser for _, s in pk.reads):
                        read_before_clr = True
                        ever_read = True
                        break
                    if any(a.load_action == "clear" for a in att_match):
                        cleared_before_read = True
                        break
                    if any(s == ser for _, s in pk.reads_after) or any(src == ser for src, _ in pk.copies_after):
                        read_before_clr = True
                        ever_read = True
                        break
                    if ser in pk.clears_after:
                        cleared_before_read = True
                        break
            if cleared_before_read and not read_before_clr:
                dd_clr_cnt += 1
                dd_clr_bytes += att.nbytes(p.layers)
            elif not ever_read and att.kind in ("d", "s"):
                dd_eofd_cnt += 1
                dd_eofd_bytes += att.nbytes(p.layers)

    # 4b. Dead Loads (unwritten attachment loaded when no draw writes color slot / tests or writes depth)
    dl_c_cnt = dl_c_bytes = 0
    dl_d_cnt = dl_d_bytes = 0
    for p in passes:
        if not p.has_fbfetch:
            for a in p.colors:
                if a.u_unwritten_load and ((p.wm_or >> (a.slot * 4)) & 0xF) == 0:
                    dl_c_cnt += 1
                    dl_c_bytes += a.nbytes(p.layers)
        if p.depth is not None and p.depth.kind == "d" and p.depth.u_unwritten_load and not p.any_dt_dw:
            a = p.depth
            bpp = 4 if a.fmt == 260 else MTL_BPP.get(a.fmt, 4)
            dl_d_cnt += 1
            dl_d_bytes += bpp * a.w * a.h * max(1, a.ms) * max(1, p.layers)

    # 5. Z-Prepass / HSR
    zpre_clean_cnt = zpre_clean_draws = 0
    zpre_read_cnt = zpre_read_draws = 0
    for i, p in enumerate(passes):
        if p.colors or p.depth is None or p.draws == 0:
            continue
        dser = p.depth.ser
        inter_reads = sum(1 for _, s in p.reads_after if s == dser) + sum(1 for src, _ in p.copies_after if src == dser)
        for k in range(i + 1, n):
            pk = passes[k]
            if pk.colors and pk.depth is not None and pk.depth.ser == dser and pk.depth.load_action == "load":
                if inter_reads == 0:
                    zpre_clean_cnt += 1
                    zpre_clean_draws += p.draws
                else:
                    zpre_read_cnt += 1
                    zpre_read_draws += p.draws
                break
            inter_reads += sum(1 for _, s in pk.reads if s == dser)
            inter_reads += sum(1 for _, s in pk.reads_after if s == dser)
            inter_reads += sum(1 for src, _ in pk.copies_after if src == dser)
            if pk.depth is not None and pk.depth.ser == dser and pk.depth.load_action == "clear":
                break

    # 6. Top Remaining Unexplained Split Reasons
    unexp_bytes: Dict[str, int] = collections.Counter()
    unexp_cnt: Dict[str, int] = collections.Counter()
    for i, p in enumerate(passes):
        if i in explained_idx:
            continue
        if p.close_tag not in ("E", "M") or not p.close_reason:
            continue
        b = p.store_bytes()
        if i + 1 < n and p.rt_sig() == passes[i + 1].rt_sig():
            b = _shared_boundary_bytes(p, passes[i + 1])
        if b == 0:
            continue
        unexp_cnt[p.close_reason] += 1
        unexp_bytes[p.close_reason] += b

    top_unexp = [
        {"reason": r, "cnt": per_f(unexp_cnt[r]), "mb_f": mb(b)}
        for r, b in unexp_bytes.most_common(top_unexplained)
    ]

    return {
        "frames": n_frames,
        "passes": per_f(len(passes)),
        "total_mb_f": mb(total_traffic),
        "hoist": {
            "phase1_cnt": per_f(hoist["phase1_cnt"]), "phase1_mb": mb(hoist["phase1_bytes"]),
            "phase3_cnt": per_f(hoist["phase3_cnt"]), "phase3_mb": mb(hoist["phase3_bytes"]),
            "phase4_cnt": per_f(hoist["phase4_cnt"]), "phase4_mb": mb(hoist["phase4_bytes"]),
            "hazard_cnt": per_f(hoist["hazard_cnt"]), "hazard_mb": mb(hoist["hazard_bytes"]),
            "other_cnt": per_f(hoist["other_blocked_cnt"]), "other_mb": mb(hoist["other_blocked_bytes"]),
            "blockers": {k: {"cnt": per_f(v), "mb": mb(hoist_blocker_bytes[k])}
                         for k, v in hoist_blockers.most_common()},
        },
        "rt_texu": {
            "clean_cnt": per_f(rt_texu_clean_cnt), "clean_mb": mb(rt_texu_clean_bytes),
            "unknown_cnt": per_f(rt_texu_unk_cnt), "unknown_mb": mb(rt_texu_unk_bytes),
        },
        "sub_depth": {
            "preattach_cnt": per_f(sub_depth["preattach_clean_cnt"]), "preattach_mb": mb(sub_depth["preattach_clean_bytes"]),
            "drop_cnt": per_f(sub_depth["drop_clean_cnt"]), "drop_mb": mb(sub_depth["drop_clean_bytes"]),
            "blocked_cnt": per_f(sub_depth["blocked_cnt"]), "blocked_mb": mb(sub_depth["blocked_bytes"]),
        },
        "dead_store": {
            "dd_clr_cnt": per_f(dd_clr_cnt), "dd_clr_mb": mb(dd_clr_bytes),
            "dd_eofd_cnt": per_f(dd_eofd_cnt), "dd_eofd_mb": mb(dd_eofd_bytes),
        },
        "dead_load": {
            "c_cnt": per_f(dl_c_cnt), "c_mb": mb(dl_c_bytes),
            "d_cnt": per_f(dl_d_cnt), "d_mb": mb(dl_d_bytes),
        },
        "parked": {
            "op_end_direct_cnt": per_f(op_end_direct_cnt), "op_end_direct_mb": mb(op_end_direct_bytes),
            "mdx_cnt": per_f(mdx_cnt), "mdx_mb": mb(mdx_bytes), "mdx_with_report": per_f(mdx_with_report),
            "pass_split_cnt": per_f(pass_split_cnt), "pass_split_mb": mb(pass_split_bytes),
            "zpre_clean_cnt": per_f(zpre_clean_cnt), "zpre_clean_draws": per_f(zpre_clean_draws),
            "zpre_read_cnt": per_f(zpre_read_cnt), "zpre_read_draws": per_f(zpre_read_draws),
        },
        "top_unexplained": top_unexp,
    }


def discover_passdumps(dirs: Sequence[str], root: Optional[str]) -> List[Tuple[str, Path]]:
    """Resolve passdump directories or log files into (label, log_path) pairs."""
    out: List[Tuple[str, Path]] = []
    candidates: List[Path] = [Path(d) for d in dirs]
    if root:
        for hit in sorted(glob.glob(os.path.join(root, "*", "passdumps", "*"))):
            p = Path(hit)
            if p.is_dir():
                candidates.append(p)
    seen: Set[Path] = set()
    for p in candidates:
        log = p if p.is_file() else p / "game.log"
        if not log.is_file():
            continue
        rp = log.resolve()
        if rp in seen:
            continue
        seen.add(rp)
        parts = log.parent.parts
        if len(parts) >= 3 and parts[-2] == "passdumps":
            label = f"{parts[-3]}/{parts[-1]}"
        else:
            label = log.parent.name
        out.append((label, log))
    return out


def detect_opmode(
    capture_dir: Optional[Path] = None,
    log_path: Optional[Path] = None,
    scene: str = "",
) -> str:
    """Detect Switch operation mode ('handheld' | 'docked' | 'unknown')."""
    dirs: List[Path] = []
    if capture_dir is not None:
        dirs.append(capture_dir)
    elif log_path is not None:
        dirs.append(log_path.parent)

    re_opmode = re.compile(r"\bDM_OPMODE\s*[=\t]\s*[\"']?([01])\b")
    re_docked = re.compile(r"\bDM_DOCKED\s*[=\t]\s*[\"']?([01])\b")
    re_op_txt = re.compile(r"operation mode\s*[:=]\s*(docked|console|handheld)\b", re.IGNORECASE)

    # 1. Check sibling launch/env files first
    for d in dirs:
        for fname in ("launch.txt", "run.env", "env.txt", "settings.env"):
            fp = d / fname
            if not fp.is_file():
                continue
            try:
                txt = fp.read_text(encoding="utf-8", errors="replace")[:8192]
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

    # 2. Check early lines of game.log (avoiding static HID bitmask help text)
    if log_path is not None and log_path.is_file():
        try:
            with log_path.open("r", encoding="utf-8", errors="replace") as f:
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

    # 3. Fall back to scene / directory name
    hints = " ".join(x for x in (scene, dirs[0].name if dirs else "") if x).lower()
    if "docked" in hints:
        return "docked"
    if "handheld" in hints:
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
    capture_dir: Optional[Path] = None,
    log_path: Optional[Path] = None,
) -> str:
    """Detect host device (e.g. 'Apple M2', 'Apple M2 (16 GB)', 'Mac14,2', or 'unknown')."""
    dirs: List[Path] = []
    if capture_dir is not None:
        dirs.append(capture_dir)
    elif log_path is not None:
        dirs.append(log_path.parent)

    re_dev_kv = re.compile(r"^(?:device|host_device|DM_DEVICE)\s*[:=\t]\s*(.+)$", re.IGNORECASE | re.MULTILINE)
    re_brand = re.compile(r"^(?:machdep\.cpu\.brand_string|chip|cpu)\s*[:=\t]\s*(.+)$", re.IGNORECASE | re.MULTILINE)
    re_model = re.compile(r"^(?:hw\.model|hardware\s+model)\s*[:=\t]\s*(.+)$", re.IGNORECASE | re.MULTILINE)
    re_mem = re.compile(r"^(?:hw\.memsize|memsize|ram|mem)\s*[:=\t]\s*([^\s,;]+(?:\s*GB)?)", re.IGNORECASE | re.MULTILINE)

    chip: Optional[str] = None
    model: Optional[str] = None
    mem_gb: Optional[str] = None

    # 1. Check sibling launch/env files
    for d in dirs:
        for fname in ("launch.txt", "run.env", "env.txt", "settings.env"):
            fp = d / fname
            if not fp.is_file():
                continue
            try:
                txt = fp.read_text(encoding="utf-8", errors="replace")[:8192]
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

    # 2. Check early lines of game.log for Metal device
    if not chip and log_path is not None and log_path.is_file():
        re_mtl_dev = re.compile(r"\[nvn-mtl\]\s+(?:Metal device|device:)\s+(.+)$")
        try:
            with log_path.open("r", encoding="utf-8", errors="replace") as f:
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

    # 3. Check sibling sample.txt header for Hardware Model if still unknown
    if not chip and not model:
        for d in dirs:
            sp = d / "sample.txt"
            if not sp.is_file():
                continue
            try:
                with sp.open("r", encoding="utf-8", errors="replace") as f:
                    for i, line in enumerate(f):
                        if i >= 40 or line.startswith("Call graph:"):
                            break
                        if line.startswith("Hardware Model:"):
                            cand = _normalize_device_str(line.split(":", 1)[1])
                            if cand != "unknown":
                                model = cand
                                break
            except OSError:
                pass

    base = chip or model
    if not base:
        return "unknown"
    if mem_gb and f"({mem_gb})" not in base:
        return f"{base} ({mem_gb})"
    return base


def format_markdown(rows: List[Tuple[str, dict]]) -> str:
    lines: List[str] = []
    lines.append("# Passdump Corpus Census")
    lines.append("")
    lines.append("| Passdump | Opmode | Device | Passes | Total MB/f | Hoist P1 | Hoist P3 | Hoist P4 | Hoist Haz | RT_TEXU (unk/cln) | SubDepth (pre+drp) | DeadStore (Clr/EOFd) | DeadLoad (C/D) | OP_END A→A | mdx_mask | pass_split | Z-Pre (cln/rd d) |")
    lines.append("|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for label, r in rows:
        h, tx, sd, ds, dl, pk = r["hoist"], r["rt_texu"], r["sub_depth"], r["dead_store"], r["dead_load"], r["parked"]
        sd_mb = round(sd["preattach_mb"] + sd["drop_mb"], 2)
        opmode = r.get("opmode", "unknown")
        device = r.get("device", "unknown")
        lines.append(
            f"| {label} | {opmode} | {device} | {r['passes']:.0f} | {r['total_mb_f']:.1f} "
            f"| {h['phase1_mb']:.1f} ({h['phase1_cnt']:.0f}) "
            f"| {h['phase3_mb']:.1f} ({h['phase3_cnt']:.0f}) "
            f"| {h['phase4_mb']:.1f} ({h['phase4_cnt']:.0f}) "
            f"| {h['hazard_mb']:.1f} "
            f"| {tx['unknown_mb']:.1f}/{tx['clean_mb']:.1f} "
            f"| {sd_mb:.1f} ({sd['preattach_cnt']:.0f}+{sd['drop_cnt']:.0f}) "
            f"| {ds['dd_clr_mb']:.1f}/{ds['dd_eofd_mb']:.1f} "
            f"| {dl['c_mb']:.1f}/{dl['d_mb']:.1f} "
            f"| {pk['op_end_direct_mb']:.1f} ({pk['op_end_direct_cnt']:.0f}) "
            f"| {pk['mdx_mb']:.1f} ({pk['mdx_cnt']:.0f}) "
            f"| {pk['pass_split_mb']:.1f} ({pk['pass_split_cnt']:.0f}) "
            f"| {pk['zpre_clean_draws']:.0f}/{pk['zpre_read_draws']:.0f} |"
        )
    lines.append("")
    lines.append("## Top Remaining Unexplained Split Reasons (MB/f)")
    lines.append("")
    for label, r in rows:
        if not r["top_unexplained"]:
            continue
        top_str = "; ".join(f"`{u['reason']}` {u['mb_f']:.1f} MB/f ({u['cnt']:.0f})" for u in r["top_unexplained"])
        lines.append(f"- **{label}**: {top_str}")
    return "\n".join(lines) + "\n"


def format_tsv(rows: List[Tuple[str, dict]]) -> str:
    cols = [
        "passdump", "opmode", "device", "frames", "passes", "total_mb_f",
        "hoist_p1_cnt", "hoist_p1_mb", "hoist_p3_cnt", "hoist_p3_mb",
        "hoist_p4_cnt", "hoist_p4_mb", "hoist_haz_cnt", "hoist_haz_mb",
        "rt_texu_unk_cnt", "rt_texu_unk_mb", "rt_texu_cln_cnt", "rt_texu_cln_mb",
        "sub_depth_pre_cnt", "sub_depth_pre_mb", "sub_depth_drp_cnt", "sub_depth_drp_mb",
        "dd_clr_cnt", "dd_clr_mb", "dd_eofd_cnt", "dd_eofd_mb",
        "dead_load_c_cnt", "dead_load_c_mb", "dead_load_d_cnt", "dead_load_d_mb",
        "op_end_direct_cnt", "op_end_direct_mb", "mdx_cnt", "mdx_mb",
        "pass_split_cnt", "pass_split_mb", "zpre_clean_draws", "zpre_read_draws",
    ]
    out = ["\t".join(cols)]
    for label, r in rows:
        h, tx, sd, ds, dl, pk = r["hoist"], r["rt_texu"], r["sub_depth"], r["dead_store"], r["dead_load"], r["parked"]
        vals = [
            label, r.get("opmode", "unknown"), r.get("device", "unknown"), r["frames"], r["passes"], r["total_mb_f"],
            h["phase1_cnt"], h["phase1_mb"], h["phase3_cnt"], h["phase3_mb"],
            h["phase4_cnt"], h["phase4_mb"], h["hazard_cnt"], h["hazard_mb"],
            tx["unknown_cnt"], tx["unknown_mb"], tx["clean_cnt"], tx["clean_mb"],
            sd["preattach_cnt"], sd["preattach_mb"], sd["drop_cnt"], sd["drop_mb"],
            ds["dd_clr_cnt"], ds["dd_clr_mb"], ds["dd_eofd_cnt"], ds["dd_eofd_mb"],
            dl["c_cnt"], dl["c_mb"], dl["d_cnt"], dl["d_mb"],
            pk["op_end_direct_cnt"], pk["op_end_direct_mb"], pk["mdx_cnt"], pk["mdx_mb"],
            pk["pass_split_cnt"], pk["pass_split_mb"], pk["zpre_clean_draws"], pk["zpre_read_draws"],
        ]
        out.append("\t".join(str(v) for v in vals))
    return "\n".join(out) + "\n"


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Offline render-pass census over nxnative passdumps.")
    ap.add_argument("dirs", nargs="*", help="Passdump directory(ies) or game.log file(s).")
    ap.add_argument("--root", default=os.environ.get("PASSDUMP_ROOT"),
                    help="Testpacks root to auto-discover <root>/*/passdumps/*/ (or set PASSDUMP_ROOT).")
    ap.add_argument("--format", choices=("md", "tsv", "json"), default="md", help="Output format (default: md).")
    ap.add_argument("--top-unexplained", type=int, default=5, help="Top unexplained E/M reasons per passdump (default: 5).")
    args = ap.parse_args(argv)

    targets = discover_passdumps(args.dirs, args.root)
    if not targets:
        ap.error("No passdump game.log files found. Pass directory paths or --root <testpacks_dir>.")

    rows: List[Tuple[str, dict]] = []
    for label, log_path in targets:
        passes, n_frames = parse_passdump_log(log_path)
        res = analyze_passes(passes, n_frames, top_unexplained=args.top_unexplained)
        scene = label.split("/", 1)[1] if "/" in label else label
        res["opmode"] = detect_opmode(capture_dir=log_path.parent, log_path=log_path, scene=scene)
        res["device"] = detect_device(capture_dir=log_path.parent, log_path=log_path)
        rows.append((label, res))

    if args.format == "json":
        print(json.dumps({label: r for label, r in rows}, indent=2))
    elif args.format == "tsv":
        sys.stdout.write(format_tsv(rows))
    else:
        sys.stdout.write(format_markdown(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
