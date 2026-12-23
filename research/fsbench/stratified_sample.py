#!/usr/bin/env python3
"""Generalized Stratified Full-Corpus Sample Benchmark (`base` vs `cand` translator trees).

Supports any game title ID, proportional stratification by stage x SM86 register
bucket (or stage x census MSL-line bucket when catalog.db SM86 coverage is partial,
with exact SM86 reg_count decoded from NVN2 blobs during non-dry runs),
apples-to-apples Metal compilation & AGX stats scoring (PS via fsbench stats,
CS via fsbench cstats, VS via vpair_stats + matched dummy FS), and hotset vs
full-corpus comparison.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import glob
import hashlib
import json
import math
import mmap
import os
import pathlib
import random
import re
import sqlite3
import struct
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter, defaultdict
from typing import Dict, List, Optional, Tuple

ORIGIN_TREE: Optional[pathlib.Path] = None
WT_STACK: Optional[pathlib.Path] = None
CATALOG_DB: Optional[pathlib.Path] = None
PY_VENV: str = sys.executable
FSBENCH: str = str(pathlib.Path(__file__).resolve().parent / "fsbench")
VPAIR_STATS: str = ""
HOTSET_JSON: Optional[pathlib.Path] = None

FC_COMMON = "216=1,218=1,219=1,222=1,223=1"

STAGE_MAP = {"pixel": "ps", "vertex": "vs", "compute": "cs"}

romfs = None  # loaded lazily from candidate/base tree dm/tools


def _load_romfs(tree: pathlib.Path):
    global romfs
    if romfs is not None:
        return romfs
    tools_dir = str(tree / "dm/tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import romfs as _romfs  # noqa: E402
    romfs = _romfs
    return romfs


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


def lines_bucket(lines: int) -> str:
    if lines <= 250:
        return "L<=250"
    if lines <= 600:
        return "L251-600"
    if lines <= 1200:
        return "L601-1200"
    return "L>1200"


def read_tree_info(tree: pathlib.Path) -> Tuple[str, str]:
    rev = "non-git"
    r = subprocess.run(["git", "-C", str(tree), "rev-parse", "--short", "HEAD"],
                       capture_output=True, text=True)
    if r.returncode == 0 and r.stdout.strip():
        rev = r.stdout.strip()
    chain = "unknown"
    ch_path = tree / "dm/gfx/nvn/dmsh_chain.h"
    if ch_path.exists():
        m = re.search(r'DMSH_CHAIN\s+"([^"]+)"', ch_path.read_text())
        if m:
            chain = m.group(1)
    return rev, chain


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
def _proportional_alloc(strata: Dict[Tuple[str, str], List[dict]], n_total: int) -> Dict[Tuple[str, str], int]:
    pop_total = sum(len(v) for v in strata.values())
    n_target = min(n_total, pop_total)
    keys_sorted = sorted(strata.keys())
    exact = {sk: n_target * len(strata[sk]) / pop_total for sk in keys_sorted}
    alloc = {sk: min(len(strata[sk]), int(math.floor(exact[sk]))) for sk in keys_sorted}
    for sk in keys_sorted:
        if alloc[sk] == 0 and len(strata[sk]) > 0:
            alloc[sk] = 1
    rem = n_target - sum(alloc.values())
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
    return alloc


def build_stratified_sample(title_id: str, n_total: int = 2000, seed: int = 401) -> Tuple[List[dict], dict]:
    con = sqlite3.connect(str(CATALOG_DB))
    hot_keys = {r[0] for r in con.execute("SELECT DISTINCT key FROM hot WHERE title_id=?", (title_id,))}

    sh_stage_counts = dict(con.execute(
        "SELECT stage, COUNT(*) FROM shaders WHERE title_id=? GROUP BY stage", (title_id,)
    ).fetchall())
    sm_stage_counts = dict(con.execute(
        "SELECT stage, COUNT(*) FROM sm86 WHERE title_id=? GROUP BY stage", (title_id,)
    ).fetchall())

    sh_ps_vs_cs = sum(sh_stage_counts.get(s, 0) for s in ("pixel", "vertex", "compute"))
    sm_ps_vs_cs = sum(sm_stage_counts.get(s, 0) for s in ("pixel", "vertex", "compute"))
    sm86_cov_pct = (100.0 * sm_ps_vs_cs / sh_ps_vs_cs) if sh_ps_vs_cs > 0 else 0.0

    use_sm86_strata = (sh_ps_vs_cs > 0 and sm_ps_vs_cs >= 0.95 * sh_ps_vs_cs)
    strata: Dict[Tuple[str, str], List[dict]] = defaultdict(list)

    if use_sm86_strata:
        strata_mode = "stage x sm86_bucket"
        rows = con.execute(
            "SELECT key, stage, sm86_regs, insts, ldl, stl, tex, source "
            "FROM sm86 WHERE title_id=? AND stage IN ('pixel','vertex','compute') ORDER BY key",
            (title_id,),
        ).fetchall()
        for k, stg, regs, insts, ldl, stl, tex, src in rows:
            b = sm86_bucket(int(regs))
            strata[(STAGE_MAP[stg], b)].append({
                "key": k,
                "stage": STAGE_MAP[stg],
                "sm86_regs": int(regs),
                "sm86_bucket": b,
                "stratum_bucket": b,
                "sm86_insts": int(insts or 0),
                "sm86_lmem": int((ldl or 0) + (stl or 0)),
                "sm86_tex": int(tex or 0),
                "source": src or "",
                "in_hot": k in hot_keys,
            })
        pop_total = len(rows)
    else:
        strata_mode = "stage x census_lines_bucket (partial catalog.db SM86; exact SM86 decoded from pkg)"
        sm_map = {
            r[0]: (int(r[1]), int(r[2] or 0), int((r[3] or 0) + (r[4] or 0)), int(r[5] or 0), r[6] or "")
            for r in con.execute(
                "SELECT key, sm86_regs, insts, ldl, stl, tex, source FROM sm86 WHERE title_id=?",
                (title_id,),
            ).fetchall()
        }
        rows = con.execute(
            "SELECT key, stage, census FROM shaders "
            "WHERE title_id=? AND stage IN ('pixel','vertex','compute') ORDER BY key",
            (title_id,),
        ).fetchall()
        for k, stg, census_row in rows:
            parts = (census_row or "").split("\t")
            src = parts[2] if len(parts) > 2 else ""
            try:
                c_lines = int(parts[4]) if len(parts) > 4 else 0
            except ValueError:
                c_lines = 0
            b = lines_bucket(c_lines)
            sm_info = sm_map.get(k)
            sm_r = sm_info[0] if sm_info else -1
            strata[(STAGE_MAP[stg], b)].append({
                "key": k,
                "stage": STAGE_MAP[stg],
                "sm86_regs": sm_r,
                "sm86_bucket": sm86_bucket(sm_r) if sm_r >= 0 else "unknown",
                "stratum_bucket": b,
                "census_lines": c_lines,
                "sm86_insts": sm_info[1] if sm_info else 0,
                "sm86_lmem": sm_info[2] if sm_info else 0,
                "sm86_tex": sm_info[3] if sm_info else 0,
                "source": (sm_info[4] if (sm_info and sm_info[4]) else src),
                "in_hot": k in hot_keys,
            })
        pop_total = len(rows)

    con.close()

    alloc = _proportional_alloc(strata, n_total)
    rng = random.Random(seed)
    sample: List[dict] = []
    stratum_meta = {}
    for sk in sorted(strata.keys()):
        pool = strata[sk]
        k_n = alloc[sk]
        picked = rng.sample(pool, k_n)
        sample.extend(picked)
        stratum_meta[f"{sk[0]}:{sk[1]}"] = {"pop": len(pool), "sample": k_n}

    meta = {
        "title_id": title_id,
        "seed": seed,
        "n_target": n_total,
        "n_sample": len(sample),
        "strata_mode": strata_mode,
        "pop_ps_vs_cs": pop_total,
        "pop_all_stages": sh_stage_counts,
        "sm86_all_stages": sm_stage_counts,
        "sm86_ps_vs_cs": sm_ps_vs_cs,
        "sm86_cov_pct": round(sm86_cov_pct, 2),
        "hot_total_keys": len(hot_keys),
        "n_in_hot": sum(1 for x in sample if x["in_hot"]),
        "strata": stratum_meta,
    }
    return sample, meta


def populate_missing_sm86_from_pkg(sample: List[dict], pkg_dir: pathlib.Path) -> int:
    """Decode NVN2 SM86 register count directly from pkg blobs for keys missing in catalog.db sm86."""
    missing = {it["key"]: it for it in sample if it["sm86_regs"] < 0}
    if not missing:
        return 0
    ctl_magic = bytes.fromhex("34127698")
    decoded = 0
    for bin_path in sorted(pkg_dir.glob("*.bin")):
        if not missing:
            break
        fd = os.open(str(bin_path), os.O_RDONLY)
        try:
            n = os.fstat(fd).st_size
            if not n:
                continue
            with mmap.mmap(fd, n, access=mmap.ACCESS_READ) as m:
                offs = [x.start() for x in re.finditer(b"BTCDBTCD", m)] + [n]
                for o, e in zip(offs, offs[1:]):
                    k = m[o + 8:o + 16].hex()
                    if k in missing:
                        rec = m[o:e]
                        ci = rec.find(ctl_magic)
                        if ci > 0x38 and ci + 0x50 <= len(rec):
                            rc = struct.unpack_from("<I", rec, ci + 0x4C)[0]
                            it = missing.pop(k)
                            it["sm86_regs"] = int(rc)
                            it["sm86_bucket"] = sm86_bucket(int(rc))
                            decoded += 1
        finally:
            os.close(fd)
    return decoded


# ---------------- Step 2: Translate Both Arms via DMSH_SOURCE_ONLY=1 ----------------
def translate_arm(
    tree: pathlib.Path,
    title_id: str,
    pkg_dir: pathlib.Path,
    keys: List[str],
    out_dir: pathlib.Path,
    tag: str,
) -> pathlib.Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    imgs = sorted(out_dir.glob("b-*.img"))
    if imgs:
        print(f"[translate:{tag}] Reusing existing {imgs[-1]}", flush=True)
        return imgs[-1]

    build_py = tree / "dm/gfx/tools/dmsh_build.py"
    env = dict(
        os.environ,
        DM_GAME=title_id,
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
    cmd = [PY_VENV, "-c", runner_code, str(build_py), str(pkg_dir), str(out_dir), *keys]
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
    """Consistent sign convention: -X.X% = reduction/improvement, +X.X% = increase."""
    if base <= 0:
        return "0.0%" if cur <= 0 else "+inf"
    d = 100.0 * (cur - base) / base
    if abs(d) < 0.05:
        return "0.0%"
    sign = "-" if d < 0 else "+"
    return f"{sign}{abs(d):.1f}%"


def agg_subset(rows: List[dict], arm: str, weighted: bool = False) -> dict:
    ok_rows = [r for r in rows if r["arms"][arm]["ok"]]
    if not ok_rows:
        return {"n_ok": 0, "n_tot": len(rows)}
    w_tot = sum((r.get("ms_frame", 1.0) if weighted else 1.0) for r in ok_rows) or 1e-9
    cliff_sum = 0.0
    sm_w_tot = 0.0
    gt104_w = 0.0
    sp64_w = 0.0
    sp64_bytes = 0
    sp64_cnt = 0
    w_wait = 0.0
    w_instr = 0.0
    w_regs = 0.0
    w_sm86 = 0.0
    for r in ok_rows:
        w = r.get("ms_frame", 1.0) if weighted else 1.0
        sm_r = r.get("sm86_regs", -1)
        st = r["arms"][arm]["stats"]
        agx_r = st["regs"]
        if sm_r >= 0:
            pos_d = max(0, reg_tier(agx_r) - reg_tier(sm_r))
            cliff_sum += w * pos_d
            w_sm86 += w * sm_r
            sm_w_tot += w
        if agx_r > 104:
            gt104_w += w
        sp = st["spill"]
        if sp >= 64:
            sp64_w += w
            sp64_bytes += sp
            sp64_cnt += 1
        w_wait += w * st.get("wait", 0)
        w_instr += w * st.get("instr", 0)
        w_regs += w * agx_r
    return {
        "n_ok": len(ok_rows),
        "n_tot": len(rows),
        "w_tot": w_tot,
        "w_sm86": (w_sm86 / sm_w_tot) if sm_w_tot > 0 else -1.0,
        "w_regs": w_regs / w_tot,
        "cliff_sum": cliff_sum,
        "cliff_mean": (cliff_sum / sm_w_tot) if sm_w_tot > 0 else 0.0,
        "gt104_pct": 100.0 * gt104_w / w_tot,
        "sp64_pct": 100.0 * sp64_w / w_tot,
        "sp64_bytes": sp64_bytes,
        "sp64_cnt": sp64_cnt,
        "w_wait": w_wait / w_tot,
        "w_instr": w_instr / w_tot,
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
    u = [ys[i] - ratio * xs[i] for i in range(n)]
    u_mean = sum(u) / n
    var_u = sum((ui - u_mean) ** 2 for ui in u) / (n - 1)
    se_ratio = math.sqrt(var_u * n) / sx
    hw_pct = 100.0 * 1.96 * se_ratio
    return f"±{hw_pct:.1f}%"


def classify_cold_outlier(src: str, sm86_regs: int) -> str:
    tags = []
    if sm86_regs > 104:
        tags.append(f"SM86>104r ({sm86_regs}r)")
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


def write_report(
    game_cfg: dict,
    results: List[dict],
    sample_meta: dict,
    base_info: Tuple[str, str],
    tl_info: Tuple[str, str],
    tl_img: pathlib.Path,
    report_path: pathlib.Path,
    elapsed_s: float,
) -> None:
    display = game_cfg["display"]
    tid = game_cfg["title_id"]
    hotset_rows: List[dict] = []
    if HOTSET_JSON and HOTSET_JSON.exists():
        hot_raw = json.loads(HOTSET_JSON.read_text())
        hotset_rows = [
            r for r in hot_raw.get("results", [])
            if r.get("game") == game_cfg["hotset_name"] and not r.get("extra")
        ]

    s_common = [r for r in results if r["arms"]["main_base"]["ok"] and r["arms"]["TL"]["ok"]]
    h_common = [r for r in hotset_rows if r["arms"]["main_base"]["ok"] and r["arms"]["TL"]["ok"]]

    def is_heavy(r: dict) -> bool:
        st = r["arms"]["main_base"]["stats"]
        return st["regs"] > 84 or st["spill"] >= 64

    subsets = [
        ("Overall (PS+VS+CS)", lambda r: True),
        ("PS", lambda r: r["stage"] == "ps"),
        ("VS", lambda r: r["stage"] == "vs"),
        ("CS", lambda r: r["stage"] == "cs"),
        ("Heavy Tail (base>84r or sp>=64B)", is_heavy),
    ]

    all_pop = sum(sample_meta["pop_all_stages"].values())
    other_stages = {k: v for k, v in sample_meta["pop_all_stages"].items() if k not in ("pixel", "vertex", "compute")}
    other_str = ", ".join(f"{v} {k}" for k, v in sorted(other_stages.items())) if other_stages else "none"

    lines = [
        f"# T-401: {sample_meta['n_sample']:,}-Shader Stratified Full-Corpus Sample — {display} (`{tid}`)",
        "",
        f"- **Date:** {time.strftime('%Y-%m-%d')} | **Elapsed:** {elapsed_s:.1f}s (M2 Air)",
        f"- **Arms (`DMSH_HALF=0`):**",
        f"  - `main_base`: `origin_main_tree` (`{base_info[0]}`, chain `{base_info[1]}`)",
        f"  - `TL`: `wt-stack` (`{tl_info[0]}`, chain `{tl_info[1]}`)",
        f"- **Compile / Score:** `metal -std=metal3.2 -O1 -fpreserve-invariance -fwrapv -w`, `FC={FC_COMMON}`; PS via `fsbench-t340 stats`, CS via `fsbench-t340 cstats`, VS via `vpair_stats` (matched dummy FS).",
        f"- **Population & Sample (`seed={sample_meta['seed']}`):** {sample_meta['n_sample']:,} shaders proportionally stratified ({sample_meta['strata_mode']}) across `{sample_meta['pop_ps_vs_cs']:,}` PS+VS+CS shaders (`{all_pop:,}` total; excluded non-PS/VS/CS: {other_str}). `catalog.db` SM86 coverage: `{sample_meta['sm86_ps_vs_cs']:,}/{sample_meta['pop_ps_vs_cs']:,}` ({sample_meta['sm86_cov_pct']:.1f}%). Sample overlap with {sample_meta['hot_total_keys']}-key hot table: `{sample_meta['n_in_hot']}` hot, `{sample_meta['n_sample'] - sample_meta['n_in_hot']}` cold-only.",
        f"- **Hotset Reference:** " + (
            f"`{HOTSET_JSON.name if HOTSET_JSON else 'hotset'}` (`N={len(hotset_rows)}` {display} hotset shaders; shown ms-weighted and unweighted)."
            if hotset_rows else
            f"No external {display} hotset JSON provided; showing in-sample `in_hot` subset (`N={sample_meta['n_in_hot']}`) beside full-corpus."
        ),
        "- **Sign convention:** `-X.X%` = reduction / improvement vs `main_base` (`+X.X%` = increase).",
        "",
        f"## 1. Side-by-Side Comparison: Full-Corpus {sample_meta['n_sample']:,}-Sample vs {display} Hotset",
        "",
        "| Slice | Dataset (N common / tot) | Base->TL w.regs (vs SM86) | Cliff-sum Base->TL (Delta, 95% CI) | >104r % Base->TL | Real sp>=64B cnt / B (Delta B, 95% CI) | Waits Base->TL (Delta) | Instrs Base->TL (Delta) | Pass |",
        "|---|---|---:|---:|---:|---:|---:|---:|---:|",
    ]

    for label, pred in subsets:
        s_all = [r for r in results if r["arms"]["main_base"]["ok"] and pred(r)] if label.startswith("Heavy") else [r for r in results if pred(r)]
        s_sub = [r for r in s_common if pred(r)]
        if not s_sub:
            continue
        sb = agg_subset(s_sub, "main_base", weighted=False)
        st = agg_subset(s_sub, "TL", weighted=False)
        ci_cl = ci95_pct_reduction(
            s_sub,
            lambda r, a: max(0, reg_tier(r["arms"][a]["stats"]["regs"]) - reg_tier(r["sm86_regs"])) if r.get("sm86_regs", -1) >= 0 else 0,
        )
        ci_sp = ci95_pct_reduction(
            s_sub,
            lambda r, a: r["arms"][a]["stats"]["spill"] if r["arms"][a]["stats"]["spill"] >= 64 else 0,
        )
        pass_tl = sum(1 for r in s_all if r["arms"]["TL"]["ok"])
        sm_str = (
            f"SM86 {sb['w_sm86']:.1f}r, {'+' if (st['w_regs']-st['w_sm86'])>=0 else '-'}{abs(st['w_regs']-st['w_sm86']):.1f}r"
            if sb["w_sm86"] >= 0 else "SM86 n/a"
        )
        lines.append(
            f"| **{label}** | **Full-Corpus** ({len(s_sub)}/{len(s_all)}) | "
            f"{sb['w_regs']:.1f}->**{st['w_regs']:.1f}r** ({sm_str}) | "
            f"{sb['cliff_sum']:.0f}->**{st['cliff_sum']:.0f}** (**{pct_delta(sb['cliff_sum'], st['cliff_sum'])}**, {ci_cl}) | "
            f"{sb['gt104_pct']:.1f}%->**{st['gt104_pct']:.1f}%** | "
            f"{sb['sp64_cnt']}->**{st['sp64_cnt']}** / {sb['sp64_bytes']}->**{st['sp64_bytes']}B** (**{pct_delta(sb['sp64_bytes'], st['sp64_bytes'])}**, {ci_sp}) | "
            f"{sb['w_wait']:.1f}->**{st['w_wait']:.1f}** ({pct_delta(sb['w_wait'], st['w_wait'])}) | "
            f"{sb['w_instr']:.0f}->**{st['w_instr']:.0f}** ({pct_delta(sb['w_instr'], st['w_instr'])}) | "
            f"{pass_tl}/{len(s_all)} |"
        )

        if hotset_rows:
            h_all = [r for r in hotset_rows if r["arms"]["main_base"]["ok"] and pred(r)] if label.startswith("Heavy") else [r for r in hotset_rows if pred(r)]
            h_sub = [r for r in h_common if pred(r)]
            if h_sub:
                hb = agg_subset(h_sub, "main_base", weighted=True)
                ht = agg_subset(h_sub, "TL", weighted=True)
                hpass = sum(1 for r in h_all if r["arms"]["TL"]["ok"])
                hd_t = ht["w_regs"] - ht["w_sm86"]
                lines.append(
                    f"| -> *{label}* | *{display} Hotset ms-wt* ({len(h_sub)}/{len(h_all)}) | "
                    f"{hb['w_regs']:.1f}->{ht['w_regs']:.1f}r (SM86 {hb['w_sm86']:.1f}r, {'+' if hd_t>=0 else '-'}{abs(hd_t):.1f}r) | "
                    f"{hb['cliff_sum']:.2f}->{ht['cliff_sum']:.2f} ({pct_delta(hb['cliff_sum'], ht['cliff_sum'])}) | "
                    f"{hb['gt104_pct']:.1f}%->{ht['gt104_pct']:.1f}% | "
                    f"{hb['sp64_cnt']}->{ht['sp64_cnt']} / {hb['sp64_bytes']}->{ht['sp64_bytes']}B ({pct_delta(hb['sp64_bytes'], ht['sp64_bytes'])}) | "
                    f"{hb['w_wait']:.1f}->{ht['w_wait']:.1f} ({pct_delta(hb['w_wait'], ht['w_wait'])}) | "
                    f"{hb['w_instr']:.0f}->{ht['w_instr']:.0f} ({pct_delta(hb['w_instr'], ht['w_instr'])}) | "
                    f"{hpass}/{len(h_all)} |"
                )
                hbu = agg_subset(h_sub, "main_base", weighted=False)
                htu = agg_subset(h_sub, "TL", weighted=False)
                hdu_t = htu["w_regs"] - htu["w_sm86"]
                lines.append(
                    f"| -> *{label}* | *{display} Hotset unwt* ({len(h_sub)}/{len(h_all)}) | "
                    f"{hbu['w_regs']:.1f}->{htu['w_regs']:.1f}r (SM86 {hbu['w_sm86']:.1f}r, {'+' if hdu_t>=0 else '-'}{abs(hdu_t):.1f}r) | "
                    f"{hbu['cliff_sum']:.0f}->{htu['cliff_sum']:.0f} ({pct_delta(hbu['cliff_sum'], htu['cliff_sum'])}) | "
                    f"{hbu['gt104_pct']:.1f}%->{htu['gt104_pct']:.1f}% | "
                    f"{hbu['sp64_cnt']}->{htu['sp64_cnt']} / {hbu['sp64_bytes']}->{htu['sp64_bytes']}B ({pct_delta(hbu['sp64_bytes'], htu['sp64_bytes'])}) | "
                    f"{hbu['w_wait']:.1f}->{htu['w_wait']:.1f} ({pct_delta(hbu['w_wait'], htu['w_wait'])}) | "
                    f"{hbu['w_instr']:.0f}->{htu['w_instr']:.0f} ({pct_delta(hbu['w_instr'], htu['w_instr'])}) | "
                    f"{hpass}/{len(h_all)} |"
                )
        else:
            in_hot_sub = [r for r in s_sub if r.get("in_hot")]
            if in_hot_sub:
                hb = agg_subset(in_hot_sub, "main_base", weighted=False)
                ht = agg_subset(in_hot_sub, "TL", weighted=False)
                hd_t = ht["w_regs"] - ht["w_sm86"]
                lines.append(
                    f"| -> *{label}* | *In-sample Hot* ({len(in_hot_sub)}) | "
                    f"{hb['w_regs']:.1f}->{ht['w_regs']:.1f}r (SM86 {hb['w_sm86']:.1f}r, {'+' if hd_t>=0 else '-'}{abs(hd_t):.1f}r) | "
                    f"{hb['cliff_sum']:.0f}->{ht['cliff_sum']:.0f} ({pct_delta(hb['cliff_sum'], ht['cliff_sum'])}) | "
                    f"{hb['gt104_pct']:.1f}%->{ht['gt104_pct']:.1f}% | "
                    f"{hb['sp64_cnt']}->{ht['sp64_cnt']} / {hb['sp64_bytes']}->{ht['sp64_bytes']}B ({pct_delta(hb['sp64_bytes'], ht['sp64_bytes'])}) | "
                    f"{hb['w_wait']:.1f}->{ht['w_wait']:.1f} ({pct_delta(hb['w_wait'], ht['w_wait'])}) | "
                    f"{hb['w_instr']:.0f}->{ht['w_instr']:.0f} ({pct_delta(hb['w_instr'], ht['w_instr'])}) | "
                    f"{len(in_hot_sub)}/{len(in_hot_sub)} |"
                )

    n_changed = sum(1 for r in s_common if r["changed"])
    n_reg_drop = sum(1 for r in s_common if r["arms"]["TL"]["stats"]["regs"] < r["arms"]["main_base"]["stats"]["regs"])
    n_reg_inc = sum(1 for r in s_common if r["arms"]["TL"]["stats"]["regs"] > r["arms"]["main_base"]["stats"]["regs"])
    n_tier_drop = sum(1 for r in s_common if reg_tier(r["arms"]["TL"]["stats"]["regs"]) < reg_tier(r["arms"]["main_base"]["stats"]["regs"]))
    n_tier_inc = sum(1 for r in s_common if reg_tier(r["arms"]["TL"]["stats"]["regs"]) > reg_tier(r["arms"]["main_base"]["stats"]["regs"]))
    n_sp_drop = sum(1 for r in s_common if r["arms"]["TL"]["stats"]["spill"] < r["arms"]["main_base"]["stats"]["spill"])
    n_sp_inc = sum(1 for r in s_common if r["arms"]["TL"]["stats"]["spill"] > r["arms"]["main_base"]["stats"]["spill"])

    base_fails = [r for r in results if not r["arms"]["main_base"]["ok"]]
    tl_fails = [r for r in results if not r["arms"]["TL"]["ok"]]
    new_tl_fails = [r for r in results if r["arms"]["main_base"]["ok"] and not r["arms"]["TL"]["ok"]]

    lines += [
        "",
        f"## 2. Touch Rate, Win/Loss Balance & Compile Safety (Full-Corpus {sample_meta['n_sample']:,}-Sample)",
        "",
        f"- **MSL touched by TL:** {n_changed}/{len(s_common)} ({100.0*n_changed/max(1,len(s_common)):.1f}%)",
        f"- **Regs improved vs regressed:** {n_reg_drop} improved / {n_reg_inc} regressed (net {n_reg_drop - n_reg_inc:+d}); **Tier improved vs regressed:** {n_tier_drop} improved / {n_tier_inc} regressed",
        f"- **Spill improved vs regressed:** {n_sp_drop} improved / {n_sp_inc} regressed",
        f"- **Compile pass rate:** `main_base` {len(results)-len(base_fails)}/{len(results)} ({100*(len(results)-len(base_fails))/max(1,len(results)):.2f}%), `TL` {len(results)-len(tl_fails)}/{len(results)} ({100*(len(results)-len(tl_fails))/max(1,len(results)):.2f}%), **new TL-only compile failures: {len(new_tl_fails)}**",
    ]
    if new_tl_fails:
        lines.append("- **New TL-only failures (first 10):**")
        for r in new_tl_fails[:10]:
            lines.append(f"  - `{r['key']}` ({r['stage'].upper()}): `{r['arms']['TL']['err']}`")

    lines += [
        "",
        f"## 3. Stratum Breakdown ({sample_meta['strata_mode']})",
        "",
        "| Stage | Stratum Bucket | Pop N | Sample N | Base->TL w.regs | Cliff-sum Base->TL (Delta) | sp>=64B Base->TL B (Delta) | Instrs Base->TL (Delta) |",
        "|---|---|---:|---:|---:|---:|---:|---:|",
    ]
    for sk in sorted(sample_meta["strata"].keys()):
        stg, b = sk.split(":", 1)
        sub = [r for r in s_common if r["stage"] == stg and r.get("stratum_bucket") == b]
        if not sub:
            continue
        sb = agg_subset(sub, "main_base", False)
        st = agg_subset(sub, "TL", False)
        lines.append(
            f"| {stg.upper()} | `{b}` | {sample_meta['strata'][sk]['pop']:,} | {len(sub)} | "
            f"{sb['w_regs']:.1f}->{st['w_regs']:.1f}r | "
            f"{sb['cliff_sum']:.0f}->{st['cliff_sum']:.0f} ({pct_delta(sb['cliff_sum'], st['cliff_sum'])}) | "
            f"{sb['sp64_bytes']}->{st['sp64_bytes']}B ({pct_delta(sb['sp64_bytes'], st['sp64_bytes'])}) | "
            f"{sb['w_instr']:.0f}->{st['w_instr']:.0f} ({pct_delta(sb['w_instr'], st['w_instr'])}) |"
        )

    cold_outliers = []
    for r in s_common:
        if r.get("in_hot"):
            continue
        st_tl = r["arms"]["TL"]["stats"]
        sm_r = r.get("sm86_regs", -1)
        delta_t = (reg_tier(st_tl["regs"]) - reg_tier(sm_r)) if sm_r >= 0 else 0
        if delta_t >= 3 or st_tl["spill"] >= 128:
            cold_outliers.append((st_tl["spill"], delta_t, st_tl["regs"], r))
    cold_outliers.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)

    lines += [
        "",
        f"## 4. Cold-Zone Outlier Check (Residual `Delta>=+3` or `spill>=128B`, NOT in Hotset: {len(cold_outliers)} total)",
        "",
        "Top 5 worst residual cold-zone shaders after `wt-stack` TL:",
        "",
        "| # | Key | Stage | SM86r | Base -> TL (regs / spill / wait / instr) | Resid Delta | Source (abbreviated) | Pattern Classification |",
        "|---:|---|---|---:|---|---:|---|---|",
    ]
    for idx, (sp, dt, rg, r) in enumerate(cold_outliers[:5], 1):
        sb = r["arms"]["main_base"]["stats"]
        st = r["arms"]["TL"]["stats"]
        src_tl = read_msl_from_img(tl_img, r["key"]) or ""
        cls = classify_cold_outlier(src_tl, r.get("sm86_regs", -1))
        src_short = r.get("source", "").split("#")[0].split("/")[-1] if r.get("source") else "-"
        sm_disp = f"{r['sm86_regs']}r" if r.get("sm86_regs", -1) >= 0 else "n/a"
        lines.append(
            f"| {idx} | `{r['key']}` | {r['stage'].upper()} | {sm_disp} | "
            f"{sb['regs']}r/{sb['spill']}B/{sb['wait']}w/{sb.get('instr',0)}i -> "
            f"**{st['regs']}r/{st['spill']}B/{st['wait']}w/{st.get('instr',0)}i** | "
            f"+{dt} | `{src_short}` | {cls} |"
        )

    if cold_outliers:
        cls_counts = Counter()
        for _, _, _, r in cold_outliers:
            src_tl = read_msl_from_img(tl_img, r["key"]) or ""
            for t in classify_cold_outlier(src_tl, r.get("sm86_regs", -1)).split(", "):
                cls_counts[t.split("(")[0]] += 1
        lines.append("")
        lines.append(
            "- Pattern frequency across all cold-zone outliers: "
            + ", ".join(f"`{k}`={v}" for k, v in cls_counts.most_common(8))
        )

    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[report] Wrote {report_path}", flush=True)


def main() -> None:
    global ORIGIN_TREE, WT_STACK, CATALOG_DB, PY_VENV, FSBENCH, VPAIR_STATS, HOTSET_JSON
    ap = argparse.ArgumentParser(description="Stratified full-corpus shader sample benchmark (base vs candidate tree).")
    ap.add_argument("--title-id", required=True, help="16-hex game title ID (e.g. 0400486024DEC000)")
    ap.add_argument("--display", default=None, help="Display name for reports (default: title ID)")
    ap.add_argument("--hotset-name", default=None, help="Game key in --hotset-json (default: --display)")
    ap.add_argument("--base-tree", type=pathlib.Path, required=True, help="Path to baseline nxnative checkout")
    ap.add_argument("--cand-tree", type=pathlib.Path, required=True, help="Path to candidate nxnative checkout")
    ap.add_argument("--pkg-dir", type=pathlib.Path, required=True, help="Path to guest shader pkg/ directory")
    ap.add_argument("--catalog-db", type=pathlib.Path, required=True, help="Path to catalog.db SQLite database")
    ap.add_argument("--out-dir", type=pathlib.Path, required=True, help="Output directory for artifacts & JSON")
    ap.add_argument("--report", type=pathlib.Path, required=True, help="Output Markdown report path")
    ap.add_argument("--fsbench", default=os.environ.get("FSBENCH_BIN", str(pathlib.Path(__file__).resolve().parent / "fsbench")),
                    help="Path to compiled fsbench binary (default: beside this script or $FSBENCH_BIN)")
    ap.add_argument("--vpair-stats", default=os.environ.get("VPAIR_STATS_BIN", ""),
                    help="Path to vpair_stats binary (for paired VS stats)")
    ap.add_argument("--hotset-json", type=pathlib.Path, default=None, help="Optional hotset comparison JSON")
    ap.add_argument("--lock-file", type=pathlib.Path, default=None, help="Optional run.lock path to guard against concurrent runs")
    ap.add_argument("--python", default=sys.executable, help="Python executable for dmsh_build.py")
    ap.add_argument("--n", type=int, default=2000)
    ap.add_argument("--seed", type=int, default=401)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--dry-run", action="store_true",
                    help="Verify sample, strata, and paths without touching lock or running compiles")
    args = ap.parse_args()

    ORIGIN_TREE = args.base_tree.resolve()
    WT_STACK = args.cand_tree.resolve()
    CATALOG_DB = args.catalog_db.resolve()
    PY_VENV = args.python
    FSBENCH = args.fsbench
    VPAIR_STATS = args.vpair_stats
    HOTSET_JSON = args.hotset_json.resolve() if args.hotset_json else None
    _load_romfs(WT_STACK if (WT_STACK / "dm/tools").exists() else ORIGIN_TREE)

    tid = args.title_id
    display = args.display or tid
    cfg = {
        "display": display,
        "title_id": tid,
        "hotset_name": args.hotset_name or display,
    }
    pkg_dir = args.pkg_dir.resolve()
    out_dir = args.out_dir.resolve()
    report_path = args.report.resolve()

    if not args.dry_run and args.lock_file:
        if args.lock_file.exists() and os.environ.get("RQ_LOCKED") != "1":
            print(
                f"ERROR: {args.lock_file} is active and RQ_LOCKED != 1. "
                "Queue this script instead of running directly.",
                file=sys.stderr,
            )
            sys.exit(2)

    base_info = read_tree_info(ORIGIN_TREE)
    tl_info = read_tree_info(WT_STACK)

    sample, sample_meta = build_stratified_sample(tid, n_total=args.n, seed=args.seed)
    keys = [x["key"] for x in sample]

    if args.dry_run:
        print(f"=== DRY RUN: {cfg['display']} ({tid}) ===")
        print(f"  main_base : {ORIGIN_TREE} ({base_info[0]}, chain={base_info[1]})")
        print(f"  cand      : {WT_STACK} ({tl_info[0]}, chain={tl_info[1]})")
        print(f"  pkg_dir   : {pkg_dir} (exists={pkg_dir.exists()}, bins={len(list(pkg_dir.glob('*.bin'))) if pkg_dir.exists() else 0})")
        print(f"  profile   : {ORIGIN_TREE / 'dm/games' / tid} (exists={(ORIGIN_TREE / 'dm/games' / tid).exists()})")
        print(f"  fsbench   : {FSBENCH} (exists={pathlib.Path(FSBENCH).exists()})")
        print(f"  vpair     : {VPAIR_STATS} (exists={bool(VPAIR_STATS) and pathlib.Path(VPAIR_STATS).exists()})")
        print(f"  out_dir   : {out_dir}")
        print(f"  report    : {report_path}")
        print(f"  pop_all   : {sum(sample_meta['pop_all_stages'].values()):,} {sample_meta['pop_all_stages']}")
        print(f"  pop_pvc   : {sample_meta['pop_ps_vs_cs']:,} | sm86_pvc={sample_meta['sm86_ps_vs_cs']:,} ({sample_meta['sm86_cov_pct']:.2f}%)")
        print(f"  strata    : {sample_meta['strata_mode']}")
        print(f"  sample    : {sample_meta['n_sample']:,} (seed={args.seed}, in_hot={sample_meta['n_in_hot']}/{sample_meta['hot_total_keys']})")
        for sk, info in sorted(sample_meta["strata"].items()):
            print(f"    {sk:14s}: pop={info['pop']:6d} -> sample={info['sample']:4d}")
        print("DRY RUN OK (0 Metal compiles).")
        return

    t0 = time.time()
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[sample] {cfg['display']} ({tid}): picked {len(sample)} shaders "
          f"(in_hot={sample_meta['n_in_hot']}, seed={args.seed}, mode={sample_meta['strata_mode']})", flush=True)

    decoded = populate_missing_sm86_from_pkg(sample, pkg_dir)
    if decoded:
        print(f"[sm86] Decoded {decoded} missing sm86_regs from {pkg_dir}", flush=True)

    base_img = translate_arm(ORIGIN_TREE, tid, pkg_dir, keys, out_dir / "base_src", "origin_main")
    tl_img = translate_arm(WT_STACK, tid, pkg_dir, keys, out_dir / "tl_src", "wt_stack")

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

    out_json = out_dir / "sample_results.json"
    payload = {
        "game": cfg["display"],
        "title_id": tid,
        "origin_main_commit": base_info[0],
        "origin_main_chain": base_info[1],
        "wt_stack_commit": tl_info[0],
        "wt_stack_chain": tl_info[1],
        "fc_common": FC_COMMON,
        "elapsed_s": round(elapsed, 1),
        "sample_meta": sample_meta,
        "results": results,
    }
    out_json.write_text(json.dumps(payload, indent=1), encoding="utf-8")
    print(f"[json] Wrote {out_json} ({out_json.stat().st_size/1024:.1f} KB)", flush=True)

    write_report(cfg, results, sample_meta, base_info, tl_info, tl_img, report_path, elapsed)
    print(f"[done] Total elapsed: {elapsed:.1f}s", flush=True)


if __name__ == "__main__":
    main()
