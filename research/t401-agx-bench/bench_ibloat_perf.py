#!/usr/bin/env python3
"""
T-401 Phase 5B: M2 GPU perf benchmark of `dmsh_ibloat.py` via fsbench-t340.

Arms:
  - A0_tl_fp32         : exact FP32 stack (wt-stack/dm/gfx/tools/dmsh_agx.py)
  - A3_tl_ibloat       : A0 + bit-exact dmsh_ibloat.py (IB-1/2/3/4, allow_non_exact=False)
  - A4_tl_ibloat_half  : A3 + dmsh_half.py narrow_loop_surviving_half

Reports per scene:
  IB-* rule hit counts, regs, thr, spill, f32/f16 instr, GPU net ms, PSNR, max_lsb, NaN.

Usage:
  python3 bench_ibloat_perf.py [--rounds 40] [--scenes-dir <dir>]
      [--arms A0_tl_fp32,A3_tl_ibloat,A4_tl_ibloat_half]
      [--out <dir>] [--allow-non-exact] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Callable, Dict, List, Tuple

WORK = Path("/Users/d/Games/OOT/0400486024DEC000-work")
T401 = WORK / "scratch" / "t401"
WT_TOOLS = T401 / "wt-stack" / "dm" / "gfx" / "tools"
FSBENCH = WORK / "t340" / "fsbench-t340"
FSBENCH_FC = "216=1,218=1,219=1,222=1,223=1"
DEFAULT_OUT = T401 / "phase5_ibloat_perf" / "out"

sys.path.insert(0, str(WT_TOOLS))
sys.path.insert(0, str(T401))
import dmsh_agx  # type: ignore
import dmsh_half  # type: ignore
import dmsh_ibloat  # type: ignore

# 8 diverse full-res (1440x810) OoT PS scenes from t279/bench/full/
DEFAULT_SCENES = [
    ("2a712d1a62f11442", "heavy_occ", WORK / "t279/bench/full/dodongo/2a712d1a/scene.json"),
    ("cc3006f9723813e9", "heavy_mat", WORK / "t279/bench/full/kokiri/cc3006f9/scene.json"),
    ("c83ad4f4522cfc21", "high_tex",  WORK / "t279/bench/full/zora/c83ad4f4/scene.json"),
    ("e6a4db77aa3a9b15", "high_tex",  WORK / "t279/bench/full/zora/e6a4db77/scene.json"),
    ("1e4d2630d24846d0", "hot_canon", WORK / "t279/bench/full/dodongo/1e4d2630/scene.json"),
    ("185d371b6c9475b2", "med_heavy", WORK / "t279/bench/full/kokiri/185d371b/scene.json"),
    ("bd75f2962d28d424", "light_tex", WORK / "t279/bench/full/kokiri/bd75f296/scene.json"),
    ("5684f5e658eda176", "alu_light", WORK / "t279/bench/full/dodongo/5684f5e6/scene.json"),
]

# Cross-game representative MSLs shown in --dry-run summary
CROSS_GAME_REPS = [
    ("PRAGMATA_PS_a97066b9b7a8942a", T401 / "rebased_uma_0122/PRAGMATA/a97066b9b7a8942a.metal"),
    ("PRAGMATA_PS_8e182922f004db85", T401 / "rebased_uma_0122/PRAGMATA/8e182922f004db85.metal"),
    ("PRAGMATA_CS_251426e9d44fd558", T401 / "rebased_uma_0122/PRAGMATA/251426e9d44fd558.metal"),
    ("OoT_CS_58f47abfa0a84773",      T401 / "rebased_uma_0122/OoT/58f47abfa0a84773.metal"),
    ("KAR_CS_c5f232b0e168024e",      T401 / "rebased_main_cs/KAR/c5f232b0e168024e.metal"),
    ("KAR_CS_eebdcc53e1ff1bc3",      T401 / "rebased_main_cs/KAR/eebdcc53e1ff1bc3.metal"),
    ("CP2077_CS_add642f4c73bb030",   T401 / "rebased_main_cs/CP2077/add642f4c73bb030.metal"),
]


def transform_a0_fp32(src: str, _allow_non_exact: bool = False) -> Tuple[str, Dict[str, int]]:
    out = dmsh_agx.bounds_spec_ssbo_cb(src)
    out = dmsh_agx.strip_nan_uv(out)
    out = dmsh_agx.strip_safe_ftz(out)
    out = dmsh_agx.outline_dm_lg_trip(out)
    out = dmsh_agx.scalarize_dyn_cb(out)
    return out, {}


def transform_a3_ibloat(src: str, allow_non_exact: bool = False) -> Tuple[str, Dict[str, int]]:
    base, _ = transform_a0_fp32(src)
    return dmsh_ibloat.apply_ibloat(base, allow_non_exact=allow_non_exact)


def transform_a4_ibloat_half(src: str, allow_non_exact: bool = False) -> Tuple[str, Dict[str, int]]:
    out, ib_stats = transform_a3_ibloat(src, allow_non_exact=allow_non_exact)
    out, half_stats = dmsh_half.narrow_loop_surviving_half(out)
    merged = dict(ib_stats)
    if isinstance(half_stats, dict):
        for k, v in half_stats.items():
            if isinstance(v, int):
                merged[f"half_{k}"] = v
    return out, merged


ARM_MAP: Dict[str, Callable[[str, bool], Tuple[str, Dict[str, int]]]] = {
    "A0_tl_fp32": transform_a0_fp32,
    "A3_tl_ibloat": transform_a3_ibloat,
    "A4_tl_ibloat_half": transform_a4_ibloat_half,
}


def discover_scenes(scenes_dir: Path | None) -> List[Tuple[str, str, Path]]:
    if scenes_dir is None:
        return list(DEFAULT_SCENES)
    found: List[Tuple[str, str, Path]] = []
    for sj in sorted(scenes_dir.rglob("scene.json")):
        key = sj.parent.name
        found.append((key, scenes_dir.name, sj))
    return found


def parse_stats(text: str) -> dict:
    stats: dict = {
        "regs": None,
        "thr": None,
        "spill": None,
        "f32": None,
        "f16": None,
        "net_ms": None,
        "psnr": None,
        "max_lsb": None,
        "nan": 0,
    }
    for pat, key, cast in [
        (r"regs[=:]\s*(\d+)", "regs", int),
        (r"thr[=:]\s*(\d+)", "thr", int),
        (r"spill[=:]\s*(\d+)", "spill", int),
        (r"f32[=:]\s*(\d+)", "f32", int),
        (r"f16[=:]\s*(\d+)", "f16", int),
        (r"net[=:\s]+([0-9.]+)\s*ms", "net_ms", float),
        (r"median[=:\s]+([0-9.]+)\s*ms", "net_ms", float),
        (r"PSNR[=:\s]+([0-9.inf]+)", "psnr", str),
        (r"max_lsb[=:\s]+([0-9]+)", "max_lsb", int),
        (r"nan[=:\s]+([0-9]+)", "nan", int),
    ]:
        if stats[key] is not None and key != "nan":
            continue
        m = re.search(pat, text, re.IGNORECASE)
        if m:
            stats[key] = cast(m.group(1))
    return stats


def run_cmd(cmd: list[str], env: dict[str, str] | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, env=env, capture_output=True, text=True)


def compile_arm(
    key: str,
    arm: str,
    metal_src: str,
    ib_stats: Dict[str, int],
    out_dir: Path,
    dry_run: bool,
) -> tuple[Path, dict]:
    arm_dir = out_dir / key / arm
    arm_dir.mkdir(parents=True, exist_ok=True)
    metal_path = arm_dir / f"{key}.metal"
    air_path = arm_dir / f"{key}.air"
    lib_path = arm_dir / f"{key}.metallib"
    metal_path.write_text(metal_src)
    if dry_run:
        return lib_path, {
            "arm": arm,
            "status": "dry-run",
            "metal": str(metal_path),
            "ib_stats": ib_stats,
        }

    r1 = run_cmd(["xcrun", "-sdk", "macosx", "metal", "-c", str(metal_path), "-o", str(air_path)])
    if r1.returncode != 0:
        return lib_path, {"arm": arm, "status": "compile_fail", "err": r1.stderr[-400:], "ib_stats": ib_stats}
    r2 = run_cmd(["xcrun", "-sdk", "macosx", "metallib", str(air_path), "-o", str(lib_path)])
    if r2.returncode != 0:
        return lib_path, {"arm": arm, "status": "link_fail", "err": r2.stderr[-400:], "ib_stats": ib_stats}

    st = run_cmd([str(FSBENCH), "stats", str(lib_path), "main0"], env={**os.environ, "FSBENCH_FC": FSBENCH_FC})
    parsed = parse_stats(st.stdout + "\n" + st.stderr)
    parsed["arm"] = arm
    parsed["status"] = "compiled"
    parsed["ib_stats"] = ib_stats
    return lib_path, parsed


def main() -> int:
    ap = argparse.ArgumentParser(description="T-401 Phase 5B ibloat fsbench benchmark")
    ap.add_argument("--rounds", type=int, default=40)
    ap.add_argument("--scenes-dir", type=Path, default=None)
    ap.add_argument("--arms", type=str, default="A0_tl_fp32,A3_tl_ibloat,A4_tl_ibloat_half")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--allow-non-exact", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    arm_names = [a.strip() for a in args.arms.split(",") if a.strip()]
    for a in arm_names:
        if a not in ARM_MAP:
            print(f"ERROR: unknown arm {a!r} (choices: {sorted(ARM_MAP)})", file=sys.stderr)
            return 2

    if not args.dry_run and os.environ.get("RQ_LOCKED") != "1" and (WORK / "run.lock").exists():
        print("ERROR: run.lock is active — refusing to compile or run fsbench.", file=sys.stderr)
        return 2
    if not args.dry_run and not FSBENCH.exists():
        print(f"ERROR: missing {FSBENCH}", file=sys.stderr)
        return 2

    scenes = discover_scenes(args.scenes_dir)
    if not scenes:
        print(f"ERROR: no scenes found (scenes_dir={args.scenes_dir})", file=sys.stderr)
        return 2

    args.out.mkdir(parents=True, exist_ok=True)
    results = []
    env = {**os.environ, "FSBENCH_FC": FSBENCH_FC}

    for key, tag, scene_json in scenes:
        if not scene_json.exists():
            print(f"SKIP {key} ({tag}): missing {scene_json}")
            continue
        meta = json.loads(scene_json.read_text())
        msl_path = Path(meta["msl"])
        if not msl_path.exists():
            print(f"SKIP {key} ({tag}): missing msl {msl_path}")
            continue
        src = msl_path.read_text()
        row: dict = {"key": key, "tag": tag, "arms": {}}
        libs: list[str] = []
        ok_all = True
        for arm_name in arm_names:
            xformed, ib_stats = ARM_MAP[arm_name](src, args.allow_non_exact)
            lib_path, res = compile_arm(key, arm_name, xformed, ib_stats, args.out, args.dry_run)
            row["arms"][arm_name] = res
            libs.append(str(lib_path))
            if not args.dry_run and res.get("status") != "compiled":
                ok_all = False
            short = {
                k: v for k, v in ib_stats.items() if v
            } if ib_stats else {}
            print(f"[{key} {tag}] {arm_name}: status={res['status']} hits={short}")

        if not args.dry_run and ok_all:
            run_dir = args.out / key / "run"
            run_dir.mkdir(parents=True, exist_ok=True)
            rn = run_cmd([str(FSBENCH), "run", str(scene_json), str(run_dir), *libs], env=env)
            (run_dir / "fsbench_run.log").write_text(rn.stdout + "\n" + rn.stderr)
            row["run_rc"] = rn.returncode
            row["run_tail"] = (rn.stdout + "\n" + rn.stderr)[-1200:]
            print(f"[{key} {tag}] fsbench run rc={rn.returncode}")

        results.append(row)

    rep_summary = {}
    if args.dry_run:
        print("\n--- Cross-game representative IB-* hit counts (CPU dry-run) ---")
        for name, mp in CROSS_GAME_REPS:
            if not mp.exists():
                print(f"SKIP {name}: missing {mp}")
                continue
            _, st = dmsh_ibloat.apply_ibloat(mp.read_text(), allow_non_exact=args.allow_non_exact)
            nz = {k: v for k, v in st.items() if v}
            rep_summary[name] = st
            print(f"[{name}] {nz}")

    summary_path = args.out / "summary.json"
    summary_path.write_text(
        json.dumps(
            {
                "arms": arm_names,
                "allow_non_exact": args.allow_non_exact,
                "scenes": results,
                "cross_game_reps": rep_summary,
            },
            indent=2,
        )
    )
    print(f"Wrote {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
