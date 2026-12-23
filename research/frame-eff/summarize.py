"""Cross-game summarizer and Phase 1 kill-line evaluator for DM_NVN_EFF_STAT dumps."""
from pathlib import Path
import argparse
import re
import sys

BUCKET_RULES = [
    ("clear_only", re.compile(r"clear_tex|clear_color|clear_ds|fam_clear|lc_land|pending_clear", re.I)),
    ("upscale_post", re.compile(r"dlss_eval|up_mfx_encode", re.I)),
    ("rt_change", re.compile(r"rp_begin|set_rt|render_target|nvn_cmd_set_render_targets|rt_sub_check|rt_mirror_drain|pass_split_try", re.I)),
    ("barrier_swrite", re.compile(r"barrier|swrite|shader_write|mem_bar", re.I)),
    ("ubd_conflict", re.compile(r"ubd_|ub_land|ub_flush|sub_update", re.I)),
    ("blit_split", re.compile(r"blit|copy|clear_buf|fill_buf|bcrt|b2b_before_texture_upload|image_prepare_one|fam_decompress", re.I)),
    ("fb_feedback", re.compile(r"fb_|feedback|dsr|sample_att|tex_read|fbc_keep|ua_sync_tex|order_draw", re.I)),
    ("geo_convert", re.compile(r"geo_|mesh|tess|xfb|tf_pass|mdx_run|ixc_run|wide_run|trst_", re.I)),
    ("cs_split", re.compile(r"dispatch|compute|enc_c_", re.I)),
    ("cb_commit_event", re.compile(r"cb_flush|cb_commit|present|event|fence|wait|finish|flush", re.I)),
]


def bucket_fn(fn):
    for name, rx in BUCKET_RULES:
        if rx.search(fn):
            return name
    return "other"


def parse_dump(text, label=None):
    """Parse the last complete EFF_SUMMARY block in a dump or host log."""
    blocks = []
    cur = None
    for raw in text.splitlines():
        line = raw.strip()
        if line.startswith("# EFF_SUMMARY "):
            m = re.search(r"frames=(\d+)", line)
            frames = int(m.group(1)) if m else 0
            cur = {"label": label or "run", "frames": frames, "metrics": {}, "rp_end": [], "stage_all": []}
        elif cur is None:
            continue
        elif line.startswith("# EFF_END"):
            blocks.append(cur)
            cur = None
        elif line.startswith("metric\t"):
            parts = line.split("\t")
            if len(parts) >= 4:
                cur["metrics"][parts[1]] = (float(parts[2]), float(parts[3]))
        elif line.startswith("rp_end\t"):
            parts = line.split("\t")
            if len(parts) >= 11:
                fn = parts[1]
                cur["rp_end"].append({
                    "fn": fn,
                    "line": int(parts[2]),
                    "bucket": bucket_fn(fn),
                    "calls": int(parts[3]),
                    "calls_pf": float(parts[4]),
                    "zero_draws": int(parts[5]),
                    "zero_pf": float(parts[6]),
                    "load_bytes": int(parts[7]),
                    "store_bytes": int(parts[8]),
                    "lb_mb_pf": float(parts[9]),
                    "sb_mb_pf": float(parts[10]),
                })
        elif line.startswith("stage_all\t"):
            parts = line.split("\t")
            if len(parts) >= 6:
                cur["stage_all"].append({
                    "fn": parts[1],
                    "line": int(parts[2]),
                    "kind": parts[3],
                    "hits": int(parts[4]),
                    "hits_pf": float(parts[5]),
                })
    if cur is not None:
        blocks.append(cur)
    if not blocks:
        raise ValueError(f"no EFF_SUMMARY block found in {label or 'input'}")
    return blocks[-1]


def evaluate_kill_lines(report):
    """Evaluate Phase 1 kill lines on a single parsed report."""
    rp = report["rp_end"]
    total_passes = sum(r["calls_pf"] for r in rp)
    non_rt_passes = sum(r["calls_pf"] for r in rp if r["bucket"] != "rt_change")
    non_rt_bw_mb = sum(r["lb_mb_pf"] + r["sb_mb_pf"] for r in rp if r["bucket"] != "rt_change")
    non_rt_pct = (100.0 * non_rt_passes / total_passes) if total_passes > 0 else 0.0

    hot_barriers = [b for b in report["stage_all"] if b["hits_pf"] >= 5.0]
    m = report["metrics"]
    res_us_pf = m.get("res_us", (0.0, 0.0))[1]
    res_max_us = m.get("res_max_us", (0.0, 0.0))[0]
    res_ms_pf = res_us_pf / 1000.0

    flags = []
    if non_rt_pct >= 10.0 or non_rt_bw_mb >= 25.0:
        flags.append(f"non_rt_rp_end ({non_rt_pct:.1f}%, {non_rt_bw_mb:.1f} MB/f)")
    if hot_barriers:
        top = max(hot_barriers, key=lambda b: b["hits_pf"])
        flags.append(f"stage_all>=5/f ({len(hot_barriers)} sites, max {top['fn']}:{top['line']} {top['hits_pf']:.1f}/f)")
    if res_ms_pf >= 0.3 or res_max_us >= 2000.0:
        flags.append(f"residency ({res_ms_pf:.3f} ms/f, max {res_max_us:.0f} us)")

    return {
        "total_passes_pf": total_passes,
        "non_rt_pct": non_rt_pct,
        "non_rt_bw_mb_pf": non_rt_bw_mb,
        "hot_barriers": hot_barriers,
        "res_ms_pf": res_ms_pf,
        "res_max_us": res_max_us,
        "flags": flags,
        "pass_phase1": bool(flags),
    }


def render_markdown(reports):
    lines = ["# Frame Execution Efficiency (Phase 0) Summary", ""]
    lines.append("| Game/Run | Frames | CB/f | RP/f | CS/f | Blit/f | Non-RT RP% | Non-RT MB/f | Res ms/f | Res max us | StageAll>=5/f | Phase 1 Gate |")
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|")
    for rep in reports:
        ev = evaluate_kill_lines(rep)
        m = rep["metrics"]
        gate = "TRIGGER" if ev["pass_phase1"] else "skip"
        lines.append(
            f"| {rep['label']} | {rep['frames']} "
            f"| {m.get('cb_commits', (0,0))[1]:.2f} "
            f"| {m.get('enc_render', (0,0))[1]:.1f} "
            f"| {m.get('enc_compute', (0,0))[1]:.1f} "
            f"| {m.get('enc_blit', (0,0))[1]:.1f} "
            f"| {ev['non_rt_pct']:.1f}% "
            f"| {ev['non_rt_bw_mb_pf']:.1f} "
            f"| {ev['res_ms_pf']:.3f} "
            f"| {ev['res_max_us']:.0f} "
            f"| {len(ev['hot_barriers'])} "
            f"| {gate} |"
        )
    for rep in reports:
        ev = evaluate_kill_lines(rep)
        lines.append("")
        lines.append(f"## {rep['label']} ({rep['frames']} frames)")
        if ev["flags"]:
            lines.append("- Flags: " + "; ".join(ev["flags"]))
        else:
            lines.append("- Flags: none")
        by_bucket = {}
        for r in rep["rp_end"]:
            b = by_bucket.setdefault(r["bucket"], [0.0, 0.0, 0.0])
            b[0] += r["calls_pf"]
            b[1] += r["zero_pf"]
            b[2] += r["lb_mb_pf"] + r["sb_mb_pf"]
        if by_bucket:
            lines.append("")
            lines.append("### `rp_end` Buckets")
            lines.append("| Bucket | Calls/f | Zero-draw/f | L+S MB/f |")
            lines.append("|---|---:|---:|---:|")
            for k, (c, z, bw) in sorted(by_bucket.items(), key=lambda kv: -kv[1][0]):
                lines.append(f"| {k} | {c:.2f} | {z:.2f} | {bw:.2f} |")
            lines.append("")
            lines.append("### Top `rp_end` Sites")
            lines.append("| Site | Bucket | Calls/f | Zero-draw/f | L+S MB/f |")
            lines.append("|---|---|---:|---:|---:|")
            for r in sorted(rep["rp_end"], key=lambda x: -x["calls_pf"])[:10]:
                bw = r["lb_mb_pf"] + r["sb_mb_pf"]
                lines.append(f"| `{r['fn']}:{r['line']}` | {r['bucket']} | {r['calls_pf']:.2f} | {r['zero_pf']:.2f} | {bw:.2f} |")
        if rep["stage_all"]:
            lines.append("")
            lines.append("### Top `MTLStageAll` Sites")
            lines.append("| Site | Kind | Hits/f |")
            lines.append("|---|---|---:|")
            for b in sorted(rep["stage_all"], key=lambda x: -x["hits_pf"])[:10]:
                lines.append(f"| `{b['fn']}:{b['line']}` | {b['kind']} | {b['hits_pf']:.2f} |")
    return "\n".join(lines) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("files", nargs="+", help="DM_NVN_EFF_OUT or host log files (optional label=path)")
    args = ap.parse_args(argv)
    reports = []
    for item in args.files:
        if "=" in item:
            label, path = item.split("=", 1)
        else:
            path = item
            label = Path(path).stem
        reports.append(parse_dump(Path(path).read_text(), label=label))
    sys.stdout.write(render_markdown(reports))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
