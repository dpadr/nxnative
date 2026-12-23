# Frame Execution Efficiency census (`frame-eff`, T-422)

Lightweight Phase 0 probe against current `origin/main` (`a7d528c76`, chain `704fe5a1b6bd`).
Completely off by default (`g_eff_on` fast-path check; zero allocations in hot paths).

## Relation to `frame-capture` (T-301)

`research/frame-capture/` (`DM_NVN_CMDLOG`) is a heavy 21-patch capture branch (based on `4c43035fa`, ~0.3–0.6 ms/f CPU) that writes per-op TSV rows for a single-frame window and joins them with Instruments counters and shader-profiler samples (`frame_capture.py`, `loadstore_table.py`, `pass_census.py`, `diagnose_frame.py`, `framegraph.py`).

`research/frame-eff/` complements it with a minimal, always-rebaseable `instrument.py` + `eff.inc` probe that runs over hundreds of frames with negligible overhead and collects what `frame-capture` does not cheaply report:

- `rp_end_at(fn, line)` reason-code histogram across many frames: `calls`, `zero_draws`, `load_bytes`, `store_bytes`.
- Every `MTLStageAll` barrier site (`after` / `before` / `both`) hit rate per frame.
- Command buffer commits/frame, render/compute/blit encoder counts/frame.
- `MTLResidencySet` commit count/frame, total µs/frame, and max single-commit µs (`g_res`, `g_snap_res` add/remove).

## Capture

Never edit a main checkout directly; instrument a disposable checkout of `origin/main`:

```bash
TOOL=/Users/d/GitHub/nxnative-toolkit/research/frame-eff
src=dm/gfx/nvn/nvn_mtl.m
python3 "$TOOL/instrument.py" "$src" --stats > "$src.new" && mv "$src.new" "$src"
make -C dm/host GAME="$GAME"
```

Run with:

```bash
export DM_NVN_EFF_STAT=1
export DM_NVN_EFF_OUT="$WORK/eff.tsv"   # optional; prints to stderr if unset
export DM_NVN_EFF_SKIP=120              # optional warmup frames (default 120)
```

Periodic summaries are written every 300 sampled frames and at exit, so even timed/killed runs emit a complete table.

## Summarize & Kill Lines

```bash
python3 "$TOOL/summarize.py" oot="$WORK_OOT/eff.tsv" dk="$WORK_DK/eff.tsv"
```

Phase 1 triggers if any of:
- Non-RT `rp_end` ≥ 10% of passes or ≥ 25 MB/f load+store
- Any `MTLStageAll` site ≥ 5×/frame
- Residency commit ≥ 0.3 ms/f or max spike ≥ 2000 µs

## Validation

```bash
python3 -B -m unittest discover tests
bash tests/check.sh /path/to/disposable/nxnative 0400486024DEC000
```
