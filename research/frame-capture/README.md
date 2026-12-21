# Frame capture (DM_NVN_CMDLOG + joiners)

One capture of a game's frame on the Mac host: every command-buffer operation of a frame window, GPU timestamps per
encoder, barriers, NVN queue and gate sync, CPU encode and submit cost, on one clock (`CLOCK_UPTIME_RAW` ns, the clock
of the host's `frames.tsv`), joined per encoder on `(frame, eid)` and swept into stages so every GPU nanosecond of a
frame lands in exactly one bucket. Optional: GPU counters and the shader profiler from an Instruments trace attached
inside the same window, and buffer / texture hazards between dispatches. Task T-301 (frame-capture).

Status: research tooling. The host side (`DM_NVN_CMDLOG`) is not on upstream `main`; it ships here as patches.

## Quick Start (`diagnose_frame.py`)

`diagnose_frame.py` is the one-command frame diagnosis entry point for any capture directory. It orchestrates any missing joiners (unless `--no-write`), streams TSVs with bounded memory, falls back to standalone counter summaries (`counters_join.standalone_summary`) when Instruments timestamps do not overlap `cmdlog.tsv`, and prints an executive summary.

```sh
python3 research/frame-capture/diagnose_frame.py <run_dir> \
  [--catalog <catalog.db>] [--stats <stats.json|tsv>] [--title-id <TID>] \
  [--compare <base_run_dir>] [--recompute] [--no-write] [--top 15] [--quiet]
```

Outputs (written into `<run_dir>` unless `--no-write` or overridden via `--out-md` / `--out-json` / `--out-hot`):
- `frame_diagnosis.md`: all 9 diagnostic sections (health/clock, stage budget, architecture/census with classifier evidence, top passes, hot shaders with optional catalog AGX/SM86, `--stats` override & cliff flags, GPU hardware counters, hazards/draw-deltas, auto-flags, Section 9 Metal-Native Target & Distance Estimate, and optional `--compare` table).
- `frame_diagnosis.json`: machine-readable version of the same report (including `metal_native_distance`, `classifier_evidence`, `stats_override`, and `comparison` when `--compare` is passed).
- `hot_shaders.tsv`: ranked hot shaders table for follow-up analysis (includes `pair_keys`, top paired `fs:<key8>` / `vs:<key8>` partners from `progs.tsv` / `vs_fs_pairs.tsv`, for feeding into `pairbench.py` / `vpair_stats`).

With `--no-write`, nothing is written inside `<run_dir>` (orchestration helpers `cnt_export.sh`, `frame_capture.main`, `loadstore_table.main`, `buf_edges.main`, `counters_join.join` and default `<run_dir>/frame_diagnosis.*` outputs are skipped). Explicit `--out-md` / `--out-json` / `--out-hot` paths that resolve outside `<run_dir>` are still honored; read-only in-memory steps (`pass_census`, `counters_join.standalone_summary`, `summarize_draws`, `summarize_draw_deltas`, `--catalog`, `--compare`) still run.

## Files

| File | What it does |
|---|---|
| `patches/0001..0021-*.patch` | Host instrumentation, `git format-patch` of the capture branch (`dm/gfx/nvn/nvn_mtl.m`, `nvn_geometry.inc`, `hle_nvn.c`, `nvn_queue.inc`, `nvn_rec.h`, `docs/env_switches.tsv`). Includes `0019` (per-draw vertex/instance counts), `0020` (10-bit draw state-delta bitmask between consecutive same-PSO draws), and `0021` (pipeline labels `v:/f:`, `c:`, mesh `o:/m:/f:` for the shader profiler, T-333). Logging/labeling only: `0001..0020` are off unless `DM_NVN_CMDLOG` is set. |
| `diagnose_frame.py <run> [...]` | Unified frame diagnosis entry point (orchestrates missing joiners, 8-section Markdown + JSON + `hot_shaders.tsv`, `--catalog`, `--compare`, `--no-write`, standalone counter fallback). |
| `frame_capture.py <run>` | The joiner (v7). Reads `<run>/cmdlog.tsv` (+ `frames.tsv`), writes `passes.tsv`, `frames_cap.tsv`, `frames_attr.tsv`, `timeline.tsv`, `edges.tsv`, `dispatches.tsv`, `progs.tsv`, `reads.tsv`, `waits.tsv`, `layer1_passes.tsv` beside it and prints the join report and gates. Its docstring lists every output column and version. |
| `summarize_draws.py <cmdlog.tsv> [label] [--focus]` | Summarizes per-draw vertex/instance counts from `draw` rows (patch `0019`/`0020`): p10/p50/p90 vertices/draw, indexed vs non-indexed vs indirect rates, and top VS by vertex share (auto-detects the primary draw-heavy pass for any game). |
| `summarize_draw_deltas.py <cmdlog.tsv> [label]` | Summarizes consecutive same-`(VS,FS)` PSO draw state deltas (`fence >> 32` 10-bit mask from patch `0020`): `same_pso_pct`, mutually exclusive delta buckets, coalescing tiers, and per-bit rates. |
| `cmdlog_check.py <run> <f0> <n>` | Window frame times, rows per op, commit -> done join, SyncWait total vs `frames.tsv`. Prints `WINROWS` and a `ROW` line. |
| `buf_edges.py <run>` | With `buf=on`: `buf_edges.tsv` (raw / waw / war between encoders and dispatches) and `dd_pairs.tsv` (adjacent game dispatches: `serial` vs `free`). |
| `loadstore_table.py <run> [f0] [n]` | Attachment load / store census per render target (uses the `t<id>` texture ids on `pass` rows). |
| `capture_e.sh` | Runner: one Relaxed capture with a counter + shader-profiler `xctrace` attach inside the window, export, overlap guard, joins. |
| `cnt_export.sh <run> [trace] [out]` | Exports the counter / shader-profiler / GPU-interval / `metal-object-label` / `graphics-compiler-activity-intervals` tables of an Instruments trace to TSV (via `mst_parse.py`; optional tables skipped if absent). |
| `mst_parse.py <xml> <tsv>` | One `xctrace export` table (XML) to TSV. |
| `mst_join.py <metal-gpu-intervals.tsv> <cmdlog.tsv>` | Joins Instruments' GPU intervals to the capture's `gpu_enc` rows by encoder label: clock offset and labeled frames in the window. |
| `counters_join.py join <run> [cnt dir]` | Splits GPU-wide counter samples and shader-profiler time over the capture's `timeline.tsv`: `counters_pass.tsv`, `counters_slices.tsv`, `programs.tsv`, `cnt_summary.txt`, and (with a shader-profiler list) `pipeline_ms.tsv` (shader ms a frame per FS / CS / mesh key, its top VS keys beside it) and `vs_fs_pairs.tsv` (real VS-FS pairs with draw counts, from `progs.tsv`). Uses 3-tier shader label resolution (`direct` pipeline label -> `metal-object-label.tsv` ID join -> keyed entry-point name `main0_<stage><key8>` -> `eid` vote in `progs.tsv`). Its `RESOLVED_WEIGHT_PCT` line gives the share resolved by pipeline label and by eid vote; `LABELS` says whether the profiler rows carry `v:/f:/c:` keys or only Instruments' `<function> (<id>)` form; `LABEL_SOURCES` reports the share from `direct`, `objlabel`, `entry`, and `vote` (plus `metal-object-label` row/key counts when present). Also provides `standalone_summary()` when CMDLOG overlap is 0. Env `STALL_TH` (30), `BW_PEAK` (100 GB/s), `BW_SCALE` (1), `SHADER_PROF_REQ` (0). |
| `counters_join.py aa <runA> <runB> [out]`, `ratio <cnt run> <plain run>` | Counter A/A spread on the top passes; perturbation of a counter run vs an uninstrumented capture. |
| `join_counters.sh <runA> <runB> [run ...]` | Joins several counter runs, A/A of the first two, overlap / coverage gate. |
| `p43/` | Phase 4.3 analyses of the `gpu_pre` stamp: `split.py` (pre vs prior end vs after-vertex, by class), `item3_where.py`, `item3_count.py` (late stamps); results in `p43/README.md` and `notes/`. |
| `pacelog/` | `DM_NVN_PACELOG` host patch and Python joiners (`pace_join.py`, `arm_stats.py`, `mst_cb.py`, `pic_diff.py`) for frame-pacing diagnostics; see `pacelog/README.md`. |
| `pass_census.py <run> [sum \| tiny [limit_us] [top]]` | Render-pass census of a `frame_capture.py` run (T-330): reads `passes.tsv`, `edges.tsv`, `reads.tsv`. `sum` (default) prints encoders a frame, render passes by whole-time bucket (<20, 20-50, 50-200, >200 us) with stage-A and whole ms a frame, and the `split` / `same_att` / `idle_class` / `role` / `kind` / `alias` shares; `tiny` groups passes under `limit_us` (20) by label / loadstore / split / same_att with their neighbours, hazards and reads. Writes nothing. |
| `framegraph.py <game.log> <frame> [--raw KEYS\|@FILE] [--sites FILE] [--list] [--trans] [--optimistic]` | Encoder-boundary audit and frame-graph bound from one `DM_NVN_PASSDUMP(_ALL)` frame with `DM_NVN_GPUPROF` on it (no CMDLOG patches needed): the host's encoder sequence and why each boundary is there, the dependency graph's critical path vs the summed node time, and a greedy schedule's encoder count; `--list` names each host-split pass, `--trans` the compute <-> render transitions without a dependency. `--raw` (env `FRAMEGRAPH_RAW`): compute key prefixes whose dispatches do raw memory stores (they read / write every buffer); default none. `--sites`: TSV `<end site>\t<reason>` for `E ... pass ends in <site>` lines, replacing the built-in table (source line numbers of the host it was written on: refresh it for another host). Depth passes with no level / slice never merge unless `--optimistic`. Writes nothing. |
| `rank.py <game.log> --key-frame F [--frames F1-F2] [--top N] [--keys-out FILE] [--tsv FILE] [--exp FILE] [--passes LO-HI]` | Ranked per-encoder GPU table (median over frames, matched by frame-local index, kind and size) and per-shader-key attributed ms, as markdown, from `DM_NVN_GPUPROF=<f1>-<f2>` and `DM_NVN_PASSDUMP=<key frame>` (+ `_ALL=1`). `--keys-out` writes `key\tus`; `--tsv` every key-frame encoder with its keys; `--exp` adds an expansion table's columns. |
| `replayprof.py <time-profile.xml> [top]` | CPU samples of the `NVN queue replay` thread from a Time Profiler export (`xctrace export` of the `time-profile` table): innermost dmhost function (and the system library under it), inclusive dmhost functions, and the "option (a)" split (binding resolution / Metal encoding / commit / planning / parse). Writes nothing. |
| `tests/test_frame_capture.py` | Cheap checks: compile, shell parse, CLI usage, `capture_e.sh` path guards, no local paths. |
| `tests/test_merged_tools.py` | `framegraph.py`, `rank.py`, `replayprof.py`, `pass_census.py` on tiny synthetic logs / tables. |
| `tests/test_diagnose_frame.py` | Unit and end-to-end tests for `summarize_draws.py`, `summarize_draw_deltas.py`, `pass_census.py`, `counters_join.standalone_summary`, and `diagnose_frame.py` (including `--catalog`, `--compare`, and `--no-write`). |

## Host patches

Base: `4c43035fa531bd98c3f98968710de8b1a547c765` (upstream `main`, 2026-12-03). 20 commits; the last two add
per-draw vertex/instance counts (`0019`) and draw state-delta bitmasks between consecutive same-PSO draws (`0020`).

```sh
git checkout -b frame-capture 4c43035fa531bd98c3f98968710de8b1a547c765
git am research/frame-capture/patches/*.patch      # from a copy of the toolkit outside this checkout
make -C dm/host GAME=<title id>
```

On a newer `main` they need a rebase (they touch `nvn_mtl.m` in many places).

## What the capture records

```text
DM_NVN_CMDLOG=<start>:<frames>[:mid=relaxed|precise|off][:pre=<frames>][:buf=on][:tpre=off][:<file>]
```

- `<start>:<frames>`: the frame window (e.g. `1800:300`). `<file>`: output, `cmdlog.tsv`.
- `mid=` (default `relaxed`): the after-vertex GPU stamp `gpu_mid`, which splits a render pass into vertex and fragment.
  `precise` changes only that stamp. `off` drops it.
- `pre=<frames>`: open the capture early (rows discarded) so writers of textures and buffers from before the window are known.
- `buf=on`: per encoder (and per dispatch: ordinal in arg bits 48-63) buffer ranges (uniform, storage with its reflected
  access, vertex, index, indirect, copy / fill / update / report) and dispatch textures (kind 7).
- `tpre=off`: no `gpu_pre` stamp.

Rows (one per op, per thread; a `# DM_NVN_CMDLOG frames a-b` header and a `cond` row with the active `DM_*` switches):
`pass` (encoder kind R / C / B / M / H:<kind>, label, NVN and Metal queue, attachments with `t<id>`, load / store),
`barrier` (`prod=`, `hazard=`, `ld=`, guest bits `gbits=`), `cpu_enc` (Metal encode begin / end), `enc_begin`, `gpu_enc`
(GPU begin / end), `gpu_mid`, `gpu_pre`, `cb_done`, `rkey` (record hash), `nq_sig` / `nq_wait` / `nq_prod` (cross-queue
sync), `gate_sig` / `gate_wake` / `gate_exec` (replay held at the main thread's gate), `disp` (compute key, grid, flags,
NVN queue in fence bits 16-31), `prog`, `tread` (texture read with its writer eid), `store` (real store actions), `buf`.
Cost: ~0.3-0.6 ms a frame of CPU on the replay thread.

### gpu_pre: "prior work drained by", not "pass start"

`gpu_pre` is the command buffer's `writeTimestampIntoHeap` right before a render encoder is created. Metal runs it as a
command-buffer-level completion stamp: it fires a fixed ~20 us after all earlier work in the buffer has finished, and
the next render encoder is not ordered after it. So it is an upper bound on when the prior work drained, not the start
of the pass: passes whose vertex stage is shorter than ~20 us finish their vertex stage (some finish entirely) before
it fires. Measured on two OoT stills: pre - max end of prior encoders in its CB is 12 / 20 / 67 us (p10 / p50 / p90)
in every class, and `b < max prior end` never happens, so the slot, ring, eid pairing and clock are right.
The joiner (v7) therefore starts a render pass at the max end of the encoders before it in its command buffer
(stage a = `[prior_e, b)`) and drops `pre` when `pre > e` (that gap keeps its hazard class).

## Stages (frames_attr.tsv, timeline.tsv)

A frame's window is its first GPU start -> the next frame's first GPU start. A sweep over the encoders' stage
segments puts each ns in one class (overlap goes to the earlier-starting encoder, once):

| Stage | What |
|---|---|
| `a_vertex` | `[prior_e, mid]` of a game render pass (launch + vertex; `[b, mid]` before v7) |
| `b_fragment` | `[mid, e]` minus f (no usable mid: `[b, e]` minus f, counted in `b_unsplit`) |
| `c_compute` | game compute / copy encoders (`C`, or `B` holding dispatches) |
| `d_host` | host-made encoders `H:*` (uploads, snapshots, UB landing, present, MetalFX `M` gaps, host passes) |
| `e_barrier` | in-buffer gaps before an encoder whose entry barrier waits on all queue stages |
| `f_loadstore` | attachment load + store bytes / 100 GB/s per render pass, capped at its fragment segment (an estimate) |
| `g_idle` | the other gaps: `gate`, `wait`, `cpu_encode`, `commit`, `present`, `cb_seam`, `in_buffer`, `other`; `unclassed` = gaps beside a command buffer with an unstamped encoder that has work |

## Gates (printed by the tools; read them before using a capture)

- `SUMCHECK` (frame_capture): `err_ms` = (a+b+c+d+f - union busy) + (e+g+unclassed - union gaps) + (sum - window),
  two independent computations; pass = `|err| < 0.1 ms` on >= 95 % of frames (current captures: 100.0 %). `CHECK`: idle
  classes sum to `idle_ms`, span - busy = idle + hole (0.000000 ms).
- `GATE pre >= prior_e` (frame_capture, v7): on >= 99 % of render encoders with a pre and a prior encoder.
- `GATE render_ub` (frame_capture): the upper-bound idle class before render passes, <= 0.05 ms a frame after reclassification (0.000 today).
- `STAGE_C_RECON`: stage c split by role; the reconstruction delta is 0 and `disp_nq` has real queue tags (no `~`).
- `MATCHED_BUSY_MS` (counters_join aa): >= 95 % of busy ms matched by key|stage|class between the A/A runs, no unmatched pass-stage >= 1 ms a frame; exit 4 otherwise.
- `OVERLAP` / `COVERAGE` (capture_e.sh, counters_join, join_counters.sh; the "DK2 gate" when it was set for Donkey Kong Bananza):
  >= 30 labeled Instruments frames in the window per run (capture_e), and for a readout >= 40 frames and >= 90 % of busy ns with counter time.
  `xctrace --attach` takes ~120 frames on OoT, ~260 on DK before it records, hence negative `CNT_AT`.

## Running a capture

Plain capture: launch the patched host with `DM_NVN_CMDLOG=1800:300:mid=relaxed:<run>/cmdlog.tsv` (and the host's
`frames.tsv` in the same run folder), then `python3 frame_capture.py <run>` and `python3 cmdlog_check.py <run> 1800 300`.
Use a parked still (no input after load) and fixed settings (frame cap, no dynamic resolution, no frame generation)
so passes repeat frame to frame. Captures of Kokiri and Castle Town in OoT and one Donkey Kong Bananza still were used.

Counter capture (`capture_e.sh`, zsh): needs an Instruments template with the GPU counter profile set by hand (the
CLI cannot set it) and >= 25 GB free. Variables (no defaults point into a game folder):

| Variable | Default | Meaning |
|---|---|---|
| `WORK` | required | runs go to `$WORK/runs/<TAG>`, scratch to `$WORK/scratch/frame-capture` |
| `HARNESS` | `$WORK` | must hold `route4.sh` (launches `APP` with the env, `KEYS`, `SAVE`, `END`; writes `frames.tsv`, `memstat.tsv`, `game.log`; stops on `<run>/abort.txt`) and `ownhost.sh` (prints this run's dmhost pid). Not in this toolkit: they belong to the local run harness. |
| `APP`, `PSO`, `KEYS`, `SAVE` | required | Mac app with the patched host, pipeline archive (APFS-cloned per run; not with `SHADER_PROF=1`), input keys, save folder |
| `SCENE`, `TAG` | required | scene label, run name |
| `TEMPLATE` | required | Instruments template (path or name) with the counter profile |
| `TEMPLATE2` | `Game Performance Overview` | second 2 s attach, table of contents only |
| `WIN`, `END` | `1800:300`, F0+4200 | CMDLOG window; last frame (the run is held past it until `xctrace` exits + `HOLD_S`) |
| `CNT_AT`, `CNT_S` | -60, 3 (12 with `SHADER_PROF=1`) | attach frame relative to F0; recording seconds |
| `CNT_STALL`, `CNT_MAX`, `CNT_KILL` | 300, 900, 60 | watchdog past the limit: SIGINT after this long without trace growth or at limit + `CNT_MAX`; SIGKILL `CNT_KILL` s later |
| `HOLD_S`, `END_EXTRA`, `CNT_MINKB` | 60, 12000, 1024 | hold after the trace, END slack, minimum trace size |
| `CAP_VOL` | unset | run folder on another volume (`<dir>/<tag>`, `runs/<tag>` a symlink); 25 GB free there, 8 GB on the work volume |
| `SHADER_PROF` | 0 | 1 = cold pipelines (compiled in the run), a second shader-list snapshot, and default `WIN=1800:600` (unless `WIN` is explicitly set) so the window covers Instruments' ~6s shader-profiler startup latency |
| `KEEP` | 0 | 1 keeps `cnt.trace` |
| `CHECK_DIR` | `$WORK/checks` | where `check-<TAG>.txt` (the gate lines) goes |
| `CONDITIONS` | unset | optional script printing GPU clock / power / die temperature for a run |
| `REF` | unset | uninstrumented capture of the same scene for `counters_join.py ratio` |
| `EXT_RUNNER`, `HB` | unset | another game's runner (`env HB WIN END zsh $EXT_RUNNER <TAG>`) and its dmhost, instead of `route4.sh` |
| `DRY` | 0 | 1 = checks only |
| `RQ_LOCKED` | 0 | must be 1: the run expects an otherwise idle machine |
| `XCTRACE` | `xcrun xctrace` | override (smoke stubs) |

Counter-run frame times are never a verdict: Instruments' counter profiler halves the frame rate (~14 fps on OoT).

## Open

- **Late `gpu_pre` stamps (15-18 % of render passes).** On tiny passes (~18 us) `pre` lands after the pass's own end
  (KK 5,566 / CT 5,635 passes), 265-336 us after the last prior end. Checked offline (`p43/`): not unstamped encoders
  (0.1 % KK / 0.3 % CT have one after the last stamped prior), no other stamped work in the gap; up to ~12 later
  encoders of the same CB finish before it, and consecutive late stamps are ~25 us apart. Read as the CB timestamp being
  serviced late, at the next GPU idle point. The joiner drops those `pre`s; the share is reported on the `OPEN` line.
- **Shader-profiler shader labels (T-333).** Instruments' `metal-shader-profiler-shader-list` is a snapshot taken ~1 s
  into a recording and often comes out empty (`SHADER_PROF=1` takes a second snapshot and widens `WIN` to `1800:600`).
  Verified live (`t333-kk-lbl1`, `metal-object-label`: 31,044 rows): Instruments never exports `MTL*PipelineDescriptor.label`
  (`patches/0021`) into `metal-object-label` (only `object-type=11` encoders/counters) or `metal-shader-profiler-intervals`
  (`label` is empty; `name` and `pso-label` print only the MSL entry-point symbol `<function> (<id>)`, e.g. `main0 (1034)`).
  Getting direct per-shader profiler resolution therefore requires keyed MSL entry-point names (`main0_<stage><key8>`),
  which `counters_join.py` parses via its `entry` tier (`LABEL_SOURCES` reports `direct`, `objlabel`, `entry`, and `vote`).
- Not covered: the second NVN queue, guest CPU vs host translation time, more scenes, an Xcode GPU frame capture cross-check.

## Log tools without the capture patches

`framegraph.py`, `rank.py` and `replayprof.py` read a plain host's log or a Time Profiler export. Examples:

```sh
# OoT example: a run with DM_NVN_GPUPROF=2400-2459 DM_NVN_PASSDUMP=2400 DM_NVN_PASSDUMP_ALL=1
python3 rank.py <run>/game.log --key-frame 2400 --frames 2400-2459 --top 40 --keys-out <run>/keys.tsv
# OoT example of --raw: the compute shaders with direct raw stores (#1833) on its 11-09 chain
python3 framegraph.py <run>/game.log 2400 --raw 58f47abf,e855420a,cee08c63,510c344f,92247831,5a2e3705,83df46a0 --trans
python3 replayprof.py <tp.xml> 40
python3 pass_census.py <capture run> tiny 20 18
```

## Tests

```sh
python3 research/frame-capture/tests/test_frame_capture.py
python3 research/frame-capture/tests/test_merged_tools.py
python3 research/frame-capture/tests/test_diagnose_frame.py
```
