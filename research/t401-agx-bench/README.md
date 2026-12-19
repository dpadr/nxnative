# T-401 AGX Benchmark & Analysis Suite

Reusable offline samplers, multi-arm hotset scorecards, texture-format census, composable MSL instruction-bloat passes, and `fsbench` GPU perf harnesses from the T-401 AGX register/spill/ALU investigation.

> **Read vs. run.** `dmsh_ibloat.py`, `test_dmsh_ibloat.py`, and `tex_format_census.py` are CPU-only (zero Metal compiles). The samplers and scorecards compile shaders and collect AGX stats on Apple silicon (run on the Air). `bench_ibloat_perf.py` and `bench_half_perf.py` run `fsbench` on the GPU.

## Scripts

| Script | Purpose | Key CLI flags |
|---|---|---|
| `run_stratified_sample.py` | Generalized 2,000-shader stratified full-corpus benchmark (`main_base` vs `wt-stack` TL) supporting `orbitals`, `pragmata`, and `oot`. Stratifies by stage × SM86 register bucket (or census MSL-line bucket when SM86 coverage is partial), scoring PS (`fsbench stats`), CS (`fsbench cstats`), and VS (`vpair_stats` + matched dummy FS). | `--game`, `--n`, `--seed`, `--workers`, `--out-dir`, `--report`, `--dry-run` |
| `run_oot_42k_sample.py` | OoT 42,847-shader stratified sampler comparing `origin/main` vs `wt-stack` (`DMSH_HALF=0`) against the OoT hotset apples-to-apples. | `--n`, `--seed`, `--workers`, `--smoke` |
| `run_mkw_scorecard.py` | MKW (`0400C3F00006E000`) 4-arm hotset scorecard (`main_base`, `TL`, `TL + half`, `TL + UMA`) using `catalog.db` `gpuprof-t404` with `vpair_stats` for VS. | `--dry-run`, `--workers` |
| `run_final_tl_uma_half_scorecard.py` | 6-arm pooled scorecard (`main_base`, `uma_base`, `TL`, `TL + half`, `TL + UMA`, `TL + half + UMA`) across OoT and PRAGMATA hotsets. | *(none; edit constants or invoke directly)* |
| `tex_format_census.py` | Cross-game texture and render-target format census from `fsbench` `scene.json` captures. | *(reads configured `scene.json` paths)* |
| `dmsh_ibloat.py` | Composable, bit-exact MSL instruction-bloat reduction passes (`IB-1` 2-seg raw-VA bounds fast path, `IB-2` sub-word SSBO CAS `noinline` + `dm_sparse_live` guard, `IB-3` constant-mask SHFL specialization, `IB-4` `spvF*`/sparse/`sin`/`cos` cleanup; non-exact rewrites strictly gated behind `--allow-non-exact`). | `<shader.metal>`, `--out`, `--allow-non-exact` |
| `test_dmsh_ibloat.py` | CPU-only unit tests for `dmsh_ibloat.py` (zero Metal compiles). | `python3 -m unittest test_dmsh_ibloat.py` |
| `bench_ibloat_perf.py` | M2 GPU perf benchmark of `dmsh_ibloat.py` via `fsbench-t340` (`A0_tl_fp32`, `A3_tl_ibloat`, `A4_tl_ibloat_half`). Reports rule hits, regs, thr, spill, f32/f16 instr, GPU net ms, PSNR, `max_lsb`, and NaN. | `--rounds`, `--scenes-dir`, `--arms`, `--out`, `--allow-non-exact`, `--dry-run` |
| `bench_half_perf.py` | M2 GPU perf benchmark of `half` narrowing via `fsbench-t340` (`A0_tl_fp32`, `A1_tl_narrow_half`, `A2_tl_native_fp16_alu`). | `--rounds`, `--out`, `--dry-run` |

## Prerequisites

- **Python 3.12+** (e.g., `/Users/d/Games/macnative-venv/bin/python3`).
- **Offline / Metal stats & GPU perf:** Apple silicon Mac with `xcrun metal`, `fsbench-t340`, built shader libraries/worktrees referenced by the scripts, and `catalog.db` for hotset queries.
- **Note on paths:** Like other experiment/research scripts in this repo, the T-401 driver scripts carry local workspace paths (`scratch/t401`, `catalog.db`, `wt-stack`) matching the environment they were run in.

## Examples

```bash
# Run CPU-only unit tests for dmsh_ibloat
python3 -m unittest test_dmsh_ibloat.py

# Apply bit-exact instruction-bloat passes to a single shader
python3 dmsh_ibloat.py path/to/shader.metal --out /tmp/shader_ibloat.metal

# Dry-run the generalized stratified sampler or MKW scorecard
python3 run_stratified_sample.py --game pragmata --n 2000 --dry-run
python3 run_mkw_scorecard.py --dry-run

# Dry-run the fsbench GPU perf harnesses
python3 bench_ibloat_perf.py --rounds 40 --dry-run
python3 bench_half_perf.py --rounds 40 --dry-run
```

## Tests

```bash
python3 -m unittest research/t401-agx-bench/test_dmsh_ibloat.py
```
