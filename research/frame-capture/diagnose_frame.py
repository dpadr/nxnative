#!/usr/bin/env python3
"""Unified frame diagnosis tool for frame_capture.py runs.

Orchestrates missing joiners (unless --recompute), streams TSVs with bounded
memory, produces all 8 diagnostic sections in JSON + Markdown + hot_shaders.tsv,
optionally enriches hot shaders from a catalog.db SQLite database, and supports
--compare against a baseline run directory.

Usage:
  diagnose_frame.py <run_dir>
    [--out-md PATH]      default: <run_dir>/frame_diagnosis.md (unless --no-write)
    [--out-json PATH]    default: <run_dir>/frame_diagnosis.json (unless --no-write)
    [--out-hot PATH]     default: <run_dir>/hot_shaders.tsv (unless --no-write)
    [--catalog PATH]     optional SQLite catalog.db (sm86 + results tables)
    [--stats PATH]       optional JSON/TSV AGX stats override (applied after --catalog)
    [--title-id TID]     optional title_id filter for --catalog
    [--top N]            default: 15 (top passes and hot shaders)
    [--recompute]        re-run underlying joiners even if TSVs already exist
    [--no-write]         print summary only, do not write files into <run_dir>
    [--compare BASE_DIR] compare <run_dir> (candidate) against BASE_DIR (baseline)
    [--quiet]            suppress stdout executive summary
"""
import argparse
import collections
import csv
import json
import os
import re
import sqlite3
import statistics
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# Peak DRAM bandwidth reference for M2-class flag heuristic (GB/s)
PEAK_DRAM_GB_S = 100.0

TITLE_ID_RE = re.compile(r"(0[14][0-9A-Fa-f]{14})")
NORM_P_RE = re.compile(r"^p\d+\s+")
NORM_D_RE = re.compile(r"\s+d\d+$")
NORM_B_RE = re.compile(r"^B:p\d+:")
NORM_HEX_RE = re.compile(r"\s+([0-9a-fA-F]{8})$")


def _fl(x, default=0.0):
    try:
        return float(x)
    except (TypeError, ValueError):
        return default


def _int(x, default=0):
    try:
        return int(x)
    except (TypeError, ValueError):
        return default


def _pct(vals, q):
    if not vals:
        return None
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(round(q * (len(s) - 1)))))
    return s[idx]


def _median(vals):
    return statistics.median(vals) if vals else None


def _mean(vals):
    return (sum(vals) / len(vals)) if vals else None


def _stream_tsv(path):
    """Yield DictReader rows from a TSV file, skipping '#' comment lines."""
    with open(path, errors="replace") as fh:
        header = None
        for raw in fh:
            if not raw or raw[0] == "#":
                continue
            line = raw.rstrip("\r\n")
            if header is None:
                header = line.split("\t")
                continue
            cols = line.split("\t")
            if len(cols) < len(header):
                cols.extend([""] * (len(header) - len(cols)))
            yield dict(zip(header, cols))


def _norm_pass_label(kind, label):
    """Normalize shifting numeric suffixes and roll up H:<kind> host passes."""
    s = (label or "").strip()
    if not s:
        return f"{kind}:<unnamed>"
    if kind == "H" or s.startswith("H:"):
        tok = s.split()[0]
        # e.g. H:clear_tex ... -> H:clear_tex
        parts = tok.split(":")
        if len(parts) >= 2:
            return f"H:{parts[1]}"
        return tok
    if kind == "B" or s.startswith("B:"):
        return NORM_B_RE.sub("B:", s)
    s = NORM_P_RE.sub("", s)
    s = NORM_D_RE.sub("", s)
    return s.strip() or f"{kind}:<unnamed>"


def _cmdlog_probe(cmdlog_path, sample_lines=4000):
    """Quickly probe cmdlog.tsv for buf=on, buf rows, and draw rows without loading into RAM."""
    has_buf = False
    has_draw = False
    try:
        with open(cmdlog_path, errors="replace") as fh:
            for i, line in enumerate(fh):
                if i < 20 and "buf=on" in line:
                    has_buf = True
                if not has_buf and "\tbuf\t" in line:
                    has_buf = True
                if not has_draw and "\tdraw\t" in line:
                    has_draw = True
                if has_buf and has_draw:
                    break
                if i >= sample_lines and line and line[0] != "#":
                    # Continue a bit only if we haven't found either yet; cap full scan fast
                    if i >= 200000:
                        break
    except OSError:
        pass
    return has_buf, has_draw


def _auto_orchestrate(run_dir, recompute=False, quiet=False, no_write=False):
    """Run missing joiners/exporters gracefully (read-only when no_write=True)."""
    notes = []
    run = Path(run_dir)
    cmdlog = run / "cmdlog.tsv"
    cnt_trace = run / "cnt.trace"
    cnt_dir = run / "cnt"

    # 1. cnt.trace -> cnt/
    if not no_write and cnt_trace.exists() and (not cnt_dir.exists() or recompute):
        export_sh = HERE / "cnt_export.sh"
        if export_sh.exists():
            try:
                r = subprocess.run(
                    ["zsh", str(export_sh), str(run)],
                    capture_output=True, text=True, timeout=300
                )
                if r.returncode == 0:
                    notes.append("ran cnt_export.sh")
                else:
                    notes.append(f"cnt_export.sh failed (rc={r.returncode})")
            except Exception as e:
                notes.append(f"cnt_export.sh error: {e}")

    # 2. cmdlog.tsv -> passes.tsv / frames_attr.tsv
    if not no_write and cmdlog.exists() and (recompute or not (run / "passes.tsv").exists() or not (run / "frames_attr.tsv").exists()):
        try:
            import frame_capture
            rc = frame_capture.main(str(run))
            notes.append(f"ran frame_capture.main (rc={rc})")
        except Exception as e:
            notes.append(f"frame_capture.main error: {e}")

    # 3. cmdlog.tsv -> loadstore.tsv
    if not no_write and cmdlog.exists() and (recompute or not (run / "loadstore.tsv").exists()):
        try:
            import loadstore_table
            loadstore_table.main(str(run))
            notes.append("ran loadstore_table.main")
        except Exception as e:
            notes.append(f"loadstore_table.main error: {e}")

    # 4. probe cmdlog.tsv for buf and draw rows
    has_buf, has_draw = (False, False)
    if cmdlog.exists():
        has_buf, has_draw = _cmdlog_probe(cmdlog)
        if not no_write and has_buf and (recompute or not (run / "buf_edges.tsv").exists()):
            try:
                import buf_edges
                buf_edges.main(str(run))
                notes.append("ran buf_edges.main")
            except Exception as e:
                notes.append(f"buf_edges.main error: {e}")

    # 5. cnt/ -> counters_join
    cnt_mode = "none"
    standalone_info = None
    if cnt_dir.exists() and any(cnt_dir.iterdir()):
        has_existing = (run / "cnt_summary.txt").exists() and (run / "counters_pass.tsv").exists()
        if has_existing and not recompute:
            cnt_mode = "joined"
        else:
            try:
                import counters_join
                ok = False
                if not no_write:
                    try:
                        res = counters_join.join(str(run), str(cnt_dir))
                        if isinstance(res, dict) and res.get("frames", 0) > 0:
                            ok = True
                        elif (run / "cnt_summary.txt").exists() and (run / "counters_pass.tsv").exists():
                            ok = True
                    except (Exception, SystemExit) as e:
                        notes.append(f"counters_join.join fallback: {e}")
                if ok:
                    cnt_mode = "joined"
                    notes.append("ran counters_join.join")
                else:
                    frames_tsv = str(run / "frames.tsv") if (run / "frames.tsv").exists() else None
                    gpustate_tsv = str(run / "gpustate.tsv") if (run / "gpustate.tsv").exists() else None
                    thermlog_tsv = str(run / "thermlog.tsv") if (run / "thermlog.tsv").exists() else None
                    standalone_info = counters_join.standalone_summary(
                        str(cnt_dir), frames_tsv, gpustate_tsv, thermlog_tsv
                    )
                    cnt_mode = "standalone"
                    notes.append("ran counters_join.standalone_summary")
            except Exception as e:
                notes.append(f"counters_join error: {e}")
    elif (run / "cnt_summary.txt").exists() and (run / "counters_pass.tsv").exists():
        cnt_mode = "joined"

    # 6. Draw & delta summaries
    draw_summary = None
    delta_summary = None
    if cmdlog.exists() and has_draw:
        try:
            import summarize_draws
            draw_summary = summarize_draws.summarize(str(cmdlog))
            if draw_summary and draw_summary.get("total_draws", 0) > 0:
                notes.append("ran summarize_draws")
                if draw_summary.get("has_deltas"):
                    import summarize_draw_deltas
                    delta_summary = summarize_draw_deltas.summarize(str(cmdlog), quiet=True)
                    notes.append("ran summarize_draw_deltas")
            else:
                draw_summary = None
        except Exception as e:
            notes.append(f"summarize_draws error: {e}")

    return notes, cnt_mode, standalone_info, draw_summary, delta_summary


def _parse_cnt_summary(path):
    """Parse key metrics out of cnt_summary.txt."""
    out = {
        "frames": None,
        "joined_pct": None,
        "clock_offset_ns": None,
        "span_s": None,
        "coverage_pct": None,
        "gpu_mhz": None,
        "active_pct": None,
        "pwr_zone_pct": None,
        "die_max_c": None,
        "dram_read_mb_f": None,
        "dram_write_mb_f": None,
        "dram_total_mb_f": None,
        "dram_total_gb_s": None,
        "occupancy_pct": None,
        "f16_pct": None,
        "f32_pct": None,
        "partial_renders": None,
        "dominant_ms": {},
        "proportional_ms": {},
        "stage_dominant": {},
        "resolved_weight_pct": None,
        "id_conf_50_pct": None,
    }
    if not path.exists():
        return out

    text = path.read_text(errors="replace")
    for line in text.splitlines():
        ls = line.strip()
        if ls.startswith("run "):
            m = re.search(r"frames\s+(\d+-\d+)\s*\((\d+)\)", ls)
            if m:
                out["frames"] = int(m.group(2))
            m = re.search(r"joined\s+\d+\s*=\s*([0-9.]+)\s*%", ls)
            if m:
                out["joined_pct"] = float(m.group(1))
            m = re.search(r"clock offset\s+(\d+)\s*ns", ls)
            if m:
                out["clock_offset_ns"] = int(m.group(1))
        elif ls.startswith("counters:"):
            m = re.search(r"span\s+([0-9.]+)\s*s", ls)
            if m:
                out["span_s"] = float(m.group(1))
        elif ls.startswith("COVERAGE"):
            m = re.search(r"([0-9.]+)\s*%", ls)
            if m:
                out["coverage_pct"] = float(m.group(1))
        elif ls.startswith("CLOCK in the recording window"):
            m = re.search(r"GPU\s+([0-9.]+)\s*MHz", ls)
            if m:
                out["gpu_mhz"] = float(m.group(1))
            m = re.search(r"active\s+([0-9.]+)\s*%", ls)
            if m:
                out["active_pct"] = float(m.group(1))
            m = re.search(r"PWR_ZONE\s+([0-9.]+)\s*%", ls)
            if m:
                out["pwr_zone_pct"] = float(m.group(1))
            m = re.search(r"die max\s+([0-9.]+)\s*C", ls)
            if m:
                out["die_max_c"] = float(m.group(1))
        elif ls.startswith("DRAM per frame"):
            m = re.search(r"read\s+([0-9.]+)\s*MB,\s*write\s+([0-9.]+)\s*MB,\s*total\s+([0-9.]+)\s*MB", ls)
            if m:
                out["dram_read_mb_f"] = float(m.group(1))
                out["dram_write_mb_f"] = float(m.group(2))
                out["dram_total_mb_f"] = float(m.group(3))
        elif ls.startswith("counters (name | group | mean | max):"):
            body = ls.split(":", 1)[1]
            for part in body.split(";"):
                cols = [c.strip() for c in part.split("|")]
                if len(cols) < 4:
                    continue
                nm = cols[0].lower()
                val = _fl(cols[2], None)
                if val is None:
                    continue
                if "total occupancy" in nm:
                    out["occupancy_pct"] = val
                elif "f16 utilization" in nm:
                    out["f16_pct"] = val
                elif "f32 utilization" in nm:
                    out["f32_pct"] = val
                elif "partial renders" in nm:
                    out["partial_renders"] = val
        elif ls.startswith("SPLIT a+b+c per frame, dominant"):
            body = ls.split(":", 1)[1]
            for k, v in re.findall(r"([a-z_]+)\s+([0-9.]+)\s*ms", body):
                out["dominant_ms"][k] = float(v)
        elif ls.startswith("SPLIT a+b+c per frame, proportional"):
            body = ls.split(":", 1)[1]
            for k, v in re.findall(r"([a-z_]+)\s+([0-9.]+)\s*ms", body):
                out["proportional_ms"][k] = float(v)
        elif ls.startswith("stage "):
            m = re.match(r"stage\s+([abc]):\s*(.*)", ls)
            if m:
                out["stage_dominant"][m.group(1)] = {
                    k: float(v) for k, v in re.findall(r"([a-z_]+)\s+([0-9.]+)\s*ms", m.group(2))
                }
        elif ls.startswith("RESOLVED_WEIGHT_PCT"):
            m = re.search(r"([0-9.]+)\s*%", ls)
            if m:
                out["resolved_weight_pct"] = float(m.group(1))
            m2 = re.search(r"([0-9.]+)\s*%\s*with id_conf", ls)
            if m2:
                out["id_conf_50_pct"] = float(m2.group(1))
        elif ls.startswith("LABEL_SOURCES "):
            body = ls[len("LABEL_SOURCES "):].strip()
            ls_map = {}
            for k, v in re.findall(r"([a-z_]+)=([0-9.]+)%", body):
                ls_map[k] = float(v)
            ol_m = re.search(r"metal-object-label:\s*(\d+)\s*rows,\s*(\d+)\s*keyed", body)
            if ol_m:
                ls_map["metal_object_label_rows"] = int(ol_m.group(1))
                ls_map["metal_object_label_keyed"] = int(ol_m.group(2))
            ls_map["raw"] = body
            out["label_sources"] = ls_map
    return out


def _parse_frames_tsv(path, cap_frames):
    """Stream frames.tsv and compute before/during/after capture window stats."""
    if not path.exists():
        return None
    f_min, f_max = (min(cap_frames), max(cap_frames)) if cap_frames else (None, None)
    buckets = {
        "before": collections.defaultdict(list),
        "during": collections.defaultdict(list),
        "after": collections.defaultdict(list),
    }
    wanted = {"@frame_ms", "@gpu_ms", "@work_ms", "@sync_wait", "@sync_wait_ms"}
    for row in _stream_tsv(path):
        nm = row.get("name", "")
        if nm not in wanted:
            continue
        fr = _int(row.get("frame"), -1)
        val = _fl(row.get("value"), None)
        if val is None or fr < 0:
            continue
        if f_min is None:
            b = "during"
        elif fr < f_min:
            b = "before"
        elif fr > f_max:
            b = "after"
        else:
            b = "during"
        buckets[b][nm].append(val)

    def summarize_bucket(d):
        if not d:
            return None
        res = {}
        fm = d.get("@frame_ms")
        if fm:
            res["count"] = len(fm)
            res["frame_ms_p50"] = round(_pct(fm, 0.5), 3)
            res["frame_ms_p95"] = round(_pct(fm, 0.95), 3)
            res["frame_ms_p99"] = round(_pct(fm, 0.99), 3)
        gm = d.get("@gpu_ms") or d.get("@work_ms")
        if gm:
            res["gpu_ms_p50"] = round(_pct(gm, 0.5), 3)
            res["gpu_ms_p95"] = round(_pct(gm, 0.95), 3)
        sw = d.get("@sync_wait_ms") or d.get("@sync_wait")
        if sw:
            res["sync_wait_p50"] = round(_pct(sw, 0.5), 3)
        return res

    out = {k: summarize_bucket(buckets[k]) for k in ("before", "during", "after")}
    # Perturbation check: capture window p50 vs before/after p50
    base_p50 = None
    if out["before"] and out["before"].get("frame_ms_p50"):
        base_p50 = out["before"]["frame_ms_p50"]
    elif out["after"] and out["after"].get("frame_ms_p50"):
        base_p50 = out["after"]["frame_ms_p50"]
    dur_p50 = out["during"]["frame_ms_p50"] if (out["during"] and out["during"].get("frame_ms_p50")) else None
    if base_p50 and dur_p50:
        delta = dur_p50 - base_p50
        out["capture_delta_ms"] = round(delta, 3)
        out["capture_perturbed"] = (delta > max(1.5, 0.10 * base_p50))
    else:
        out["capture_delta_ms"] = None
        out["capture_perturbed"] = False
    return out


def _parse_gpustate_thermlog(run):
    """Stream gpustate.tsv and thermlog.tsv for active GPU clock / power / thermal summary."""
    out = {
        "gpu_mhz_mean": None,
        "gpu_active_pct": None,
        "pwr_zone_pct": None,
        "die_max_c": None,
        "gpu_w_mean": None,
        "rows_active": 0,
    }
    gs = run / "gpustate.tsv"
    if gs.exists():
        mhzs, acts, zones = [], [], []
        for row in _stream_tsv(gs):
            act = _fl(row.get("active"), 0.0)
            if act > 0.5:
                mhzs.append(_fl(row.get("mhz"), 0.0))
                acts.append(act * 100.0)
                pmix = row.get("pwrctrl_mix", "")
                pctrl = row.get("pwrctrl", "")
                if "PWR_ZONE" in pmix:
                    m = re.search(r"PWR_ZONE=([0-9.]+)", pmix)
                    zones.append(float(m.group(1)) * 100.0 if m else 100.0)
                elif "PWR_ZONE" in pctrl:
                    zones.append(100.0)
                else:
                    zones.append(0.0)
        if mhzs:
            out["rows_active"] = len(mhzs)
            out["gpu_mhz_mean"] = round(_mean(mhzs), 1)
            out["gpu_active_pct"] = round(_mean(acts), 1)
            out["pwr_zone_pct"] = round(_mean(zones), 1)

    tl = run / "thermlog.tsv"
    if tl.exists():
        tdies, gws = [], []
        for row in _stream_tsv(tl):
            td = _fl(row.get("tdie_max"), None)
            if td is not None:
                tdies.append(td)
            gw = _fl(row.get("gpu_w"), None)
            if gw is not None and gw > 0:
                gws.append(gw)
        if tdies:
            out["die_max_c"] = round(max(tdies), 1)
        if gws:
            out["gpu_w_mean"] = round(_mean(gws), 2)
    return out


def _parse_frames_attr(path):
    """Stream frames_attr.tsv for stage a..g budget, idle sub-classes, and trust gates."""
    if not path.exists():
        return None, set()
    fields = [
        "window_ms", "a_vertex_ms", "b_fragment_ms", "c_compute_ms",
        "d_host_ms", "e_barrier_ms", "f_loadstore_ms", "g_idle_ms",
        "unclassed_ms", "overlap_ms", "err_ms", "b_unsplit_ms",
        "g_gate_ms", "g_wait_ms", "g_cpu_encode_ms", "g_commit_ms",
        "g_present_ms", "g_cb_seam_ms", "g_in_buffer_ms", "g_other_ms",
        "d_mfx_ms", "d_host_pass_ms",
    ]
    data = {k: [] for k in fields}
    frames = set()
    for row in _stream_tsv(path):
        fr = _int(row.get("frame"), -1)
        if fr >= 0:
            frames.add(fr)
        for k in fields:
            if k in row and row[k] != "":
                data[k].append(_fl(row[k]))
    if not frames:
        return None, frames

    win_med = _median(data["window_ms"]) or 1.0
    stages = {}
    for k in fields:
        vals = data[k]
        if vals:
            med = _median(vals)
            mean = _mean(vals)
            stages[k] = {
                "median_ms": round(med, 4),
                "mean_ms": round(mean, 4),
                "pct": round(100.0 * med / win_med, 2) if k != "window_ms" else 100.0,
            }
    return {
        "frames": len(frames),
        "frame_min": min(frames),
        "frame_max": max(frames),
        "window_ms_median": round(win_med, 4),
        "window_ms_mean": round(_mean(data["window_ms"]) or 0.0, 4),
        "stages": stages,
    }, frames


def _infer_title_id(run_dir):
    """Infer 16-hex title_id from game.log, run.env, or run_dir basename (never parent dirs)."""
    run = Path(run_dir)
    # 1. Check game.log (first 60 lines; prefer explicit 'profile <TID>')
    gl = run / "game.log"
    if gl.exists():
        try:
            with open(gl, errors="replace") as fh:
                fallback = None
                for i, line in enumerate(fh):
                    if i >= 60:
                        break
                    m_prof = re.search(r"\bprofile\s+(0[14][0-9A-Fa-f]{14})\b", line)
                    if m_prof:
                        return m_prof.group(1).upper()
                    if fallback is None:
                        m = TITLE_ID_RE.search(line)
                        if m:
                            fallback = m.group(1).upper()
                if fallback:
                    return fallback
        except OSError:
            pass
    # 2. Check run.env
    re_path = run / "run.env"
    if re_path.exists():
        try:
            txt = re_path.read_text(errors="replace")[:8192]
            m = TITLE_ID_RE.search(txt)
            if m:
                return m.group(1).upper()
        except OSError:
            pass
    # 3. Check run_dir basename only (never parent workdir path)
    m = TITLE_ID_RE.search(run.name)
    if m:
        return m.group(1).upper()
    return None


def _is_outside_dir(path, base_dir):
    """Return True if path resolves strictly outside base_dir."""
    try:
        Path(path).resolve().relative_to(Path(base_dir).resolve())
        return False
    except ValueError:
        return True


def _stream_passes_and_shaders(run, top_n=15):
    """Stream passes.tsv, progs.tsv, dispatches.tsv, counters_pass.tsv, pipeline_ms.tsv with bounded memory."""
    passes_path = run / "passes.tsv"
    if not passes_path.exists():
        return None

    enc_map = {}       # (frame, eid) -> (norm_label, kind, ms, has_depth, n_color)
    pass_stats = collections.defaultdict(lambda: {
        "kind": "",
        "count": 0,
        "ms": 0.0,
        "vtx_ms": 0.0,
        "frag_ms": 0.0,
        "comp_ms": 0.0,
        "rd_B": 0.0,
        "wr_B": 0.0,
        "occ_sum": 0.0,
        "occ_n": 0,
        "dom_counts": collections.Counter(),
        "draws": 0,
        "dispatches": 0,
        "shaders": collections.Counter(),
        "max_color_rts": 0,
    })
    frames = set()
    labeled_enc = 0
    total_enc = 0
    depth_prepass_hits = 0
    shadow_map_hits = 0
    mrt_gbuffer_hits = 0
    post_hits = 0
    comp_enc = 0
    render_enc = 0
    host_enc = 0
    res_set = collections.Counter()
    res_tier_hits = collections.Counter()
    HEX8_PREFIX_RE = re.compile(r"^[0-9a-f]{8}")
    RES_RE = re.compile(r"(\d{2,5})x(\d{2,5})")

    for row in _stream_tsv(passes_path):
        fr = row.get("frame", "")
        eid = row.get("eid", "")
        kind = row.get("kind", "?")
        label = row.get("label", "")
        norm = _norm_pass_label(kind, label)
        if fr != "":
            frames.add(_int(fr))
        total_enc += 1
        if label and label != "-" and not label.startswith("p") or (kind == "R" and any(c.isalpha() for c in label)):
            labeled_enc += 1

        gb = _fl(row.get("gpu_b"), 0.0)
        ge = _fl(row.get("gpu_e"), 0.0)
        ms = (ge - gb) / 1e6 if (gb > 0 and ge >= gb) else 0.0
        v_ms = _fl(row.get("vertex_ms"), 0.0)
        f_ms = _fl(row.get("frag_ms"), 0.0)
        if ms == 0.0 and (v_ms > 0 or f_ms > 0):
            ms = v_ms + f_ms

        ls = row.get("loadstore", "")
        color_slots = re.findall(r"c(\d+):", ls)
        n_color = len(set(color_slots))
        has_depth = "d0:" in ls

        # Renderer heuristics
        ll = norm.lower()
        res_m = RES_RE.search(ll)
        if res_m:
            rw, rh = int(res_m.group(1)), int(res_m.group(2))
            res_set[(rw, rh)] += 1
        if kind == "R":
            render_enc += 1
            if n_color >= 3:
                mrt_gbuffer_hits += 1
            elif n_color == 0 and has_depth:
                depth_prepass_hits += 1
            if "shadow" in ll or (has_depth and n_color == 0 and res_m and int(res_m.group(1)) == int(res_m.group(2)) and int(res_m.group(1)) >= 512):
                shadow_map_hits += 1
                res_tier_hits["shadow"] += 1
            if any(tok in ll for tok in ("post", "bloom", "tonemap", "fxaa", "upscale", "mfx", "metalfx", "taa", "fsr", "dlss")):
                post_hits += 1
            if any(tok in ll for tok in ("upscale", "mfx", "metalfx", "taa", "fsr", "dlss")):
                res_tier_hits["upscale"] += 1
        elif kind == "B" or kind == "C":
            comp_enc += 1
        elif kind == "H":
            host_enc += 1

        ps = pass_stats[norm]
        ps["kind"] = kind
        ps["count"] += 1
        ps["ms"] += ms
        ps["vtx_ms"] += v_ms
        ps["frag_ms"] += f_ms
        if n_color > ps["max_color_rts"]:
            ps["max_color_rts"] = n_color
        enc_map[(fr, eid)] = (norm, kind, ms)

    nf = len(frames) or 1

    # Stream counters_pass.tsv to enrich per-pass stage ms, DRAM, occupancy, dominant limiter
    cpass_path = run / "counters_pass.tsv"
    if cpass_path.exists():
        for row in _stream_tsv(cpass_path):
            fr = row.get("frame", "")
            eid = row.get("eid", "")
            info = enc_map.get((fr, eid))
            if not info:
                continue
            norm = info[0]
            ps = pass_stats[norm]
            stage = row.get("stage", "")
            ms = _fl(row.get("ms"), 0.0)
            if stage == "a":
                ps["vtx_ms"] += ms
            elif stage == "b":
                ps["frag_ms"] += ms
            elif stage == "c":
                ps["comp_ms"] += ms
            ps["rd_B"] += _fl(row.get("rd_B"), 0.0)
            ps["wr_B"] += _fl(row.get("wr_B"), 0.0)
            occ = _fl(row.get("1_total_occupancy"), None)
            if occ is not None and row.get("1_total_occupancy", "-") != "-":
                ps["occ_sum"] += occ
                ps["occ_n"] += 1
            # Dominant class heuristic from limiter columns
            alu = _fl(row.get("1_alu_limiter"), 0.0)
            tex = max(_fl(row.get("5_texture_sample_limiter"), 0.0), _fl(row.get("7_texture_filtering_limiter"), 0.0))
            bw = max(_fl(row.get("11_buffer_read_limiter"), 0.0), _fl(row.get("21_gpu_last_level_cache_limiter"), 0.0), _fl(row.get("28_mmu_limiter"), 0.0))
            if max(alu, tex, bw) >= 30.0:
                dom = max([("alu", alu), ("texture", tex), ("bandwidth", bw)], key=lambda x: x[1])[0]
            else:
                dom = "stalled"
            ps["dom_counts"][dom] += 1

    # Stream progs.tsv for shader attribution, draw counts per pass, & VS+FS pairings
    shader_stats = collections.defaultdict(lambda: {
        "stage": "",
        "est_ms": 0.0,
        "count": 0,
        "passes": collections.Counter(),
    })
    pair_counts = collections.defaultdict(collections.Counter)
    progs_path = run / "progs.tsv"
    if progs_path.exists():
        # Need per-eid total count to apportion encoder ms proportionally
        eid_progs = collections.defaultdict(list)
        for row in _stream_tsv(progs_path):
            fr = row.get("frame", "")
            eid = row.get("eid", "")
            prog = row.get("program", "").strip()
            cnt = _int(row.get("count"), 0)
            if not prog or cnt <= 0:
                continue
            eid_progs[(fr, eid)].append((prog, cnt))

        for (fr, eid), plist in eid_progs.items():
            info = enc_map.get((fr, eid))
            if not info:
                continue
            norm, kind, enc_ms = info
            tot_cnt = sum(c for _, c in plist) or 1
            pass_stats[norm]["draws"] += tot_cnt if kind == "R" else 0
            for prog, cnt in plist:
                share_ms = enc_ms * (cnt / tot_cnt)
                pass_stats[norm]["shaders"][prog] += cnt
                vs_keys = []
                fs_keys = []
                for tok in re.split(r"[/\s]+", prog):
                    if len(tok) < 2:
                        continue
                    ch = tok[0].lower()
                    if ch in ("v", "f", "c"):
                        st = {"v": "vs", "f": "fs", "c": "cs"}[ch]
                        key = tok[1:].lower()
                    else:
                        st = "cs" if kind == "B" else "unk"
                        key = tok.lower()
                    if st == "vs":
                        vs_keys.append(key[:8])
                    elif st == "fs":
                        fs_keys.append(key[:8])
                    ss = shader_stats[(key, st)]
                    ss["stage"] = st
                    ss["est_ms"] += share_ms
                    ss["count"] += cnt
                    ss["passes"][norm] += share_ms
                if vs_keys and fs_keys:
                    for vk in vs_keys:
                        for fk in fs_keys:
                            pair_counts[(vk, "vs")][fk] += cnt
                            pair_counts[(fk, "fs")][vk] += cnt

    # Merge vs_fs_pairs.tsv if present (without double-counting pairs already seen in progs.tsv)
    pairs_path = run / "vs_fs_pairs.tsv"
    if pairs_path.exists():
        for row in _stream_tsv(pairs_path):
            raw_v = (row.get("vs") or row.get("vs_key") or "").strip().lower()
            raw_f = (row.get("fs") or row.get("fs_key") or "").strip().lower()
            if not raw_v or not raw_f:
                continue
            vk = raw_v[1:9] if (len(raw_v) >= 9 and raw_v[0] == "v" and HEX8_PREFIX_RE.match(raw_v[1:])) else raw_v[:8]
            fk = raw_f[1:9] if (len(raw_f) >= 9 and raw_f[0] == "f" and HEX8_PREFIX_RE.match(raw_f[1:])) else raw_f[:8]
            draws = _int(row.get("draws") or row.get("count"), 1)
            if fk not in pair_counts[(vk, "vs")]:
                pair_counts[(vk, "vs")][fk] += max(1, draws)
            if vk not in pair_counts[(fk, "fs")]:
                pair_counts[(fk, "fs")][vk] += max(1, draws)

    # Stream dispatches.tsv for compute dispatch counts
    disp_path = run / "dispatches.tsv"
    if disp_path.exists():
        for row in _stream_tsv(disp_path):
            fr = row.get("frame", "")
            eid = row.get("eid", "")
            info = enc_map.get((fr, eid))
            if not info:
                continue
            norm = info[0]
            pass_stats[norm]["dispatches"] += 1

    # Load pipeline_ms.tsv if present for profiler ground truth
    prof_map = {}
    pms_path = run / "pipeline_ms.tsv"
    if pms_path.exists():
        for row in _stream_tsv(pms_path):
            key = (row.get("key") or row.get("shader") or "").strip().lower()
            if not key:
                continue
            if len(key) >= 9 and key[0] in "vfcmo" and HEX8_PREFIX_RE.match(key[1:]):
                key = key[1:]
            ms_raw = (
                row.get("ms_per_frame")
                or row.get("ms_frame")
                or row.get("prof_ms_frame")
                or row.get("ms")
            )
            prof_map[key[:8]] = (
                _fl(ms_raw, None),
                _fl(row.get("id_conf"), None),
            )

    # Load loadstore.tsv per-pass MB/f if available
    ls_by_pass = collections.defaultdict(lambda: [0.0, 0.0])
    ls_total_load = 0.0
    ls_total_store = 0.0
    ls_rt_bytes = collections.Counter()
    ls_unread_stores = 0
    ls_unwritten_loads = 0
    ls_path = run / "loadstore.tsv"
    if ls_path.exists():
        prev_written = set()
        for row in _stream_tsv(ls_path):
            fr = row.get("frame", "")
            eid = row.get("eid", "")
            mb_l = _fl(row.get("mb_load"), 0.0)
            mb_s = _fl(row.get("mb_store"), 0.0)
            load_op = (row.get("load") or "").lower()
            store_op = (row.get("store") or "").lower()
            tex = row.get("tex", "")
            size = row.get("size", "")
            slot = row.get("slot", "")
            ls_total_load += mb_l
            ls_total_store += mb_s
            if tex:
                ls_rt_bytes[f"{tex} ({size})"] += (mb_l + mb_s)
            if load_op == "load" and tex and (fr, tex) not in prev_written:
                ls_unwritten_loads += 1
            if store_op == "store" and tex:
                prev_written.add((fr, tex))
            info = enc_map.get((fr, eid))
            if info:
                ls_by_pass[info[0]][0] += mb_l
                ls_by_pass[info[0]][1] += mb_s

    total_busy_ms = sum(p["ms"] for p in pass_stats.values()) / nf

    # Build top passes
    top_passes = []
    for norm, ps in sorted(pass_stats.items(), key=lambda kv: -kv[1]["ms"])[:top_n]:
        ms_f = ps["ms"] / nf
        pct_busy = (100.0 * ms_f / total_busy_ms) if total_busy_ms > 0 else 0.0
        ls_l, ls_s = ls_by_pass.get(norm, [0.0, 0.0])
        top_keys = [k for k, _ in ps["shaders"].most_common(3)]
        dom = ps["dom_counts"].most_common(1)[0][0] if ps["dom_counts"] else None
        occ = round(ps["occ_sum"] / ps["occ_n"], 1) if ps["occ_n"] > 0 else None
        dram_mb_f = round((ps["rd_B"] + ps["wr_B"]) / 1e6 / nf, 2) if (ps["rd_B"] or ps["wr_B"]) else None
        top_passes.append({
            "label": norm,
            "kind": ps["kind"],
            "ms_frame": round(ms_f, 4),
            "pct_gpu_busy": round(pct_busy, 2),
            "vtx_ms_frame": round(ps["vtx_ms"] / nf, 4),
            "frag_ms_frame": round(ps["frag_ms"] / nf, 4),
            "comp_ms_frame": round(ps["comp_ms"] / nf, 4),
            "count_per_frame": round(ps["count"] / nf, 2),
            "ls_load_mb_f": round(ls_l / nf, 2),
            "ls_store_mb_f": round(ls_s / nf, 2),
            "draws_per_frame": round(ps["draws"] / nf, 1),
            "dispatches_per_frame": round(ps["dispatches"] / nf, 1),
            "top_shaders": top_keys,
            "counter_dom": dom,
            "occupancy_pct": occ,
            "dram_mb_f": dram_mb_f,
        })

    # Host churn check
    host_clear_ms_f = pass_stats.get("H:clear_tex", {}).get("ms", 0.0) / nf

    # Build hot shaders
    hot_shaders = []
    for (key, st), ss in sorted(shader_stats.items(), key=lambda kv: -kv[1]["est_ms"])[:top_n]:
        est_ms_f = ss["est_ms"] / nf
        top_p, top_p_ms = ss["passes"].most_common(1)[0] if ss["passes"] else ("", 0.0)
        top_p_total = pass_stats[top_p]["ms"] if (top_p and top_p in pass_stats) else 0.0
        pass_share = (100.0 * top_p_ms / top_p_total) if top_p_total > 0 else 0.0
        prof_ms, id_conf = prof_map.get(key[:8], (None, None))
        if st == "vs":
            partners = pair_counts.get((key[:8], "vs"))
            pair_keys = ",".join(f"fs:{pk}" for pk, _ in partners.most_common(3)) if partners else "-"
        elif st == "fs":
            partners = pair_counts.get((key[:8], "fs"))
            pair_keys = ",".join(f"vs:{pk}" for pk, _ in partners.most_common(3)) if partners else "-"
        else:
            pair_keys = "-"
        hot_shaders.append({
            "key": key,
            "stage": st,
            "est_ms_frame": round(est_ms_f, 4),
            "pass_share_pct": round(pass_share, 1),
            "passes": len(ss["passes"]),
            "draws_or_dispatches_per_frame": round(ss["count"] / nf, 1),
            "top_pass": top_p,
            "prof_ms_frame": round(prof_ms, 4) if prof_ms is not None else None,
            "id_conf": round(id_conf, 2) if id_conf is not None else None,
            "pair_keys": pair_keys,
        })

    # Count read edges from reads.tsv if present
    read_edges_n = 0
    reads_path = run / "reads.tsv"
    if reads_path.exists():
        try:
            with open(reads_path, errors="replace") as fh:
                for line in fh:
                    if line and line[0] != "#":
                        read_edges_n += 1
            if read_edges_n > 0:
                read_edges_n -= 1  # subtract header
        except OSError:
            read_edges_n = 0

    # Derive resolution tiers from observed WxH sizes
    if res_set:
        max_px = max(w * h for w, h in res_set)
        for (rw, rh), cnt in res_set.items():
            px = rw * rh
            if max_px > 0 and px >= 0.75 * max_px:
                res_tier_hits["full_res"] += cnt
            elif max_px > 0 and 0.15 * max_px <= px < 0.75 * max_px:
                res_tier_hits["half_res"] += cnt
    res_tiers = sorted(res_tier_hits.keys())

    # Renderer classification with explicit evidence metrics
    total_draws_f = sum(p["draws"] for p in pass_stats.values()) / nf
    total_dispatches_f = sum(p["dispatches"] for p in pass_stats.values()) / nf
    mrt_per_f = round(mrt_gbuffer_hits / nf, 2)
    depth_only_per_f = round(depth_prepass_hits / nf, 2)
    read_edges_per_f = round(read_edges_n / nf, 2)
    draw_disp_ratio = round(total_draws_f / total_dispatches_f, 2) if total_dispatches_f > 0 else None

    traits = []
    if depth_prepass_hits > 0:
        traits.append("Depth Pre-Pass")
    if shadow_map_hits > 0:
        traits.append("Shadow Maps")
    if mrt_gbuffer_hits > 0:
        traits.append("MRT G-Buffer (>=3 color RTs)")
    if comp_enc / nf >= 5.0 or total_dispatches_f >= 10.0:
        traits.append("Compute Lighting/Culling")
    if post_hits > 0:
        traits.append("Post-Process / Upscale")

    comp_share = (comp_enc / total_enc) if total_enc else 0.0
    if mrt_per_f >= 0.5:
        arch = "Deferred (MRT)"
    elif comp_share >= 0.45 or (total_dispatches_f > 0 and total_draws_f < total_dispatches_f * 2.0):
        arch = "Compute-Driven"
    elif depth_only_per_f >= 0.5 and (comp_enc / nf >= 5.0 or total_dispatches_f >= 10.0):
        arch = "Forward+"
    else:
        arch = "Forward"

    classifier_evidence = {
        "mrt_passes_per_f": mrt_per_f,
        "depth_only_passes_per_f": depth_only_per_f,
        "compute_dispatches_per_f": round(total_dispatches_f, 2),
        "draws_per_f": round(total_draws_f, 2),
        "draw_vs_dispatch_ratio": draw_disp_ratio,
        "res_tiers": res_tiers,
        "read_edges_per_f": read_edges_per_f,
    }

    loadstore_summary = None
    if ls_path.exists():
        loadstore_summary = {
            "load_mb_f": round(ls_total_load / nf, 2),
            "store_mb_f": round(ls_total_store / nf, 2),
            "total_mb_f": round((ls_total_load + ls_total_store) / nf, 2),
            "unwritten_loads_per_frame": round(ls_unwritten_loads / nf, 2),
            "unread_stores_per_frame": round(ls_unread_stores / nf, 2),
            "top_rts": [
                {"rt": rt, "mb_f": round(mb / nf, 2)}
                for rt, mb in ls_rt_bytes.most_common(8)
            ],
        }

    return {
        "frames": len(frames),
        "total_enc_per_frame": round(total_enc / nf, 1),
        "render_enc_per_frame": round(render_enc / nf, 1),
        "comp_enc_per_frame": round(comp_enc / nf, 1),
        "host_enc_per_frame": round(host_enc / nf, 1),
        "labeled_pct": round(100.0 * labeled_enc / max(1, total_enc), 1),
        "total_busy_ms_frame": round(total_busy_ms, 4),
        "host_clear_ms_frame": round(host_clear_ms_f, 4),
        "arch": arch,
        "traits": traits,
        "classifier_evidence": classifier_evidence,
        "loadstore": loadstore_summary,
        "top_passes": top_passes,
        "hot_shaders": hot_shaders,
    }


def _compute_cliff_flag(agx_regs=None, agx_spill=None, sm86_regs=None):
    """Compute register/spill cliff flag string from AGX and SM86 counts."""
    flags = []
    if sm86_regs is not None and sm86_regs >= 200:
        flags.append(">=200r monster")
    if (agx_spill is not None and agx_spill > 0) or (agx_regs is not None and agx_regs > 128):
        flags.append(">128r spill")
    elif agx_regs is not None and agx_regs > 104:
        flags.append(">104r cliff")
    return ", ".join(flags) if flags else ""


def _enrich_catalog(hot_shaders, catalog_path, title_id=None, run_dir=None):
    """Enrich hot_shaders list from SQLite catalog.db (sm86 + latest results tables)."""
    if not catalog_path or not hot_shaders:
        return None
    cp = Path(catalog_path)
    if not cp.exists():
        return {"error": f"catalog not found: {catalog_path}"}

    # Auto-infer title_id if omitted (never from parent workdir path)
    explicit_tid = bool(title_id)
    if not title_id and run_dir:
        title_id = _infer_title_id(run_dir)

    con = sqlite3.connect(str(cp))
    con.row_factory = sqlite3.Row
    try:
        prefixes = sorted({s["key"][:8].lower() for s in hot_shaders if s.get("key")})
        if not prefixes:
            return None

        placeholders = ",".join("?" for _ in prefixes)

        def _query_catalog(tid_filter):
            s_map = {}
            r_map = {}
            sql_sm86 = f"SELECT title_id, key, sm86_regs, lmem_ops, sph_lmem, fp16_pct FROM sm86 WHERE lower(substr(key,1,8)) IN ({placeholders})"
            params = list(prefixes)
            if tid_filter:
                sql_sm86 += " AND upper(title_id) = ?"
                params.append(tid_filter.upper())
            for row in con.execute(sql_sm86, params):
                p = row["key"][:8].lower()
                if p not in s_map:
                    s_map[p] = dict(row)

            sql_res = f"SELECT title_id, key, regs, spill, instrs, at FROM results WHERE lower(substr(key,1,8)) IN ({placeholders})"
            params_r = list(prefixes)
            if tid_filter:
                sql_res += " AND upper(title_id) = ?"
                params_r.append(tid_filter.upper())
            sql_res += " ORDER BY at DESC"
            for row in con.execute(sql_res, params_r):
                p = row["key"][:8].lower()
                if p not in r_map:
                    r_map[p] = dict(row)
            return s_map, r_map

        sm86_map, res_map = _query_catalog(title_id)

        # If inferred title_id yielded 0 hits, retry without filter and prefer the title_id with most hits
        if not explicit_tid and not sm86_map and not res_map:
            tid_hits = collections.Counter()
            for row in con.execute(
                f"SELECT upper(title_id) AS tid, lower(substr(key,1,8)) AS p FROM sm86 WHERE lower(substr(key,1,8)) IN ({placeholders})",
                list(prefixes),
            ):
                if row["tid"]:
                    tid_hits[row["tid"]] += 1
            for row in con.execute(
                f"SELECT upper(title_id) AS tid, lower(substr(key,1,8)) AS p FROM results WHERE lower(substr(key,1,8)) IN ({placeholders})",
                list(prefixes),
            ):
                if row["tid"]:
                    tid_hits[row["tid"]] += 1
            if tid_hits:
                title_id = tid_hits.most_common(1)[0][0]
                sm86_map, res_map = _query_catalog(title_id)
            else:
                title_id = None
        elif not title_id and (sm86_map or res_map):
            tid_hits = collections.Counter()
            for r in sm86_map.values():
                if r.get("title_id"):
                    tid_hits[r["title_id"].upper()] += 1
            for r in res_map.values():
                if r.get("title_id"):
                    tid_hits[r["title_id"].upper()] += 1
            if tid_hits:
                title_id = tid_hits.most_common(1)[0][0]

        matched = 0
        for s in hot_shaders:
            p = s["key"][:8].lower()
            sm = sm86_map.get(p)
            rs = res_map.get(p)
            if sm or rs:
                matched += 1
            agx_regs = rs["regs"] if (rs and rs["regs"] is not None) else None
            agx_spill = rs["spill"] if (rs and rs["spill"] is not None) else None
            agx_instrs = rs["instrs"] if (rs and rs["instrs"] is not None) else None
            sm86_regs = sm["sm86_regs"] if (sm and sm["sm86_regs"] is not None) else None
            sm86_lmem = sm["lmem_ops"] if (sm and sm["lmem_ops"] is not None) else None
            sm86_fp16 = sm["fp16_pct"] if (sm and sm["fp16_pct"] is not None) else None

            s["agx_regs"] = agx_regs
            s["agx_spill"] = agx_spill
            s["agx_instrs"] = agx_instrs
            s["sm86_regs"] = sm86_regs
            s["sm86_lmem"] = sm86_lmem
            s["sm86_fp16_pct"] = round(sm86_fp16, 1) if sm86_fp16 is not None else None
            s["cliff_flag"] = _compute_cliff_flag(agx_regs, agx_spill, sm86_regs)
            if rs is not None and (agx_regs is not None or agx_spill is not None or agx_instrs is not None):
                s["agx_source"] = "catalog"
                if s.get("stage") == "vs":
                    s["agx_note"] = "standalone vstats (fvnull)"

        return {"path": str(cp), "title_id": title_id, "matched": matched, "total": len(hot_shaders)}
    finally:
        con.close()


def _parse_opt_int(val):
    if val is None or val == "" or val == "-":
        return None
    try:
        return int(round(float(val)))
    except (TypeError, ValueError):
        return None


def _norm_stats_stage(raw):
    st = (raw or "").strip().lower()
    if st in ("v", "vs", "vert", "vertex"):
        return "vs"
    if st in ("f", "fs", "ps", "frag", "fragment", "pixel"):
        return "fs"
    if st in ("c", "cs", "comp", "compute"):
        return "cs"
    return st or None


def _apply_stats_override(hot_shaders, stats_path):
    """Overlay AGX stats from a JSON or TSV file onto hot_shaders (after --catalog)."""
    if not stats_path or not hot_shaders:
        return None
    sp = Path(stats_path)
    if not sp.exists():
        return {"error": f"stats file not found: {stats_path}"}

    raw_text = sp.read_text(errors="replace")
    stripped = raw_text.lstrip()
    entries = []
    if sp.suffix.lower() == ".json" or stripped.startswith("{") or stripped.startswith("["):
        payload = json.loads(raw_text)
        if isinstance(payload, list):
            for item in payload:
                if isinstance(item, dict) and item.get("key"):
                    entries.append(item)
        elif isinstance(payload, dict):
            for k, v in payload.items():
                if isinstance(v, dict):
                    row = dict(v)
                    row.setdefault("key", k)
                    entries.append(row)
        else:
            return {"error": f"unsupported JSON stats format in {stats_path}"}
    else:
        for row in _stream_tsv(sp):
            if row.get("key"):
                entries.append(row)

    by_key_stage = {}
    by_key = {}
    hex8_re = re.compile(r"^[0-9a-f]{8}")
    for item in entries:
        rk = str(item.get("key", "")).strip().lower()
        if not rk:
            continue
        st = _norm_stats_stage(item.get("stage"))
        if len(rk) >= 9 and rk[0] in "vfcmo" and hex8_re.match(rk[1:]):
            if not st and rk[0] in "vfc":
                st = {"v": "vs", "f": "fs", "c": "cs"}[rk[0]]
            rk = rk[1:]
        k8 = rk[:8]
        if st:
            by_key_stage[(k8, st)] = item
        if k8 not in by_key:
            by_key[k8] = item

    matched = 0
    for s in hot_shaders:
        k8 = s.get("key", "")[:8].lower()
        st = _norm_stats_stage(s.get("stage"))
        ov = by_key_stage.get((k8, st)) or by_key.get(k8)
        if not ov:
            continue
        matched += 1
        for field, aliases in (
            ("agx_regs", ("agx_regs", "regs")),
            ("agx_spill", ("agx_spill", "spill")),
            ("agx_instrs", ("agx_instrs", "instrs", "insts")),
        ):
            for a in aliases:
                if a in ov:
                    s[field] = _parse_opt_int(ov[a])
                    break
        note = ov.get("note") if "note" in ov else ov.get("agx_note")
        s["agx_note"] = (str(note).strip() if note is not None else "")
        s["agx_source"] = "stats_override"
        s["cliff_flag"] = _compute_cliff_flag(
            s.get("agx_regs"), s.get("agx_spill"), s.get("sm86_regs")
        )

    return {"path": str(sp), "entries": len(entries), "matched": matched, "total": len(hot_shaders)}


def _parse_hazards(run):
    """Parse dd_pairs.tsv and buf_edges.tsv if present."""
    out = {}
    dd = run / "dd_pairs.tsv"
    if dd.exists():
        free_n = 0
        serial_n = 0
        total_n = 0
        for row in _stream_tsv(dd):
            total_n += 1
            cls = (row.get("verdict") or row.get("class") or row.get("kind") or row.get("dep") or row.get("pair") or "").lower()
            if "free" in cls:
                free_n += 1
            elif "serial" in cls or "haz" in cls or "raw" in cls or "waw" in cls or "war" in cls:
                serial_n += 1
        if total_n:
            out["dd_pairs"] = {
                "total": total_n,
                "free": free_n,
                "serial": serial_n,
                "free_pct": round(100.0 * free_n / total_n, 1),
            }

    be = run / "buf_edges.tsv"
    if be.exists():
        hz = collections.Counter()
        for row in _stream_tsv(be):
            h = (row.get("hazard") or row.get("type") or "").lower()
            if h:
                hz[h] += 1
        if hz:
            out["buf_hazards"] = dict(hz.most_common(10))
    return out if out else None


def _ascii_bar(stages, width=40):
    """Render a compact 40-char ASCII stacked bar for a..g stages."""
    chars = [
        ("a_vertex_ms", "A"),
        ("b_fragment_ms", "B"),
        ("c_compute_ms", "C"),
        ("d_host_ms", "D"),
        ("e_barrier_ms", "E"),
        ("f_loadstore_ms", "F"),
        ("g_idle_ms", "G"),
    ]
    vals = [(ch, (stages.get(k) or {}).get("pct", 0.0)) for k, ch in chars]
    total = sum(v for _, v in vals) or 1.0
    bar = []
    used = 0
    for i, (ch, pct) in enumerate(vals):
        if i == len(vals) - 1:
            n = max(0, width - used)
        else:
            n = int(round(width * pct / total))
            n = min(n, width - used)
        bar.append(ch * n)
        used += n
    return "[" + "".join(bar) + "]"


def _build_flags(diag):
    """Emit structured auto-flags sorted by severity and est_ms descending."""
    flags = []
    sev_rank = {"high": 0, "med": 1, "low": 2}

    def add(fid, sev, title, detail, est_ms=0.0):
        flags.append({
            "id": fid,
            "severity": sev,
            "title": title,
            "detail": detail,
            "est_ms": round(est_ms, 3),
        })

    clk = diag["health"]["clock"]
    pwr = clk.get("pwr_zone_pct")
    die = clk.get("die_max_c")
    if (pwr is not None and pwr > 20) or (die is not None and die > 85):
        add("THERMAL_OR_CLOCK_CONFOUND", "high",
            "Thermal or power-zone confound detected",
            f"PWR_ZONE={pwr}%, die_max={die} C — verify clocks before trusting comparisons.", 0.0)

    cnt = diag["counters"]
    dom = cnt.get("dominant_ms") or {}
    tot_dom = sum(dom.values()) or 0.0
    stalled_ms = dom.get("stalled", 0.0)
    stalled_pct = (100.0 * stalled_ms / tot_dom) if tot_dom > 0 else cnt.get("stalled_pct")
    if stalled_pct is not None and stalled_pct > 40:
        add("HIGH_STALL", "high",
            "High GPU stall fraction",
            f"Stalled {stalled_pct:.1f}% ({stalled_ms:.2f} ms/f dominant).", stalled_ms)

    # Low DRAM utilization while heavily stalled
    gb_s = cnt.get("dram_total_gb_s")
    if gb_s is not None and stalled_pct is not None and stalled_pct > 40 and gb_s < 0.30 * PEAK_DRAM_GB_S:
        add("LOW_DRAM_UTIL", "med",
            "Low DRAM bandwidth utilization while stalled",
            f"DRAM {gb_s:.1f} GB/s (<30% of {PEAK_DRAM_GB_S:.0f} GB/s peak) with {stalled_pct:.1f}% stalled — latency/occupancy bound.",
            stalled_ms * 0.5)

    # Spilling hot shaders
    spillers = [
        s for s in diag["hot_shaders"]
        if (s.get("agx_spill") or 0) > 0
        or (s.get("agx_regs") or 0) > 104
        or (s.get("sm86_regs") or 0) >= 200
    ]
    if spillers:
        est = sum(s.get("est_ms_frame", 0.0) for s in spillers)
        names = ", ".join(f"{s['key']}({s.get('cliff_flag','')})" for s in spillers[:4])
        add("SPILLING_HOT_SHADERS", "high",
            f"{len(spillers)} hot shader(s) at spill/register cliff",
            names, est)

    f16 = cnt.get("f16_pct")
    if f16 is not None and f16 < 1.0:
        add("LOW_F16", "low",
            "Very low F16 utilization",
            f"F16 utilization is {f16:.2f}% — check fp16 relaxation/promotion opportunities.", 0.0)

    budget = (diag.get("budget") or {}).get("stages") or {}
    d_host = (budget.get("d_host_ms") or {}).get("median_ms", 0.0)
    h_clear = diag["architecture"].get("host_clear_ms_frame", 0.0)
    if d_host > 1.0 or h_clear > 1.0:
        add("HOST_CHURN", "med",
            "Elevated host pass / clear churn",
            f"d_host={d_host:.2f} ms/f, H:clear_tex={h_clear:.2f} ms/f.", max(d_host, h_clear))

    # Tiny pass splits
    census = diag["architecture"].get("census") or {}
    tiny_n = ((census.get("buckets") or {}).get("<20") or {}).get("count_per_frame", 0.0)
    same_att = 0.0
    for k, v in ((census.get("columns") or {}).get("same_att") or []):
        if k not in ("-", "0", "none", ""):
            same_att += v
    if tiny_n > 20 or same_att > 10:
        add("TINY_PASS_SPLITS", "med",
            "Frequent tiny render passes / same-attachment splits",
            f"<20 us passes: {tiny_n:.1f}/f, same_att splits: {same_att:.1f}/f.", tiny_n * 0.01)

    # Redundant load/store
    ls = diag["architecture"].get("loadstore") or {}
    ls_tot = ls.get("total_mb_f", 0.0)
    unread = ls.get("unread_stores_per_frame", 0.0)
    f_ls = (budget.get("f_loadstore_ms") or {}).get("median_ms", 0.0)
    if ls_tot > 200 or unread > 5:
        add("REDUNDANT_LOADSTORE", "med",
            "High attachment load/store traffic",
            f"load+store={ls_tot:.1f} MB/f, unread stores={unread:.1f}/f, f_loadstore={f_ls:.2f} ms/f.", f_ls)

    e_bar = (budget.get("e_barrier_ms") or {}).get("median_ms", 0.0)
    if e_bar > 0.5:
        add("BARRIER_OVER_SERIALIZATION", "high" if e_bar > 2.0 else "med",
            "Significant barrier wait time",
            f"e_barrier={e_bar:.2f} ms/f.", e_bar)

    dd = (diag.get("hazards") or {}).get("dd_pairs") or {}
    if dd.get("free_pct", 0.0) > 20.0:
        add("FREE_DD_PAIRS", "med",
            "Many free adjacent D->D compute pairs",
            f"{dd['free']}/{dd['total']} ({dd['free_pct']:.1f}%) adjacent compute pairs have no buffer hazard.", 0.0)

    g_idle = (budget.get("g_idle_ms") or {}).get("median_ms", 0.0)
    if g_idle > 1.5:
        sub_keys = ["g_gate_ms", "g_wait_ms", "g_cpu_encode_ms", "g_commit_ms", "g_present_ms", "g_cb_seam_ms", "g_in_buffer_ms", "g_other_ms"]
        top_sub = max(((k[2:-3], (budget.get(k) or {}).get("median_ms", 0.0)) for k in sub_keys), key=lambda x: x[1])
        add("CPU_OR_GATE_IDLE", "high" if g_idle > 4.0 else "med",
            "High GPU idle gap within frame window",
            f"g_idle={g_idle:.2f} ms/f; top sub-class: {top_sub[0]} ({top_sub[1]:.2f} ms/f).", g_idle)

    dr = diag.get("hazards") or {}
    t2 = (((dr.get("draw_deltas") or {}).get("tiers") or {}).get("tier2_vs_ubo") or {})
    t2_pct = t2.get("pct_reduction", 0.0) * 100.0
    if t2_pct > 20.0:
        add("DRAW_COALESCE_OPPORTUNITY", "low",
            "Large Tier-2 draw coalescing opportunity",
            f"Tier 2 (offset+VS_UBO) could eliminate {t2_pct:.1f}% of primary-pass draws ({t2.get('eliminated_per_frame',0):.1f}/f).", 0.0)

    ls_src = (diag["health"]["trust"].get("label_sources") or {})
    if ls_src and ls_src.get("vote", 0.0) > 0:
        direct_total = (
            float(ls_src.get("direct", 0.0) or 0.0)
            + float(ls_src.get("objlabel", 0.0) or 0.0)
            + float(ls_src.get("entry", 0.0) or 0.0)
        )
        if direct_total == 0.0:
            add("SHADER_LABELS_VOTE_ONLY", "low",
                "Shader profiler rows resolved by eid vote only (0% labeled)",
                "Apply patches/0021 (pipeline labels) and capture with SHADER_PROF=1 (or keyed entry-point names main0_<stage><key8>).", 0.0)

    flags.sort(key=lambda f: (sev_rank.get(f["severity"], 9), -f["est_ms"], f["id"]))
    return flags


def _estimate_metal_native_distance(diag):
    """Estimate conservative structural distance to a Metal-native frame (T-302)."""
    budget = diag.get("budget") or {}
    stages = budget.get("stages") or {}
    arch = diag.get("architecture") or {}
    census = arch.get("census") or {}
    ls = arch.get("loadstore") or {}
    hz = diag.get("hazards") or {}
    cnt = diag.get("counters") or {}

    current_ms = budget.get("window_ms_median")
    if not current_ms or current_ms <= 0:
        current_ms = arch.get("total_busy_ms_frame") or 0.0
    if current_ms <= 0:
        return None

    # 1. pass_merging: <20 us tiny-pass stage-A overhead (capped at 50%) + same_att reopen note
    tiny_bucket = (census.get("buckets") or {}).get("<20") or {}
    tiny_n = tiny_bucket.get("count_per_frame", 0.0) or 0.0
    tiny_a_ms = tiny_bucket.get("stage_a_ms_per_frame")
    if tiny_a_ms is None:
        tiny_a_ms = tiny_bucket.get("a_ms_per_frame")
    if tiny_a_ms is None:
        tiny_a_ms = tiny_bucket.get("whole_ms_per_frame", 0.0) or 0.0
    same_att = 0.0
    for k, v in ((census.get("columns") or {}).get("same_att") or []):
        if k not in ("-", "0", "none", "no", ""):
            same_att += v
    pass_merging_ms = min(0.5 * tiny_a_ms, tiny_a_ms) if tiny_a_ms > 0 else 0.0

    # 2. loadstore_trim: f_loadstore share attributable to unread/unwritten ops or excess > 100 MB/f
    f_ls_ms = (stages.get("f_loadstore_ms") or {}).get("median_ms", 0.0) or 0.0
    ls_tot_mb = ls.get("total_mb_f", 0.0) or 0.0
    unread_n = ls.get("unread_stores_per_frame", 0.0) or 0.0
    unwritten_n = ls.get("unwritten_loads_per_frame", 0.0) or 0.0
    if f_ls_ms > 0:
        if ls_tot_mb > 100.0:
            excess_frac = (ls_tot_mb - 100.0) / ls_tot_mb
            loadstore_trim_ms = f_ls_ms * excess_frac
        elif (unread_n + unwritten_n) > 0:
            loadstore_trim_ms = min(f_ls_ms, f_ls_ms * 0.25)
        else:
            loadstore_trim_ms = 0.0
    else:
        loadstore_trim_ms = 0.0

    # 3. barrier_and_overlap: e_barrier ms/f (+ note free D->D pairs)
    e_bar_ms = (stages.get("e_barrier_ms") or {}).get("median_ms", 0.0) or 0.0
    dd = hz.get("dd_pairs") or {}

    # 4. host_churn: d_host ms/f
    d_host_ms = (stages.get("d_host_ms") or {}).get("median_ms", 0.0) or 0.0
    h_clear_ms = arch.get("host_clear_ms_frame", 0.0) or 0.0

    # 5. idle_gaps: g_idle ms/f broken out into top contributors
    g_idle_ms = (stages.get("g_idle_ms") or {}).get("median_ms", 0.0) or 0.0
    idle_subs = {}
    for k in ("g_gate_ms", "g_cpu_encode_ms", "g_commit_ms", "g_wait_ms", "g_cb_seam_ms", "g_present_ms", "g_in_buffer_ms", "g_other_ms"):
        v = (stages.get(k) or {}).get("median_ms", 0.0) or 0.0
        if v > 0:
            idle_subs[k[2:-3]] = round(v, 4)
    top_idle = dict(sorted(idle_subs.items(), key=lambda kv: -kv[1])[:5])

    levers = {
        "pass_merging": {
            "ms": round(pass_merging_ms, 4),
            "note": f"tiny<20us={tiny_n:.1f}/f (50% cap of a_vtx), same_att={same_att:.1f}/f",
        },
        "loadstore_trim": {
            "ms": round(loadstore_trim_ms, 4),
            "note": f"f_ls={f_ls_ms:.3f} ms, total={ls_tot_mb:.1f} MB/f, unwritten={unwritten_n:.1f}/f, unread={unread_n:.1f}/f",
        },
        "barrier_and_overlap": {
            "ms": round(e_bar_ms, 4),
            "note": f"e_barrier={e_bar_ms:.3f} ms" + (f", free D->D={dd.get('free', 0)}/{dd.get('total', 0)} ({dd.get('free_pct', 0)}%)" if dd else ""),
        },
        "host_churn": {
            "ms": round(d_host_ms, 4),
            "note": f"d_host={d_host_ms:.3f} ms (H:clear_tex={h_clear_ms:.3f} ms)",
        },
        "idle_gaps": {
            "ms": round(g_idle_ms, 4),
            "top_contributors": top_idle,
            "note": ", ".join(f"{k}={v:.3f}" for k, v in top_idle.items()) if top_idle else "none",
        },
    }

    raw_sum = sum(v["ms"] for v in levers.values())
    structural_reducible_ms = min(raw_sum, current_ms)
    derived_target_ms = max(0.0, current_ms - structural_reducible_ms)
    distance_pct = (100.0 * structural_reducible_ms / current_ms) if current_ms > 0 else 0.0

    # Separate shader/compiler stall headroom (NOT structural)
    dom = cnt.get("dominant_ms") or {}
    tot_dom = sum(dom.values()) or 0.0
    stalled_ms = dom.get("stalled", 0.0) or 0.0
    stalled_pct = (100.0 * stalled_ms / tot_dom) if tot_dom > 0 else cnt.get("stalled_pct")
    shader_stall_headroom_ms = None
    if stalled_pct is not None and stalled_pct > 30.0:
        shader_stall_headroom_ms = round(stalled_ms if stalled_ms > 0 else current_ms * (stalled_pct / 100.0), 4)

    out = {
        "current_frame_ms": round(current_ms, 4),
        "structural_reducible_ms": round(structural_reducible_ms, 4),
        "derived_structural_target_ms": round(derived_target_ms, 4),
        "distance_pct": round(distance_pct, 2),
        "levers": levers,
    }
    if shader_stall_headroom_ms is not None:
        out["shader_stall_headroom_ms"] = shader_stall_headroom_ms
        out["stalled_pct"] = round(stalled_pct, 1)
    return out


def diagnose_run(run_dir, top_n=15, catalog=None, stats=None, title_id=None, recompute=False, quiet=False, no_write=False):
    """Run full diagnosis on a single run directory and return structured dict."""
    run = Path(run_dir).resolve()
    notes, cnt_mode, standalone_info, draw_summary, delta_summary = _auto_orchestrate(
        run, recompute=recompute, quiet=quiet, no_write=no_write
    )

    budget, cap_frames = _parse_frames_attr(run / "frames_attr.tsv")
    frames_stats = _parse_frames_tsv(run / "frames.tsv", cap_frames)
    gs_tl = _parse_gpustate_thermlog(run)
    cnt_parsed = _parse_cnt_summary(run / "cnt_summary.txt") if cnt_mode == "joined" else {}

    # Merge standalone counter info if used
    if cnt_mode == "standalone" and isinstance(standalone_info, dict):
        cnt_parsed = {
            "frames": standalone_info.get("frames"),
            "coverage_pct": standalone_info.get("coverage_pct"),
            "dram_read_mb_f": standalone_info.get("dram_read_mb_f"),
            "dram_write_mb_f": standalone_info.get("dram_write_mb_f"),
            "dram_total_mb_f": standalone_info.get("dram_total_mb_f"),
            "occupancy_pct": standalone_info.get("occupancy_pct"),
            "f16_pct": standalone_info.get("f16_pct"),
            "f32_pct": standalone_info.get("f32_pct"),
            "partial_renders": standalone_info.get("partial_renders"),
            "dominant_ms": standalone_info.get("dominant_ms") or {},
            "proportional_ms": standalone_info.get("proportional_ms") or {},
            "stage_dominant": {},
        }

    # Compute DRAM GB/s if we have MB/f and window_ms
    win_ms = (budget or {}).get("window_ms_median")
    dram_mb_f = cnt_parsed.get("dram_total_mb_f")
    dram_gb_s = None
    if dram_mb_f and win_ms and win_ms > 0:
        dram_gb_s = round((dram_mb_f / 1000.0) / (win_ms / 1000.0), 1)
        cnt_parsed["dram_total_gb_s"] = dram_gb_s

    ps_data = _stream_passes_and_shaders(run, top_n=top_n) or {
        "frames": 0, "total_enc_per_frame": 0, "render_enc_per_frame": 0,
        "comp_enc_per_frame": 0, "host_enc_per_frame": 0, "labeled_pct": 0,
        "total_busy_ms_frame": 0, "host_clear_ms_frame": 0, "arch": "Unknown",
        "traits": [], "classifier_evidence": None, "loadstore": None, "top_passes": [], "hot_shaders": [],
    }

    # Optional pass_census
    census = None
    census_tiny = None
    if (run / "passes.tsv").exists():
        try:
            import pass_census
            census = pass_census.census_summary(str(run))
            if (run / "edges.tsv").exists() and (run / "reads.tsv").exists():
                census_tiny = pass_census.census_tiny(str(run), limit_us=20.0, top=10)
        except Exception as e:
            notes.append(f"pass_census error: {e}")

    # Optional catalog enrichment
    cat_meta = None
    if catalog:
        cat_meta = _enrich_catalog(ps_data["hot_shaders"], catalog, title_id=title_id, run_dir=run)

    # Optional --stats override (applied AFTER --catalog, or standalone)
    stats_meta = None
    if stats:
        stats_meta = _apply_stats_override(ps_data["hot_shaders"], stats)

    # Hazards & draw diagnostics
    hazards = _parse_hazards(run) or {}
    if draw_summary:
        hazards["draws"] = {
            "primary_pass": draw_summary.get("primary_pass"),
            "draw_stats": draw_summary.get("draw_stats"),
            "top_vs": (draw_summary.get("top_vs") or [])[:8],
        }
    if delta_summary:
        hazards["draw_deltas"] = {
            "pass_label": delta_summary.get("pass_label"),
            "same_pso_pct": delta_summary.get("same_pso_pct"),
            "tiers": delta_summary.get("tiers"),
            "buckets": delta_summary.get("buckets"),
        }

    # Clock merge (prefer cnt_summary recording-window clock, fallback to gpustate/thermlog)
    clock = {
        "gpu_mhz": cnt_parsed.get("gpu_mhz") if cnt_parsed.get("gpu_mhz") is not None else gs_tl.get("gpu_mhz_mean"),
        "active_pct": cnt_parsed.get("active_pct") if cnt_parsed.get("active_pct") is not None else gs_tl.get("gpu_active_pct"),
        "pwr_zone_pct": cnt_parsed.get("pwr_zone_pct") if cnt_parsed.get("pwr_zone_pct") is not None else gs_tl.get("pwr_zone_pct"),
        "die_max_c": cnt_parsed.get("die_max_c") if cnt_parsed.get("die_max_c") is not None else gs_tl.get("die_max_c"),
        "gpu_w_mean": gs_tl.get("gpu_w_mean"),
    }

    trust = {
        "frames_attr": (budget or {}).get("frames"),
        "sumcheck_err_ms": ((budget or {}).get("stages") or {}).get("err_ms", {}).get("median_ms"),
        "overlap_ms": ((budget or {}).get("stages") or {}).get("overlap_ms", {}).get("median_ms"),
        "coverage_pct": cnt_parsed.get("coverage_pct"),
        "resolved_weight_pct": cnt_parsed.get("resolved_weight_pct"),
        "labeled_pct": ps_data.get("labeled_pct"),
        "label_sources": cnt_parsed.get("label_sources"),
    }

    diag = {
        "run_name": run.name,
        "run_dir": str(run),
        "orchestration_notes": notes,
        "health": {
            "frames": frames_stats,
            "clock": clock,
            "trust": trust,
        },
        "budget": budget,
        "architecture": {
            "arch": ps_data["arch"],
            "traits": ps_data["traits"],
            "classifier_evidence": ps_data.get("classifier_evidence"),
            "total_enc_per_frame": ps_data["total_enc_per_frame"],
            "render_enc_per_frame": ps_data["render_enc_per_frame"],
            "comp_enc_per_frame": ps_data["comp_enc_per_frame"],
            "host_enc_per_frame": ps_data["host_enc_per_frame"],
            "total_busy_ms_frame": ps_data["total_busy_ms_frame"],
            "host_clear_ms_frame": ps_data["host_clear_ms_frame"],
            "census": census,
            "census_tiny": census_tiny,
            "loadstore": ps_data["loadstore"],
        },
        "top_passes": ps_data["top_passes"],
        "hot_shaders": ps_data["hot_shaders"],
        "catalog": cat_meta,
        "stats_override": stats_meta,
        "counters": {
            "mode": cnt_mode,
            **cnt_parsed,
        },
        "hazards": hazards if hazards else None,
        "flags": [],
    }
    diag["flags"] = _build_flags(diag)
    diag["metal_native_distance"] = _estimate_metal_native_distance(diag)
    return diag


def _compare_diags(cand, base):
    """Compare candidate diagnosis against baseline diagnosis (cand - base)."""
    def dval(a, b):
        if a is None or b is None:
            return None
        return round(a - b, 4)

    cb = (cand.get("budget") or {}).get("stages") or {}
    bb = (base.get("budget") or {}).get("stages") or {}
    stage_deltas = {}
    for k in ["window_ms", "a_vertex_ms", "b_fragment_ms", "c_compute_ms", "d_host_ms", "e_barrier_ms", "f_loadstore_ms", "g_idle_ms"]:
        cv = (cb.get(k) or {}).get("median_ms")
        bv = (bb.get(k) or {}).get("median_ms")
        stage_deltas[k] = {"cand": cv, "base": bv, "delta": dval(cv, bv)}

    cp = {p["label"]: p["ms_frame"] for p in cand.get("top_passes", [])}
    bp = {p["label"]: p["ms_frame"] for p in base.get("top_passes", [])}
    all_labels = sorted(set(cp) | set(bp))
    p_diffs = []
    for lbl in all_labels:
        cv = cp.get(lbl, 0.0)
        bv = bp.get(lbl, 0.0)
        p_diffs.append({"label": lbl, "cand_ms": round(cv, 4), "base_ms": round(bv, 4), "delta_ms": round(cv - bv, 4)})
    regressions = sorted([p for p in p_diffs if p["delta_ms"] > 0], key=lambda x: -x["delta_ms"])[:10]
    wins = sorted([p for p in p_diffs if p["delta_ms"] < 0], key=lambda x: x["delta_ms"])[:10]

    cl = ((cand.get("architecture") or {}).get("loadstore") or {}).get("total_mb_f")
    bl = ((base.get("architecture") or {}).get("loadstore") or {}).get("total_mb_f")
    cc = cand.get("counters") or {}
    bc = base.get("counters") or {}

    return {
        "candidate": cand["run_name"],
        "baseline": base["run_name"],
        "window_ms": stage_deltas["window_ms"],
        "stages": stage_deltas,
        "loadstore_mb_f": {"cand": cl, "base": bl, "delta": dval(cl, bl)},
        "dram_total_mb_f": {"cand": cc.get("dram_total_mb_f"), "base": bc.get("dram_total_mb_f"), "delta": dval(cc.get("dram_total_mb_f"), bc.get("dram_total_mb_f"))},
        "occupancy_pct": {"cand": cc.get("occupancy_pct"), "base": bc.get("occupancy_pct"), "delta": dval(cc.get("occupancy_pct"), bc.get("occupancy_pct"))},
        "f16_pct": {"cand": cc.get("f16_pct"), "base": bc.get("f16_pct"), "delta": dval(cc.get("f16_pct"), bc.get("f16_pct"))},
        "top_regressions": regressions,
        "top_wins": wins,
    }


def _write_hot_tsv(hot_shaders, path):
    cols = [
        "key", "stage", "est_ms_frame", "pass_share_pct", "passes",
        "draws_or_dispatches_per_frame", "top_pass", "prof_ms_frame", "id_conf",
        "agx_regs", "agx_spill", "agx_instrs", "sm86_regs", "sm86_lmem",
        "sm86_fp16_pct", "cliff_flag", "pair_keys", "agx_source", "agx_note",
    ]
    with open(path, "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for row in hot_shaders:
            w.writerow({c: ("" if row.get(c) is None else row.get(c)) for c in cols})


def _render_md(diag, comparison=None):
    lines = []
    lines.append(f"# Frame Diagnosis: `{diag['run_name']}`")
    lines.append("")

    # Section 1
    lines.append("## 1. Run Health, Timing & Trust Gates")
    fs = diag["health"].get("frames") or {}
    for wname in ("before", "during", "after"):
        w = fs.get(wname)
        if w:
            lines.append(
                f"- **{wname.capitalize()}**: n={w.get('count')} | frame p50={w.get('frame_ms_p50')} ms "
                f"(p95={w.get('frame_ms_p95')}, p99={w.get('frame_ms_p99')}) | gpu p50={w.get('gpu_ms_p50')}"
            )
    if fs.get("capture_delta_ms") is not None:
        pert = "YES" if fs.get("capture_perturbed") else "no"
        lines.append(f"- **Capture perturbation**: {fs['capture_delta_ms']:+.3f} ms (perturbed={pert})")
    clk = diag["health"]["clock"]
    lines.append(
        f"- **Clock / Thermals**: GPU={clk.get('gpu_mhz')} MHz | active={clk.get('active_pct')}% | "
        f"PWR_ZONE={clk.get('pwr_zone_pct')}% | die_max={clk.get('die_max_c')} C | gpu_w={clk.get('gpu_w_mean')} W"
    )
    tr = diag["health"]["trust"]
    lines.append(
        f"- **Trust Gates**: frames={tr.get('frames_attr')} | SUMCHECK err={tr.get('sumcheck_err_ms')} ms | "
        f"OVERLAP={tr.get('overlap_ms')} ms | COVERAGE={tr.get('coverage_pct')}% | "
        f"RESOLVED_WEIGHT={tr.get('resolved_weight_pct')}% | LABELED={tr.get('labeled_pct')}%"
    )
    if tr.get("label_sources"):
        lines.append(f"- **Label Sources**: {tr['label_sources'].get('raw', '')}")
    lines.append("")

    # Section 2
    lines.append("## 2. Frame Budget Breakdown (`a..g` + `g_idle` sub-classes)")
    b = diag.get("budget")
    if b and b.get("stages"):
        st = b["stages"]
        lines.append(f"Window median: **{b['window_ms_median']:.3f} ms** (mean {b['window_ms_mean']:.3f} ms, {b['frames']} frames)")
        lines.append(f"`{_ascii_bar(st)}`  (A=vtx B=frag C=comp D=host E=bar F=ls G=idle)")
        lines.append("")
        lines.append("| Stage | Median (ms) | Mean (ms) | % Window |")
        lines.append("|---|---:|---:|---:|")
        for k, lbl in [
            ("a_vertex_ms", "a_vertex"), ("b_fragment_ms", "b_fragment"),
            ("b_unsplit_ms", "  b_unsplit"), ("c_compute_ms", "c_compute"),
            ("d_host_ms", "d_host"), ("e_barrier_ms", "e_barrier"),
            ("f_loadstore_ms", "f_loadstore"), ("g_idle_ms", "g_idle"),
            ("unclassed_ms", "unclassed"),
        ]:
            if k in st:
                d = st[k]
                lines.append(f"| {lbl} | {d['median_ms']:.3f} | {d['mean_ms']:.3f} | {d['pct']:.1f}% |")
        idle_subs = ["g_gate_ms", "g_wait_ms", "g_cpu_encode_ms", "g_commit_ms", "g_present_ms", "g_cb_seam_ms", "g_in_buffer_ms", "g_other_ms"]
        sub_strs = [f"{k[2:-3]}={st[k]['median_ms']:.3f}" for k in idle_subs if k in st and st[k]['median_ms'] > 0]
        if sub_strs:
            lines.append("")
            lines.append("**g_idle sub-classes (ms/f):** " + ", ".join(sub_strs))
    else:
        lines.append("_No `frames_attr.tsv` data available._")
    lines.append("")

    # Section 3
    arch = diag["architecture"]
    lines.append("## 3. Renderer Architecture & Structural Pass Anatomy")
    lines.append(
        f"- **Classification**: `{arch['arch']}` | Encoders/f: total={arch['total_enc_per_frame']}, "
        f"R={arch['render_enc_per_frame']}, B/C={arch['comp_enc_per_frame']}, H={arch['host_enc_per_frame']}"
    )
    if arch["traits"]:
        lines.append("- **Traits**: " + ", ".join(arch["traits"]))
    ce = arch.get("classifier_evidence")
    if ce:
        tiers = ", ".join(ce["res_tiers"]) if ce.get("res_tiers") else "none"
        lines.append(
            f"- **Classifier evidence**: MRT={ce['mrt_passes_per_f']}/f, depth_only={ce['depth_only_passes_per_f']}/f, "
            f"draws={ce['draws_per_f']}/f, dispatches={ce['compute_dispatches_per_f']}/f, "
            f"draw/disp={ce['draw_vs_dispatch_ratio']}, read_edges={ce['read_edges_per_f']}/f, res_tiers=[{tiers}]"
        )
    cs = arch.get("census")
    if cs:
        bk = cs.get("buckets") or {}
        lines.append("- **Render pass buckets**: " + " | ".join(
            f"{b}: {bk[b]['count_per_frame']:.1f}/f ({bk[b]['whole_ms_per_frame']:.2f} ms)"
            for b in ("<20", "20-50", "50-200", ">200") if b in bk
        ))
    ls = arch.get("loadstore")
    if ls:
        lines.append(
            f"- **Load/Store**: load={ls['load_mb_f']:.1f} MB/f, store={ls['store_mb_f']:.1f} MB/f, "
            f"total={ls['total_mb_f']:.1f} MB/f (unwritten loads={ls['unwritten_loads_per_frame']:.1f}/f)"
        )
    lines.append("")

    # Section 4
    lines.append(f"## 4. Normalized Top-{len(diag['top_passes'])} Heaviest Passes")
    if diag["top_passes"]:
        lines.append("| Pass | K | ms/f | %Busy | Vtx | Frag | Comp | n/f | L/S MB | Dom | Occ% | Top Shaders |")
        lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---|---:|---|")
        for p in diag["top_passes"]:
            ls_mb = f"{p['ls_load_mb_f']:.1f}/{p['ls_store_mb_f']:.1f}"
            sh = ", ".join(p["top_shaders"][:2])
            occ = f"{p['occupancy_pct']:.1f}" if p["occupancy_pct"] is not None else "-"
            lines.append(
                f"| `{p['label'][:36]}` | {p['kind']} | {p['ms_frame']:.3f} | {p['pct_gpu_busy']:.1f}% | "
                f"{p['vtx_ms_frame']:.2f} | {p['frag_ms_frame']:.2f} | {p['comp_ms_frame']:.2f} | "
                f"{p['count_per_frame']:.1f} | {ls_mb} | {p['counter_dom'] or '-'} | {occ} | `{sh}` |"
            )
    else:
        lines.append("_No pass data available._")
    lines.append("")

    # Section 5
    lines.append(f"## 5. Hot Shaders ({len(diag['hot_shaders'])})")
    ls_tr = diag["health"]["trust"].get("label_sources")
    if ls_tr:
        lines.append(f"_Shader label resolution: {ls_tr.get('raw', '')}_")
    cm = diag.get("catalog")
    if cm:
        lines.append(f"_Catalog enrichment: `{cm.get('path')}` (title_id={cm.get('title_id')}, matched {cm.get('matched')}/{cm.get('total')})_")
    sm_ov = diag.get("stats_override")
    if sm_ov:
        lines.append(f"_Stats override: `{sm_ov.get('path')}` (matched {sm_ov.get('matched')}/{sm_ov.get('total')})_")
    if any(s.get("agx_note") == "standalone vstats (fvnull)" for s in diag["hot_shaders"]):
        lines.append("> Note: Standalone `catalog.db` VS rows pair with `fvnull()` (hiding VS spill / ~79% of instrs); true VS regs/spill require paired `vpair_stats` (pass `--stats`).")
    if diag["hot_shaders"]:
        lines.append("| Key | Stg | est ms/f | Pass% | Top Pass | AGX r/sp | SM86 r/fp16% | Cliff | Pairs |")
        lines.append("|---|---|---:|---:|---|---:|---:|---|---|")
        for s in diag["hot_shaders"]:
            agx = f"{s.get('agx_regs')}/{s.get('agx_spill')}" if s.get("agx_regs") is not None else "-"
            sm = f"{s.get('sm86_regs')}/{s.get('sm86_fp16_pct')}%" if s.get("sm86_regs") is not None else "-"
            pk = s.get("pair_keys") or "-"
            lines.append(
                f"| `{s['key']}` | {s['stage']} | {s['est_ms_frame']:.3f} | {s['pass_share_pct']:.0f}% | "
                f"`{s['top_pass'][:26]}` | {agx} | {sm} | {s.get('cliff_flag','')} | `{pk}` |"
            )
    else:
        lines.append("_No shader data available._")
    lines.append("")

    # Section 6
    cnt = diag["counters"]
    lines.append(f"## 6. GPU Hardware Counters (mode=`{cnt.get('mode')}`)")
    if cnt.get("mode") != "none":
        dom = cnt.get("dominant_ms") or {}
        prop = cnt.get("proportional_ms") or {}
        if dom:
            lines.append("- **Dominant (ms/f)**: " + ", ".join(f"{k}={v:.2f}" for k, v in dom.items()))
        if prop:
            lines.append("- **Proportional (ms/f)**: " + ", ".join(f"{k}={v:.2f}" for k, v in prop.items()))
        lines.append(
            f"- **DRAM**: read={cnt.get('dram_read_mb_f')} MB/f, write={cnt.get('dram_write_mb_f')} MB/f, "
            f"total={cnt.get('dram_total_mb_f')} MB/f ({cnt.get('dram_total_gb_s')} GB/s)"
        )
        lines.append(
            f"- **Occupancy / Precision**: occ={cnt.get('occupancy_pct')}%, F16={cnt.get('f16_pct')}%, "
            f"F32={cnt.get('f32_pct')}%, partial_renders={cnt.get('partial_renders')}"
        )
    else:
        lines.append("_No GPU hardware counter data available._")
    lines.append("")

    # Section 7
    lines.append("## 7. Hazards, Barriers & Draw-Call Diagnostics")
    hz = diag.get("hazards") or {}
    if hz.get("dd_pairs"):
        d = hz["dd_pairs"]
        lines.append(f"- **D->D compute pairs**: free={d['free']} ({d['free_pct']}%), serial={d['serial']}, total={d['total']}")
    if hz.get("buf_hazards"):
        lines.append("- **Buffer hazards**: " + ", ".join(f"{k}={v}" for k, v in hz["buf_hazards"].items()))
    if hz.get("draws") and hz["draws"].get("draw_stats"):
        ds = hz["draws"]["draw_stats"]
        lines.append(
            f"- **Primary pass draws (`{ds['ckey']}`)**: {ds['draws_per_frame']:.1f}/f | "
            f"vtx/draw p10={ds['vtx_p10']}/p50={ds['vtx_p50']}/p90={ds['vtx_p90']} | "
            f"indexed={ds['indexed_pct']:.1%}, indirect={ds['indirect_pct']:.1%}"
        )
    if hz.get("draw_deltas") and hz["draw_deltas"].get("tiers"):
        dd = hz["draw_deltas"]
        lines.append(f"- **Same-PSO rate**: {dd.get('same_pso_pct', 0):.1%}")
        for tk, tv in dd["tiers"].items():
            lines.append(f"  - `{tk}`: -{tv['eliminated_per_frame']:.1f}/f (-{tv['pct_reduction']:.1%})")
    if not hz:
        lines.append("_No hazard/draw-delta data available._")
    lines.append("")

    # Section 8
    lines.append("## 8. Auto-Flags & Prioritized Recommendations")
    if diag["flags"]:
        for f in diag["flags"]:
            lines.append(f"- **[{f['severity'].upper()}] `{f['id']}`** ({f['est_ms']:.2f} ms): {f['title']} — {f['detail']}")
    else:
        lines.append("_No warning flags triggered._")
    lines.append("")

    # Section 9
    lines.append("## 9. Metal-Native Target & Distance Estimate")
    mnd = diag.get("metal_native_distance")
    if mnd:
        lines.append(
            f"- **Current frame**: `{mnd['current_frame_ms']:.3f} ms` | "
            f"**Structural reducible**: `{mnd['structural_reducible_ms']:.3f} ms` (`{mnd['distance_pct']:.1f}%`) | "
            f"**Derived structural target**: `{mnd['derived_structural_target_ms']:.3f} ms`"
        )
        lines.append("| Lever | Est. ms/f | Evidence |")
        lines.append("|---|---:|---|")
        for lk, lv in (mnd.get("levers") or {}).items():
            lines.append(f"| `{lk}` | {lv['ms']:.3f} | {lv['note']} |")
        if mnd.get("shader_stall_headroom_ms") is not None:
            lines.append(
                f"- **Shader/compiler stall headroom (NOT structural)**: `{mnd['shader_stall_headroom_ms']:.3f} ms/f` "
                f"(stalled `{mnd.get('stalled_pct', 0):.1f}%` — compiler/shader optimization headroom, separate from structural target)"
            )
    else:
        lines.append("_Insufficient timing data for Metal-native distance estimate._")
    lines.append("")

    # Optional Comparison
    if comparison:
        lines.append(f"## Comparison: `{comparison['candidate']}` vs `{comparison['baseline']}` (cand - base)")
        lines.append("| Metric | Base | Cand | Delta |")
        lines.append("|---|---:|---:|---:|")
        for k, d in comparison["stages"].items():
            if d["cand"] is not None or d["base"] is not None:
                lines.append(f"| {k} | {d['base']} | {d['cand']} | {d['delta']:+.3f} |" if d["delta"] is not None else f"| {k} | {d['base']} | {d['cand']} | - |")
        if comparison["top_regressions"]:
            lines.append("\n**Top Regressions (ms/f):**")
            for p in comparison["top_regressions"][:5]:
                lines.append(f"- `{p['label']}`: {p['base_ms']:.3f} -> {p['cand_ms']:.3f} ({p['delta_ms']:+.3f} ms)")
        if comparison["top_wins"]:
            lines.append("\n**Top Wins (ms/f):**")
            for p in comparison["top_wins"][:5]:
                lines.append(f"- `{p['label']}`: {p['base_ms']:.3f} -> {p['cand_ms']:.3f} ({p['delta_ms']:+.3f} ms)")
        lines.append("")

    return "\n".join(lines)


def _print_exec_summary(diag, comparison=None):
    b = diag.get("budget") or {}
    clk = diag["health"]["clock"]
    arch = diag["architecture"]
    print(f"=== {diag['run_name']} ({arch['arch']}) ===")
    if b:
        print(f"  window p50: {b['window_ms_median']:.3f} ms ({b['frames']}f) | GPU {clk.get('gpu_mhz')} MHz, PWR_ZONE {clk.get('pwr_zone_pct')}%, die {clk.get('die_max_c')} C")
    else:
        print(f"  busy: {arch['total_busy_ms_frame']:.3f} ms/f | enc/f: {arch['total_enc_per_frame']}")
    print(f"  top passes: " + ", ".join(f"{p['label'][:24]}={p['ms_frame']:.2f}ms" for p in diag["top_passes"][:3]))
    if diag["flags"]:
        print("  flags: " + ", ".join(f"[{f['severity']}] {f['id']}" for f in diag["flags"][:5]))
    mnd = diag.get("metal_native_distance")
    if mnd:
        extra = f" | stall headroom={mnd['shader_stall_headroom_ms']:.2f}ms (non-structural)" if mnd.get("shader_stall_headroom_ms") is not None else ""
        print(
            f"  metal-native target: {mnd['derived_structural_target_ms']:.2f} ms "
            f"(reducible {mnd['structural_reducible_ms']:.2f} ms / {mnd['distance_pct']:.1f}% of {mnd['current_frame_ms']:.2f} ms){extra}"
        )
    if comparison:
        w = comparison["window_ms"]
        print(f"  compare vs {comparison['baseline']}: window delta={w['delta']} ms (base={w['base']} -> cand={w['cand']})")


def main(argv=None):
    ap = argparse.ArgumentParser(description="Unified frame diagnosis tool for frame_capture.py runs.")
    ap.add_argument("run_dir", help="Path to frame_capture run directory")
    ap.add_argument("--out-md", help="Output Markdown path (default: <run_dir>/frame_diagnosis.md)")
    ap.add_argument("--out-json", help="Output JSON path (default: <run_dir>/frame_diagnosis.json)")
    ap.add_argument("--out-hot", help="Output hot shaders TSV path (default: <run_dir>/hot_shaders.tsv)")
    ap.add_argument("--catalog", help="Optional SQLite catalog.db path (sm86 + results tables)")
    ap.add_argument("--stats", help="Optional JSON/TSV AGX stats override file (applied after --catalog)")
    ap.add_argument("--title-id", help="Optional title_id filter for --catalog")
    ap.add_argument("--top", type=int, default=15, help="Top N passes and hot shaders (default: 15)")
    ap.add_argument("--recompute", action="store_true", help="Re-run underlying joiners even if TSVs exist")
    ap.add_argument("--no-write", action="store_true", help="Print summary only, do not write files into <run_dir>")
    ap.add_argument("--compare", metavar="BASE_DIR", help="Compare <run_dir> (candidate) against BASE_DIR (baseline)")
    ap.add_argument("--quiet", action="store_true", help="Suppress stdout executive summary")
    args = ap.parse_args(argv)

    run = Path(args.run_dir)
    if not run.exists() or not run.is_dir():
        print(f"error: run directory not found: {run}", file=sys.stderr)
        return 1

    diag = diagnose_run(
        run, top_n=args.top, catalog=args.catalog, stats=args.stats, title_id=args.title_id,
        recompute=args.recompute, quiet=args.quiet, no_write=args.no_write
    )

    comparison = None
    if args.compare:
        base_run = Path(args.compare)
        if not base_run.exists() or not base_run.is_dir():
            print(f"error: baseline directory not found: {base_run}", file=sys.stderr)
            return 1
        base_diag = diagnose_run(
            base_run, top_n=args.top, catalog=args.catalog, title_id=args.title_id,
            recompute=False, quiet=True, no_write=args.no_write
        )
        comparison = _compare_diags(diag, base_diag)
        diag["comparison"] = comparison

    out_md = Path(args.out_md) if args.out_md else (None if args.no_write else (run / "frame_diagnosis.md"))
    out_json = Path(args.out_json) if args.out_json else (None if args.no_write else (run / "frame_diagnosis.json"))
    out_hot = Path(args.out_hot) if args.out_hot else (None if args.no_write else (run / "hot_shaders.tsv"))

    md_text = None
    for label, p in (("--out-md", out_md), ("--out-json", out_json), ("--out-hot", out_hot)):
        if args.no_write and p is not None and not _is_outside_dir(p, run):
            print(f"note: --no-write skipping {label} inside run_dir: {p}", file=sys.stderr)
            if label == "--out-md":
                out_md = None
            elif label == "--out-json":
                out_json = None
            else:
                out_hot = None

    if out_md is not None:
        md_text = _render_md(diag, comparison)
        out_md.write_text(md_text)
    if out_json is not None:
        out_json.write_text(json.dumps(diag, indent=2))
    if out_hot is not None:
        _write_hot_tsv(diag["hot_shaders"], out_hot)

    if not args.quiet:
        _print_exec_summary(diag, comparison)
    return 0


if __name__ == "__main__":
    sys.exit(main())
