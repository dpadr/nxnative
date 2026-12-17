#!/usr/bin/env python3
"""5-way shader hotset comparator: Guest SASS (SM86 or Maxwell SM53) vs AGX M2 arms.

Joins:
  - Guest SASS reference TSV (sm86_<game>.tsv or T-323 join TSV; supports both
    `sm86_regs`/`sph_lmem`/`insts` and `sm_sm86_regs`/`sm_sph_lmem`/`sm_insts` columns)
  - AGX M2 arms under `<dir>/arms/<arm>/{stats_ps_cs.tsv,vpair_stats.tsv}`
    (default arms: base, phi, ustack, ab9)
  - Hotset weights (`<dir>/keys_by_stage.tsv`, `<dir>/pairs.tsv`)
  - Optional rewrite manifest (`manifest.json`) for U1-U6 / AB-9 tags per key

Outputs (under --out-dir, default --dir):
  - compare_summary.md : 5-way stage summary, arm-to-arm deltas, top-25 residual spillers & >104r shaders
  - compare_all.tsv    : one row per key, guest + all AGX arms + weights + U-tags
  - pairs_compare.tsv  : one row per (vs_key, ps_key) pair, guest + all AGX arms
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import os
from pathlib import Path
from typing import Dict, List, Optional, Tuple

DEFAULT_ARM_LABELS = {
    "base": "Base",
    "phi": "T-335 phi",
    "ustack": "T-349 raw+U-stack",
    "ab9": "+AB-9",
}


def _int(val, default=None) -> Optional[int]:
    if val is None or val == "" or val == "?":
        return default
    try:
        return int(val)
    except ValueError:
        try:
            return int(float(val))
        except ValueError:
            return default


def _float(val, default=0.0) -> float:
    if val is None or val == "":
        return default
    try:
        return float(val)
    except ValueError:
        return default


def percentile(vals: List[int], p: float) -> Optional[int]:
    if not vals:
        return None
    s = sorted(vals)
    idx = min(len(s) - 1, max(0, int(math.ceil((p / 100.0) * len(s))) - 1))
    return s[idx]


def load_guest_sass(path: Optional[Path]) -> Dict[str, dict]:
    out: Dict[str, dict] = {}
    if not path or not path.is_file():
        return out
    with path.open() as f:
        for r in csv.DictReader(f, delimiter="\t"):
            k = r["key"]
            out[k] = {
                "ok": True,
                "regs": _int(r.get("sm86_regs") if r.get("sm86_regs") is not None else r.get("sm_sm86_regs")),
                "spill": _int(r.get("sph_lmem") if r.get("sph_lmem") is not None else r.get("sm_sph_lmem"), 0),
                "instr": _int(r.get("insts") if r.get("insts") is not None else r.get("sm_insts")),
                "ldl": _int(r.get("ldl") if r.get("ldl") is not None else r.get("sm_ldl"), 0),
                "stl": _int(r.get("stl") if r.get("stl") is not None else r.get("sm_stl"), 0),
                "bra": _int(r.get("bra") if r.get("bra") is not None else r.get("sm_bra")),
                "tex": _int(r.get("tex") if r.get("tex") is not None else r.get("sm_tex")),
                "ldg": _int(r.get("ldg") if r.get("ldg") is not None else r.get("sm_ldg")),
            }
    return out


def extract_u_tags(entry: dict) -> List[str]:
    if not isinstance(entry, dict):
        return []
    if isinstance(entry.get("tags"), list):
        return [str(x) for x in entry["tags"]]
    tags = []
    if entry.get("u1_raw_find") or entry.get("u1_lg_abort") or entry.get("u1_atomic_f32") or entry.get("u1"):
        tags.append("U1")
    if entry.get("u2_raw_write") or entry.get("u2_helpers") or entry.get("u2"):
        tags.append("U2")
    if (
        entry.get("u3_raw_base")
        or (entry.get("u3_helpers_stripped") or 0) > 0
        or (entry.get("u3_passthrough_stripped") or 0) > 0
        or entry.get("u3_cache_vars_deleted")
        or (entry.get("u3_consumers_inlined") or 0) > 0
        or entry.get("u3")
    ):
        tags.append("U3")
    if (entry.get("u4_defs_stubbed") or 0) > 0 or (entry.get("u4_else_stripped") or 0) > 0 or entry.get("u4"):
        tags.append("U4(ctrl)" if entry.get("u4_only_control") else "U4")
    if entry.get("u5") or entry.get("u5_stage_in"):
        tags.append("U5")
    if (entry.get("u6a_tex_clamps") or 0) > 0 or (entry.get("u6a_samp_clamps") or 0) > 0 or entry.get("u6a"):
        tags.append("U6a")
    if (entry.get("u6b_selects") or 0) > 0 or (entry.get("u6b_guards_dropped") or 0) > 0 or entry.get("u6b"):
        tags.append("U6b")
    if entry.get("ab9") or entry.get("ab9_applied") or (entry.get("ab9_rewrites") or 0) > 0:
        tags.append("AB-9")
    return tags


def load_manifest(base_dir: Path, manifest_path: Optional[Path]) -> Dict[str, List[str]]:
    tags_by_key: Dict[str, List[str]] = {}
    candidates = [manifest_path] if manifest_path else [
        p for p in (
            base_dir / "manifest.json",
            base_dir / "arms" / "ustack" / "manifest.json",
            base_dir / "arms" / "ab9" / "manifest.json",
        ) if p.is_file()
    ]
    for p in candidates:
        if not p or not p.is_file():
            continue
        try:
            data = json.loads(p.read_text())
        except Exception:
            continue
        keys_map = data.get("keys", data) if isinstance(data, dict) else {}
        if isinstance(keys_map, dict):
            for k, v in keys_map.items():
                if not isinstance(v, dict):
                    continue
                t = extract_u_tags(v)
                if t:
                    cur = tags_by_key.setdefault(k, [])
                    for x in t:
                        if x not in cur:
                            cur.append(x)
    return tags_by_key


def load_arm_stats(arm_dir: Path) -> Tuple[bool, Dict[str, dict], Dict[Tuple[str, str], dict], str]:
    ps_cs_path = arm_dir / "stats_ps_cs.tsv"
    vpair_path = arm_dir / "vpair_stats.tsv"
    present = ps_cs_path.is_file() or vpair_path.is_file()
    single: Dict[str, dict] = {}
    pairs: Dict[Tuple[str, str], dict] = {}
    fc_seen = ""

    if ps_cs_path.is_file():
        with ps_cs_path.open() as f:
            for r in csv.DictReader(f, delimiter="\t"):
                ok = r.get("ok") in ("1", "True", "true")
                if not fc_seen and r.get("fc"):
                    fc_seen = r["fc"]
                single[r["key"]] = {
                    "ok": ok,
                    "stage": r.get("stage", ""),
                    "regs": _int(r.get("regs")),
                    "spill": _int(r.get("spill")),
                    "instr": _int(r.get("instr")),
                    "alu": _int(r.get("alu")),
                    "ld": _int(r.get("ld")),
                    "wait": _int(r.get("wait")),
                    "ureg": _int(r.get("ureg")),
                    "tgmem": _int(r.get("tgmem")),
                    "maxtg": _int(r.get("maxtg")),
                }

    if vpair_path.is_file():
        with vpair_path.open() as f:
            for r in csv.DictReader(f, delimiter="\t"):
                ok = r.get("ok") in ("1", "True", "true")
                if not fc_seen and r.get("fc"):
                    fc_seen = r["fc"]
                vs_k, ps_k = r["vs_key"], r["ps_key"]
                pairs[(vs_k, ps_k)] = {
                    "ok": ok,
                    "fmt": r.get("fmt", ""),
                    "vs": {
                        "ok": ok,
                        "regs": _int(r.get("vs_regs")),
                        "spill": _int(r.get("vs_spill")),
                        "instr": _int(r.get("vs_instr")),
                        "alu": _int(r.get("vs_alu")),
                        "ld": _int(r.get("vs_ld")),
                        "wait": _int(r.get("vs_wait")),
                        "ureg": _int(r.get("vs_ureg")),
                    },
                    "ps": {
                        "ok": ok,
                        "regs": _int(r.get("ps_regs")),
                        "spill": _int(r.get("ps_spill")),
                        "instr": _int(r.get("ps_instr")),
                        "alu": _int(r.get("ps_alu")),
                        "ld": _int(r.get("ps_ld")),
                        "wait": _int(r.get("ps_wait")),
                        "ureg": _int(r.get("ps_ureg")),
                    },
                }

    return present, single, pairs, fc_seen


def resolve_key_metric(
    key: str,
    stage: str,
    arm: str,
    sm86: Dict[str, dict],
    arm_single: Dict[str, dict],
    arm_pairs: Dict[Tuple[str, str], dict],
    vs_to_pairs: Dict[str, List[Tuple[str, str]]],
) -> Optional[dict]:
    if arm == "sm86":
        return sm86.get(key)
    if stage in ("PS", "CS"):
        return arm_single.get(key)
    plist = vs_to_pairs.get(key, [])
    if plist:
        valid = []
        for vp in plist:
            pr = arm_pairs.get(vp)
            if pr and pr["ok"] and pr["vs"]["regs"] is not None:
                v = dict(pr["vs"])
                v["worst_ps"] = vp[1]
                v["n_pairs"] = len(plist)
                v["source"] = "paired"
                valid.append(v)
        if valid:
            return max(
                valid,
                key=lambda d: (
                    d["spill"] if d["spill"] is not None else -1,
                    d["regs"] if d["regs"] is not None else -1,
                    d["instr"] if d["instr"] is not None else -1,
                ),
            )
        return None
    s = arm_single.get(key)
    if s:
        s = dict(s)
        s["source"] = "unpaired"
        return s
    return None


def summarize_records(records: List[Tuple[Optional[dict], float]]) -> dict:
    n_total = len(records)
    ok_recs = [(m, w) for m, w in records if m and m.get("ok") and m.get("regs") is not None]
    n_ok = len(ok_recs)
    if n_ok == 0:
        return {"n_total": n_total, "n_ok": 0}

    regs = [m["regs"] for m, _ in ok_recs]
    spills = [m["spill"] or 0 for m, _ in ok_recs]
    instrs = [m["instr"] or 0 for m, _ in ok_recs]

    spillers = sum(1 for s in spills if s > 0)
    spill_b = sum(spills)
    gt104 = sum(1 for r in regs if r > 104)
    at128 = sum(1 for r in regs if r >= 128)
    tot_instr = sum(instrs)

    w_sum = sum(w for _, w in ok_recs)
    w_spill = sum(w * (m["spill"] or 0) for m, w in ok_recs)
    w_regs = (sum(w * m["regs"] for m, w in ok_recs) / w_sum) if w_sum > 0 else 0.0

    return {
        "n_total": n_total,
        "n_ok": n_ok,
        "spillers": spillers,
        "spill_b": spill_b,
        "gt104": gt104,
        "at128": at128,
        "p50": percentile(regs, 50),
        "p90": percentile(regs, 90),
        "max_r": max(regs),
        "tot_instr": tot_instr,
        "w_spill": w_spill,
        "w_regs": w_regs,
        "w_sum": w_sum,
    }


def fmt_pct(delta: float, base: float) -> str:
    if base == 0:
        return "n/a" if delta != 0 else "0.0%"
    return f"{(delta / base) * 100.0:+.1f}%"


def fmt_cell(m: Optional[dict], with_instr: bool = True) -> str:
    if not m or not m.get("ok") or m.get("regs") is None:
        return "—"
    r = m["regs"]
    sp = m.get("spill") or 0
    if with_instr:
        ins = m.get("instr")
        ins_s = f"{ins}" if ins is not None else "?"
        return f"{r}r / {sp}B / {ins_s}"
    return f"{r}r / {sp}B"


def main() -> None:
    env_dir = os.environ.get("HOTSET_DIR")
    ap = argparse.ArgumentParser(description="5-way shader hotset comparator (Guest SASS vs AGX M2 arms)")
    ap.add_argument(
        "--dir",
        type=Path,
        default=Path(env_dir) if env_dir else None,
        required=env_dir is None,
        help="Hotset directory containing keys_by_stage.tsv, pairs.tsv, and arms/ (or set HOTSET_DIR)",
    )
    ap.add_argument("--sm86", type=Path, default=None, help="Guest SASS reference TSV (SM86 or Maxwell SM53)")
    ap.add_argument("--title", default=None, help="Game / hotset title for markdown report (default: --dir basename)")
    ap.add_argument("--guest-label", default="SM86", help="Label for guest SASS column (e.g. SM86 or SM53)")
    ap.add_argument("--manifest", type=Path, default=None, help="Optional rewrite manifest.json")
    ap.add_argument("--arms", default="base,phi,ustack,ab9", help="Comma-separated AGX arm names")
    ap.add_argument("--out-dir", type=Path, default=None, help="Output directory (default: --dir)")
    args = ap.parse_args()

    base_dir: Path = args.dir
    out_dir: Path = args.out_dir or base_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    title = args.title or base_dir.name
    guest_label = args.guest_label
    agx_arms = [a.strip() for a in args.arms.split(",") if a.strip()]
    all_cols = ["sm86"] + agx_arms

    arm_labels = dict(DEFAULT_ARM_LABELS)
    arm_labels["sm86"] = guest_label

    keys_tsv = base_dir / "keys_by_stage.tsv"
    pairs_tsv = base_dir / "pairs.tsv"
    with keys_tsv.open() as f:
        hot_rows = list(csv.DictReader(f, delimiter="\t"))
    pair_rows: List[dict] = []
    if pairs_tsv.is_file():
        with pairs_tsv.open() as f:
            pair_rows = list(csv.DictReader(f, delimiter="\t"))

    vs_to_pairs: Dict[str, List[Tuple[str, str]]] = {}
    for pr in pair_rows:
        vs_to_pairs.setdefault(pr["vs_key"], []).append((pr["vs_key"], pr["ps_key"]))

    sm86_path = args.sm86
    if sm86_path is None:
        cand = base_dir / "sm86.tsv"
        if cand.is_file():
            sm86_path = cand
    sm86 = load_guest_sass(sm86_path)
    tags_by_key = load_manifest(base_dir, args.manifest)

    arm_present: Dict[str, bool] = {"sm86": bool(sm86)}
    arm_single: Dict[str, Dict[str, dict]] = {}
    arm_pairs: Dict[str, Dict[Tuple[str, str], dict]] = {}
    fc_by_arm: Dict[str, str] = {}

    for a in agx_arms:
        present, single, pairs, fc_seen = load_arm_stats(base_dir / "arms" / a)
        arm_present[a] = present
        arm_single[a] = single
        arm_pairs[a] = pairs
        if fc_seen:
            fc_by_arm[a] = fc_seen

    key_metrics: Dict[str, Dict[str, Optional[dict]]] = {}
    for hr in hot_rows:
        k = hr["key"]
        st = hr["stage"]
        key_metrics[k] = {}
        for col in all_cols:
            if col == "sm86":
                key_metrics[k][col] = sm86.get(k)
            else:
                key_metrics[k][col] = resolve_key_metric(
                    k, st, col, sm86, arm_single[col], arm_pairs[col], vs_to_pairs
                )

    # --- Write compare_all.tsv ---
    all_tsv = out_dir / "compare_all.tsv"
    with all_tsv.open("w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        hdr = ["key", "stage", "vs_source", "ms_f_sum", "count_f_sum", "u_tags"]
        hdr += ["sm86_regs", "sm86_sph_lmem", "sm86_instr", "sm86_ldl", "sm86_stl"]
        for a in agx_arms:
            hdr += [f"{a}_ok", f"{a}_regs", f"{a}_spill", f"{a}_instr", f"{a}_alu", f"{a}_ld", f"{a}_wait", f"{a}_ureg"]
        w.writerow(hdr)
        for hr in hot_rows:
            k = hr["key"]
            st = hr["stage"]
            vs_src = "-" if st != "VS" else ("paired" if k in vs_to_pairs else "unpaired")
            sm = key_metrics[k]["sm86"] or {}
            row = [
                k, st, vs_src, hr.get("ms_f_sum", "0"), hr.get("count_f_sum", "0"),
                ",".join(tags_by_key.get(k, [])),
                sm.get("regs", ""), sm.get("spill", ""), sm.get("instr", ""),
                sm.get("ldl", ""), sm.get("stl", ""),
            ]
            for a in agx_arms:
                m = key_metrics[k][a] or {}
                row += [
                    int(bool(m.get("ok"))),
                    "" if m.get("regs") is None else m["regs"],
                    "" if m.get("spill") is None else m["spill"],
                    "" if m.get("instr") is None else m["instr"],
                    "" if m.get("alu") is None else m["alu"],
                    "" if m.get("ld") is None else m["ld"],
                    "" if m.get("wait") is None else m["wait"],
                    "" if m.get("ureg") is None else m["ureg"],
                ]
            w.writerow(row)

    # --- Write pairs_compare.tsv ---
    pairs_out_tsv = out_dir / "pairs_compare.tsv"
    with pairs_out_tsv.open("w", newline="") as f:
        w = csv.writer(f, delimiter="\t")
        hdr = [
            "vs_key", "ps_key", "ms_f", "count_f", "passes",
            "sm86_vs_regs", "sm86_vs_spill", "sm86_vs_instr",
            "sm86_ps_regs", "sm86_ps_spill", "sm86_ps_instr",
        ]
        for a in agx_arms:
            hdr += [
                f"{a}_ok", f"{a}_fmt",
                f"{a}_vs_regs", f"{a}_vs_spill", f"{a}_vs_instr",
                f"{a}_ps_regs", f"{a}_ps_spill", f"{a}_ps_instr",
            ]
        w.writerow(hdr)
        for pr in pair_rows:
            vk, pk = pr["vs_key"], pr["ps_key"]
            smv = sm86.get(vk) or {}
            smp = sm86.get(pk) or {}
            row = [
                vk, pk, pr.get("ms_f", "0"), pr.get("count_f", "0"), pr.get("passes", ""),
                smv.get("regs", ""), smv.get("spill", ""), smv.get("instr", ""),
                smp.get("regs", ""), smp.get("spill", ""), smp.get("instr", ""),
            ]
            for a in agx_arms:
                ap_r = arm_pairs[a].get((vk, pk))
                if ap_r and ap_r["ok"]:
                    row += [
                        1, ap_r["fmt"],
                        ap_r["vs"].get("regs", ""), ap_r["vs"].get("spill", ""), ap_r["vs"].get("instr", ""),
                        ap_r["ps"].get("regs", ""), ap_r["ps"].get("spill", ""), ap_r["ps"].get("instr", ""),
                    ]
                else:
                    row += [0, "", "", "", "", "", "", ""]
            w.writerow(row)

    # --- Build stage groups for summary ---
    ps_rows = [r for r in hot_rows if r["stage"] == "PS"]
    vs_rows = [r for r in hot_rows if r["stage"] == "VS"]
    vs_paired_rows = [r for r in vs_rows if r["key"] in vs_to_pairs]
    vs_unpaired_rows = [r for r in vs_rows if r["key"] not in vs_to_pairs]
    cs_rows = [r for r in hot_rows if r["stage"] == "CS"]

    stage_groups = [
        ("PS", f"PS ({len(ps_rows)})", [(r["key"], _float(r.get("ms_f_sum"))) for r in ps_rows], "key"),
        ("VS_all", f"VS unique ({len(vs_rows)}: {len(vs_paired_rows)} paired + {len(vs_unpaired_rows)} depth-only)", [(r["key"], _float(r.get("ms_f_sum"))) for r in vs_rows], "key"),
        ("VS_paired", f"VS paired unique ({len(vs_paired_rows)})", [(r["key"], _float(r.get("ms_f_sum"))) for r in vs_paired_rows], "key"),
        ("VS_pairs", f"VS per-pair ({len(pair_rows)} pairs)", [((r["vs_key"], r["ps_key"]), _float(r.get("ms_f"))) for r in pair_rows], "pair_vs"),
        ("CS", f"CS ({len(cs_rows)})", [(r["key"], _float(r.get("ms_f_sum"))) for r in cs_rows], "key"),
        ("Total", f"Total ({len(hot_rows)})", [(r["key"], _float(r.get("ms_f_sum"))) for r in hot_rows], "key"),
    ]

    summary_stats: Dict[str, Dict[str, dict]] = {}
    for gid, _, items, kind in stage_groups:
        summary_stats[gid] = {}
        for col in all_cols:
            recs = []
            for ident, w in items:
                if kind == "key":
                    recs.append((key_metrics[ident][col], w))
                else:
                    vk, pk = ident
                    if col == "sm86":
                        recs.append((sm86.get(vk), w))
                    else:
                        pr = arm_pairs[col].get((vk, pk))
                        recs.append((pr["vs"] if (pr and pr["ok"]) else None, w))
            summary_stats[gid][col] = summarize_records(recs)

    # --- Render compare_summary.md ---
    md: List[str] = []
    md.append(f"# {title} ({len(hot_rows)}-Key Hotset) — 5-Way AGX M2 vs {guest_label} Comparison")
    md.append("")
    fcs = sorted(set(fc_by_arm.values()))
    fc_str = ", ".join(fcs) if fcs else "not yet run"
    present_str = ", ".join(f"`{a}` ({'ok' if arm_present[a] else 'pending'})" for a in agx_arms)
    md.append(f"- **Hotset:** {len(hot_rows)} keys (`{len(ps_rows)}` PS, `{len(vs_rows)}` VS [`{len(vs_paired_rows)}` paired across `{len(pair_rows)}` VS/PS pairs + `{len(vs_unpaired_rows)}` unpaired depth-only], `{len(cs_rows)}` CS)")
    md.append(f"- **Function constants (`FSBENCH_FC`):** `{fc_str}`")
    md.append(f"- **AGX arms:** {present_str}")
    sm_ldl_nz = sum(1 for r in hot_rows if (sm86.get(r["key"]) or {}).get("ldl", 0) > 0)
    sm_stl_nz = sum(1 for r in hot_rows if (sm86.get(r["key"]) or {}).get("stl", 0) > 0)
    sm_src_name = sm86_path.name if sm86_path else "none"
    md.append(f"- **{guest_label} reference:** `sm86_regs`, `sph_lmem` (local memory bytes; hotset `ldl>0`: {sm_ldl_nz}, `stl>0`: {sm_stl_nz}), `insts` from `{sm_src_name}`")
    md.append(f"- **VS pairing rule:** paired VS keys take worst-case `(spill, regs, instr)` across their real `(vs, ps)` pairs in `vpair_stats.tsv`; per-pair totals over all {len(pair_rows)} pairs are also shown.")
    md.append("")

    md.append("## 1. Stage Summary (5-Way)")
    md.append("")
    md.append("| Stage | Arm | ok / N | Spillers | Spill B | >104r | 128r | p50 / p90 / max r | Total instr | ms_f-wt spill B | ms_f-wt regs |")
    md.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for gid, glabel, _, _ in stage_groups:
        first = True
        for col in all_cols:
            st = summary_stats[gid][col]
            lbl = arm_labels.get(col, col)
            stage_col = f"**{glabel}**" if first else ""
            first = False
            if st["n_ok"] == 0:
                md.append(f"| {stage_col} | {lbl} | 0 / {st['n_total']} | — | — | — | — | — | — | — | — |")
            else:
                md.append(
                    f"| {stage_col} | {lbl} | {st['n_ok']} / {st['n_total']} "
                    f"| {st['spillers']} | {st['spill_b']:,} | {st['gt104']} | {st['at128']} "
                    f"| {st['p50']} / {st['p90']} / {st['max_r']} | {st['tot_instr']:,} "
                    f"| {st['w_spill']:,.1f} | {st['w_regs']:.1f} |"
                )
    md.append("")

    md.append("## 2. Arm-to-Arm Deltas")
    md.append("")
    transitions = [
        ("base", "phi", "Base → Phi"),
        ("base", "ustack", "Base → U-stack"),
        ("ustack", "ab9", "U-stack → +AB-9"),
        ("base", "ab9", "Base → +AB-9"),
    ]
    md.append("| Transition | Stage | ΔSpillers | ΔSpill B (%) | Δ>104r | Δ128r | ΔTotal instr (%) | Δms_f-wt spill B (%) | Δms_f-wt regs |")
    md.append("|---|---|---:|---:|---:|---:|---:|---:|---:|")
    delta_stages = [
        ("PS", "PS"),
        ("VS_all", "VS unique"),
        ("VS_pairs", f"VS {len(pair_rows)} pairs"),
        ("CS", "CS"),
        ("Total", "Total"),
    ]
    for a0, a1, tlabel in transitions:
        if a0 not in agx_arms or a1 not in agx_arms:
            continue
        first = True
        for gid, glabel in delta_stages:
            s0 = summary_stats[gid].get(a0, {"n_ok": 0})
            s1 = summary_stats[gid].get(a1, {"n_ok": 0})
            tcol = f"**{tlabel}**" if first else ""
            first = False
            if s0["n_ok"] == 0 or s1["n_ok"] == 0:
                md.append(f"| {tcol} | {glabel} | — | — | — | — | — | — | — |")
            else:
                d_sp = s1["spillers"] - s0["spillers"]
                d_sb = s1["spill_b"] - s0["spill_b"]
                d_104 = s1["gt104"] - s0["gt104"]
                d_128 = s1["at128"] - s0["at128"]
                d_ins = s1["tot_instr"] - s0["tot_instr"]
                d_ws = s1["w_spill"] - s0["w_spill"]
                d_wr = s1["w_regs"] - s0["w_regs"]
                md.append(
                    f"| {tcol} | {glabel} | {d_sp:+d} | {d_sb:+,} ({fmt_pct(d_sb, s0['spill_b'])}) "
                    f"| {d_104:+d} | {d_128:+d} | {d_ins:+,} ({fmt_pct(d_ins, s0['tot_instr'])}) "
                    f"| {d_ws:+,.1f} ({fmt_pct(d_ws, s0['w_spill'])}) | {d_wr:+.2f} |"
                )
    md.append("")

    target_arm = None
    for cand in reversed(agx_arms):
        if summary_stats["Total"][cand]["n_ok"] > 0:
            target_arm = cand
            break

    target_lbl = arm_labels.get(target_arm, target_arm) if target_arm else (arm_labels.get(agx_arms[-1], agx_arms[-1]) if agx_arms else "AGX")

    arm_hdr = " | ".join(f"{arm_labels.get(a, a)} (r/B/ins)" for a in agx_arms)
    arm_sep = "|".join(["---"] * len(agx_arms))

    md.append(f"## 3. Top 25 Residual Spillers after {target_lbl}")
    md.append("")
    if target_arm is None:
        md.append("_No AGX arm stats available yet._")
    else:
        spillers_list = []
        for hr in hot_rows:
            k = hr["key"]
            m = key_metrics[k][target_arm]
            if m and m.get("ok") and (m.get("spill") or 0) > 0:
                spillers_list.append((m["spill"], _float(hr.get("ms_f_sum")), hr))
        spillers_list.sort(key=lambda x: (x[0], x[1]), reverse=True)
        if not spillers_list:
            md.append(f"_0 residual spillers after {target_lbl}!_")
        else:
            md.append(f"_Total residual spillers: {len(spillers_list)} (showing top {min(25, len(spillers_list))}, sorted by spill B then ms_f)._")
            md.append("")
            md.append(f"| # | Key | Stage | ms_f | {guest_label} (r/B) | {arm_hdr} | U-tags |")
            md.append(f"|---:|---|---|---:|---|{arm_sep}|---|")
            for idx, (_, ms_f, hr) in enumerate(spillers_list[:25], 1):
                k = hr["key"]
                st = hr["stage"]
                utags = ",".join(tags_by_key.get(k, [])) or "—"
                arm_cells = " | ".join(fmt_cell(key_metrics[k].get(a)) for a in agx_arms)
                md.append(
                    f"| {idx} | `{k}` | {st} | {ms_f:.4f} "
                    f"| {fmt_cell(key_metrics[k]['sm86'], with_instr=False)} "
                    f"| {arm_cells} "
                    f"| {utags} |"
                )
    md.append("")

    md.append(f"## 4. Top 25 Residual `>104r` Shaders after {target_lbl}")
    md.append("")
    if target_arm is None:
        md.append("_No AGX arm stats available yet._")
    else:
        gt104_list = []
        for hr in hot_rows:
            k = hr["key"]
            m = key_metrics[k][target_arm]
            if m and m.get("ok") and (m.get("regs") or 0) > 104:
                gt104_list.append((_float(hr.get("ms_f_sum")), m["regs"], m.get("spill") or 0, hr))
        gt104_list.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
        if not gt104_list:
            md.append(f"_0 residual >104r shaders after {target_lbl}!_")
        else:
            md.append(f"_Total residual >104r shaders: {len(gt104_list)} (showing top {min(25, len(gt104_list))}, sorted by ms_f descending)._")
            md.append("")
            md.append(f"| # | Key | Stage | ms_f | {guest_label} (r/B) | {arm_hdr} | U-tags |")
            md.append(f"|---:|---|---|---:|---|{arm_sep}|---|")
            for idx, (ms_f, _, _, hr) in enumerate(gt104_list[:25], 1):
                k = hr["key"]
                st = hr["stage"]
                utags = ",".join(tags_by_key.get(k, [])) or "—"
                arm_cells = " | ".join(fmt_cell(key_metrics[k].get(a)) for a in agx_arms)
                md.append(
                    f"| {idx} | `{k}` | {st} | {ms_f:.4f} "
                    f"| {fmt_cell(key_metrics[k]['sm86'], with_instr=False)} "
                    f"| {arm_cells} "
                    f"| {utags} |"
                )
    md.append("")

    summary_md = out_dir / "compare_summary.md"
    summary_md.write_text("\n".join(md))
    print(f"wrote {summary_md}, {all_tsv}, {pairs_out_tsv}")


if __name__ == "__main__":
    main()
