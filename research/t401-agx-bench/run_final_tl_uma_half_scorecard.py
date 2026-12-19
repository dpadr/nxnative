#!/usr/bin/env python3
"""T-401 Final 6-Arm Scorecard:
  1. main_base      (origin/main 08d4fc706)
  2. uma_base       (latest prod-phase2-uma 0122aea0a, Mode 1 + FC 237=1 on M2)
  3. TL             (origin/main + committed wt-stack 62bf2eaea, DMSH_HALF=0)
  4. TL + half      (TL + wt-stack/dmsh_half.py R12 on PS)
  5. TL + UMA       (0122aea0a UMA + wt-stack 62bf2eaea, DMSH_HALF=0)
  6. TL + half + UMA (TL + UMA + wt-stack/dmsh_half.py R12 on PS)

Games: OoT (0400486024DEC000), PRAGMATA (0400C76024710000)
Stages: PS (fsbench-t340 stats), VS (vpair_stats + matched dummy FS), CS (fsbench-t340 cstats)
Sign convention: negative % (-X.X%) = reduction / improvement vs main_base.
"""
from __future__ import annotations

import concurrent.futures
import glob
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

WORK = pathlib.Path("/Users/d/Games/OOT/0400486024DEC000-work")
T401 = WORK / "scratch/t401"
WT_STACK = T401 / "wt-stack"
UMA_TREE = WORK / "t349/prod-phase2-uma"
TESTPACKS = pathlib.Path("/Volumes/2TB/nxnative-external/testpacks")
PY314 = "/opt/homebrew/bin/python3.14"

FSBENCH = str(WORK / "t340/fsbench-t340")
FSBENCH_TYPEDFC = str(WORK / "t349/phase2-apples-to-apples/fsbench-e6f38d2b9-typedfc")
VPAIR_STATS = str(WORK / "scratch/t326/vpair_stats")

UMA_MSL_DIR = T401 / "rebased_uma_0122"
OUT_DIR = T401 / "out_final_uma"
OUT_JSON = OUT_DIR / "final_results.json"
REPORT_MD = WORK / "notes/T-401-final-tl-uma-half-scorecard.md"

# Import committed wt-stack passes directly
sys.path.insert(0, str(WT_STACK / "dm/gfx/tools"))
sys.path.insert(0, str(WT_STACK / "dm/tools"))
import dmsh_agx  # noqa: E402
import dmsh_loop  # noqa: E402
import dmsh_half  # noqa: E402
import dmsh_rewrite as wt_rewrite  # noqa: E402
import romfs  # noqa: E402

FC_COMMON = "216=1,218=1,219=1,222=1,223=1"
FC_UMA = "216=1,218=1,219=1,222=1,223=1,237=1"

ARMS = ["main_base", "uma_base", "TL", "TL_half", "TL_UMA", "TL_half_UMA"]
ARM_LABELS = {
    "main_base": "main_base",
    "uma_base": "uma_base",
    "TL": "TL",
    "TL_half": "TL + half",
    "TL_UMA": "TL + UMA",
    "TL_half_UMA": "TL + half + UMA",
}
GAMES = [
    ("OoT", "0400486024DEC000"),
    ("PRAGMATA", "0400C76024710000"),
]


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
    import hashlib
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


# ---------------- Load Hotset Manifests from Existing Rebased JSONs ----------------
def load_items() -> List[dict]:
    items: List[dict] = []

    # PS
    ps_d = json.loads((T401 / "out_rebased/rebased_results.json").read_text())
    for r in ps_d["results"]:
        if r["game"] in ("OoT", "PRAGMATA"):
            items.append({
                "stage": "ps",
                "game": r["game"],
                "title_id": r["title_id"],
                "key": r["key"],
                "ms_frame": float(r["ms_frame"]),
                "sm86_regs": int(r["sm86_regs"]),
                "f1_keep": r.get("f1_keep"),
                "tg_size": None,
                "extra": False,
                "main_msl": str(T401 / "rebased_main_msl" / r["game"] / f"{r['key']}.metal"),
            })
    ex = ps_d.get("extra_oot")
    if ex:
        items.append({
            "stage": "ps",
            "game": "OoT",
            "title_id": ex["title_id"],
            "key": ex["key"],
            "ms_frame": float(ex.get("ms_frame", 0.0)),
            "sm86_regs": int(ex["sm86_regs"]),
            "f1_keep": ex.get("f1_keep"),
            "tg_size": None,
            "extra": True,
            "main_msl": str(T401 / "rebased_main_msl" / "OoT" / f"{ex['key']}.metal"),
        })

    # VS
    vs_d = json.loads((T401 / "out_vs_rebased/vs_rebased_results.json").read_text())
    for r in vs_d["results"]:
        if r["game"] in ("OoT", "PRAGMATA"):
            items.append({
                "stage": "vs",
                "game": r["game"],
                "title_id": r["title_id"],
                "key": r["key"],
                "ms_frame": float(r["ms_frame"]),
                "sm86_regs": int(r["sm86_regs"]),
                "f1_keep": r.get("f1_keep"),
                "tg_size": None,
                "extra": False,
                "main_msl": str(T401 / "rebased_main_vs" / r["game"] / f"{r['key']}.metal"),
            })

    # Extra hero VS: OoT b1f06157308e3b22
    if not any(it["stage"] == "vs" and it["key"] == "b1f06157308e3b22" for it in items):
        items.append({
            "stage": "vs",
            "game": "OoT",
            "title_id": "0400486024DEC000",
            "key": "b1f06157308e3b22",
            "ms_frame": 0.0,
            "sm86_regs": 255,
            "f1_keep": 0,
            "tg_size": None,
            "extra": True,
            "main_msl": str(T401 / "rebased_main_vs/OoT/b1f06157308e3b22.metal"),
        })

    # CS
    cs_d = json.loads((T401 / "out_cs_rebased/cs_rebased_results.json").read_text())
    for r in cs_d["results"]:
        if r["game"] in ("OoT", "PRAGMATA"):
            items.append({
                "stage": "cs",
                "game": r["game"],
                "title_id": r["title_id"],
                "key": r["key"],
                "ms_frame": float(r["ms_frame"]),
                "sm86_regs": int(r["sm86_regs"]),
                "f1_keep": r.get("f1_keep"),
                "tg_size": r.get("tg_size"),
                "extra": False,
                "main_msl": str(T401 / "rebased_main_cs" / r["game"] / f"{r['key']}.metal"),
            })

    return items


# ---------------- Step 1: Translate OoT + PRAGMATA Hotsets via UMA (0122aea0a) ----------------
def translate_uma_hotsets(items: List[dict]) -> None:
    uma_build = UMA_TREE / "dm/gfx/tools/dmsh_build.py"
    by_game: Dict[Tuple[str, str], List[dict]] = defaultdict(list)
    for it in items:
        by_game[(it["game"], it["title_id"])].append(it)

    for (game, tid), gitems in by_game.items():
        gdir = UMA_MSL_DIR / game
        gdir.mkdir(parents=True, exist_ok=True)
        missing = sorted({it["key"] for it in gitems if not (gdir / f"{it['key']}.metal").exists()})
        if not missing:
            print(f"[UMA translate] {game}: all {len(gitems)} keys already cached in {gdir}", flush=True)
            continue
        pkg_dir = TESTPACKS / tid / "shaders/pkg"
        tmp_out = UMA_MSL_DIR / f"_tmp_{game}"
        imgs = sorted(tmp_out.glob("b-*.img")) if tmp_out.exists() else []
        t0 = time.time()
        if not imgs:
            if tmp_out.exists():
                shutil.rmtree(tmp_out)
            tmp_out.mkdir(parents=True, exist_ok=True)
            env = dict(
                os.environ,
                DM_GAME=tid,
                DM_GAMES_DIR=str(T401 / "origin_main_tree/dm/games"),
                DM_GAMES_FIRST="1",
                DMSH_SOURCE_ONLY="1",
                PYTHONPATH=str(UMA_TREE / "dm/gfx/tools"),
            )
            runner_code = (
                "import sys; "
                "p = sys.argv[1]; "
                "sys.argv = [p] + sys.argv[2:]; "
                "src = open(p).read().replace("
                "'return sorted(set(want) | {ps for vs in want for ps in pairs.get(vs, ()) if ps in locations}) if want else sorted(locations)', "
                "'return sorted(set(want)) if want else sorted(locations)'); "
                "exec(compile(src, p, 'exec'), {'__name__': '__main__', '__file__': p})"
            )
            cmd = [PY314, "-c", runner_code, str(uma_build), str(pkg_dir), str(tmp_out), *missing]
            print(f"[UMA translate] {game}: translating {len(missing)} keys via 0122aea0a...", flush=True)
            r = subprocess.run(cmd, env=env, capture_output=True, text=True)
            imgs = sorted(tmp_out.glob("b-*.img"))
            if not imgs:
                raise RuntimeError(f"UMA dmsh_build failed for {game} (rc={r.returncode}): {(r.stderr or r.stdout)[-400:]}")
        img_path = imgs[-1]
        copied = 0
        for k in missing:
            try:
                msl = romfs.open(f"{img_path}/{k}_b.metal").read()
                (gdir / f"{k}.metal").write_text(msl, encoding="utf-8")
                copied += 1
            except Exception:
                continue
        shutil.rmtree(tmp_out, ignore_errors=True)
        print(f"[UMA translate] {game}: extracted {copied}/{len(missing)} .metal in {time.time()-t0:.1f}s ({img_path.name})", flush=True)


# ---------------- Step 2: Apply Committed wt-stack (62bf2eaea) Transforms ----------------
_RE_UMA_MODE_VAL = re.compile(
    r'constant\s+uint\s+dm_uma_mode_val\s*=\s*is_function_constant_defined\(dm_uma_mode\)\s*\?\s*dm_uma_mode\s*:\s*0u\s*;'
)


def specialize_uma_mode1(src: str) -> str:
    return _RE_UMA_MODE_VAL.sub("constant uint dm_uma_mode_val = 1u;", src)


def apply_wt_stack(src: str, stage: str, f1_keep: Optional[int], tg_size: Optional[int], with_half: bool) -> str:
    s = dmsh_agx.bounds_spec_ssbo_cb(src)
    s = dmsh_agx.scalarize_dyn_cb(s)
    s = dmsh_agx.strip_nan_uv(s)
    s = dmsh_agx.strip_safe_ftz(s, f1_keep=f1_keep)
    if stage == "cs":
        s = dmsh_agx.exclude_cas_retry_lg(s)
        s = dmsh_agx.outline_dm_lg_trip(s)
        if isinstance(tg_size, list) and len(tg_size) == 3:
            s = wt_rewrite.max_threads(s, tg_size)
        elif isinstance(tg_size, int) and tg_size > 0:
            s = wt_rewrite.max_threads(s, [tg_size, 1, 1])
    if stage == "ps":
        s, _ = dmsh_loop.prune_guarded_join_phis(s)
        s, _ = dmsh_loop.sink_post_loop_defs(s)
        if with_half:
            s, _ = dmsh_half.narrow_loop_surviving_half(s, max_fanout=6)
    return s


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
    game = it["game"]
    key = it["key"]
    main_path = pathlib.Path(it["main_msl"])
    uma_path = UMA_MSL_DIR / game / f"{key}.metal"

    main_src = main_path.read_text() if main_path.exists() else None
    uma_src_raw = uma_path.read_text() if uma_path.exists() else None

    dummy_fs_lib = get_dummy_fs_lib(main_src, fs_cache_dir) if (stage == "vs" and main_src) else None

    arms_out: Dict[str, dict] = {}
    with tempfile.TemporaryDirectory(prefix=f"t401_{stage}_{key[:8]}_") as td:
        # 1. main_base
        if main_src is not None:
            ok, st, err = compile_and_score(main_src, stage, FC_COMMON, td, "main_base", dummy_fs_lib)
            arms_out["main_base"] = {"ok": ok, "stats": st, "err": err}
        else:
            arms_out["main_base"] = {"ok": False, "stats": {}, "err": "missing_main_msl"}

        # 2. uma_base
        if uma_src_raw is not None:
            uma_m1 = specialize_uma_mode1(uma_src_raw)
            ok, st, err = compile_and_score(uma_m1, stage, FC_UMA, td, "uma_base", dummy_fs_lib)
            arms_out["uma_base"] = {"ok": ok, "stats": st, "err": err}
        else:
            arms_out["uma_base"] = {"ok": False, "stats": {}, "err": "missing_uma_msl"}

        # 3. TL
        if main_src is not None:
            tl_src = apply_wt_stack(main_src, stage, it["f1_keep"], it["tg_size"], with_half=False)
            ok, st, err = compile_and_score(tl_src, stage, FC_COMMON, td, "TL", dummy_fs_lib)
            arms_out["TL"] = {"ok": ok, "stats": st, "err": err}
        else:
            arms_out["TL"] = {"ok": False, "stats": {}, "err": "missing_main_msl"}

        # 4. TL + half (on VS/CS, identical to TL)
        if stage == "ps" and main_src is not None:
            tlh_src = apply_wt_stack(main_src, stage, it["f1_keep"], it["tg_size"], with_half=True)
            if tlh_src == tl_src:
                arms_out["TL_half"] = dict(arms_out["TL"])
            else:
                ok, st, err = compile_and_score(tlh_src, stage, FC_COMMON, td, "TL_half", dummy_fs_lib)
                arms_out["TL_half"] = {"ok": ok, "stats": st, "err": err}
        else:
            arms_out["TL_half"] = dict(arms_out["TL"])

        # 5. TL + UMA
        if uma_src_raw is not None:
            uma_m1 = specialize_uma_mode1(uma_src_raw)
            tlu_src = apply_wt_stack(uma_m1, stage, it["f1_keep"], it["tg_size"], with_half=False)
            ok, st, err = compile_and_score(tlu_src, stage, FC_UMA, td, "TL_UMA", dummy_fs_lib)
            arms_out["TL_UMA"] = {"ok": ok, "stats": st, "err": err}
        else:
            arms_out["TL_UMA"] = {"ok": False, "stats": {}, "err": "missing_uma_msl"}

        # 6. TL + half + UMA (on VS/CS, identical to TL + UMA)
        if stage == "ps" and uma_src_raw is not None:
            uma_m1 = specialize_uma_mode1(uma_src_raw)
            tlhu_src = apply_wt_stack(uma_m1, stage, it["f1_keep"], it["tg_size"], with_half=True)
            if tlhu_src == tlu_src:
                arms_out["TL_half_UMA"] = dict(arms_out["TL_UMA"])
            else:
                ok, st, err = compile_and_score(tlhu_src, stage, FC_UMA, td, "TL_half_UMA", dummy_fs_lib)
                arms_out["TL_half_UMA"] = {"ok": ok, "stats": st, "err": err}
        else:
            arms_out["TL_half_UMA"] = dict(arms_out["TL_UMA"])

    res = dict(it)
    res["arms"] = arms_out
    res["has_uma_raw"] = bool(uma_src_raw and "dm_uma_mode_val" in uma_src_raw)
    return res


# ---------------- Parity Check: dm_uma_mode_val=1u vs typedfc 236=1 ----------------
def verify_uma_mode1_parity(items: List[dict]) -> str:
    # Pick first OoT PS or CS shader that has dm_uma_mode_val
    for it in items:
        if it["stage"] == "ps" and it["game"] == "OoT":
            p = UMA_MSL_DIR / it["game"] / f"{it['key']}.metal"
            if p.exists():
                src = p.read_text()
                if "dm_uma_mode_val" in src:
                    with tempfile.TemporaryDirectory(prefix="t401_parity_") as td:
                        # A: specialized literal 1u via fsbench-t340
                        ok1, st1, _ = compile_and_score(specialize_uma_mode1(src), "ps", FC_UMA, td, "lit", None)
                        # B: raw FC 236=1 via fsbench-e6f38d2b9-typedfc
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


# ---------------- Aggregation & Reporting (Exact Sign Convention: -X.X% = reduction) ----------------
def pct_delta(base: float, cur: float) -> str:
    if base <= 0:
        return "0.0%" if cur <= 0 else "+∞"
    d = 100.0 * (cur - base) / base
    if abs(d) < 0.05:
        return "0.0%"
    sign = "−" if d < 0 else "+"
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
    # Filter to non-extra rows where main_base succeeded (keep compile pass rate on all non-extra rows)
    base_rows = [r for r in rows if not r["extra"]]
    # Use common valid rows across all 6 arms for strict apples-to-apples, and report compile pass rate on all base_rows
    common = [r for r in base_rows if all(r["arms"][a]["ok"] for a in ARMS)]
    base_agg = agg_rows(common, "main_base")

    lines = [
        f"### {title} (N={len(base_rows)}, common ok={len(common)}, {base_agg['ms']:.2f} ms/f, SM86 w.regs={base_agg['w_sm86']:.1f}r)",
        "",
        "| Arm | w.regs (vs SM86) | Cliff-ms (Δ vs base) | >104r %ms | Real sp≥64B B / %ms (Δ B) | sp==32B %ms | w.Waits (Δ vs base) | Pass |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for a in ARMS:
        ag = agg_rows(common, a)
        pass_ok = sum(1 for r in base_rows if r["arms"][a]["ok"])
        d_sm = ag["w_regs"] - ag["w_sm86"]
        sm_s = f"{ag['w_regs']:.1f}r ({'+' if d_sm >= 0 else '−'}{abs(d_sm):.1f}r)"
        cl_s = f"{ag['cliff_ms']:.2f} ({pct_delta(base_agg['cliff_ms'], ag['cliff_ms'])})" if a != "main_base" else f"{ag['cliff_ms']:.2f} (base)"
        sp_s = (f"{ag['sp64_bytes']}B / {ag['sp64_pct']:.1f}% ({pct_delta(base_agg['sp64_bytes'], ag['sp64_bytes'])})"
                if a != "main_base" else f"{ag['sp64_bytes']}B / {ag['sp64_pct']:.1f}% (base)")
        wt_s = f"{ag['w_wait']:.1f} ({pct_delta(base_agg['w_wait'], ag['w_wait'])})" if a != "main_base" else f"{ag['w_wait']:.1f} (base)"
        lines.append(
            f"| **{ARM_LABELS[a]}** | {sm_s} | {cl_s} | {ag['gt104_pct']:.1f}% | {sp_s} | {ag['sp32_pct']:.1f}% | {wt_s} | {pass_ok}/{len(base_rows)} |"
        )
    lines.append("")
    return lines


def hero_row(results: List[dict], game: str, stage: str, key_prefix: str) -> List[str]:
    matches = [r for r in results if r["game"] == game and r["stage"] == stage and r["key"].startswith(key_prefix)]
    if not matches:
        return [f"- Hero `{game} {stage.upper()} {key_prefix}`: NOT FOUND"]
    r = matches[0]
    lines = [
        f"#### Hero: {game} `{r['key']}` ({stage.upper()}, SM86={r['sm86_regs']}r, weight={r['ms_frame']:.3f} ms/f, UMA_raw={r['has_uma_raw']})",
        "",
        "| Arm | regs | spill B | instr | waits | status |",
        "|---|---:|---:|---:|---:|---|",
    ]
    for a in ARMS:
        ar = r["arms"][a]
        if ar["ok"]:
            st = ar["stats"]
            lines.append(f"| **{ARM_LABELS[a]}** | {st['regs']}r | {st['spill']}B | {st['instr']} | {st['wait']} | ok |")
        else:
            lines.append(f"| **{ARM_LABELS[a]}** | — | — | — | — | FAIL: `{ar['err'][:60]}` |")
    lines.append("")
    return lines


def main() -> None:
    t0 = time.time()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    items = load_items()
    print(f"Loaded {len(items)} shaders across OoT + PRAGMATA (PS+VS+CS).", flush=True)

    # Step 1: Translate via latest UMA (0122aea0a)
    translate_uma_hotsets(items)

    # Parity check
    parity_note = verify_uma_mode1_parity(items)
    print(f"[Parity] {parity_note}", flush=True)

    # Step 2 & 3: Score all 6 arms in parallel
    fs_cache_dir = OUT_DIR / "dummy_fs_cache"
    fs_cache_dir.mkdir(parents=True, exist_ok=True)
    results: List[dict] = []
    done = 0
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
        futs = [ex.submit(score_one_shader, it, fs_cache_dir) for it in items]
        for fut in concurrent.futures.as_completed(futs):
            results.append(fut.result())
            done += 1
            if done % 50 == 0 or done == len(items):
                print(f"[Score] {done}/{len(items)} shaders done ({time.time()-t0:.1f}s)", flush=True)

    # Sort deterministically
    results.sort(key=lambda r: (r["game"], r["stage"], r["extra"], -r["ms_frame"], r["key"]))

    elapsed = time.time() - t0
    payload = {
        "origin_main_commit": "08d4fc706",
        "wt_stack_commit": "62bf2eaea",
        "wt_stack_chain": "0e337adf794d",
        "uma_commit": "0122aea0a",
        "uma_chain": "8af19ed23957",
        "fc_common": FC_COMMON,
        "fc_uma": FC_UMA,
        "uma_mode": 1,
        "parity_check": parity_note,
        "elapsed_s": round(elapsed, 2),
        "results": results,
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2))

    # Build report
    md: List[str] = [
        "# T-401 Final 6-Arm Scorecard: `origin/main` vs `UMA (0122aea0a)` vs `TL (62bf2eaea)` vs `TL + half` vs `TL + UMA` vs `TL + half + UMA`",
        "",
        f"- **Device:** Apple M2 (Air), offline `metal -std=metal3.2 -O1 -fpreserve-invariance -fwrapv -w` + `fsbench-t340` (`stats` PS / `cstats` CS) + `vpair_stats` (VS with matched dummy FS consuming all `[[user(locnN)]]`).",
        f"- **Commits:** `origin/main`=`08d4fc706` (`4107b75d96c9`), `wt-stack`=`62bf2eaea` (`0e337adf794d`), `prod-phase2-uma`=`0122aea0a` (`8af19ed23957`).",
        f"- **Function Constants:** non-UMA arms `FSBENCH_FC={FC_COMMON}`; UMA arms `FSBENCH_FC={FC_UMA}` + `dm_uma_mode_val=1u` (Mode 1, M2 active fast path; FC 237 `dm_lg_inline=1` is the M2 default in `0122aea0a` `nvn_mtl.m:19727`).",
        f"- **UMA Mode 1 Parity Check (`dm_uma_mode_val=1u` vs `fsbench-e6f38d2b9-typedfc` `236=1`):** `{parity_note}`.",
        f"- **Sign Convention:** `−X.X%` = reduction / improvement vs `main_base`; `+X.X%` = increase / regression.",
        f"- **Runtime:** {elapsed:.1f}s across {len(results)} shaders.",
        "",
        "## 1. Combined Summary (All 3 Stages: PS + VS + CS)",
        "",
    ]
    for game, _ in GAMES:
        grows = [r for r in results if r["game"] == game]
        md.extend(make_table(grows, f"{game} Combined (PS + VS + CS)"))
    md.extend(make_table(results, "OoT + PRAGMATA Pooled (PS + VS + CS)"))

    md.append("## 2. Per-Stage Breakdown (PS, VS, CS)")
    md.append("")
    for stage in ("ps", "vs", "cs"):
        for game, _ in GAMES:
            srows = [r for r in results if r["game"] == game and r["stage"] == stage]
            md.extend(make_table(srows, f"{game} {stage.upper()}"))

    md.append("## 3. Hero Shaders")
    md.append("")
    md.extend(hero_row(results, "OoT", "ps", "1e4d2630"))
    md.extend(hero_row(results, "OoT", "vs", "b1f06157"))

    # Note any compile failures
    fails = []
    for r in results:
        for a in ARMS:
            if not r["arms"][a]["ok"]:
                fails.append((r["game"], r["stage"], r["key"][:8], a, r["arms"][a]["err"]))
    md.append(f"## 4. Compile Failures ({len(fails)} total)")
    md.append("")
    if not fails:
        md.append("None — 100% compile & stats pass across all 6 arms.")
    else:
        for g, st, k, a, e in fails[:30]:
            md.append(f"- `{g} {st} {k} {a}`: `{e}`")
    md.append("")

    # Note wt-stack dmsh_build.py ordering finding
    md.extend([
        "## 5. Implementation Note on `wt-stack` (`62bf2eaea`) `dmsh_build.py` Pass Ordering",
        "",
        "- In this offline scorecard, committed `dmsh_agx` / `dmsh_loop` / `dmsh_half` / `wt_rewrite.max_threads` were applied to post-`dmsh_build` `.metal` outputs (where `dm_sb_fits_on` and `dm_lg_go`/`dm_lg_cap` are already present).",
        "- **Important audit note:** In `wt-stack` commit `62bf2eaea` (`dm/gfx/tools/dmsh_build.py`), `dmsh_agx.bounds_spec_ssbo_cb` (line 981) runs **before** `dmsh_rewrite.sb_fits` (line 1005), and `dmsh_agx.exclude_cas_retry_lg` / `outline_dm_lg_trip` (lines 986–987) run **before** `dmsh_rewrite.compute_loops` (line 1035). In a live `dmsh_build.py` run, those two hooks (`dm_sb_fits_on` high-SSBO gate and CS-1/CS-2) will be no-ops unless moved after `sb_fits` and `compute_loops` respectively!",
        "",
    ])

    REPORT_MD.write_text("\n".join(md))
    print(f"Wrote {REPORT_MD} and {OUT_JSON} in {elapsed:.1f}s.", flush=True)


if __name__ == "__main__":
    main()
