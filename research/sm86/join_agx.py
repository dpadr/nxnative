#!/usr/bin/env python3
"""Join an SM86/SM53 SASS decode TSV with an AGX compiler stats TSV.

Computes AGX/guest ratios (instruction count, registers, branches, textures, loads),
register-pressure-vs-spill buckets, Pearson correlations, and feature-group breakdowns.
Pure Python 3.9+ stdlib; all paths are CLI arguments.
"""
from __future__ import annotations

import argparse
import collections
import csv
import math
from pathlib import Path
import sys

STAGE_MAP = {
    "pixel": "ps", "ps": "ps",
    "vertex": "vs", "vs": "vs",
    "compute": "cs", "cs": "cs",
    "mesh": "ms", "ms": "ms",
    "task": "ts", "ts": "ts",
    "geometry": "gs", "gs": "gs",
    "hull": "hs", "hs": "hs",
    "domain": "ds", "ds": "ds",
}

SM_COLS = [
    "sm86_regs", "insts", "bra", "tex", "ldg", "stg", "lds", "sts", "smem_total",
    "atom_total", "shfl", "vote", "bar", "fp16", "fp16_pct", "ldl", "stl",
    "sph_lmem", "cbuf_inline", "tg",
]

AGX_COLS = [
    "ok", "regs", "spill", "instr", "alu", "f16", "f32", "tex", "ld", "atom",
    "br", "wait", "tgmem",
]


def _f(val: str | None) -> float:
    if val in ("", None):
        return 0.0
    try:
        return float(val)
    except ValueError:
        return 0.0


def quantile(vals: list[float], p: float) -> float:
    if not vals:
        return float("nan")
    s = sorted(vals)
    return s[min(len(s) - 1, int(p * len(s)))]


def pearson(xs: list[float], ys: list[float]) -> float:
    n = len(xs)
    if n < 2:
        return float("nan")
    mx = sum(xs) / n
    my = sum(ys) / n
    dx = sum((x - mx) ** 2 for x in xs)
    dy = sum((y - my) ** 2 for y in ys)
    if dx <= 0 or dy <= 0:
        return float("nan")
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    return cov / math.sqrt(dx * dy)


def feature_tags(row: dict[str, str]) -> str:
    tags = []
    if _f(row.get("sm_smem_total")):
        tags.append("smem")
    if _f(row.get("sm_fp16")) and _f(row.get("sm_fp16_pct")) >= 10:
        tags.append("fp16")
    if _f(row.get("sm_shfl")) or _f(row.get("sm_vote")):
        tags.append("shfl/vote")
    if _f(row.get("sm_atom_total")):
        tags.append("atom")
    if _f(row.get("sm_bar")):
        tags.append("bar")
    if _f(row.get("sm_ldl")) or _f(row.get("sm_stl")):
        tags.append("lmem")
    if _f(row.get("sm_ldg")) >= 50:
        tags.append("ldg50+")
    if _f(row.get("sm_bra")) >= 30:
        tags.append("bra30+")
    return "+".join(tags) or "plain"


def join_tables(sm_rows: list[dict[str, str]], agx_by_key: dict[str, dict[str, str]], vs_ok: bool = False) -> list[dict[str, str]]:
    out = []
    for s in sm_rows:
        key = s["key"]
        a = agx_by_key.get(key)
        st = STAGE_MAP.get(s.get("stage", "").lower(), s.get("stage", "").lower())
        if a is None:
            agx_status = "none"
        elif st == "vs" and not vs_ok:
            agx_status = "bad_vs"
        elif a.get("ok") == "1":
            agx_status = "ok"
        else:
            agx_status = "fail"
        row: dict[str, str] = {"key": key, "stage": st, "agx": agx_status}
        for c in SM_COLS:
            row["sm_" + c] = s.get(c, "")
        for c in AGX_COLS:
            row["agx_" + c] = a.get(c, "") if a else ""
        good = agx_status == "ok"
        si = _f(s.get("insts"))
        sb = _f(s.get("bra"))
        sr = _f(s.get("sm86_regs"))
        stex = _f(s.get("tex"))
        smld = _f(s.get("ldg")) + _f(s.get("lds")) + _f(s.get("ldl"))
        row["r_instr"] = f"{_f(a['instr']) / si:.3f}" if good and si else ""
        row["r_regs"] = f"{_f(a['regs']) / sr:.3f}" if good and sr else ""
        row["r_br"] = f"{(_f(a['br']) + 1) / (sb + 1):.3f}" if good else ""
        row["r_tex"] = f"{_f(a['tex']) / stex:.3f}" if good and stex else ""
        row["r_ld"] = f"{_f(a['ld']) / smld:.3f}" if good and smld else ""
        row["feats"] = feature_tags(row)
        out.append(row)
    return out


def format_report(joined: list[dict[str, str]], vs_ok: bool = False) -> str:
    lines: list[str] = []
    good = [r for r in joined if r["agx"] == "ok"]
    status_counts = collections.Counter((r["stage"], r["agx"]) for r in joined)
    lines.append("# AGX vs SASS Join Summary")
    lines.append("")
    lines.append("## Join status by stage")
    lines.append("| stage | ok | fail | bad_vs | none |")
    lines.append("|---|---:|---:|---:|---:|")
    for st in sorted({r["stage"] for r in joined}):
        lines.append(
            f"| {st} | {status_counts[(st, 'ok')]} | {status_counts[(st, 'fail')]} "
            f"| {status_counts[(st, 'bad_vs')]} | {status_counts[(st, 'none')]} |"
        )
    lines.append("")
    lines.append("## Ratios AGX / SASS (usable rows)")
    lines.append("| stage | n | r_instr med/p90/p99 | r_regs med/p90 | r_br med/p90 | spill % | regs r | insts r |")
    lines.append("|---|---:|---|---|---|---:|---:|---:|")
    stages = ("ps", "cs", "vs") if vs_ok else ("ps", "cs")
    for st in stages:
        R = [r for r in good if r["stage"] == st]
        if not R:
            continue
        ri = [float(r["r_instr"]) for r in R if r["r_instr"]]
        rr = [float(r["r_regs"]) for r in R if r["r_regs"]]
        rb = [float(r["r_br"]) for r in R if r["r_br"]]
        sp_pct = 100.0 * sum(1 for r in R if _f(r["agx_spill"]) > 0) / len(R)
        pr = pearson([_f(r["sm_sm86_regs"]) for r in R], [_f(r["agx_regs"]) for r in R])
        pi = pearson([_f(r["sm_insts"]) for r in R], [_f(r["agx_instr"]) for r in R])
        lines.append(
            f"| {st} | {len(R)} | {quantile(ri, 0.5):.2f} / {quantile(ri, 0.9):.2f} / {quantile(ri, 0.99):.2f} "
            f"| {quantile(rr, 0.5):.2f} / {quantile(rr, 0.9):.2f} "
            f"| {quantile(rb, 0.5):.2f} / {quantile(rb, 0.9):.2f} "
            f"| {sp_pct:.1f}% | {pr:.2f} | {pi:.2f} |"
        )
    lines.append("")
    lines.append("## Register pressure vs AGX spill")
    lines.append("| stage | guest regs | n | AGX regs med | spill % |")
    lines.append("|---|---|---:|---:|---:|")
    for st in stages:
        R = [r for r in good if r["stage"] == st]
        if not R:
            continue
        bins: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
        for r in R:
            g = int(_f(r["sm_sm86_regs"]))
            b = "<=32" if g <= 32 else "33-64" if g <= 64 else "65-128" if g <= 128 else ">128"
            bins[b].append(r)
        for b in ("<=32", "33-64", "65-128", ">128"):
            L = bins.get(b, [])
            if not L:
                continue
            med = quantile([_f(r["agx_regs"]) for r in L], 0.5)
            sp = 100.0 * sum(1 for r in L if _f(r["agx_spill"]) > 0) / len(L)
            lines.append(f"| {st} | {b} | {len(L)} | {med:.0f} | {sp:.1f}% |")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sm86", type=Path, required=True, help="SM86/SM53 decode TSV")
    ap.add_argument("--agx", type=Path, required=True, help="Deduped AGX stats TSV")
    ap.add_argument("--out", type=Path, help="Optional output joined TSV path")
    ap.add_argument("--report", type=Path, help="Optional output markdown summary path")
    ap.add_argument("--vs-ok", action="store_true", help="Treat VS AGX rows as valid (vsfix)")
    a = ap.parse_args(argv)

    with a.sm86.open(encoding="utf-8", errors="replace") as f:
        sm_rows = list(csv.DictReader(f, delimiter="\t"))
    with a.agx.open(encoding="utf-8", errors="replace") as f:
        agx_by_key = {r["key"]: r for r in csv.DictReader(f, delimiter="\t")}

    joined = join_tables(sm_rows, agx_by_key, vs_ok=a.vs_ok)
    if a.out and joined:
        a.out.parent.mkdir(parents=True, exist_ok=True)
        with a.out.open("w", encoding="utf-8", newline="") as fo:
            w = csv.DictWriter(fo, list(joined[0].keys()), delimiter="\t")
            w.writeheader()
            w.writerows(joined)
    report = format_report(joined, vs_ok=a.vs_ok)
    if a.report:
        a.report.parent.mkdir(parents=True, exist_ok=True)
        a.report.write_text(report, encoding="utf-8")
    else:
        sys.stdout.write(report)
    return 0


if __name__ == "__main__":
    sys.exit(main())
