#!/usr/bin/env python3
"""T-401 MKW (0400C3F00006E000) Offline Hotset Matrix Scorecard:
  1. main_base  (origin/main 08d4fc706)
  2. TL         (wt-stack 15988eabf, DMSH_HALF=0)
  3. TL + half  (wt-stack 15988eabf, DMSH_HALF=1 on PS; identical to TL on VS/CS)
  4. TL + UMA   (wt-tl-uma 762537091, Mode 1 + FC 237=1 on M2, DMSH_HALF=0)

Hotset: catalog.db gpuprof-t404 (647 hot shaders: 328 PS, 238 VS, 81 CS; 38.57 ms/f).
Stages: PS (fsbench-t340 stats), VS (vpair_stats + matched dummy FS), CS (fsbench-t340 cstats).
Sign convention: negative % (-X.X%) = reduction / improvement vs main_base.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import glob
import hashlib
import json
import os
import pathlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from typing import Dict, List, Optional, Tuple

WORK = pathlib.Path("/Users/d/Games/OOT/0400486024DEC000-work")
T401 = WORK / "scratch/t401"
ORIGIN_TREE = T401 / "origin_main_tree"
WT_STACK = T401 / "wt-stack"
WT_TL_UMA = T401 / "wt-tl-uma"

CATALOG_DB = pathlib.Path("/Volumes/2TB/nxnative-external/testpacks/catalog.db")
MKW_BUILD = pathlib.Path("/Volumes/2TB/nxnative-external/MKW/0400C3F00006E000_build")
MKW_PKG = MKW_BUILD / "shader/pkg"
MKW_TABLES = MKW_BUILD / "shader/tables"
TID = "0400C3F00006E000"
SCENE = "gpuprof-t404"

PY314 = "/opt/homebrew/bin/python3.14"
FSBENCH = str(WORK / "t340/fsbench-t340")
FSBENCH_TYPEDFC = str(WORK / "t349/phase2-apples-to-apples/fsbench-e6f38d2b9-typedfc")
VPAIR_STATS = str(WORK / "scratch/t326/vpair_stats")

OUT_DIR = T401 / "out_mkw_scorecard"
MSL_CACHE_DIR = OUT_DIR / "msl"
PROFILE_DIR = OUT_DIR / "profile"
OUT_JSON = OUT_DIR / "mkw_results.json"
REPORT_MD = WORK / "notes/T-401-mkw-scorecard.md"

sys.path.insert(0, str(WT_STACK / "dm/tools"))
import romfs  # noqa: E402

FC_COMMON = "216=1,218=1,219=1,222=1,223=1"
FC_UMA = "216=1,218=1,219=1,222=1,223=1,237=1"

ARMS = ["main_base", "TL", "TL_half", "TL_UMA"]
ARM_LABELS = {
    "main_base": "main_base",
    "TL": "TL",
    "TL_half": "TL + half",
    "TL_UMA": "TL + UMA",
}
STAGE_MAP = {"pixel": "ps", "vertex": "vs", "compute": "cs"}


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


def find_metal_tools() -> Tuple[List[str], List[str]]:
    matches = sorted(glob.glob(
        "/var/run/com.apple.security.cryptexd/mnt/com.apple.MobileAsset.MetalToolchain-*/Metal.xctoolchain/usr/bin/metal"
    ))
    if matches:
        m = matches[-1]
        return [m], [str(pathlib.Path(m).with_name("metallib"))]
    return ["xcrun", "-sdk", "macosx", "metal"], ["xcrun", "-sdk", "macosx", "metallib"]


METAL_CMD, METALLIB_CMD = find_metal_tools()


# ---------------- Dummy FS for VS (prevents varying dead-stripping) ----------------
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


# ---------------- Load MKW Hotset from catalog.db ----------------
def load_mkw_items() -> List[dict]:
    con = sqlite3.connect(str(CATALOG_DB))
    rows = con.execute("""
        SELECT h.key, s.stage, h.ms_frame, h.share, h.rank, s.sm86_regs, s.insts, s.lmem_ops
        FROM hot h
        JOIN sm86 s ON s.title_id = h.title_id AND s.key = h.key
        WHERE h.title_id = ? AND h.scene = ?
        ORDER BY h.ms_frame DESC
    """, (TID, SCENE)).fetchall()
    con.close()
    items: List[dict] = []
    for key, stg, ms_frame, share, rank, sm86_regs, insts, lmem_ops in rows:
        st = STAGE_MAP.get(stg)
        if not st:
            continue
        items.append({
            "game": "MKW",
            "title_id": TID,
            "scene": SCENE,
            "stage": st,
            "key": key,
            "ms_frame": float(ms_frame),
            "share": float(share),
            "rank": int(rank),
            "sm86_regs": int(sm86_regs),
            "sm86_insts": int(insts),
            "sm86_lmem": int(lmem_ops),
        })
    return items


def prepare_profile_dir() -> pathlib.Path:
    """Assemble a clean DM_GAMES_DIR with game.tsv + MKW v917504 shader tables (no placeholder files)."""
    gdir = PROFILE_DIR / TID
    gdir.mkdir(parents=True, exist_ok=True)
    src_game = ORIGIN_TREE / "dm/games" / TID / "game.tsv"
    dst_game = gdir / "game.tsv"
    shutil.copy2(src_game, dst_game)
    for tbl in ("shader_map.tsv", "shader_facts.tsv", "shader_pairs.tsv", "pso_pairs.tsv"):
        src = MKW_TABLES / tbl
        dst = gdir / tbl
        if src.exists():
            if dst.is_symlink() or dst.exists():
                dst.unlink()
            dst.symlink_to(src)
    return PROFILE_DIR


def translate_arm_hotset(arm: str, tree: pathlib.Path, keys: List[str], games_dir: pathlib.Path, extra_env: Dict[str, str]) -> pathlib.Path:
    """Translate requested keys with dmsh_build.py (DMSH_SOURCE_ONLY=1) and extract .metal files."""
    arm_dir = MSL_CACHE_DIR / arm
    arm_dir.mkdir(parents=True, exist_ok=True)
    missing = sorted({k for k in keys if not (arm_dir / f"{k}.metal").exists()})
    if not missing:
        print(f"[Translate:{arm}] all {len(keys)} keys already cached in {arm_dir}", flush=True)
        return arm_dir

    build_py = tree / "dm/gfx/tools/dmsh_build.py"
    tmp_out = MSL_CACHE_DIR / f"_tmp_{arm}"
    if tmp_out.exists():
        shutil.rmtree(tmp_out)
    tmp_out.mkdir(parents=True, exist_ok=True)

    env = dict(
        os.environ,
        DM_GAME=TID,
        DM_GAMES_DIR=str(games_dir),
        DM_GAMES_FIRST="1",
        DMSH_SOURCE_ONLY="1",
        PYTHONPATH=str(tree / "dm/gfx/tools"),
        **extra_env,
    )
    # Prevent dmsh_build.py from expanding VS keys to all paired PS keys
    runner_code = (
        "import sys; "
        "p = sys.argv[1]; "
        "sys.argv = [p] + sys.argv[2:]; "
        "src = open(p).read().replace("
        "'return sorted(set(want) | {ps for vs in want for ps in pairs.get(vs, ()) if ps in locations}) if want else sorted(locations)', "
        "'return sorted(set(want)) if want else sorted(locations)'); "
        "exec(compile(src, p, 'exec'), {'__name__': '__main__', '__file__': p})"
    )
    cmd = [PY314, "-c", runner_code, str(build_py), str(MKW_PKG), str(tmp_out), *missing]
    t0 = time.time()
    print(f"[Translate:{arm}] translating {len(missing)} keys via {tree.name}...", flush=True)
    r = subprocess.run(cmd, env=env, capture_output=True, text=True)
    imgs = sorted(tmp_out.glob("b-*.img"))
    if not imgs:
        raise RuntimeError(f"dmsh_build failed for {arm} (rc={r.returncode}): {(r.stderr or r.stdout)[-500:]}")
    img_path = imgs[-1]
    copied = 0
    for k in missing:
        try:
            msl = romfs.open(f"{img_path}/{k}_b.metal").read()
            (arm_dir / f"{k}.metal").write_text(msl, encoding="utf-8")
            copied += 1
        except Exception:
            continue
    shutil.rmtree(tmp_out, ignore_errors=True)
    print(f"[Translate:{arm}] extracted {copied}/{len(missing)} .metal in {time.time()-t0:.1f}s ({img_path.name})", flush=True)
    return arm_dir


_RE_UMA_MODE_VAL = re.compile(
    r'constant\s+uint\s+dm_uma_mode_val\s*=\s*is_function_constant_defined\(dm_uma_mode\)\s*\?\s*dm_uma_mode\s*:\s*0u\s*;'
)


def specialize_uma_mode1(src: str) -> str:
    return _RE_UMA_MODE_VAL.sub("constant uint dm_uma_mode_val = 1u;", src)


# ---------------- Compile & Score ----------------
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


def compile_and_score(src: str, stage: str, fc: str, td: str, tag: str, dummy_fs_lib: Optional[str]) -> Tuple[bool, dict, str]:
    msl_p = os.path.join(td, f"{tag}.metal")
    air_p = os.path.join(td, f"{tag}.air")
    lib_p = os.path.join(td, f"{tag}.metallib")
    with open(msl_p, "w") as f:
        f.write(src)
    r1 = subprocess.run([*METAL_CMD, "-std=metal3.2", "-O1", "-fpreserve-invariance", "-fwrapv", "-w", "-c", msl_p, "-o", air_p],
                        capture_output=True, text=True)
    if r1.returncode != 0:
        return False, {}, f"metal_err: {(r1.stderr or r1.stdout).strip()[:180]}"
    r2 = subprocess.run([*METALLIB_CMD, air_p, "-o", lib_p],
                        capture_output=True, text=True)
    if r2.returncode != 0:
        return False, {}, f"metallib_err: {(r2.stderr or r2.stdout).strip()[:180]}"

    env = dict(os.environ, FSBENCH_FC=fc)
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


def score_one_shader(it: dict, fs_cache_dir: pathlib.Path) -> dict:
    stage = it["stage"]
    key = it["key"]

    def read_arm(arm: str) -> Optional[str]:
        p = MSL_CACHE_DIR / arm / f"{key}.metal"
        return p.read_text() if p.exists() else None

    main_src = read_arm("main_base")
    tl_src = read_arm("TL")
    tlh_src = read_arm("TL_half") if stage == "ps" else tl_src
    tlu_raw = read_arm("TL_UMA")

    dummy_fs_lib = get_dummy_fs_lib(main_src, fs_cache_dir) if (stage == "vs" and main_src) else None

    arms_out: Dict[str, dict] = {}
    with tempfile.TemporaryDirectory(prefix=f"t401_mkw_{stage}_{key[:8]}_") as td:
        # 1. main_base
        if main_src is not None:
            ok, st, err = compile_and_score(main_src, stage, FC_COMMON, td, "main_base", dummy_fs_lib)
            arms_out["main_base"] = {"ok": ok, "stats": st, "err": err}
        else:
            arms_out["main_base"] = {"ok": False, "stats": {}, "err": "missing_main_msl"}

        # 2. TL
        if tl_src is not None:
            if tl_src == main_src:
                arms_out["TL"] = dict(arms_out["main_base"])
            else:
                ok, st, err = compile_and_score(tl_src, stage, FC_COMMON, td, "TL", dummy_fs_lib)
                arms_out["TL"] = {"ok": ok, "stats": st, "err": err}
        else:
            arms_out["TL"] = {"ok": False, "stats": {}, "err": "missing_tl_msl"}

        # 3. TL + half
        if stage == "ps" and tlh_src is not None:
            if tlh_src == tl_src:
                arms_out["TL_half"] = dict(arms_out["TL"])
            else:
                ok, st, err = compile_and_score(tlh_src, stage, FC_COMMON, td, "TL_half", dummy_fs_lib)
                arms_out["TL_half"] = {"ok": ok, "stats": st, "err": err}
        else:
            arms_out["TL_half"] = dict(arms_out["TL"])

        # 4. TL + UMA
        if tlu_raw is not None:
            tlu_src = specialize_uma_mode1(tlu_raw)
            ok, st, err = compile_and_score(tlu_src, stage, FC_UMA, td, "TL_UMA", dummy_fs_lib)
            arms_out["TL_UMA"] = {"ok": ok, "stats": st, "err": err}
        else:
            arms_out["TL_UMA"] = {"ok": False, "stats": {}, "err": "missing_tlu_msl"}

    res = dict(it)
    res["arms"] = arms_out
    res["has_uma_raw"] = bool(tlu_raw and "dm_uma_mode_val" in tlu_raw)
    return res


def verify_uma_mode1_parity(items: List[dict]) -> str:
    for it in items:
        if it["stage"] == "ps":
            p = MSL_CACHE_DIR / "TL_UMA" / f"{it['key']}.metal"
            if p.exists():
                src = p.read_text()
                if "dm_uma_mode_val" in src:
                    with tempfile.TemporaryDirectory(prefix="t401_mkw_parity_") as td:
                        ok1, st1, _ = compile_and_score(specialize_uma_mode1(src), "ps", FC_UMA, td, "lit", None)
                        msl_p = os.path.join(td, "fc.metal")
                        air_p = os.path.join(td, "fc.air")
                        lib_p = os.path.join(td, "fc.metallib")
                        open(msl_p, "w").write(src)
                        subprocess.run([*METAL_CMD, "-std=metal3.2", "-O1", "-fpreserve-invariance", "-fwrapv", "-w", "-c", msl_p, "-o", air_p], check=True, capture_output=True)
                        subprocess.run([*METALLIB_CMD, air_p, "-o", lib_p], check=True, capture_output=True)
                        env = dict(os.environ, FSBENCH_FC=FC_UMA + ",236=1")
                        r = subprocess.run([FSBENCH_TYPEDFC, "stats", lib_p], env=env, capture_output=True, text=True)
                        st2 = parse_stats((r.stdout or "") + "\n" + (r.stderr or ""), "ps")
                        match = (ok1 and st2 is not None and st1["regs"] == st2["regs"] and st1["spill"] == st2["spill"] and st1["instr"] == st2["instr"])
                        return (f"key={it['key'][:8]} lit1u=({st1.get('regs')}r/{st1.get('spill')}B/{st1.get('instr')}i) "
                                f"vs typedfc_236=1=({st2.get('regs') if st2 else None}r/{st2.get('spill') if st2 else None}B/{st2.get('instr') if st2 else None}i) "
                                f"match={match}")
    return "no_uma_ps_found"


# ---------------- Aggregation & Reporting (-X.X% = reduction/improvement) ----------------
def pct_delta(base: float, cur: float) -> str:
    if base <= 0:
        return "0.0%" if cur <= 0 else "+inf"
    d = 100.0 * (cur - base) / base
    if abs(d) < 0.05:
        return "0.0%"
    sign = "-" if d < 0 else "+"
    return f"{sign}{abs(d):.1f}%"


def agg_rows(rows: List[dict], arm: str) -> dict:
    ok_rows = [r for r in rows if r["arms"][arm]["ok"]]
    w_tot = sum(r["ms_frame"] for r in ok_rows) or 1e-9
    cliff_ms = 0.0
    gt104_ms = 0.0
    sp64_ms = 0.0
    sp64_bytes = 0
    sp64_cnt = 0
    sp32_ms = 0.0
    w_wait = 0.0
    w_regs = 0.0
    w_sm86 = 0.0
    for r in ok_rows:
        w = r["ms_frame"]
        sm_r = r["sm86_regs"]
        st = r["arms"][arm]["stats"]
        agx_r = st["regs"]
        pos_d = max(0, reg_tier(agx_r) - reg_tier(sm_r))
        cliff_ms += w * pos_d
        if agx_r > 104:
            gt104_ms += w
        sp = st["spill"]
        if sp >= 64:
            sp64_ms += w
            sp64_bytes += sp
            sp64_cnt += 1
        elif sp == 32:
            sp32_ms += w
        w_wait += w * st["wait"]
        w_regs += w * agx_r
        w_sm86 += w * sm_r
    return {
        "n_ok": len(ok_rows),
        "n_tot": len(rows),
        "ms": w_tot,
        "w_sm86": w_sm86 / w_tot,
        "w_regs": w_regs / w_tot,
        "cliff_ms": cliff_ms,
        "gt104_pct": 100.0 * gt104_ms / w_tot,
        "sp64_ms": sp64_ms,
        "sp64_pct": 100.0 * sp64_ms / w_tot,
        "sp64_bytes": sp64_bytes,
        "sp64_cnt": sp64_cnt,
        "sp32_pct": 100.0 * sp32_ms / w_tot,
        "w_wait": w_wait / w_tot,
    }


def make_table(rows: List[dict], title: str) -> List[str]:
    common = [r for r in rows if all(r["arms"][a]["ok"] for a in ARMS)]
    base_agg = agg_rows(common, "main_base")
    lines = [
        f"### {title} (N={len(rows)}, common ok={len(common)}, {base_agg['ms']:.2f} ms/f, SM86 w.regs={base_agg['w_sm86']:.1f}r)",
        "",
        "| Arm | w.regs (vs SM86) | Cliff-ms (d vs base) | >104r %ms | Real sp>=64B B / %ms (d B) | sp==32B %ms | w.Waits (d vs base) | Pass |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for a in ARMS:
        ag = agg_rows(common, a)
        pass_ok = sum(1 for r in rows if r["arms"][a]["ok"])
        d_sm = ag["w_regs"] - ag["w_sm86"]
        sm_s = f"{ag['w_regs']:.1f}r ({'+' if d_sm >= 0 else '-'}{abs(d_sm):.1f}r)"
        cl_s = f"{ag['cliff_ms']:.2f} ({pct_delta(base_agg['cliff_ms'], ag['cliff_ms'])})" if a != "main_base" else f"{ag['cliff_ms']:.2f} (base)"
        sp_s = (f"{ag['sp64_bytes']}B / {ag['sp64_pct']:.1f}% ({pct_delta(base_agg['sp64_bytes'], ag['sp64_bytes'])})"
                if a != "main_base" else f"{ag['sp64_bytes']}B / {ag['sp64_pct']:.1f}% (base)")
        wt_s = f"{ag['w_wait']:.1f} ({pct_delta(base_agg['w_wait'], ag['w_wait'])})" if a != "main_base" else f"{ag['w_wait']:.1f} (base)"
        lines.append(
            f"| **{ARM_LABELS[a]}** | {sm_s} | {cl_s} | {ag['gt104_pct']:.1f}% | {sp_s} | {ag['sp32_pct']:.1f}% | {wt_s} | {pass_ok}/{len(rows)} |"
        )
    lines.append("")
    return lines


def top_movers_table(rows: List[dict], arm: str, top_n: int = 15) -> List[str]:
    scored = []
    for r in rows:
        b = r["arms"]["main_base"]
        c = r["arms"][arm]
        if not (b["ok"] and c["ok"]):
            continue
        dr = c["stats"]["regs"] - b["stats"]["regs"]
        ds = c["stats"]["spill"] - b["stats"]["spill"]
        dw = c["stats"]["wait"] - b["stats"]["wait"]
        if dr != 0 or ds != 0:
            scored.append((r["ms_frame"], r, b["stats"], c["stats"], dr, ds, dw))
    scored.sort(key=lambda x: (-x[0], x[4]))
    lines = [
        f"### Top Hot Shaders Changed in `{ARM_LABELS[arm]}` vs `main_base` (showing up to {top_n} of {len(scored)} changed)",
        "",
        "| Key | Stage | ms/f | SM86 | base (r/sp/w) | arm (r/sp/w) | d_regs | d_spill |",
        "|---|---|---:|---:|---|---|---:|---:|",
    ]
    for ms, r, bs, cs, dr, ds, _ in scored[:top_n]:
        lines.append(
            f"| `{r['key'][:12]}` | {r['stage'].upper()} | {ms:.3f} | {r['sm86_regs']}r | "
            f"{bs['regs']}r/{bs['spill']}B/{bs['wait']}w | {cs['regs']}r/{cs['spill']}B/{cs['wait']}w | "
            f"{dr:+d}r | {ds:+d}B |"
        )
    lines.append("")
    return lines


def main() -> None:
    ap = argparse.ArgumentParser(description="T-401 MKW offline hotset matrix scorecard")
    ap.add_argument("--dry-run", action="store_true", help="Validate inputs/paths only (ZERO compiles, run.lock untouched)")
    ap.add_argument("--workers", type=int, default=8, help="Parallel compile workers")
    args = ap.parse_args()

    items = load_mkw_items()
    by_stage = {st: [it for it in items if it["stage"] == st] for st in ("ps", "vs", "cs")}
    print(
        f"[MKW] Loaded {len(items)} hot shaders ({SCENE}): "
        + ", ".join(f"{st.upper()}={len(by_stage[st])} ({sum(x['ms_frame'] for x in by_stage[st]):.2f} ms/f)" for st in ("ps", "vs", "cs")),
        flush=True,
    )

    # Validate paths
    checks = [
        ("catalog.db", CATALOG_DB),
        ("MKW pkg", MKW_PKG),
        ("MKW tables", MKW_TABLES / "shader_map.tsv"),
        ("origin_main_tree", ORIGIN_TREE / "dm/gfx/tools/dmsh_build.py"),
        ("wt-stack", WT_STACK / "dm/gfx/tools/dmsh_build.py"),
        ("wt-tl-uma", WT_TL_UMA / "dm/gfx/tools/dmsh_build.py"),
        ("fsbench", pathlib.Path(FSBENCH)),
        ("vpair_stats", pathlib.Path(VPAIR_STATS)),
    ]
    missing_paths = [(lbl, p) for lbl, p in checks if not p.exists()]
    if missing_paths:
        for lbl, p in missing_paths:
            print(f"[ERROR] missing {lbl}: {p}", file=sys.stderr)
        sys.exit(2)

    if args.dry_run:
        t_keys = {
            tok
            for l in (MKW_TABLES / "shader_map.tsv").read_text().splitlines()
            if l and not l.startswith("#")
            for tok in l.split("\t")
        }
        covered = sum(1 for it in items if it["key"] in t_keys)
        print(f"[DRY-RUN] All 8 required paths verified. shader_map coverage: {covered}/{len(items)}.", flush=True)
        print(f"[DRY-RUN] Metal tools: {METAL_CMD[0]} | {METALLIB_CMD[0]}", flush=True)
        print(f"[DRY-RUN] Arms: {ARMS} | FC_COMMON={FC_COMMON} | FC_UMA={FC_UMA}", flush=True)
        print(f"[DRY-RUN] Out JSON: {OUT_JSON} | Report: {REPORT_MD}", flush=True)
        print("[DRY-RUN] OK (0 Metal compiles, run.lock untouched).", flush=True)
        return

    # Respect run.lock unless running under rq.sh (RQ_LOCKED=1)
    if (WORK / "run.lock").exists() and os.environ.get("RQ_LOCKED") != "1":
        sys.exit("REFUSED: run.lock is active and RQ_LOCKED != 1. Queue this job via rq.sh.")

    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    games_dir = prepare_profile_dir()

    all_keys = [it["key"] for it in items]
    ps_keys = [it["key"] for it in by_stage["ps"]]

    # Step 1: Translate all 4 arms from MKW pkg (DMSH_SOURCE_ONLY=1)
    translate_arm_hotset("main_base", ORIGIN_TREE, all_keys, games_dir, {})
    translate_arm_hotset("TL", WT_STACK, all_keys, games_dir, {"DMSH_HALF": "0"})
    translate_arm_hotset("TL_half", WT_STACK, ps_keys, games_dir, {"DMSH_HALF": "1"})
    translate_arm_hotset("TL_UMA", WT_TL_UMA, all_keys, games_dir, {"DMSH_HALF": "0"})

    # Parity check for UMA Mode 1
    parity_note = verify_uma_mode1_parity(items)
    print(f"[Parity] {parity_note}", flush=True)

    # Step 2: Compile & score all shaders in parallel
    fs_cache_dir = OUT_DIR / "dummy_fs_cache"
    fs_cache_dir.mkdir(parents=True, exist_ok=True)
    results: List[dict] = []
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        futs = [ex.submit(score_one_shader, it, fs_cache_dir) for it in items]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())
            done += 1
            if done % 50 == 0 or done == len(items):
                print(f"[Score] {done}/{len(items)} shaders done ({time.time()-t0:.1f}s)", flush=True)

    results.sort(key=lambda r: (r["stage"], -r["ms_frame"], r["key"]))
    elapsed = time.time() - t0

    payload = {
        "game": "MKW",
        "title_id": TID,
        "scene": SCENE,
        "origin_main_commit": "08d4fc706",
        "wt_stack_commit": "15988eabf",
        "wt_tl_uma_commit": "762537091",
        "fc_common": FC_COMMON,
        "fc_uma": FC_UMA,
        "uma_mode": 1,
        "parity_check": parity_note,
        "elapsed_s": round(elapsed, 2),
        "results": results,
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2))

    md: List[str] = [
        "# T-401 MKW (`0400C3F00006E000`) Offline Hotset Scorecard: `main_base` vs `TL` vs `TL + half` vs `TL + UMA`",
        "",
        f"- **Device:** Apple M2 (Air), offline `metal -std=metal3.2 -O1 -fpreserve-invariance -fwrapv -w` + `fsbench-t340` (`stats` PS / `cstats` CS) + `vpair_stats` (VS with matched dummy FS consuming all `[[user(locnN)]]`).",
        f"- **Hotset:** `catalog.db` `{SCENE}` (1,654 frames; {len(results)} hot shaders: {len(by_stage['ps'])} PS / {len(by_stage['vs'])} VS / {len(by_stage['cs'])} CS; {sum(x['ms_frame'] for x in results):.2f} ms/f total).",
        "- **Commits:** `main_base`=`08d4fc706`, `TL`=`15988eabf` (`DMSH_HALF=0`), `TL + half`=`15988eabf` (`DMSH_HALF=1` on PS), `TL + UMA`=`762537091` (`DMSH_HALF=0`, Mode 1).",
        f"- **Function Constants:** non-UMA arms `FSBENCH_FC={FC_COMMON}`; `TL + UMA` `FSBENCH_FC={FC_UMA}` + `dm_uma_mode_val=1u`.",
        f"- **UMA Mode 1 Parity Check (`dm_uma_mode_val=1u` vs `typedfc 236=1`):** `{parity_note}`.",
        "- **Sign Convention:** `-X.X%` = reduction / improvement vs `main_base`; `+X.X%` = increase / regression.",
        f"- **Runtime:** {elapsed:.1f}s across {len(results)} shaders.",
        "",
        "## 1. Combined Summary (All 3 Stages: PS + VS + CS)",
        "",
    ]
    md.extend(make_table(results, "MKW Combined (PS + VS + CS)"))

    md.append("## 2. Per-Stage Breakdown (PS, VS, CS)")
    md.append("")
    for st in ("ps", "vs", "cs"):
        srows = [r for r in results if r["stage"] == st]
        md.extend(make_table(srows, f"MKW {st.upper()}"))

    md.append("## 3. Top Changed Hot Shaders")
    md.append("")
    md.extend(top_movers_table(results, "TL", top_n=15))
    md.extend(top_movers_table(results, "TL_half", top_n=15))
    md.extend(top_movers_table(results, "TL_UMA", top_n=15))

    fails = []
    for r in results:
        for a in ARMS:
            if not r["arms"][a]["ok"]:
                fails.append((r["stage"], r["key"][:8], a, r["arms"][a]["err"]))
    md.append(f"## 4. Compile Failures ({len(fails)} total)")
    md.append("")
    if not fails:
        md.append("None — 100% compile & stats pass across all 4 arms.")
    else:
        for st, k, a, e in fails[:30]:
            md.append(f"- `{st} {k} {a}`: `{e}`")
    md.append("")

    REPORT_MD.write_text("\n".join(md))
    print(f"Wrote {REPORT_MD} and {OUT_JSON} in {elapsed:.1f}s.", flush=True)


if __name__ == "__main__":
    main()
