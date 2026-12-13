# GPU state (busy, clock, power, run conditions)

Readers for what a test run on the Mac host played under and how hard the GPU worked: GPU busy share from a Metal System
Trace, a known-answer test of the host's GPU busy probe against such a trace, GPU clock / watts / energy per arm of an
in-run A/B (`DM_AB`), the run's conditions (paging, heat, power source, other load, occluding windows), the hot-state table
per 300-frame window and a soak run minute by minute. They only read files a run folder already holds; nothing here starts
the host or the GPU. Python 3 standard library only; `gpubusy.py` and `gpubusy_kat.py` call `xcrun xctrace export`.

Status: research tooling (T-329 move; first written for T-118, T-120 and the GPU busy work). Never on upstream `main`.

## The run folder

The tools read a run folder as the test harness writes it. Every input is optional unless the tool says so.

| File | Written by | Columns / lines used |
|---|---|---|
| `game.log` | the host | `DM_AB: switches set to ab alternate every N frames`, `[ab] phase k <label>: ... frame p50 / p90 / mean ... GPU busy X ms over N profiled frames`; `timing up to frame N: ...`, `translation detail up to frame N: ... mean clock G GHz`; `DM_NVN_GPUPROF clock: ...`, `[gpuprof] ...` encoder and frame lines; `guest memory: anonymous (...)`; `DM_KEYS: cannot read` |
| `frames.tsv` | the host | `<frame>\t@t_s\t<s>` (seconds from the host's start), `@frame_ms`, `@gpu_ms`, `@sync_ms`, `@proc_cpu_ms` |
| `run.env` | the route script | `key\tvalue`: `host_start_epoch`, `started`, `save`, `keys`, `end`, `route`, `area`, `input`, `envtxt`, `extra`, `app`, `settings`, `boot`, `load_start`, `swap_start`, `free_inactive_start`, `top3_start`, `focus`, `mem_before`, `mem_after`, `wired_wait` |
| `gpustate.tsv` | IOReport sampler, 1 Hz | header, then `epoch_s, mhz, active share, pwrctrl` (first three numeric) |
| `thermlog.tsv` | thermal sampler, 1 Hz | header with `epoch_s`, `gpu_w`, `pwrctrl`, `tdie_mean`, `tdie_max`, `tdie2_max`, `batt_max`, `cltm`, `cltm_mhz`, `therm` |
| `vmstat.tsv` | vm_stat sampler, 1 Hz | header, then `HH:MM:SS, _, _, swapins, swapouts, _, _, swap used, wired` (16 KB pages) |
| `therm.tsv`, `power.tsv`, `cpu.tsv`, `winwatch.tsv`, `abort.txt` | the route script's samplers and guards | thermal level; power source (third column); per-second CPU with other processes; on-screen windows; guard abort reason |
| `trace.trace`, `trace_*.trace` | `xctrace record` (Metal System Trace) | `metal-gpu-state-intervals`, `gpu-performance-state-intervals` |

## Tools

| Tool | Reads | Prints / writes |
|---|---|---|
| `gpubusy.py <trace>` | a Metal System Trace | `busy 78.4% of 5.98 s (active 4.69 s); perf state ...`: Active share of the GPU state track. The GPU busy source of truth (the log's GPU p50 is a span, not busy time). |
| `gpubusy_kat.py <run> [--trace T] [--search 0.02] [--frames] [--keep-active out.tsv] [--active intervals.txt]` | `game.log` `[gpuprof]` lines (host run with `DM_NVN_GPUPROF=every:<n>` or `<f1>-<f2>`, BRIEF off), `<run>/trace.trace` | Probe busy vs trace Active over the same frames, one clock shift for all; `probe / trace ... PASS (within 3 %)` or FAIL, misses by gap length, trace resolution. `--active` replaces the trace by `unix start end` lines (tests). `--keep-active` writes the Active intervals near the frames. |
| `abpower.py <run> [--from 2000]` | `game.log` `[ab]` lines, `run.env`, `frames.tsv`, `gpustate.tsv`, `thermlog.tsv` | Per DM_AB arm (each phase without its first quarter): GPU MHz over active time, active share, W, mJ a frame, % PWR_ZONE, die °C, GPU-on and busy M cycles a frame; B - A as `d_k = B_k - (A_{k-1} + A_{k+1}) / 2`, median with a bootstrap 95 % interval and `noise` / `B higher` / `B lower`. |
| `runcond.py <run>...` | `run.env`, `power.tsv`, `therm.tsv`, `vmstat.tsv`, `cpu.tsv`, `winwatch.tsv`, `frames.tsv`, `abort.txt`, `game.log` | One conditions line per run: area, input, settings, A/B, GUEST_FILE, memory, env.txt, power, thermal, swap-in, then flags `<< PAGING`, `ABORTED`, `INVALID`, `LOADED`, `SYNC-STALL`, `OCCLUDED`, `NOT-FULLSCREEN`, `GUEST_FILE OFF`, `LONG UPTIME`, `SWAP AT START`. `runcond.py --info <save> <keys> <end> <route>` prints the `area` and `input` lines a route script writes into `run.env`. Import: `cond(run)`, `line(run)`, `spoiled_windows(run)`. |
| `conditions.py <run>` | `thermlog.tsv`, `gpustate.tsv` | The clock-and-heat line: die start / max, GPU mean MHz over busy seconds, PWR_ZONE share and onset, busy watts, CLTM cap, pressure levels; warns when thermlog stopped early. The frame-capture runner takes it as `CONDITIONS=`. |
| `hotbands.py <run>... [--from 1500] [--tsv out.tsv]` | `game.log` `timing` / `translation detail` lines, `frames.tsv`, `vmstat.tsv` | Markdown table of 300-frame windows binned by the submit thread's clock (~1.7 / 2.0 / 2.3 / >= 2.5 GHz): frame, GPU span, submit CPU, cycles, instructions, swap-ins/outs; fits frame, span and CPU against 1 / clock. `--tsv` writes one row per window. |
| `soak_report.py <run>` | `frames.tsv`, `game.log`, `vmstat.tsv`, `therm.tsv`, `power.tsv`, `trace_*.trace` | Tab table per minute: frames, p50 / p95 / p99 / max, frames over 33.3 and 16.7 ms, GPU p50, process CPU a frame, submit clock and cycles, swap-ins a second, thermal level; then `gpubusy.py` on each trace. |

`soak_report.py` stays its own script beside `hotbands.py` (the inventory proposed a merge): it reports by wall-clock minute
from `frames.tsv` and runs `gpubusy.py` on traces, while `hotbands.py` bins log windows by CPU clock; neither is a flag of
the other.

## Arguments and environment

| Variable | Tools | Meaning (default) |
|---|---|---|
| `RUNS_DIR` | `abpower.py`, `runcond.py` | Folder where a bare run name is looked up (`<RUNS_DIR>/<name>`). Unset: the argument must be a path. |
| `AREA_ALIAS` | `runcond.py` | `<save folder>=<area>,...`: renames a save folder to its area name (unset: the folder's name). |
| `ROUTE_AREA` | `runcond.py` | `<area>:<route>,<route>`: runs with no `save` in `run.env` on these routes played in `<area>` (unset: `?`). |
| `TITLE_END` | `runcond.py` | A keys file whose inputs all end by this frame is title navigation only: `held still` (0 = off). |
| `ENVTXT_SINCE` | `runcond.py` | `YYYY-MM-DD HH:MM` the route script began recording `envtxt`; older runs without it read GUEST_FILE `off` (unset: `?`). |
| `SWAP_FLAG` | `runcond.py` | Swap-in MB/s above which a run is flagged `PAGING` (off). |
| `UPTIME_LONG_H`, `SWAP_NOTE_GB` | `runcond.py` | Long-uptime flag in hours (72) and swap used at start flag in GB (1.5). |

`runcond.py` adds residency churn to a SYNC-STALL flag when a `reschurn` module (the harness's `reschurn.brief(run)`) is on
`PYTHONPATH`; without it the flag is printed alone.

Example settings for an OoT harness (an example, not a default): `RUNS_DIR=<work>/runs AREA_ALIAS=route3-start=kokiri
ROUTE_AREA=kokiri:route,route2,route3 TITLE_END=700 ENVTXT_SINCE='2026-11-12 13:20'`.

## Examples

```sh
python3 gpubusy.py <run>/trace.trace
python3 gpubusy_kat.py <run> --frames
RUNS_DIR=<work>/runs python3 abpower.py <run name> --from 2000
RUNS_DIR=<work>/runs python3 runcond.py <run name> <run name>
python3 conditions.py <run>
python3 hotbands.py <run1> <run2> --from 1500 --tsv bands.tsv
python3 soak_report.py <soak run>
```

## Tests

`python3 -m unittest discover -s tests` builds tiny synthetic run folders (a few rows each) and checks each tool's main
output lines; `gpubusy.py` gets a fake `xcrun` on `PATH`. No GPU, trace or host is needed.
