# abstats: A/B statistics for host runs

The tools that turn host runs into an A/B verdict: B - A with a 95 % interval and `noise` / `B higher` / `B lower`. They read the host's own logs and the per-run tables a run harness writes beside them; they never start a host. Standard library only, except where a tool imports nxnative's `dm/tools/gpuprof.py` or `runcond.py` (research/gpustate).

| Tool | What it compares |
|---|---|
| `abstat.py` | a block of separate runs (A and B sides): per-run gate, window medians, bootstrap verdicts, then the `abmodel.py` window model |
| `abmodel.py` | the window model: log(metric) on arm + route-window effects, randomization interval |
| `abinrun.py` | one in-run A/B (`DM_AB=<frames>`): each B phase against its two A neighbours |
| `abinrun_bands.py` | the same in-run estimate pooled over several runs, split by CPU clock band |
| `abphase.py` | one in-run A/B by phase mask: per-arm frame, GPU busy, clock, energy, heat |
| `abreplay.py` | one `nvn_replay` capture replayed with config A and B, ABBA order, per encoder |
| `mc_sum.py` | route runs: frame, span and the per-pass medians that moved between two run groups |

The window model, the A/A rules and why a verdict is read only on a parked still or an in-run toggle are in [GPU measurement](../../docs/development.md#gpu-measurement).

## Environment

| Variable | Used by | Meaning | Default |
|---|---|---|---|
| `AB_WORK` | abstat, abmodel, mc_sum | the work folder holding `runs/` | the current folder |
| `AB_RUNS` | abstat, abmodel, mc_sum | the runs folder (`<tag>.ab` blocks, `<run>/` folders) | `$AB_WORK/runs` |
| `NXNATIVE` | abstat, abreplay | an nxnative checkout (the main one: a removed worktree breaks the import) | — |
| `GPUPROF_DIR` | abstat, abreplay | the folder with `gpuprof.py` | `$NXNATIVE/dm/tools` |
| `RUNCOND_DIR` | abstat, abinrun | the folder with `runcond.py` (LOADED / OCCLUDED windows, SYNC-STALL rule, GUEST_FILE check) | `../gpustate` in this repo |
| `GPUBUSY` | abstat | `gpubusy.py`, run on a run's `trace.trace` when there is one | `$RUNCOND_DIR/gpubusy.py` |
| `MANIFEST_CHECK` | abstat | the manifest gate, called as `<script> <manifest> <run dir>`; exit 0 passes | `$AB_WORK/manifest_check.sh` |
| `MAINPASS` | abstat | the main 3D pass size a run must show (also `--mainpass`) | `1440x810` (the handheld test size) |
| `MINCLK` | abstat | default `--minclk` (GHz) | 0 |
| `ABMODEL_FULLMHZ` | abmodel | the "full clock" floor, GPU MHz | 1390 (an M2's top GPU state; set it for other chips) |
| `NVN_REPLAY` | abreplay | the `nvn_replay` binary (also `--replay`) | `$NXNATIVE/dm/gfx/tests/nvn_replay` |

`abinrun.py` and `abphase.py` take the run folder (or `game.log`) as an argument and need no paths. `abmodel.py --selftest` and the tests need none of these.

## Inputs

A run folder holds the host's `game.log` and, when the harness records them: `frames.tsv` (`frame <TAB> @name <TAB> value`: `@t_s`, `@frame_ms`, `@gpu_ms`, `@cpu_ms`, `@sync_ms`, `@rt_load_mb`, `@rt_store_mb`; the host writes it with `DM_NVN_TSV`), `run.env` (`host_start_epoch <TAB> s`), `gpustate.tsv` (`epoch_s mhz active`, 1 s IOReport samples), `thermlog.tsv` (`epoch_s tdie_max zone`, plus `gpu_w zone_share` for abphase), `vmstat.tsv` (swap-ins, page-outs), `memstat.tsv`, `power.tsv`, `therm.tsv`. Every table is optional: a missing one leaves its row out.

A block file `<runs>/<tag>.ab` lists a separate-run A/B: lines `side <TAB> run <TAB> app <TAB> manifest <TAB> switches`, side `A`, `B`, or anything else for a warm-up run (not counted); a run name ending in `T` is a traced run (GPU busy only). A `# env.txt ...` comment line is echoed in the header.

The host lines read: `timing up to frame N: frame time p50 / p95 ... submit+present p50 ... GPU p50`, `translation detail up to frame N: submit per frame ... M cycles (... cycles per instruction) ... mean clock ... GHz`, `power up to frame N: ...`, `[gpuprof] ...` (`DM_NVN_GPUPROF=every:<n>`), `DM_AB: switches set to ab alternate every N frames`, `[ab] phase k <label>: ...`, `[burn] frame ...` (`DM_BURN`).

## abstat.py

```bash
AB_WORK=<work> NXNATIVE=<nxnative> abstat.py <tag> [--from 1800] [--mainpass 1440x810] [--boot 4000] [--minclk GHz] [--matched [--clkmatch 0.15]] [--drop-failed] [--model-k 400]
abstat.py --inrun <run> [abinrun options]          # runs abinrun.py
```

Prints one line per run (gate result: manifest, main pass, `[RED]` lines other than the texture-type mismatch, LOADED / OCCLUDED / GUEST_FILE OFF from runcond; then its medians, GPU MHz, CPU energy, power, footprint), then deterministic per-frame rows (submit instructions / cycles per draw, encoders, draws, attachment MB), GPU per profiled frame (encoder sum, span, the largest pass shapes, also paired by frame), frame metrics per side with a two-level bootstrap (runs, then windows), CPU energy, and with `--matched` clock-matched adjacent pairs. A side with a failing run is `NOT REPORTED` (exit 1). Last, the window model (below); `--model-k 0` leaves it out. Writes nothing.

## abmodel.py

```bash
AB_WORK=<work> abmodel.py <tag> [--from 1800] [--K 400] [--runs A:run1,B:run2,...]
abmodel.py --selftest
```

Reads each run's `frames.tsv`, `gpustate.tsv`, `thermlog.tsv`, `vmstat.tsv`. One row per run × 300-frame window; prints B - A % for frame time and GPU M cycles (all windows, and full-clock windows with swap-ins / page-outs as covariates), the arm's effect on GPU MHz and PWR_ZONE share, each with an interval from `K` label reshuffles and its p. `--selftest` builds synthetic runs in a temp folder and checks the model recovers a -3 % effect, an A/A stays at 0, and a clock-only block is flagged.

## abinrun.py

```bash
RUNCOND_DIR=<dir with runcond.py> abinrun.py <run dir or game.log> [--from 1800] [--boot 4000] [--aa] [--minclk GHz|auto] [--clkmatch %]
```

One run with `DM_AB=<frames>` and the switch under test set to `ab`. For each B phase with A on both sides, d = B - (A before + A after) / 2; prints median d with a bootstrap 95 % over phases: deterministic rows (submit M instructions / cycles, passes, attachment MB), GPU clock and active share (`gpustate.tsv`), GPU busy / idle / span (profiled frames), CPU energy, timing, per-pass GPU, game-thread CPU (`frames.tsv`). Pairs touching a LOADED / OCCLUDED window or a SYNC-STALL frame drop from the clock-dependent rows. `--aa`: an A/A run with no switch (odd phases read as B).

Clock gates (folded in from the former `abinrun_clk.py` variant): `--minclk` keeps a B phase only when it and both neighbours have a median CPU clock at or above the floor (`auto` = the run's median phase clock - 0.3 GHz); `--clkmatch P` keeps it only when its clock is within P % of its neighbours' mean. Both are off by default, and then the report is the same as without them; with a gate on it prints a `clock gate: k of n B phases kept` line, and exits 4 when the gate leaves out every B phase.

## abinrun_bands.py

```bash
abinrun_bands.py <run dir>... [--from 1800] [--boot 4000]
```

The in-run estimate pooled over several runs and binned by the triple's CPU clock (~1.7 / ~2.0 / ~2.3 / >= 2.5 GHz): per band, frame p50 / mean, GPU p50 and submit M cycles, with the `[burn]` lines' ms a burn in that band and the frame delta as a share of it (the `DM_BURN` positive control). Kept beside `abinrun.py`, not merged: it takes many runs and pools by band, a different estimate rather than a flag on one run's report.

## abphase.py

```bash
abphase.py <run dir> --ab 600 --n 12 --mask 0,3,5 [--from 1800] [--settle 60]
```

An in-run A/B whose switch is on in the phases with `phase % n` in the mask. Reads `run.env`, `frames.tsv`, `gpustate.tsv`, `thermlog.tsv`. Prints one line per arm (frames, frame ms, GPU span, GPU busy, MHz, M cycles a frame, GPU mJ a frame, % PWR_ZONE, die °C, attachment MB), each phase's frame ms and busy, and `on - off` for frame ms and GPU busy with the phase standard error. A 1 s sample counts for a phase only when every frame ending in that second belongs to it, outside its settle frames.

## abreplay.py

```bash
NXNATIVE=<nxnative> abreplay.py <capture> --a 'A=DM_X=0' --b 'B=DM_MSL_DIR=<lib dir>' [--n 6] [--warm 5] [--replay <nvn_replay>] [--out <prefix>] [--top 25]
abreplay.py <capture> --a ... --b ... --out <prefix> --from-logs <prefix>.00.A.log <prefix>.01.B.log ...   # re-analyse saved logs
```

Runs `nvn_replay` once per config per cycle in ABBA order with `DM_NVN_GPUPROF=every:1`, writes each process log as `<out>.<i>.<config>.log`, drops each process's first replay, pairs A and B within a cycle, and prints the frame span, encoder sum and replay GPU B - A with a bootstrap over cycles, the A-A cycle-to-cycle spread, whether pictures match live, and a table of the encoders that moved most. Writes `<out>.ab.tsv` (per encoder: kind, size, A µs, B - A, interval). Needs a GPU only when it runs the replays (not with `--from-logs`).

## mc_sum.py

```bash
AB_WORK=<work> mc_sum.py mcD1 mcD2 mcC1 mcC2
```

Per run, from frame 1300 (gameplay): frame p50 / p95, log GPU p50, gpuprof busy and span, hangs / faults / `[RED]` counts. Groups runs named `mcD*` against the rest (except `mcW`) and lists the passes (keyed by order in the frame, size, attachments and draws) whose median moved most, and the sum of matched pass medians. The `mcD` / frame-1300 naming is how its first route runs were laid out: name your runs to match or edit the constants.

## Tests

```bash
python3 -m unittest discover -s research/abstats/tests -v
```

Tiny synthetic runs (a few rows each) per tool, with stubs for `gpuprof.py`, `runcond.py` and the manifest gate; no host, GPU or checkout needed.
