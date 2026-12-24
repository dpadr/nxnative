#!/usr/bin/env python3
"""MST x Passdump Work-Density & Bottleneck Analyzer.

Joins Metal System Trace GPU intervals (`metal-gpu-intervals.tsv`, plus optional
`gpustate.tsv` and `frames.tsv`) with nxnative passdump logs (`game.log`) so every
GPU phase shows both duration (ms/f) and work density, alongside automatic
bottleneck classification and recommended Frame Pass Manager flags.

Can run in three modes:
  - Joined:        --mst <dir> --passdump <game.log>
  - MST-only:      --mst <dir>
  - Passdump-only: --passdump <game.log>
"""
from __future__ import annotations

import argparse
import bisect
import collections
import csv
import json
import re
import statistics
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

GPU_CHANNELS = ("Vertex", "Fragment", "Compute")
KEY_IDLE_TRANSITIONS = (
    "Compute->Vertex",
    "Compute->Compute",
    "Fragment->Vertex",
    "Vertex->Fragment",
)
NORM_LABEL = "Command Buffer 0:Metal4FX_Normalize"

RE_KV = re.compile(r"(\w+)=([^\s]+)")
RE_DISPATCH_GRID = re.compile(r"dispatch\s+\S+\s+(\d+)x(\d+)x(\d+)")


def _try_import_tbdr_dag() -> Any:
    """Import sibling research/profiles/tbdr-dag/tbdr_dag.py if available."""
    cand = Path(__file__).resolve().parents[1] / "profiles" / "tbdr-dag"
    if cand.is_dir():
        s = str(cand)
        if s not in sys.path:
            sys.path.insert(0, s)
        try:
            import tbdr_dag  # type: ignore
            return tbdr_dag
        except Exception:
            return None
    return None


def _merge_intervals(ivs: List[Tuple[int, int]]) -> List[Tuple[int, int]]:
    if not ivs:
        return []
    ivs = sorted(ivs)
    out: List[List[int]] = [[ivs[0][0], ivs[0][1]]]
    for s, e in ivs[1:]:
        if s <= out[-1][1]:
            if e > out[-1][1]:
                out[-1][1] = e
        else:
            out.append([s, e])
    return [(a, b) for a, b in out]


def _parse_frames_tsv_median(frames_tsv: Path) -> Optional[float]:
    if not frames_tsv.is_file():
        return None
    vals: List[float] = []
    with frames_tsv.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line or line.startswith("#") or line.startswith("frame\t"):
                continue
            parts = line.rstrip("\n").split("\t")
            if len(parts) >= 3 and parts[1] == "@frame_ms":
                try:
                    v = float(parts[2])
                    if v > 0:
                        vals.append(v)
                except ValueError:
                    pass
    return statistics.median(vals) if vals else None


def _parse_gpustate_tsv(gpustate_tsv: Path) -> Tuple[Optional[float], Optional[float]]:
    if not gpustate_tsv.is_file():
        return None, None
    hot_mhz: List[float] = []
    all_mhz: List[Tuple[float, float]] = []
    with gpustate_tsv.open(encoding="utf-8", errors="replace") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for r in reader:
            try:
                mhz = float(r.get("mhz", "") or 0)
                active = float(r.get("active", "") or 0)
            except ValueError:
                continue
            if mhz <= 0:
                continue
            all_mhz.append((mhz, active))
            if active >= 0.8:
                hot_mhz.append(mhz)
    if hot_mhz:
        return round(statistics.mean(hot_mhz), 1), round(statistics.median(hot_mhz), 1)
    if all_mhz:
        wsum = sum(a for _, a in all_mhz)
        if wsum > 0:
            wmean = sum(m * a for m, a in all_mhz) / wsum
            return round(wmean, 1), round(statistics.median([m for m, _ in all_mhz]), 1)
        plain = [m for m, _ in all_mhz]
        return round(statistics.mean(plain), 1), round(statistics.median(plain), 1)
    return None, None


def parse_mst(mst_dir: Path) -> Dict[str, Any]:
    """Parse MST directory (`metal-gpu-intervals.tsv`, optional `gpustate.tsv`, `frames.tsv`)."""
    tsv = mst_dir / "metal-gpu-intervals.tsv" if mst_dir.is_dir() else mst_dir
    base_dir = tsv.parent
    if not tsv.is_file():
        raise FileNotFoundError(f"missing metal-gpu-intervals.tsv: {tsv}")

    rows: List[Tuple[int, int, str]] = []
    norm_starts: List[int] = []
    min_s: Optional[int] = None
    max_e: Optional[int] = None

    with tsv.open(encoding="utf-8", errors="replace") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for r in reader:
            proc = r.get("process", "")
            # Include BOTH dmhost* AND proc=='' M2 driver execution rows
            if not (proc.startswith("dmhost") or proc == ""):
                continue
            ch = r.get("channel-name", "")
            if ch not in GPU_CHANNELS:
                continue
            try:
                s = int(r["start"])
                dur = int(r["duration"])
            except (KeyError, ValueError):
                continue
            if dur <= 0:
                continue
            e = s + dur
            rows.append((s, e, ch))
            if min_s is None or s < min_s:
                min_s = s
            if max_e is None or e > max_e:
                max_e = e
            if ch == "Vertex" and r.get("event-label", "") == NORM_LABEL:
                norm_starts.append(s)

    if not rows or min_s is None or max_e is None:
        raise ValueError(f"no dmhost/driver GPU intervals found in {tsv}")

    norm_starts.sort()
    frame_source: str
    per_frame_bounds: Optional[List[int]] = None
    if len(norm_starts) >= 2:
        t0, t1 = norm_starts[0], norm_starts[-1]
        n_frames = float(len(norm_starts) - 1)
        frame_ms = (t1 - t0) / 1e6 / n_frames
        frame_source = NORM_LABEL
        per_frame_bounds = norm_starts
    else:
        t0, t1 = min_s, max_e
        span_ms = (t1 - t0) / 1e6
        f_med = _parse_frames_tsv_median(base_dir / "frames.tsv")
        if f_med and f_med > 0:
            frame_ms = f_med
            n_frames = max(span_ms / frame_ms, 1.0)
            frame_source = "frames.tsv (@frame_ms median)"
        else:
            n_frames = 1.0
            frame_ms = span_ms
            frame_source = "trace span (1 window)"

    by_ch: Dict[str, List[Tuple[int, int]]] = {c: [] for c in GPU_CHANNELS}
    all_iv: List[Tuple[int, int, str]] = []
    for s, e, ch in rows:
        cs = max(s, t0)
        ce = min(e, t1)
        if cs < ce:
            by_ch[ch].append((cs, ce))
            all_iv.append((cs, ce, ch))

    ch_ms: Dict[str, float] = {}
    ch_merged: Dict[str, List[Tuple[int, int]]] = {}
    for ch in GPU_CHANNELS:
        m = _merge_intervals(by_ch[ch])
        ch_merged[ch] = m
        ch_ms[ch] = sum(e - s for s, e in m) / 1e6 / n_frames

    # Max Vertex bar: median of per-frame max Vertex bar when frame bounds exist, else overall max
    if per_frame_bounds is not None and len(per_frame_bounds) >= 2:
        per_f_max = [0] * (len(per_frame_bounds) - 1)
        for s, e in ch_merged["Vertex"]:
            i = bisect.bisect_right(per_frame_bounds, s) - 1
            if 0 <= i < len(per_f_max):
                d_ns = min(e, per_frame_bounds[i + 1]) - s
                if d_ns > per_f_max[i]:
                    per_f_max[i] = d_ns
        max_vertex_bar_ms = statistics.median(per_f_max) / 1e6 if per_f_max else 0.0
        max_vertex_bar_peak_ms = (max(per_f_max) / 1e6) if per_f_max else 0.0
    else:
        max_vertex_bar_ms = max((e - s for s, e in ch_merged["Vertex"]), default=0) / 1e6
        max_vertex_bar_peak_ms = max_vertex_bar_ms

    # Overall GPU busy union & idle-gap transitions
    all_iv.sort()
    merged_typed: List[List[Any]] = []  # [start, end, start_ch, end_ch]
    for s, e, ch in all_iv:
        if not merged_typed or s > merged_typed[-1][1]:
            merged_typed.append([s, e, ch, ch])
        else:
            if e >= merged_typed[-1][1]:
                merged_typed[-1][1] = e
                merged_typed[-1][3] = ch

    gpu_busy_union_ms = sum(x[1] - x[0] for x in merged_typed) / 1e6 / n_frames
    span_per_frame_ms = (t1 - t0) / 1e6 / n_frames
    gpu_idle_ms = max(0.0, span_per_frame_ms - gpu_busy_union_ms)
    gpu_util_pct = (100.0 * gpu_busy_union_ms / span_per_frame_ms) if span_per_frame_ms > 0 else 0.0

    raw_trans: Dict[str, float] = collections.defaultdict(float)
    for a, b in zip(merged_typed, merged_typed[1:]):
        gap_ms = (b[0] - a[1]) / 1e6 / n_frames
        if gap_ms > 0:
            raw_trans[f"{a[3]}->{b[2]}"] += gap_ms

    idle_by_transition: Dict[str, float] = {
        k: round(raw_trans.get(k, 0.0), 3) for k in KEY_IDLE_TRANSITIONS
    }
    for k, v in sorted(raw_trans.items(), key=lambda x: -x[1]):
        if k not in idle_by_transition:
            idle_by_transition[k] = round(v, 3)

    gpu_mhz, gpu_mhz_median = _parse_gpustate_tsv(base_dir / "gpustate.tsv")

    return {
        "mst_dir": str(base_dir),
        "frame_source": frame_source,
        "n_frames": round(n_frames, 2),
        "frame_ms": round(frame_ms, 3),
        "gpu_busy_union_ms": round(gpu_busy_union_ms, 3),
        "gpu_idle_ms": round(gpu_idle_ms, 3),
        "gpu_util_pct": round(gpu_util_pct, 1),
        "vertex_ms": round(ch_ms["Vertex"], 3),
        "fragment_ms": round(ch_ms["Fragment"], 3),
        "compute_ms": round(ch_ms["Compute"], 3),
        "max_vertex_bar_ms": round(max_vertex_bar_ms, 3),
        "max_vertex_bar_peak_ms": round(max_vertex_bar_peak_ms, 3),
        "idle_by_transition": idle_by_transition,
        "gpu_mhz": gpu_mhz,
        "gpu_mhz_median": gpu_mhz_median,
    }


def parse_passdump(passdump_path: Path) -> Dict[str, Any]:
    """Parse passdump `game.log` for vertex/draw, compute, and TBDR fragment metrics."""
    log_path = passdump_path / "game.log" if passdump_path.is_dir() else passdump_path
    if not log_path.is_file():
        raise FileNotFoundError(f"missing passdump log: {log_path}")

    frames: set[str] = set()
    # (frame_tag, pid, vtx, is_opaque, state_full, state_pso)
    draws: List[Tuple[str, int, int, bool, Tuple[str, ...], Tuple[str, str]]] = []
    dispatches: List[Tuple[int, bool]] = []  # (threadgroups, is_indirect)
    barriers = 0
    pass_ids: set[Tuple[str, int]] = set()

    with log_path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if not line.startswith("[pass] "):
                continue
            parts = line.rstrip("\n").split(None, 3)
            if len(parts) < 4:
                continue
            ftag, tag, body = parts[1], parts[2], parts[3]
            frames.add(ftag)
            if tag == "d":
                tok = body.split(None, 1)
                if not tok or not tok[0].isdigit():
                    continue
                pid = int(tok[0])
                kv = dict(RE_KV.findall(body))
                try:
                    vc = int(kv.get("vc", "0"))
                except ValueError:
                    vc = 0
                try:
                    inst = max(int(kv.get("inst", "1")), 1)
                except ValueError:
                    inst = 1
                vtx = vc * inst
                vs = kv.get("vs", "-")
                fs = kv.get("fs", "-")
                blend = kv.get("blend", "0")
                b0 = kv.get("b0", "0")
                dt = kv.get("dt", "0")
                dw = kv.get("dw", "0")
                df = kv.get("df", "0")
                cull = kv.get("cull", "0")
                st = kv.get("st", "0")
                is_opaque = blend in ("0", "0x0")
                state_full = (vs, fs, blend, b0, dt, dw, df, cull, st)
                state_pso = (vs, fs)
                draws.append((ftag, pid, vtx, is_opaque, state_full, state_pso))
            elif tag == "g":
                gm = RE_DISPATCH_GRID.search(body)
                tgs = (int(gm[1]) * int(gm[2]) * int(gm[3])) if gm else 0
                is_ind = "indirect=0x" in body
                dispatches.append((tgs, is_ind))
            elif tag == "I":
                barriers += 1
            elif tag == "P":
                tok = body.split(None, 1)
                if tok and tok[0].isdigit():
                    pass_ids.add((ftag, int(tok[0])))

    n_frames = max(len(frames), 1)

    # Vertex / Draw shape
    n_draws = len(draws)
    draws_per_frame = n_draws / n_frames
    all_vtx = [d[2] for d in draws]
    known_vtx = [v for v in all_vtx if v > 0]
    vtx_sample = known_vtx if known_vtx else all_vtx
    p50_vtx = statistics.median(vtx_sample) if vtx_sample else 0.0
    pct_small_draws = (
        100.0 * sum(1 for v in vtx_sample if v <= 600) / len(vtx_sample)
        if vtx_sample
        else 0.0
    )
    total_vtx_per_frame = sum(all_vtx) / n_frames
    zero_vtx_draws = n_draws - len(known_vtx)

    pso_switches = 0
    consec_saved = 0
    if draws:
        pso_switches = 1
        for a, b in zip(draws, draws[1:]):
            if a[0] != b[0] or a[1] != b[1] or a[5] != b[5]:
                pso_switches += 1
            if a[0] == b[0] and a[1] == b[1] and a[4] == b[4]:
                consec_saved += 1

    consec_same_state_reduction_pct = (100.0 * consec_saved / n_draws) if n_draws else 0.0

    # Opaque-sorted within each (frame, pass)
    by_pass: Dict[Tuple[str, int], List[Tuple[bool, Tuple[str, ...]]]] = collections.defaultdict(list)
    for d in draws:
        by_pass[(d[0], d[1])].append((d[3], d[4]))
    sorted_after = 0
    for ds in by_pass.values():
        opaque_states = set()
        blended_states: List[Tuple[str, ...]] = []
        for is_op, st in ds:
            if is_op:
                opaque_states.add(st)
            else:
                blended_states.append(st)
        b_runs = sum(1 for i, s in enumerate(blended_states) if i == 0 or s != blended_states[i - 1])
        sorted_after += len(opaque_states) + b_runs
    opaque_sorted_reduction_pct = (
        100.0 * (n_draws - sorted_after) / n_draws if n_draws else 0.0
    )

    # Compute shape
    n_disp = len(dispatches)
    known_disp = [tgs for tgs, is_ind in dispatches if not is_ind]
    tiny_disp = sum(1 for tgs in known_disp if tgs <= 64)
    pct_tiny_dispatches = (100.0 * tiny_disp / len(known_disp)) if known_disp else 0.0

    # Fragment / TBDR shape (reuse tbdr_dag.py when importable)
    tbdr_dag = _try_import_tbdr_dag()
    tbdr_info: Dict[str, Any] = {
        "tbdr_dag_used": False,
        "render_passes_per_frame": round(len(pass_ids) / n_frames, 1),
        "baseline_dram_mb": None,
        "rp_hoist_mb": None,
        "fs_load_dc_mb": None,
        "subpass_mb": None,
        "subpass_incl_read_mb": None,
    }
    if tbdr_dag is not None:
        try:
            dag = tbdr_dag.analyze(log_path)
            strict = dag["modes"]["strict"]
            base = strict["layers"]["baseline"]
            l5 = strict["l5"]
            sub_store = float(l5["subpass_pass_store_mb"]) + float(l5["subpass_tile_cs_store_mb"])
            sub_incl = float(l5["total_incl_texread_mb"]) - float(l5["fs_load_dontcare_mb"])
            tbdr_info = {
                "tbdr_dag_used": True,
                "render_passes_per_frame": round(float(base["passes"]), 1),
                "baseline_dram_mb": round(float(base["dram"]), 1),
                "rp_hoist_mb": round(float(strict["wide_hoist_saved"]), 1),
                "fs_load_dc_mb": round(float(l5["fs_load_dontcare_mb"]), 1),
                "subpass_mb": round(sub_store, 1),
                "subpass_incl_read_mb": round(sub_incl, 1),
            }
            if n_disp == 0 and dag.get("stats", {}).get("dispatches", 0):
                n_disp = int(dag["stats"]["dispatches"])
        except Exception:
            pass

    return {
        "passdump_log": str(log_path),
        "n_frames": n_frames,
        "vertex": {
            "draws_per_frame": round(draws_per_frame, 1),
            "p50_vtx": round(p50_vtx, 1),
            "pct_small_draws": round(pct_small_draws, 1),
            "pso_switches_per_frame": round(pso_switches / n_frames, 1),
            "consec_same_state_reduction_pct": round(consec_same_state_reduction_pct, 1),
            "opaque_sorted_reduction_pct": round(opaque_sorted_reduction_pct, 1),
            "total_vtx_per_frame": round(total_vtx_per_frame, 1),
            "indirect_or_zero_vtx_draws": round(zero_vtx_draws / n_frames, 1),
        },
        "compute": {
            "dispatches_per_frame": round(n_disp / n_frames, 1),
            "known_grid_dispatches": round(len(known_disp) / n_frames, 1),
            "indirect_dispatches": round((n_disp - len(known_disp)) / n_frames, 1),
            "pct_tiny_dispatches": round(pct_tiny_dispatches, 1),
            "barriers_per_frame": round(barriers / n_frames, 1),
        },
        "fragment": tbdr_info,
    }


def classify_phases(
    mst: Optional[Dict[str, Any]],
    passdump: Optional[Dict[str, Any]],
) -> Tuple[Dict[str, Dict[str, Any]], List[str], Dict[str, Any]]:
    """Classify Vertex, Fragment, Compute, Idle phases and emit recommended passes."""
    joined: Dict[str, Any] = {}
    if mst and passdump:
        v_ms = mst["vertex_ms"]
        c_ms = mst["compute_ms"]
        f_ms = mst["fragment_ms"]
        joined["vtx_per_ms"] = (
            round(passdump["vertex"]["total_vtx_per_frame"] / v_ms, 1) if v_ms > 0 else None
        )
        joined["draws_per_ms"] = (
            round(passdump["vertex"]["draws_per_frame"] / v_ms, 1) if v_ms > 0 else None
        )
        joined["dispatches_per_ms"] = (
            round(passdump["compute"]["dispatches_per_frame"] / c_ms, 1) if c_ms > 0 else None
        )
        dram = passdump["fragment"].get("baseline_dram_mb")
        joined["dram_mb_per_ms"] = (
            round(dram / f_ms, 1) if (dram is not None and f_ms > 0) else None
        )

    recommended: List[str] = []

    def add_rec(flag: str) -> None:
        if flag not in recommended:
            recommended.append(flag)

    # 1. Vertex
    v_diag = "ALU / SATURATED"
    v_rec: List[str] = []
    if passdump:
        pv = passdump["vertex"]
        if pv["p50_vtx"] <= 400 or pv["consec_same_state_reduction_pct"] >= 50.0:
            v_diag = "STRAW (micro-draw)"
            v_rec.append("DRAW_COALESCE")
            add_rec("DRAW_COALESCE")
    else:
        v_diag = "UNKNOWN (no passdump)"

    # 2. Fragment
    f_diags: List[str] = []
    f_rec: List[str] = []
    if passdump:
        pf = passdump["fragment"]
        if pf.get("rp_hoist_mb") is not None and pf["rp_hoist_mb"] >= 50.0:
            f_diags.append("SEAM / PASS-BOUNDARY")
            f_rec.append("RP_HOIST + PASS_SPLIT=0")
            add_rec("RP_HOIST + PASS_SPLIT=0")
        if pf.get("fs_load_dc_mb") is not None and pf["fs_load_dc_mb"] >= 20.0:
            f_diags.append("LOAD-WASTE")
            f_rec.append("FS_LOAD_DC")
            add_rec("FS_LOAD_DC")
        f_diag = " + ".join(f_diags) if f_diags else "ALU / SATURATED"
    else:
        f_diag = "UNKNOWN (no passdump)"

    # 3. Compute
    c_diag = "ALU / SATURATED"
    c_rec: List[str] = []
    if passdump:
        pc = passdump["compute"]
        if pc["dispatches_per_frame"] >= 150.0 and pc["pct_tiny_dispatches"] >= 60.0:
            c_diag = "STRAW (micro-dispatch)"
            c_rec.append("CS_BATCH / CS_FUSE")
            add_rec("CS_BATCH / CS_FUSE")
    else:
        c_diag = "UNKNOWN (no passdump)"

    # 4. Idle
    i_diag = "N/A (no MST)"
    i_rec: List[str] = []
    if mst:
        trans = mst["idle_by_transition"]
        top_t, top_v = max(trans.items(), key=lambda kv: kv[1]) if trans else ("none", 0.0)
        if mst["gpu_idle_ms"] >= 3.0 or mst["gpu_util_pct"] < 85.0:
            i_diag = f"SEAM / IDLE-BUBBLE ({top_t} {top_v:.2f} ms/f)"
            if top_t.startswith("Compute->") and "CS_BATCH / CS_FUSE" not in i_rec:
                i_rec.append("SYNC / BARRIER_ELIDE")
        else:
            i_diag = "LOW / SATURATED"

    phases = {
        "Vertex": {
            "mst_ms": mst["vertex_ms"] if mst else None,
            "diagnosis": v_diag,
            "recommended": v_rec,
        },
        "Fragment": {
            "mst_ms": mst["fragment_ms"] if mst else None,
            "diagnosis": f_diag,
            "recommended": f_rec,
        },
        "Compute": {
            "mst_ms": mst["compute_ms"] if mst else None,
            "diagnosis": c_diag,
            "recommended": c_rec,
        },
        "Idle": {
            "mst_ms": mst["gpu_idle_ms"] if mst else None,
            "diagnosis": i_diag,
            "recommended": i_rec,
        },
    }
    return phases, recommended, joined


def analyze(
    mst_dir: Optional[Path] = None,
    passdump_path: Optional[Path] = None,
) -> Dict[str, Any]:
    if mst_dir is None and passdump_path is None:
        raise ValueError("must provide at least one of --mst or --passdump")
    mst = parse_mst(mst_dir) if mst_dir is not None else None
    passdump = parse_passdump(passdump_path) if passdump_path is not None else None
    phases, recommended, joined = classify_phases(mst, passdump)
    return {
        "mst": mst,
        "passdump": passdump,
        "joined": joined,
        "phases": phases,
        "recommended_passes": recommended,
    }


def _density_char(diag: str) -> str:
    if "STRAW" in diag:
        return ":"
    if "SEAM" in diag:
        return "="
    if "LOAD-WASTE" in diag:
        return "~"
    if "IDLE" in diag or diag.startswith("LOW"):
        return "."
    return "#"


def render_markdown(res: Dict[str, Any]) -> str:
    mst = res["mst"]
    pd = res["passdump"]
    joined = res["joined"]
    phases = res["phases"]
    recs = res["recommended_passes"]

    lines: List[str] = ["### MST x Passdump Work-Density & Bottleneck Summary", ""]

    # Header summary bullets
    meta: List[str] = []
    if mst:
        mhz_str = f"{mst['gpu_mhz']:.0f} MHz" if mst.get("gpu_mhz") else "n/a"
        meta.append(
            f"**MST:** {mst['frame_ms']:.2f} ms/f ({mst['n_frames']:g} frames via `{mst['frame_source']}`) "
            f"| GPU busy union **{mst['gpu_busy_union_ms']:.2f} ms/f** ({mst['gpu_util_pct']:.1f}%) "
            f"| Idle **{mst['gpu_idle_ms']:.2f} ms/f** | Max Vertex bar **{mst['max_vertex_bar_ms']:.2f} ms** "
            f"| GPU clock **{mhz_str}**"
        )
    if pd:
        meta.append(f"**Passdump:** `{pd['passdump_log']}` ({pd['n_frames']} frame(s))")
    meta.append(
        "**Recommended Pass-Manager Flags:** "
        + (", ".join(f"`{r}`" for r in recs) if recs else "`NONE` (ALU/saturated)")
    )
    lines.extend(f"- {m}" for m in meta)
    lines.append("")

    # Main table
    lines.append("| Phase | MST (ms/f) | Work Volume & Density | Diagnosis | Recommended |")
    lines.append("|---|---:|---|---|---|")

    # Vertex row
    v_ms_s = f"{mst['vertex_ms']:.2f} (max bar {mst['max_vertex_bar_ms']:.2f})" if mst else "—"
    if pd:
        pv = pd["vertex"]
        v_work = (
            f"{pv['draws_per_frame']:g} draws/f, p50={pv['p50_vtx']:g} vtx "
            f"({pv['pct_small_draws']:.1f}% <=600), {pv['pso_switches_per_frame']:g} PSO sw, "
            f"consec -{pv['consec_same_state_reduction_pct']:.1f}% / sort -{pv['opaque_sorted_reduction_pct']:.1f}%"
        )
        if joined.get("vtx_per_ms") is not None:
            v_work += f", {joined['vtx_per_ms']/1000.0:.1f}k vtx/ms"
    else:
        v_work = "—"
    v_rec_s = ", ".join(f"`{x}`" for x in phases["Vertex"]["recommended"]) or "—"
    lines.append(f"| **Vertex** | {v_ms_s} | {v_work} | **{phases['Vertex']['diagnosis']}** | {v_rec_s} |")

    # Fragment row
    f_ms_s = f"{mst['fragment_ms']:.2f}" if mst else "—"
    if pd:
        pf = pd["fragment"]
        parts = [f"{pf['render_passes_per_frame']:g} RPs/f"]
        if pf.get("baseline_dram_mb") is not None:
            parts.append(f"DRAM {pf['baseline_dram_mb']:.1f} MB/f")
        if pf.get("rp_hoist_mb") is not None:
            parts.append(f"hoist -{pf['rp_hoist_mb']:.1f} MB")
        if pf.get("fs_load_dc_mb") is not None:
            parts.append(f"FS-DC -{pf['fs_load_dc_mb']:.1f} MB")
        if pf.get("subpass_mb") is not None:
            parts.append(f"subpass -{pf['subpass_mb']:.1f} MB")
        f_work = ", ".join(parts)
    else:
        f_work = "—"
    f_rec_s = ", ".join(f"`{x}`" for x in phases["Fragment"]["recommended"]) or "—"
    lines.append(f"| **Fragment** | {f_ms_s} | {f_work} | **{phases['Fragment']['diagnosis']}** | {f_rec_s} |")

    # Compute row
    c_ms_s = f"{mst['compute_ms']:.2f}" if mst else "—"
    if pd:
        pc = pd["compute"]
        c_work = (
            f"{pc['dispatches_per_frame']:g} disp/f "
            f"({pc['pct_tiny_dispatches']:.1f}% <=64 TGs), "
            f"{pc['barriers_per_frame']:g} barriers/f"
        )
    else:
        c_work = "—"
    c_rec_s = ", ".join(f"`{x}`" for x in phases["Compute"]["recommended"]) or "—"
    lines.append(f"| **Compute** | {c_ms_s} | {c_work} | **{phases['Compute']['diagnosis']}** | {c_rec_s} |")

    # Idle row
    i_ms_s = f"{mst['gpu_idle_ms']:.2f} ({100.0 - mst['gpu_util_pct']:.1f}%)" if mst else "—"
    if mst:
        tr = mst["idle_by_transition"]
        top4 = ", ".join(f"{k} {tr.get(k, 0.0):.2f}" for k in KEY_IDLE_TRANSITIONS)
        i_work = f"gaps (ms/f): {top4}"
    else:
        i_work = "—"
    i_rec_s = ", ".join(f"`{x}`" for x in phases["Idle"]["recommended"]) or "—"
    lines.append(f"| **Idle** | {i_ms_s} | {i_work} | **{phases['Idle']['diagnosis']}** | {i_rec_s} |")

    # ASCII Width x Density bar
    lines.append("")
    lines.append("```text")
    lines.append("Width x Density  ([#]=ALU/Saturated  [:]=Straw  [=]=Seam/Pass-Boundary  [~]=Load-Waste  [.]=Idle)")
    bar_width = 40
    if mst:
        denom = max(
            mst["vertex_ms"] + mst["fragment_ms"] + mst["compute_ms"] + mst["gpu_idle_ms"],
            1e-6,
        )
        for name, val in (
            ("Vertex", mst["vertex_ms"]),
            ("Fragment", mst["fragment_ms"]),
            ("Compute", mst["compute_ms"]),
            ("Idle", mst["gpu_idle_ms"]),
        ):
            diag = phases[name]["diagnosis"]
            ch = "." if name == "Idle" else _density_char(diag)
            n = max(1, int(round(bar_width * val / denom))) if val > 0 else 0
            bar = (ch * n).ljust(bar_width)
            lines.append(f"  {name:8s} |{bar}| {val:5.2f} ms/f  {diag}")
    elif pd:
        for name in ("Vertex", "Fragment", "Compute"):
            diag = phases[name]["diagnosis"]
            ch = _density_char(diag)
            bar = (ch * 16).ljust(bar_width)
            lines.append(f"  {name:8s} |{bar}|   n/a ms/f  {diag}")
    lines.append("```")
    return "\n".join(lines)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="MST x Passdump Work-Density & Bottleneck Analyzer")
    ap.add_argument("--mst", type=Path, default=None, help="MST directory with metal-gpu-intervals.tsv")
    ap.add_argument("--passdump", type=Path, default=None, help="Passdump game.log (or its directory)")
    ap.add_argument("--format", choices=("md", "json"), default="md", help="Output format (default: md)")
    args = ap.parse_args(argv)
    if args.mst is None and args.passdump is None:
        ap.error("provide at least one of --mst or --passdump")
    res = analyze(args.mst, args.passdump)
    if args.format == "json":
        print(json.dumps(res, indent=2))
    else:
        print(render_markdown(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
