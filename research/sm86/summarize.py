#!/usr/bin/env python3
"""Cross-game summarizer for SM86 (Switch 2 Ampere) and SM53 (Switch 1 Maxwell) SASS decode TSVs.

Reads per-game decode TSVs (explicit --game entries or auto-discovered from --testpacks-dir),
aggregates instruction/register/feature/category distributions per game and per stage, compares
coverage against an optional LIBRARY.md, and emits compact summary.tsv and summary.md files.

Pure Python 3.9+ stdlib; no hardcoded local paths.
"""
from __future__ import annotations

import argparse
import collections
import csv
from pathlib import Path
import re
import sys

STAGE_NORM = {
    "pixel": "ps", "ps": "ps",
    "vertex": "vs", "vs": "vs",
    "compute": "cs", "cs": "cs",
    "mesh": "ms", "ms": "ms",
    "task": "ts", "ts": "ts",
    "geometry": "gs", "gs": "gs",
    "hull": "hs", "hs": "hs",
    "domain": "ds", "ds": "ds",
}

CAT_ORDER = [
    "FP32", "INT/MOV/PRED", "TEX/SURF", "GLOBAL_RAW_MEM", "CF_BRANCH",
    "CF_CONV", "UNIFORM_ALU", "CBUF_LOAD", "ATTR/IPA", "FP16",
    "FP16_UNPACK", "SHARED_MEM", "LOCAL_MEM", "SYNC/WARP", "NOP/SCHED",
]

SUMMARY_TSV_COLS = [
    "title_id", "game", "arch", "scope", "stage", "shaders", "ok", "unknown_ops", "errors",
    "insts_total", "insts_med", "insts_p90", "insts_p99",
    "regs_med", "regs_p90", "regs_gt64_pct", "regs_gt128_pct",
    "pred_pct", "cbuf_inline_pct",
    "raw_mem_pct", "ldg_ops", "stg_ops",
    "lmem_pct", "smem_pct", "bar_pct", "warp_pct", "atom_pct",
    "fp16_any_pct", "fp16_ge10_pct", "tex_pct",
    "top_cats",
]


def _int(v: str | None) -> int:
    if not v:
        return 0
    try:
        return int(float(v))
    except ValueError:
        return 0


def _float(v: str | None) -> float:
    if not v:
        return 0.0
    try:
        return float(v)
    except ValueError:
        return 0.0


def quantile(vals: list[int | float], p: float) -> float:
    if not vals:
        return 0.0
    s = sorted(vals)
    return float(s[min(len(s) - 1, int(p * len(s)))])


def parse_library_md(path: Path) -> list[dict[str, str]]:
    """Parse the top game table in LIBRARY.md -> list of {game, title_id, sw, graphics}."""
    games = []
    in_table = False
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("| Game | Title ID |"):
            in_table = True
            continue
        if in_table:
            if not line.startswith("|"):
                break
            if line.startswith("|---"):
                continue
            parts = [p.strip() for p in line.strip("|").split("|")]
            if len(parts) < 5:
                continue
            name = parts[0]
            tid = parts[1].strip("`")
            sw = parts[2]
            gfx = parts[4]
            if re.fullmatch(r"[0-9A-Fa-f]{16}", tid):
                games.append({"game": name, "title_id": tid.upper(), "sw": sw, "graphics": gfx})
    return games


def discover_testpacks(testpacks_dir: Path, lib_names: dict[str, str]) -> list[tuple[str, str, str, Path]]:
    """Return [(title_id, game_name, scope, tsv_path)] from <testpacks>/<title_id>/sm86/*.tsv.

    Prefers full-corpus <title_id>.tsv over partial hotset sm86_*.tsv when both exist.
    """
    found = []
    if not testpacks_dir.is_dir():
        return found
    for tid_dir in sorted(testpacks_dir.iterdir()):
        if not tid_dir.is_dir() or not re.fullmatch(r"[0-9A-Fa-f]{16}", tid_dir.name):
            continue
        sm_dir = tid_dir / "sm86"
        if not sm_dir.is_dir():
            continue
        tid = tid_dir.name.upper()
        full_tsv = sm_dir / f"{tid_dir.name}.tsv"
        if not full_tsv.is_file():
            # Case-insensitive fallback for <title_id>.tsv
            for cand in sm_dir.glob("*.tsv"):
                if cand.stem.upper() == tid:
                    full_tsv = cand
                    break
        if full_tsv.is_file():
            scope = "full"
            chosen = full_tsv
        else:
            partials = sorted(sm_dir.glob("sm86_*.tsv"))
            if not partials:
                partials = sorted(sm_dir.glob("*.tsv"))
            if not partials:
                continue
            scope = "hotset"
            chosen = partials[0]
        name = lib_names.get(tid, tid)
        found.append((tid, name, scope, chosen))
    return found


def summarize_tsv(title_id: str, game: str, scope: str, path: Path) -> tuple[dict, list[dict]]:
    """Summarize one decode TSV into (overall_row, per_stage_rows)."""
    by_stage: dict[str, list[dict[str, str]]] = collections.defaultdict(list)
    all_rows: list[dict[str, str]] = []
    arch_counts: collections.Counter = collections.Counter()

    with path.open(encoding="utf-8", errors="replace") as f:
        reader = csv.DictReader(f, delimiter="\t")
        for row in reader:
            cats = row.get("cats", "")
            if cats == "MAXWELL_SM53":
                arch_counts["SM53"] += 1
            elif cats:
                arch_counts["SM86"] += 1
            st = STAGE_NORM.get(row.get("stage", "").lower(), row.get("stage", "").lower() or "?")
            all_rows.append(row)
            by_stage[st].append(row)

    arch = arch_counts.most_common(1)[0][0] if arch_counts else ("SM53" if title_id.startswith("0100") else "SM86")

    def agg(stage_label: str, rows: list[dict[str, str]]) -> dict:
        n = len(rows)
        ok = sum(1 for r in rows if r.get("status") == "ok")
        unk_rows = sum(1 for r in rows if r.get("status") == "unknown_ops")
        err_rows = sum(1 for r in rows if r.get("status") == "error")
        valid = [r for r in rows if r.get("status") != "error"]
        nv = len(valid)

        insts_list = [_int(r.get("insts")) for r in valid]
        regs_list = [_int(r.get("sm86_regs")) for r in valid]
        insts_total = sum(insts_list)
        pred_total = sum(_int(r.get("predicated")) for r in valid)
        cbuf_total = sum(_int(r.get("cbuf_inline")) for r in valid)
        ldg_ops = sum(_int(r.get("ldg")) for r in valid)
        stg_ops = sum(_int(r.get("stg")) for r in valid)

        regs_gt64 = sum(1 for x in regs_list if x > 64)
        regs_gt128 = sum(1 for x in regs_list if x > 128)
        raw_mem_n = sum(1 for r in valid if (_int(r.get("ldg")) + _int(r.get("stg")) + _int(r.get("atomg"))) > 0)
        lmem_n = sum(1 for r in valid if (_int(r.get("sph_lmem")) > 0 or _int(r.get("lmem_ops")) > 0))
        smem_n = sum(1 for r in valid if _int(r.get("smem_total")) > 0)
        bar_n = sum(1 for r in valid if _int(r.get("bar")) > 0)
        warp_n = sum(1 for r in valid if (_int(r.get("shfl")) + _int(r.get("vote")) + _int(r.get("warp"))) > 0)
        atom_n = sum(1 for r in valid if _int(r.get("atom_total")) > 0)
        fp16_any_n = sum(1 for r in valid if _int(r.get("fp16")) > 0)
        fp16_ge10_n = sum(1 for r in valid if _float(r.get("fp16_pct")) >= 10.0)
        tex_n = sum(1 for r in valid if _int(r.get("tex")) > 0)

        cat_totals: collections.Counter = collections.Counter()
        for r in valid:
            cstr = r.get("cats", "")
            if not cstr or cstr == "MAXWELL_SM53":
                continue
            for part in cstr.split(","):
                if "=" not in part:
                    continue
                k, v = part.split("=", 1)
                cat_totals[k] += _int(v)
        cat_sum = sum(cat_totals.values())
        top_cats = ",".join(
            f"{k}={100.0 * v / cat_sum:.1f}%"
            for k, v in cat_totals.most_common(6)
        ) if cat_sum else ("MAXWELL_SM53" if arch == "SM53" else "")

        pct = lambda x: round(100.0 * x / nv, 1) if nv else 0.0
        return {
            "title_id": title_id,
            "game": game,
            "arch": arch,
            "scope": scope,
            "stage": stage_label,
            "shaders": n,
            "ok": ok,
            "unknown_ops": unk_rows,
            "errors": err_rows,
            "insts_total": insts_total,
            "insts_med": int(quantile(insts_list, 0.5)),
            "insts_p90": int(quantile(insts_list, 0.9)),
            "insts_p99": int(quantile(insts_list, 0.99)),
            "regs_med": int(quantile(regs_list, 0.5)),
            "regs_p90": int(quantile(regs_list, 0.9)),
            "regs_gt64_pct": pct(regs_gt64),
            "regs_gt128_pct": pct(regs_gt128),
            "pred_pct": round(100.0 * pred_total / insts_total, 1) if insts_total else 0.0,
            "cbuf_inline_pct": round(100.0 * cbuf_total / insts_total, 1) if insts_total else 0.0,
            "raw_mem_pct": pct(raw_mem_n),
            "ldg_ops": ldg_ops,
            "stg_ops": stg_ops,
            "lmem_pct": pct(lmem_n),
            "smem_pct": pct(smem_n),
            "bar_pct": pct(bar_n),
            "warp_pct": pct(warp_n),
            "atom_pct": pct(atom_n),
            "fp16_any_pct": pct(fp16_any_n),
            "fp16_ge10_pct": pct(fp16_ge10_n),
            "tex_pct": pct(tex_n),
            "top_cats": top_cats,
            "_cat_totals": cat_totals,
        }

    overall = agg("all", all_rows)
    stage_rows = [agg(st, by_stage[st]) for st in sorted(by_stage.keys())]
    return overall, stage_rows


def render_markdown(
    overalls: list[dict],
    all_stage_rows: list[dict],
    library_games: list[dict[str, str]],
    agx_join_notes: str = "",
) -> str:
    lines: list[str] = []
    full_games = [g for g in overalls if g["scope"] == "full"]
    hotset_games = [g for g in overalls if g["scope"] != "full"]
    total_shaders = sum(g["shaders"] for g in overalls)
    total_insts = sum(g["insts_total"] for g in overalls)

    lines.append("# Cross-Game SM86 / SM53 SASS Census Summary")
    lines.append("")
    lines.append(
        f"Generated by `research/sm86/summarize.py`. Covers **{len(overalls)} games** "
        f"({len(full_games)} full-corpus, {len(hotset_games)} hotset-only; "
        f"**{total_shaders:,} shaders**, **{total_insts:,} guest SASS instructions**)."
    )
    lines.append("")

    # 1. Per-game overview table
    lines.append("## Per-game overview")
    lines.append("")
    lines.append("| Game | Title ID | Arch | Scope | Shaders | Insts med / p90 / p99 | Regs med / p90 (>64 / >128) | Raw-mem % | LMem % | SMem % | Bar % | Warp % | Atom % | FP16 >=10% |")
    lines.append("|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for g in sorted(overalls, key=lambda r: (0 if r["scope"] == "full" else 1, -r["shaders"], r["game"])):
        lines.append(
            f"| {g['game']} | `{g['title_id']}` | {g['arch']} | {g['scope']} | {g['shaders']:,} "
            f"| {g['insts_med']:,} / {g['insts_p90']:,} / {g['insts_p99']:,} "
            f"| {g['regs_med']} / {g['regs_p90']} ({g['regs_gt64_pct']}% / {g['regs_gt128_pct']}%) "
            f"| {g['raw_mem_pct']}% | {g['lmem_pct']}% | {g['smem_pct']}% | {g['bar_pct']}% "
            f"| {g['warp_pct']}% | {g['atom_pct']}% | {g['fp16_ge10_pct']}% |"
        )
    lines.append("")

    # 2. Aggregate SM86 opcode category mix (full-corpus SM86 games)
    sm86_cats: collections.Counter = collections.Counter()
    sm86_full = [g for g in full_games if g["arch"] == "SM86"]
    for g in sm86_full:
        sm86_cats.update(g["_cat_totals"])
    cat_total = sum(sm86_cats.values())
    if cat_total > 0:
        lines.append(f"## SM86 instruction category mix ({len(sm86_full)} full-corpus Switch 2 games, {cat_total:,} instructions)")
        lines.append("")
        lines.append("| Category | Instructions | Share |")
        lines.append("|---|---:|---:|")
        shown = 0
        for cat in CAT_ORDER:
            if sm86_cats[cat]:
                lines.append(f"| `{cat}` | {sm86_cats[cat]:,} | {100.0 * sm86_cats[cat] / cat_total:.2f}% |")
                shown += sm86_cats[cat]
        other = cat_total - shown
        if other:
            lines.append(f"| `OTHER` | {other:,} | {100.0 * other / cat_total:.2f}% |")
        lines.append("")

    # 3. Per-stage breakdown across full-corpus games
    lines.append("## Per-stage highlights (full-corpus games)")
    lines.append("")
    lines.append("| Game | Stage | Shaders | Insts med / p90 | Regs med / p90 (>64%) | Raw-mem % | SMem % | Bar % | Warp % | FP16 >=10% |")
    lines.append("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    full_tids = {g["title_id"] for g in full_games}
    for r in sorted(all_stage_rows, key=lambda x: (x["game"], -x["shaders"])):
        if r["title_id"] not in full_tids:
            continue
        if r["shaders"] < 20 and r["stage"] not in ("ps", "vs", "cs", "ms"):
            continue
        lines.append(
            f"| {r['game']} | `{r['stage']}` | {r['shaders']:,} "
            f"| {r['insts_med']:,} / {r['insts_p90']:,} "
            f"| {r['regs_med']} / {r['regs_p90']} ({r['regs_gt64_pct']}%) "
            f"| {r['raw_mem_pct']}% | {r['smem_pct']}% | {r['bar_pct']}% | {r['warp_pct']}% | {r['fp16_ge10_pct']}% |"
        )
    lines.append("")

    # 4. Optional distilled AGX vs SM86 join notes
    if agx_join_notes.strip():
        lines.append(agx_join_notes.strip())
        lines.append("")

    # 5. Coverage against LIBRARY.md
    if library_games:
        covered_map = {g["title_id"]: g for g in overalls}
        lines.append("## Coverage vs 2TB Game Library (`LIBRARY.md`)")
        lines.append("")
        n_full = sum(1 for lg in library_games if lg["title_id"] in covered_map and covered_map[lg["title_id"]]["scope"] == "full")
        n_hot = sum(1 for lg in library_games if lg["title_id"] in covered_map and covered_map[lg["title_id"]]["scope"] != "full")
        n_na = sum(1 for lg in library_games if "no NVN" in lg["graphics"] or lg["graphics"].startswith("GL"))
        n_miss = len(library_games) - n_full - n_hot - n_na
        lines.append(
            f"Of **{len(library_games)}** titles in `LIBRARY.md`: "
            f"**{n_full}** full-corpus decoded, **{n_hot}** hotset-only decoded, "
            f"**{n_miss}** missing SASS decode TSVs, **{n_na}** non-NVN (n/a)."
        )
        lines.append("")
        lines.append("| Game | Title ID | Sw | Status | Note |")
        lines.append("|---|---|---|---|---|")
        for lg in sorted(library_games, key=lambda x: (x["sw"], x["game"].lower())):
            tid = lg["title_id"]
            if tid in covered_map:
                g = covered_map[tid]
                st = f"covered ({g['scope']}, {g['arch']})"
                note = f"{g['shaders']:,} shaders"
            elif "no NVN" in lg["graphics"] or lg["graphics"].startswith("GL"):
                st = "n/a (GL / no NVN)"
                note = lg["graphics"]
            else:
                st = "missing"
                note = "needs decode_sass.py run on testpack shaders"
            lines.append(f"| {lg['game']} | `{tid}` | Switch {lg['sw']} | {st} | {note} |")
        lines.append("")

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--testpacks-dir", type=Path, help="Directory of <title_id>/sm86/*.tsv testpacks")
    ap.add_argument("--game", action="append", default=[],
                    help="Explicit game input as TITLE_ID:NAME:SCOPE=PATH (repeatable; SCOPE is full or hotset)")
    ap.add_argument("--library", type=Path, help="Optional LIBRARY.md path for game names and coverage gap table")
    ap.add_argument("--agx-notes", type=Path, help="Optional markdown snippet of distilled AGX-vs-SM86 findings")
    ap.add_argument("--out-md", type=Path, required=True, help="Output summary.md path")
    ap.add_argument("--out-tsv", type=Path, required=True, help="Output summary.tsv path")
    a = ap.parse_args(argv)

    library_games = parse_library_md(a.library) if a.library and a.library.is_file() else []
    lib_names = {g["title_id"]: g["game"] for g in library_games}

    inputs: list[tuple[str, str, str, Path]] = []
    if a.testpacks_dir:
        inputs.extend(discover_testpacks(a.testpacks_dir, lib_names))
    for spec in a.game:
        lhs, _, rhs = spec.partition("=")
        parts = lhs.split(":")
        if len(parts) == 3:
            tid, name, scope = parts
        elif len(parts) == 2:
            tid, name, scope = parts[0], parts[1], "full"
        else:
            tid, name, scope = parts[0], parts[0], "full"
        inputs.append((tid.upper(), name, scope, Path(rhs)))

    if not inputs:
        sys.exit("No input decode TSVs found (pass --testpacks-dir and/or --game)")

    overalls: list[dict] = []
    all_stage_rows: list[dict] = []
    for tid, name, scope, path in inputs:
        ov, st_rows = summarize_tsv(tid, name, scope, path)
        overalls.append(ov)
        all_stage_rows.extend(st_rows)

    agx_notes = a.agx_notes.read_text(encoding="utf-8") if a.agx_notes and a.agx_notes.is_file() else ""
    md = render_markdown(overalls, all_stage_rows, library_games, agx_notes)

    a.out_md.parent.mkdir(parents=True, exist_ok=True)
    a.out_md.write_text(md, encoding="utf-8")

    a.out_tsv.parent.mkdir(parents=True, exist_ok=True)
    with a.out_tsv.open("w", encoding="utf-8", newline="") as fo:
        w = csv.DictWriter(fo, SUMMARY_TSV_COLS, delimiter="\t", extrasaction="ignore")
        w.writeheader()
        for row in sorted(overalls + all_stage_rows, key=lambda r: (r["game"], 0 if r["stage"] == "all" else 1, r["stage"])):
            w.writerow(row)

    print(f"summarize: {len(overalls)} games -> {a.out_md} and {a.out_tsv}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
