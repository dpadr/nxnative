#!/usr/bin/env python3
"""T-401 Option A: 2,000-Shader Stratified Sample Across All 42,847 OoT Shaders
vs OoT Hotset Apples-to-Apples (`origin/main` 08d4fc706 vs latest `wt-stack` 15988eabf, DMSH_HALF=0).
"""
from __future__ import annotations

import argparse
import concurrent.futures
import glob
import hashlib
import json
import math
import os
import pathlib
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

WORK = pathlib.Path("/Users/d/Games/OOT/0400486024DEC000-work")
T401 = WORK / "scratch/t401"
ORIGIN_TREE = T401 / "origin_main_tree"
WT_STACK = T401 / "wt-stack"
TESTPACKS = pathlib.Path("/Volumes/2TB/nxnative-external/testpacks")
CATALOG_DB = TESTPACKS / "catalog.db"
OOT_TID = "0400486024DEC000"
OOT_PKG = TESTPACKS / OOT_TID / "shaders/pkg"
PY314 = "/opt/homebrew/bin/python3.14"

FSBENCH = str(WORK / "t340/fsbench-t340")
VPAIR_STATS = str(WORK / "scratch/t326/vpair_stats")
HOTSET_JSON = T401 / "out_final_uma/final_results.json"

OUT_DIR = T401 / "out_42k_sample"
OUT_JSON = OUT_DIR / "sample_results.json"
REPORT_MD = WORK / "notes/T-401-oot-42k-stratified-sample.md"

FC_COMMON = "216=1,218=1,219=1,222=1,223=1"

sys.path.insert(0, str(WT_STACK / "dm/tools"))
import romfs  # noqa: E402


def reg_tier(regs: int) -> int:
    if regs <= 48:
        return 0
    if regs <= 64:
        return 1
    if regs <= 84:
        return 2
    if regs <= 104:
        return 3
    if regs <= 116:
        return 4
    return 5


def sm86_bucket(regs: int) -> str:
    if regs <= 48:
        return "<=48"
    if regs <= 84:
        return "49-84"
    if regs <= 104:
        return "85-104"
    return ">104"


def find_metal_tools() -> Tuple[List[str], List[str]]:
    matches = sorted(glob.glob(
        "/var/run/com.apple.security.cryptexd/mnt/com.apple.MobileAsset.MetalToolchain-*/Metal.xctoolchain/usr/bin/metal"
    ))
    if matches:
        m = matches[-1]
        return [m], [str(pathlib.Path(m).with_name("metallib"))]
    return ["xcrun", "-sdk", "macosx", "metal"], ["xcrun", "-sdk", "macosx", "metallib"]


METAL_CMD, METALLIB_CMD = find_metal_tools()


# ---------------- Dummy FS for VS (exact Phase 3.7 logic) ----------------
_RE_MAIN0_OUT = re.compile(r'struct\s+main0_out\s*\{([^}]*)\}\s*;', re.S)
_RE_OUT_FIELD = re.compile(
    r'^\s*([a-zA-Z_]\w*)\s+([a-zA-Z_]\w*)\s*'
    r'((?:\[\[[^\]]+\]\]\s*)*)'
    r'\[\[user\((locn\d+)\)\]\]'
    r'((?:\s*\[\[[^\]]+\]\])*)\s*;'
)
_FS_CACHE_LOCK = threading.Lock()
_FS_CACHE: Dict[str, str] = {}


def make_dummy_fs_source(vs_src: str) -> str:
    m = _RE_MAIN0_OUT.search(vs_src)
    fields: List[Tuple[str, str, str, str]] = []
    if m:
        for line in m.group(1).splitlines():
            mf = _RE_OUT_FIELD.match(line)
            if mf:
                ty, nm, extra1, loc, extra2 = mf.group(1), mf.group(2), mf.group(3), mf.group(4), mf.group(5)
                is_int = ty.startswith(("int", "uint", "short", "ushort"))
                has_flat = ("flat" in extra1) or ("flat" in extra2)
                qual = " [[flat]]" if (is_int or has_flat) else ""
                fields.append((ty, nm, loc, qual))
    if not fields:
        return (
            "#include <metal_stdlib>\nusing namespace metal;\n"
            "fragment float4 main0() { return float4(0.0); }\n"
        )
    lines = ["#include <metal_stdlib>", "using namespace metal;", "struct main0_in {"]
    for ty, nm, loc, qual in fields:
        lines.append(f"    {ty} {nm} [[user({loc})]]{qual};")
    lines += ["};", "fragment float4 main0(main0_in in [[stage_in]]) {", "    float4 acc = float4(0.0);"]
    for ty, nm, _, _ in fields:
        if ty in ("float4", "half4") or ty.endswith("4"):
            lines.append(f"    acc += float4(in.{nm});")
        elif ty in ("float3", "half3") or ty.endswith("3"):
            lines.append(f"    acc.xyz += float3(in.{nm});")
        elif ty in ("float2", "half2") or ty.endswith("2"):
            lines.append(f"    acc.xy += float2(in.{nm});")
        else:
            lines.append(f"    acc.x += float(in.{nm});")
    lines += ["    return acc;", "}"]
    return "\n".join(lines) + "\n"


def get_dummy_fs_lib(vs_src: str, cache_dir: pathlib.Path) -> Optional[str]:
    fs_src = make_dummy_fs_source(vs_src)
    h = hashlib.sha256(fs_src.encode()).hexdigest()[:16]
    with _FS_CACHE_LOCK:
        if h in _FS_CACHE:
            return _FS_CACHE[h]
    lib_path = cache_dir / f"dummy_fs_{h}.metallib"
    if not lib_path.exists():
        msl_p = cache_dir / f"dummy_fs_{h}.metal"
        air_p = cache_dir / f"dummy_fs_{h}.air"
        msl_p.write_text(fs_src)
        r1 = subprocess.run([*METAL_CMD, "-std=metal3.2", "-O1", "-w", "-c", str(msl_p), "-o", str(air_p)],
                            capture_output=True, text=True)
        if r1.returncode != 0:
            return None
        r2 = subprocess.run([*METALLIB_CMD, str(air_p), "-o", str(lib_path)],
                            capture_output=True, text=True)
        if r2.returncode != 0:
            return None
    with _FS_CACHE_LOCK:
        _FS_CACHE[h] = str(lib_path)
    return str(lib_path)


# ---------------- Step 1: Stratified Sample ----------------
STAGE_MAP = {"pixel": "ps", "vertex": "vs", "compute": "cs"}


def build_stratified_sample(n_total: int = 2000, seed: int = 42) -> Tuple[List[dict], dict]:
    con = sqlite3.connect(str(CATALOG_DB))
    hot_keys = {r[0] for r in con.execute("SELECT DISTINCT key FROM hot WHERE title_id=?", (OOT_TID,))}
    rows = con.execute(
        "SELECT key, stage, sm86_regs, insts, ldl, stl, tex, source "
        "FROM sm86 WHERE title_id=? AND stage IN ('pixel','vertex','compute') ORDER BY key",
        (OOT_TID,),
    ).fetchall()
    all_stage_counts = dict(con.execute(
        "SELECT stage, COUNT(*) FROM sm86 WHERE title_id=? GROUP BY stage", (OOT_TID,)
    ).fetchall())
    con.close()

    pop_total = len(rows)
    strata: Dict[Tuple[str, str], List[dict]] = defaultdict(list)
    for k, stg, regs, insts, ldl, stl, tex, src in rows:
        b = sm86_bucket(int(regs))
        strata[(STAGE_MAP[stg], b)].append({
            "key": k,
            "stage": STAGE_MAP[stg],
            "sm86_regs": int(regs),
            "sm86_bucket": b,
            "sm86_insts": int(insts or 0),
            "sm86_lmem": int((ldl or 0) + (stl or 0)),
            "sm86_tex": int(tex or 0),
            "source": src or "",
            "in_hot": k in hot_keys,
        })

    # Proportional allocation with exact remainder rounding (Hamilton / largest remainder)
    keys_sorted = sorted(strata.keys())
    exact = {sk: n_total * len(strata[sk]) / pop_total for sk in keys_sorted}
    alloc = {sk: min(len(strata[sk]), int(math.floor(exact[sk]))) for sk in keys_sorted}
    # Ensure non-empty strata get at least 1
    for sk in keys_sorted:
        if alloc[sk] == 0 and len(strata[sk]) > 0:
            alloc[sk] = 1
    rem = n_total - sum(alloc.values())
    if rem > 0:
        order = sorted(keys_sorted, key=lambda sk: (exact[sk] - math.floor(exact[sk])), reverse=True)
        for sk in order:
            if rem <= 0:
                break
            if alloc[sk] < len(strata[sk]):
                alloc[sk] += 1
                rem -= 1
    elif rem < 0:
        order = sorted(keys_sorted, key=lambda sk: alloc[sk], reverse=True)
        for sk in order:
            if rem >= 0:
                break
            if alloc[sk] > 1:
                alloc[sk] -= 1
                rem += 1

    rng = random.Random(seed)
    sample: List[dict] = []
    stratum_meta = {}
    for sk in keys_sorted:
        pool = strata[sk]
        k_n = alloc[sk]
        picked = rng.sample(pool, k_n)
        sample.extend(picked)
        stratum_meta[f"{sk[0]}:{sk[1]}"] = {"pop": len(pool), "sample": k_n}

    meta = {
        "seed": seed,
        "n_target": n_total,
        "n_sample": len(sample),
        "pop_ps_vs_cs": pop_total,
        "pop_all_stages": all_stage_counts,
        "n_in_hot": sum(1 for x in sample if x["in_hot"]),
        "strata": stratum_meta,
    }
    return sample, meta


# ---------------- Step 2: Translate Both Arms via DMSH_SOURCE_ONLY=1 ----------------
def translate_arm(tree: pathlib.Path, keys: List[str], out_dir: pathlib.Path, tag: str) -> pathlib.Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    imgs = sorted(out_dir.glob("b-*.img"))
    if imgs:
        print(f"[translate:{tag}] Reusing existing {imgs[-1]}", flush=True)
        return imgs[-1]

    build_py = tree / "dm/gfx/tools/dmsh_build.py"
    env = dict(
        os.environ,
        DM_GAME=OOT_TID,
        DM_GAMES_DIR=str(ORIGIN_TREE / "dm/games"),
        DM_GAMES_FIRST="1",
        DMSH_SOURCE_ONLY="1",
        DMSH_HALF="0",
        PYTHONPATH=str(tree / "dm/gfx/tools"),
    )
    # Prevent VS->PS pair expansion so only our exact sampled keys are translated
    runner_code = (
        "import sys; "
        "p = sys.argv[1]; "
        "sys.argv = [p] + sys.argv[2:]; "
        "src = open(p).read().replace("
        "'return sorted(set(want) | {ps for vs in want for ps in pairs.get(vs, ()) if ps in locations}) if want else sorted(locations)', "
        "'return sorted(set(want)) if want else sorted(locations)'); "
        "exec(compile(src, p, 'exec'), {'__name__': '__main__', '__file__': p})"
    )
    t0 = time.time()
    print(f"[translate:{tag}] Translating {len(keys)} keys with {build_py} ...", flush=True)
    cmd = [PY314, "-c", runner_code, str(build_py), str(OOT_PKG), str(out_dir), *keys]
    r = subprocess.run(cmd, env=env, capture_output=True, text=True)
    imgs = sorted(out_dir.glob("b-*.img"))
    if not imgs:
        raise RuntimeError(f"dmsh_build ({tag}) failed rc={r.returncode}: {(r.stderr or r.stdout)[-600:]}")
    print(f"[translate:{tag}] Done in {time.time()-t0:.1f}s -> {imgs[-1].name}", flush=True)
    return imgs[-1]


# ---------------- Step 3: Compile & Score ----------------
_RE_KV = re.compile(r'\b(regs|spill|instr|alu|tex|wait|threads|simd|mem|sfu|bra|bar)=(\d+)\b')


def parse_stats(out: str, stage: str) -> Optional[dict]:
    lines = out.splitlines()
    target = lines
    if stage == "vs":
        vs_lines = [l for l in lines if "Vertex Shader" in l or "regs=" in l]
        if any("Vertex Shader" in l for l in vs_lines):
            target = [l for l in vs_lines if "Vertex Shader" in l]
    for l in reversed(target):
        if "regs=" in l and "spill=" in l:
            kv = {m.group(1): int(m.group(2)) for m in _RE_KV.finditer(l)}
            if "regs" in kv and "spill" in kv:
                kv.setdefault("wait", 0)
                kv.setdefault("tex", 0)
                kv.setdefault("instr", 0)
                return kv
    return None


def compile_and_score(src: str, stage: str, td: str, tag: str, dummy_fs_lib: Optional[str]) -> Tuple[bool, dict, str]:
    msl_p = os.path.join(td, f"{tag}.metal")
    air_p = os.path.join(td, f"{tag}.air")
    lib_p = os.path.join(td, f"{tag}.metallib")
    with open(msl_p, "w") as f:
        f.write(src)
    r1 = subprocess.run(
        [*METAL_CMD, "-std=metal3.2", "-O1", "-fpreserve-invariance", "-fwrapv", "-w", "-c", msl_p, "-o", air_p],
        capture_output=True, text=True,
    )
    if r1.returncode != 0:
        return False, {}, f"metal_err: {(r1.stderr or r1.stdout).strip()[:180]}"
    r2 = subprocess.run([*METALLIB_CMD, air_p, "-o", lib_p], capture_output=True, text=True)
    if r2.returncode != 0:
        return False, {}, f"metallib_err: {(r2.stderr or r2.stdout).strip()[:180]}"

    env = dict(os.environ, FSBENCH_FC=FC_COMMON)
    if stage == "ps":
        cmd = [FSBENCH, "stats", lib_p]
    elif stage == "cs":
        cmd = [FSBENCH, "cstats", lib_p]
    else:
        if not dummy_fs_lib:
            return False, {}, "no_dummy_fs"
        cmd = [VPAIR_STATS, lib_p, dummy_fs_lib]
    r3 = subprocess.run(cmd, env=env, capture_output=True, text=True)
    out = (r3.stdout or "") + "\n" + (r3.stderr or "")
    st = parse_stats(out, stage)
    if r3.returncode == 0 and st is not None:
        return True, st, ""
    return False, {}, f"stats_err(rc={r3.returncode}): {out.strip()[:180]}"


def read_msl_from_img(img_path: pathlib.Path, key: str) -> Optional[str]:
    try:
        return romfs.open(f"{img_path}/{key}_b.metal").read()
    except Exception:
        return None


def score_one(it: dict, base_img: pathlib.Path, tl_img: pathlib.Path, fs_cache_dir: pathlib.Path) -> dict:
    key = it["key"]
    stage = it["stage"]
    base_src = read_msl_from_img(base_img, key)
    tl_src = read_msl_from_img(tl_img, key)

    dummy_fs_lib = get_dummy_fs_lib(base_src, fs_cache_dir) if (stage == "vs" and base_src) else None
    changed = (base_src != tl_src)

    arms: Dict[str, dict] = {}
    with tempfile.TemporaryDirectory(prefix=f"t401s_{stage}_{key[:8]}_") as td:
        if base_src is not None:
            ok_b, st_b, err_b = compile_and_score(base_src, stage, td, "base", dummy_fs_lib)
            arms["main_base"] = {"ok": ok_b, "stats": st_b, "err": err_b}
        else:
            arms["main_base"] = {"ok": False, "stats": {}, "err": "missing_base_msl"}

        if tl_src is None:
            arms["TL"] = {"ok": False, "stats": {}, "err": "missing_tl_msl"}
        elif not changed and arms["main_base"]["ok"]:
            arms["TL"] = dict(arms["main_base"])
        else:
            ok_t, st_t, err_t = compile_and_score(tl_src, stage, td, "tl", dummy_fs_lib)
            arms["TL"] = {"ok": ok_t, "stats": st_t, "err": err_t}

    res = dict(it)
    res["changed"] = changed
    res["arms"] = arms
    return res


# ---------------- Step 4: Metrics & Reporting ----------------
def pct_delta(base: float, cur: float) -> str:
    if base <= 0:
        return "0.0%" if cur <= 0 else "+∞"
    d = 100.0 * (cur - base) / base
    if abs(d) < 0.05:
        return "0.0%"
    sign = "−" if d < 0 else "+"
    return f"{sign}{abs(d):.1f}%"


def agg_subset(rows: List[dict], arm: str, weighted: bool = False) -> dict:
    ok_rows = [r for r in rows if r["arms"][arm]["ok"]]
    if not ok_rows:
        return {"n_ok": 0, "n_tot": len(rows)}
    w_tot = sum((r.get("ms_frame", 1.0) if weighted else 1.0) for r in ok_rows) or 1e-9
    cliff_sum = 0.0
    gt104_w = 0.0
    sp64_w = 0.0
    sp64_bytes = 0
    sp64_cnt = 0
    w_wait = 0.0
    w_regs = 0.0
    w_sm86 = 0.0
    for r in ok_rows:
        w = r.get("ms_frame", 1.0) if weighted else 1.0
        sm_r = r["sm86_regs"]
        st = r["arms"][arm]["stats"]
        agx_r = st["regs"]
        pos_d = max(0, reg_tier(agx_r) - reg_tier(sm_r))
        cliff_sum += w * pos_d
        if agx_r > 104:
            gt104_w += w
        sp = st["spill"]
        if sp >= 64:
            sp64_w += w
            sp64_bytes += sp
            sp64_cnt += 1
        w_wait += w * st["wait"]
        w_regs += w * agx_r
        w_sm86 += w * sm_r
    return {
        "n_ok": len(ok_rows),
        "n_tot": len(rows),
        "w_tot": w_tot,
        "w_sm86": w_sm86 / w_tot,
        "w_regs": w_regs / w_tot,
        "cliff_sum": cliff_sum,
        "cliff_mean": cliff_sum / w_tot,
        "gt104_pct": 100.0 * gt104_w / w_tot,
        "sp64_pct": 100.0 * sp64_w / w_tot,
        "sp64_bytes": sp64_bytes,
        "sp64_cnt": sp64_cnt,
        "w_wait": w_wait / w_tot,
    }


def ci95_pct_reduction(rows: List[dict], fn_val) -> str:
    """Delta-method 95% CI on relative % change (sum(TL)-sum(base))/sum(base)."""
    n = len(rows)
    if n < 5:
        return "n/a"
    xs = [fn_val(r, "main_base") for r in rows]
    ys = [fn_val(r, "TL") for r in rows]
    sx = sum(xs)
    sy = sum(ys)
    if sx <= 0:
        return "n/a"
    ratio = sy / sx
    # Variance of ratio R = Y_bar / X_bar via Taylor linearization: u_i = y_i - R * x_i
    u = [ys[i] - ratio * xs[i] for i in range(n)]
    u_mean = sum(u) / n
    var_u = sum((ui - u_mean) ** 2 for ui in u) / (n - 1)
    se_ratio = math.sqrt(var_u * n) / sx
    hw_pct = 100.0 * 1.96 * se_ratio
    return f"±{hw_pct:.1f}%"


def classify_cold_outlier(src: str, sm86_regs: int) -> str:
    tags = []
    if sm86_regs > 104:
        tags.append(f"SM86>{104}r ({sm86_regs}r)")
    if "dm_uma_" in src or "dm_global" in src or "device ulong" in src:
        tags.append("SW-UMA/global")
    n_tex = len(re.findall(r'\.(sample|read|gather)\(', src))
    if n_tex >= 12:
        tags.append(f"tex-heavy({n_tex})")
    n_loops = len(re.findall(r'\b(for|while)\s*\(', src))
    if n_loops >= 3:
        tags.append(f"loops({n_loops})")
    n_ssbo = len(re.findall(r'\bs\d+\[', src))
    if n_ssbo >= 8:
        tags.append(f"ssbo-heavy({n_ssbo})")
    if "threadgroup " in src:
        tags.append("tg-mem")
    if "atomic_" in src:
        tags.append("atomics")
    return ", ".join(tags) if tags else "general ALU/live-range"


def write_report(results: List[dict], sample_meta: dict, base_img: pathlib.Path, tl_img: pathlib.Path, elapsed_s: float) -> None:
    hot_raw = json.loads(HOTSET_JSON.read_text())
    oot_hot = [r for r in hot_raw["results"] if r["game"] == "OoT" and not r.get("extra")]

    # Common valid sets
    s_common = [r for r in results if r["arms"]["main_base"]["ok"] and r["arms"]["TL"]["ok"]]
    h_common = [r for r in oot_hot if r["arms"]["main_base"]["ok"] and r["arms"]["TL"]["ok"]]

    def is_heavy(r: dict) -> bool:
        st = r["arms"]["main_base"]["stats"]
        return st["regs"] > 84 or st["spill"] >= 64

    subsets = [
        ("Overall (PS+VS+CS)", lambda r: True),
        ("PS", lambda r: r["stage"] == "ps"),
        ("VS", lambda r: r["stage"] == "vs"),
        ("CS", lambda r: r["stage"] == "cs"),
        ("Heavy Tail (base>84r or sp≥64B)", is_heavy),
    ]

    lines = [
        "# T-401 Option A: 2,000-Shader Stratified Sample Across All 42,847 OoT Shaders vs OoT Hotset",
        "",
        f"- **Date:** 2026-12-19 | **Elapsed:** {elapsed_s:.1f}s (8 workers, M2 Air)",
        f"- **Arms (100% Bit-Exact, `DMSH_HALF=0`):**",
        f"  - `main_base`: `origin/main` (`08d4fc706`, chain `4107b75d96c9`)",
        f"  - `TL`: latest `wt-stack` (`15988eabf`, chain `4263f805d623` — `dmsh_agx` R1/R2/R4/R5/R5b/R6 + CS-1/CS-2 + `dmsh_loop` R10/R11 w/ fixed transitive `loop_live_texs` + CS `max_threads` + `15988eabf` pass ordering after `dmsh_rewrite`)",
        f"- **Compile / Score:** `metal -std=metal3.2 -O1 -fpreserve-invariance -fwrapv -w`, `FC={FC_COMMON}`; PS via `fsbench-t340 stats`, CS via `fsbench-t340 cstats`, VS via `vpair_stats` (matched dummy FS).",
        f"- **Population & Sample (`seed={sample_meta['seed']}`):** {sample_meta['n_sample']:,} shaders proportionally stratified across `{sample_meta['pop_ps_vs_cs']:,}` PS+VS+CS shaders in `catalog.db` (`{sum(sample_meta['pop_all_stages'].values()):,}` total incl. {sample_meta['pop_all_stages'].get('mesh',0)} mesh + {sample_meta['pop_all_stages'].get('task',0)} task excluded from PS/VS/CS scoring). `{sample_meta['n_in_hot']}` sampled shaders overlap the 194-key OoT hot table; `{sample_meta['n_sample'] - sample_meta['n_in_hot']}` are cold-only.",
        f"- **Hotset Reference:** `{HOTSET_JSON.name}` (`N={len(oot_hot)}` non-extra OoT hotset shaders: 51 PS + 50 VS + 39 CS; shown both **ms-weighted** and **unweighted**). Note: hotset `TL` was evaluated on `62bf2eaea` (before `5448e2d94`/`15988eabf` pass-ordering fix); full-game 2,000-sample uses live `wt-stack` `15988eabf`.",
        "- **Sign convention:** `−X.X%` = reduction / improvement vs `main_base`.",
        "",
        "## 1. Side-by-Side Comparison: Full-Game 2,000-Sample vs OoT Hotset",
        "",
        "| Slice | Dataset (N common / tot) | Base→TL w.regs (vs SM86) | Cliff-sum Base→TL (Δ, 95% CI) | >104r % Base→TL | Real sp≥64B cnt / B (Δ B, 95% CI) | Waits Base→TL (Δ) | Pass |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]

    for label, pred in subsets:
        # 1) Full-game 2k sample (unweighted = unbiased pop estimate)
        s_all = [r for r in results if pred(r) if r["arms"]["main_base"]["ok"]] if label.startswith("Heavy") else [r for r in results if pred(r)]
        s_sub = [r for r in s_common if pred(r)]
        sb = agg_subset(s_sub, "main_base", weighted=False)
        st = agg_subset(s_sub, "TL", weighted=False)
        ci_cl = ci95_pct_reduction(s_sub, lambda r, a: max(0, reg_tier(r["arms"][a]["stats"]["regs"]) - reg_tier(r["sm86_regs"])))
        ci_sp = ci95_pct_reduction(s_sub, lambda r, a: r["arms"][a]["stats"]["spill"] if r["arms"][a]["stats"]["spill"] >= 64 else 0)
        pass_tl = sum(1 for r in s_all if r["arms"]["TL"]["ok"])
        d_sm_b = sb["w_regs"] - sb["w_sm86"]
        d_sm_t = st["w_regs"] - st["w_sm86"]
        lines.append(
            f"| **{label}** | **Full-Game 2k** ({len(s_sub)}/{len(s_all)}) | "
            f"{sb['w_regs']:.1f}→**{st['w_regs']:.1f}r** (SM86 {sb['w_sm86']:.1f}r, {'+' if d_sm_t>=0 else '−'}{abs(d_sm_t):.1f}r) | "
            f"{sb['cliff_sum']:.0f}→**{st['cliff_sum']:.0f}** (**{pct_delta(sb['cliff_sum'], st['cliff_sum'])}**, {ci_cl}) | "
            f"{sb['gt104_pct']:.1f}%→**{st['gt104_pct']:.1f}%** | "
            f"{sb['sp64_cnt']}→**{st['sp64_cnt']}** / {sb['sp64_bytes']}→**{st['sp64_bytes']}B** (**{pct_delta(sb['sp64_bytes'], st['sp64_bytes'])}**, {ci_sp}) | "
            f"{sb['w_wait']:.1f}→**{st['w_wait']:.1f}** ({pct_delta(sb['w_wait'], st['w_wait'])}) | "
            f"{pass_tl}/{len(s_all)} |"
        )

        # 2) OoT Hotset (ms-weighted)
        h_all = [r for r in oot_hot if pred(r) if r["arms"]["main_base"]["ok"]] if label.startswith("Heavy") else [r for r in oot_hot if pred(r)]
        h_sub = [r for r in h_common if pred(r)]
        if h_sub:
            hb = agg_subset(h_sub, "main_base", weighted=True)
            ht = agg_subset(h_sub, "TL", weighted=True)
            hpass = sum(1 for r in h_all if r["arms"]["TL"]["ok"])
            hd_t = ht["w_regs"] - ht["w_sm86"]
            lines.append(
                f"| ↳ *{label}* | *OoT Hotset ms-wt* ({len(h_sub)}/{len(h_all)}) | "
                f"{hb['w_regs']:.1f}→{ht['w_regs']:.1f}r (SM86 {hb['w_sm86']:.1f}r, {'+' if hd_t>=0 else '−'}{abs(hd_t):.1f}r) | "
                f"{hb['cliff_sum']:.2f}→{ht['cliff_sum']:.2f} ({pct_delta(hb['cliff_sum'], ht['cliff_sum'])}) | "
                f"{hb['gt104_pct']:.1f}%→{ht['gt104_pct']:.1f}% | "
                f"{hb['sp64_cnt']}→{ht['sp64_cnt']} / {hb['sp64_bytes']}→{ht['sp64_bytes']}B ({pct_delta(hb['sp64_bytes'], ht['sp64_bytes'])}) | "
                f"{hb['w_wait']:.1f}→{ht['w_wait']:.1f} ({pct_delta(hb['w_wait'], ht['w_wait'])}) | "
                f"{hpass}/{len(h_all)} |"
            )
            # 3) OoT Hotset (unweighted)
            hbu = agg_subset(h_sub, "main_base", weighted=False)
            htu = agg_subset(h_sub, "TL", weighted=False)
            hdu_t = htu["w_regs"] - htu["w_sm86"]
            lines.append(
                f"| ↳ *{label}* | *OoT Hotset unwt* ({len(h_sub)}/{len(h_all)}) | "
                f"{hbu['w_regs']:.1f}→{htu['w_regs']:.1f}r (SM86 {hbu['w_sm86']:.1f}r, {'+' if hdu_t>=0 else '−'}{abs(hdu_t):.1f}r) | "
                f"{hbu['cliff_sum']:.0f}→{htu['cliff_sum']:.0f} ({pct_delta(hbu['cliff_sum'], htu['cliff_sum'])}) | "
                f"{hbu['gt104_pct']:.1f}%→{htu['gt104_pct']:.1f}% | "
                f"{hbu['sp64_cnt']}→{htu['sp64_cnt']} / {hbu['sp64_bytes']}→{htu['sp64_bytes']}B ({pct_delta(hbu['sp64_bytes'], htu['sp64_bytes'])}) | "
                f"{hbu['w_wait']:.1f}→{htu['w_wait']:.1f} ({pct_delta(hbu['w_wait'], htu['w_wait'])}) | "
                f"{hpass}/{len(h_all)} |"
            )

    # Touch rate & regression check
    n_changed = sum(1 for r in s_common if r["changed"])
    n_reg_drop = sum(1 for r in s_common if r["arms"]["TL"]["stats"]["regs"] < r["arms"]["main_base"]["stats"]["regs"])
    n_reg_inc = sum(1 for r in s_common if r["arms"]["TL"]["stats"]["regs"] > r["arms"]["main_base"]["stats"]["regs"])
    n_tier_drop = sum(1 for r in s_common if reg_tier(r["arms"]["TL"]["stats"]["regs"]) < reg_tier(r["arms"]["main_base"]["stats"]["regs"]))
    n_tier_inc = sum(1 for r in s_common if reg_tier(r["arms"]["TL"]["stats"]["regs"]) > reg_tier(r["arms"]["main_base"]["stats"]["regs"]))
    n_sp_drop = sum(1 for r in s_common if r["arms"]["TL"]["stats"]["spill"] < r["arms"]["main_base"]["stats"]["spill"])
    n_sp_inc = sum(1 for r in s_common if r["arms"]["TL"]["stats"]["spill"] > r["arms"]["main_base"]["stats"]["spill"])

    # Compile failure details
    base_fails = [r for r in results if not r["arms"]["main_base"]["ok"]]
    tl_fails = [r for r in results if not r["arms"]["TL"]["ok"]]
    new_tl_fails = [r for r in results if r["arms"]["main_base"]["ok"] and not r["arms"]["TL"]["ok"]]

    lines += [
        "",
        "## 2. Touch Rate, Win/Loss Balance & Compile Safety (Full-Game 2,000-Sample)",
        "",
        f"- **MSL touched by TL:** {n_changed}/{len(s_common)} ({100.0*n_changed/max(1,len(s_common)):.1f}%)",
        f"- **Regs improved vs regressed:** {n_reg_drop} improved / {n_reg_inc} regressed (net +{n_reg_drop - n_reg_inc}); **Tier improved vs regressed:** {n_tier_drop} improved / {n_tier_inc} regressed",
        f"- **Spill improved vs regressed:** {n_sp_drop} improved / {n_sp_inc} regressed",
        f"- **Compile pass rate:** `main_base` {len(results)-len(base_fails)}/{len(results)} ({100*(len(results)-len(base_fails))/len(results):.2f}%), `TL` {len(results)-len(tl_fails)}/{len(results)} ({100*(len(results)-len(tl_fails))/len(results):.2f}%), **new TL-only compile failures: {len(new_tl_fails)}**",
    ]
    if new_tl_fails:
        lines.append("- **New TL-only failures (first 10):**")
        for r in new_tl_fails[:10]:
            lines.append(f"  - `{r['key']}` ({r['stage'].upper()}): `{r['arms']['TL']['err']}`")

    # Section 3: Per-stratum breakdown
    lines += [
        "",
        "## 3. Stratum Breakdown (Stage × SM86 Register Bucket)",
        "",
        "| Stage | SM86 Bucket | Pop N | Sample N | Base→TL w.regs | Cliff-sum Base→TL (Δ) | sp≥64B Base→TL B (Δ) |",
        "|---|---|---:|---:|---:|---:|---:|",
    ]
    for stg in ("ps", "vs", "cs"):
        for b in ("<=48", "49-84", "85-104", ">104"):
            sk = f"{stg}:{b}"
            if sk not in sample_meta["strata"]:
                continue
            sub = [r for r in s_common if r["stage"] == stg and r["sm86_bucket"] == b]
            if not sub:
                continue
            sb = agg_subset(sub, "main_base", False)
            st = agg_subset(sub, "TL", False)
            lines.append(
                f"| {stg.upper()} | `{b}` | {sample_meta['strata'][sk]['pop']:,} | {len(sub)} | "
                f"{sb['w_regs']:.1f}→{st['w_regs']:.1f}r | "
                f"{sb['cliff_sum']:.0f}→{st['cliff_sum']:.0f} ({pct_delta(sb['cliff_sum'], st['cliff_sum'])}) | "
                f"{sb['sp64_bytes']}→{st['sp64_bytes']}B ({pct_delta(sb['sp64_bytes'], st['sp64_bytes'])}) |"
            )

    # Section 4: Cold-Zone Outlier Check (top 5 worst residual Δ>=+3 or spill>=128B NOT in hot)
    cold_outliers = []
    for r in s_common:
        if r["in_hot"]:
            continue
        st_tl = r["arms"]["TL"]["stats"]
        st_b = r["arms"]["main_base"]["stats"]
        delta_t = reg_tier(st_tl["regs"]) - reg_tier(r["sm86_regs"])
        if delta_t >= 3 or st_tl["spill"] >= 128:
            cold_outliers.append((st_tl["spill"], delta_t, st_tl["regs"], r))
    cold_outliers.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)

    lines += [
        "",
        f"## 4. Cold-Zone Outlier Check (Residual `Δ≥+3` or `spill≥128B`, NOT in Hotset: {len(cold_outliers)} total)",
        "",
        "Top 5 worst residual cold-zone shaders after `wt-stack` TL:",
        "",
        "| # | Key | Stage | SM86r | Base → TL (regs / spill / wait) | Resid Δ | Source (abbreviated) | Pattern Classification |",
        "|---:|---|---|---:|---|---:|---|---|",
    ]
    for idx, (sp, dt, rg, r) in enumerate(cold_outliers[:5], 1):
        sb = r["arms"]["main_base"]["stats"]
        st = r["arms"]["TL"]["stats"]
        src_tl = read_msl_from_img(tl_img, r["key"]) or ""
        cls = classify_cold_outlier(src_tl, r["sm86_regs"])
        src_short = r["source"].split("#")[0].split("/")[-1] if r["source"] else "—"
        lines.append(
            f"| {idx} | `{r['key']}` | {r['stage'].upper()} | {r['sm86_regs']}r | "
            f"{sb['regs']}r/{sb['spill']}B/{sb['wait']}w → **{st['regs']}r/{st['spill']}B/{st['wait']}w** | "
            f"+{dt} | `{src_short}` | {cls} |"
        )

    # Also list top 5 by Δ>=+3 specifically if different from top spill
    cold_delta = [x for x in cold_outliers if x[1] >= 3]
    cold_delta.sort(key=lambda x: (x[1], x[0], x[2]), reverse=True)
    if cold_delta:
        lines += [
            "",
            f"Summary of all `{len(cold_outliers)}` cold-zone outliers (`Δ≥+3`: {len(cold_delta)}, `spill≥128B`: {sum(1 for x in cold_outliers if x[0]>=128)}):",
        ]
        cls_counts = Counter()
        for _, _, _, r in cold_outliers:
            src_tl = read_msl_from_img(tl_img, r["key"]) or ""
            for t in classify_cold_outlier(src_tl, r["sm86_regs"]).split(", "):
                cls_counts[t.split("(")[0]] += 1
        lines.append("- Pattern frequency across all cold-zone outliers: " + ", ".join(f"`{k}`={v}" for k, v in cls_counts.most_common(8)))

    REPORT_MD.parent.mkdir(parents=True, exist_ok=True)
    REPORT_MD.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[report] Wrote {REPORT_MD}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--smoke", action="store_true", help="Run on 30 shaders only without overwriting final report")
    args = ap.parse_args()

    t0 = time.time()
    n_req = 30 if args.smoke else args.n
    out_dir = OUT_DIR / ("_smoke" if args.smoke else "")
    out_dir.mkdir(parents=True, exist_ok=True)

    sample, sample_meta = build_stratified_sample(n_total=n_req, seed=args.seed)
    keys = [x["key"] for x in sample]
    print(f"[sample] Picked {len(sample)} shaders (in_hot={sample_meta['n_in_hot']}, seed={args.seed})", flush=True)

    base_img = translate_arm(ORIGIN_TREE, keys, out_dir / "base_src", "origin_main")
    tl_img = translate_arm(WT_STACK, keys, out_dir / "tl_src", "wt_stack")

    fs_cache_dir = out_dir / "dummy_fs_cache"
    fs_cache_dir.mkdir(parents=True, exist_ok=True)

    t_score = time.time()
    results: List[dict] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(score_one, it, base_img, tl_img, fs_cache_dir) for it in sample]
        done = 0
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())
            done += 1
            if done % 200 == 0 or done == len(sample):
                print(f"[score] {done}/{len(sample)} ({time.time()-t_score:.1f}s)", flush=True)

    results.sort(key=lambda r: (r["stage"], r["key"]))
    elapsed = time.time() - t0

    if args.smoke:
        ok_b = sum(1 for r in results if r["arms"]["main_base"]["ok"])
        ok_t = sum(1 for r in results if r["arms"]["TL"]["ok"])
        chg = sum(1 for r in results if r["changed"])
        print(f"[smoke] Done in {elapsed:.1f}s: base_ok={ok_b}/{len(results)} tl_ok={ok_t}/{len(results)} changed={chg}", flush=True)
        for r in results:
            if not r["arms"]["main_base"]["ok"] or not r["arms"]["TL"]["ok"]:
                print("  FAIL:", r["key"], r["stage"], r["arms"])
        return

    payload = {
        "origin_main_commit": "08d4fc706",
        "origin_main_chain": "4107b75d96c9",
        "wt_stack_commit": "15988eabf",
        "wt_stack_chain": "4263f805d623",
        "fc_common": FC_COMMON,
        "elapsed_s": round(elapsed, 1),
        "sample_meta": sample_meta,
        "results": results,
    }
    OUT_JSON.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print(f"[json] Wrote {OUT_JSON} ({OUT_JSON.stat().st_size/1024:.1f} KB)", flush=True)

    write_report(results, sample_meta, base_img, tl_img, elapsed)
    print(f"[done] Total elapsed: {elapsed:.1f}s", flush=True)


if __name__ == "__main__":
    main()
