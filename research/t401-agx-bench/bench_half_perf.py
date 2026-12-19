#!/usr/bin/env python3
"""
T-401 Phase 5B: M2 GPU perf benchmark of `half` via fsbench-t340.

Separates:
  - A0_tl_fp32           : exact FP32 stack via wt-stack/dm/gfx/tools/dmsh_agx.py
  - A1_tl_narrow_half    : A0 + wt-stack/dm/gfx/tools/dmsh_half.py narrow_loop_surviving_half
  - A2_tl_native_fp16_alu: A0 + narrow_bounded_half + native half ALU declarations/ops
                           (without widening back to float) to measure 2x M2 FP16 ALU

Reports per scene:
  regs, thr, spill, f32/f16 instr counts, GPU net ms, delta% vs A0, PSNR, max_lsb, NaN.

Usage:
  python3 bench_half_perf.py [--rounds 40] [--out <dir>] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

WORK = Path("/Users/d/Games/OOT/0400486024DEC000-work")
WT_TOOLS = WORK / "scratch" / "t401" / "wt-stack" / "dm" / "gfx" / "tools"
FSBENCH = WORK / "t340" / "fsbench-t340"
FSBENCH_FC = "216=1,218=1,219=1,222=1,223=1"
DEFAULT_OUT = WORK / "scratch" / "t401" / "phase5_half_perf" / "out"

sys.path.insert(0, str(WT_TOOLS))
import dmsh_agx  # type: ignore
import dmsh_half  # type: ignore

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

_SAFE_DECL_RE = re.compile(
    r"^(\s*)float\s+(_\d+|v\d+)\s*=\s*(clamp|saturate|max|min)\s*\(([^;]+)\);",
    re.MULTILINE,
)


def transform_a0_fp32(src: str) -> str:
    """Apply the wt-stack dmsh_agx.py FP32 baseline passes."""
    out = dmsh_agx.bounds_spec_ssbo_cb(src)
    out = dmsh_agx.strip_nan_uv(out)
    out = dmsh_agx.strip_safe_ftz(out)
    out = dmsh_agx.outline_dm_lg_trip(out)
    out = dmsh_agx.scalarize_dyn_cb(out)
    return out


def transform_a1_narrow_half(src: str) -> str:
    """A0 + real narrow_loop_surviving_half storage narrowing from dmsh_half.py."""
    base = transform_a0_fp32(src)
    out, _stats = dmsh_half.narrow_loop_surviving_half(base)
    return out


def transform_a2_native_fp16_alu(src: str) -> str:
    """A0 + narrow_bounded_half + native half ALU ops (no widening back to float)."""
    base = transform_a0_fp32(src)
    out, _stats = dmsh_half.narrow_bounded_half(base)
    out, _stats2 = dmsh_half.narrow_loop_surviving_half(out)

    def repl(m: re.Match) -> str:
        indent, name, fn, args = m.group(1), m.group(2), m.group(3), m.group(4)
        return f"{indent}half {name} = half({fn}({args}));"

    out = _SAFE_DECL_RE.sub(repl, out)
    out = re.sub(
        r"\bclamp\(([^,]+),\s*0\.0,\s*1\.0\)",
        r"clamp(half(\1), half(0.0h), half(1.0h))",
        out,
    )
    return out


def parse_stats(text: str) -> dict:
    """Extract regs, thr, spill, f32, f16, net_ms, psnr, max_lsb, nan from fsbench output."""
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


def compile_arm(key: str, arm: str, metal_src: str, out_dir: Path, dry_run: bool) -> tuple[Path, dict]:
    arm_dir = out_dir / key / arm
    arm_dir.mkdir(parents=True, exist_ok=True)
    metal_path = arm_dir / f"{key}.metal"
    air_path = arm_dir / f"{key}.air"
    lib_path = arm_dir / f"{key}.metallib"
    metal_path.write_text(metal_src)
    if dry_run:
        return lib_path, {"arm": arm, "status": "dry-run", "metal": str(metal_path)}

    r1 = run_cmd(["xcrun", "-sdk", "macosx", "metal", "-c", str(metal_path), "-o", str(air_path)])
    if r1.returncode != 0:
        return lib_path, {"arm": arm, "status": "compile_fail", "err": r1.stderr[-400:]}
    r2 = run_cmd(["xcrun", "-sdk", "macosx", "metallib", str(air_path), "-o", str(lib_path)])
    if r2.returncode != 0:
        return lib_path, {"arm": arm, "status": "link_fail", "err": r2.stderr[-400:]}

    st = run_cmd([str(FSBENCH), "stats", str(lib_path), "main0"], env={**os.environ, "FSBENCH_FC": FSBENCH_FC})
    parsed = parse_stats(st.stdout + "\n" + st.stderr)
    parsed["arm"] = arm
    parsed["status"] = "compiled"
    return lib_path, parsed


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--rounds", type=int, default=40)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if not args.dry_run and os.environ.get("RQ_LOCKED") != "1" and (WORK / "run.lock").exists():
        print("ERROR: run.lock is active — refusing to compile or run fsbench.", file=sys.stderr)
        return 2
    if not FSBENCH.exists():
        print(f"ERROR: missing {FSBENCH}", file=sys.stderr)
        return 2

    args.out.mkdir(parents=True, exist_ok=True)
    results = []
    env = {**os.environ, "FSBENCH_FC": FSBENCH_FC}

    arms = [
        ("A0_tl_fp32", transform_a0_fp32),
        ("A1_tl_narrow_half", transform_a1_narrow_half),
        ("A2_tl_native_fp16_alu", transform_a2_native_fp16_alu),
    ]

    for key, tag, scene_json in DEFAULT_SCENES:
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
        for arm_name, xform in arms:
            lib_path, res = compile_arm(key, arm_name, xform(src), args.out, args.dry_run)
            row["arms"][arm_name] = res
            libs.append(str(lib_path))
            if not args.dry_run and res.get("status") != "compiled":
                ok_all = False
            print(f"[{key} {tag}] {arm_name}: {res}")

        if not args.dry_run and ok_all:
            run_dir = args.out / key / "run"
            run_dir.mkdir(parents=True, exist_ok=True)
            rn = run_cmd([str(FSBENCH), "run", str(scene_json), str(run_dir), *libs], env=env)
            (run_dir / "fsbench_run.log").write_text(rn.stdout + "\n" + rn.stderr)
            row["run_rc"] = rn.returncode
            row["run_tail"] = (rn.stdout + "\n" + rn.stderr)[-1200:]
            print(f"[{key} {tag}] fsbench run rc={rn.returncode}")

        results.append(row)

    summary_path = args.out / "summary.json"
    summary_path.write_text(json.dumps(results, indent=2))
    print(f"Wrote {summary_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
