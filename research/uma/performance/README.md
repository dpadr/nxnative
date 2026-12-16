# T-349 · Does flat guest memory pay for itself?

[Current results and next experiments](findings.md) cover P9 gameplay and the P10 compiler survey.

## Decision

Measure speed first. Keep the current architecture until matched end-to-end data support a change. The earlier T-350 hypothesis is closed. The [single-buffer experiment](../flat/README.md) established addressability on one M2. The [file-backed control](../census/origin/README.md) shows why an unused resident resource can still consume RAM. Neither predicts frame time.

Use a detached OoT worktree at c0c465fae981cc9b35f61e4042525d8ab8767568, matching the census and T-347 A (chain 802d58183c87, inputs 806c15426c22). Shared main 4558d6a9587c265d8972ae3d01acea8ade2563e1 has verified apps for both titles (chain 97977ce15a1e) but predates sparse segmentation and deferred residency. Reserve it for compatibility work. PRAGMATA's 6304ee3c5 warm recheck recorded GPU execution errors. Require clean warm repeats before using that build, or rebuild from a modern common parent. Compare arms only within the same game, parent, host binary and library. Recheck gains on upstream main before adoption. Verify host and library stamps independently of wrapper metadata.

## Phases and exits

1. **Pilot and controls.** Build a single runtime-switchable Mac host for stock A, residency-only R and flat raw backing B0. Check the heap range, device limit, alignment, protection, exit status and counters. Test boundaries including the 4 GiB split and fallback for holes, aliases, sparse and nonheap ranges. Start with Kokiri. Stop on a fault, missing coverage, pressure or image mismatch. A pilot pass permits paired testing only.
2. **Isolate costs.** In R wrap the actual open heap once and submit it with the residency set, leaving stock lookups intact. In B0 reuse that buffer for eligible raw table entries. Keep logical ranges, shader ABI, cache hints, synchronization, guest files, render targets and staging intact. A→R measures residency overhead. R→B0 isolates replacing pool backing in raw maps. B0 still performs shader lookup. A null B0 result cannot rule out a shader fast path.
3. **Performance prototype B.** Record raw and direct binding coverage. For ordinary validated buffers retain logical length and offsets and use 64-bit GPU addresses. Avoid duplicate creation and promotion where proven equivalent. Build a separate stamped shader variant for direct translation of proven in-bounds heap accesses. Keep fallback for unresolved and out-of-heap references. Preserve cross-boundary access semantics and invalid-address behavior. Compare CPU-only and shader-only deltas separately and then combined. Perform the chain regeneration, rebuilds and regression suite for any translator edit.
4. **Replicate.** Test Castle Town, PRAGMATA's pinned scene and a traversal. Include A/A and alternate ABBA and BAAB, at least four paired blocks per scene. Use the same host switches, isolated cloned warm archives, fixed saves, resolution and input, no frame generation or diagnostics in timing captures. Exclude first-load frames by fixed marker before looking at timing. Check screenshots at matched frame markers against A/A tolerance, workload counts, shader misses and RED lines. Separate warm-up and cold-load cost. Collect CPU submit, GPU duration, wall frame p50/p95/p99, peak footprint and wired memory, swap deltas and pressure. For capped samples report CPU/GPU headroom only. Collect hardware counters and power in separate passes if available. Preserve rejected runs and reasons. Reject pressure, thermal throttling or background load imbalance for speed inference, retain them for feasibility.
5. **Decision.** Use per-run paired ratios and uncertainty across blocks, never treat adjacent frames as independent. Require a repeatable gain beyond A/A variability and no material p95 regression. Provisional bands for combined B are below 3% stop, 3–5% extract narrow changes, at least 5% test segmented C, at least 10% prioritize a current-main replication. Include energy at equivalent performance. No architecture decision from a partial path or an underpowered result. Compare C against both A and B to price selective residency separately.

## Device policy under test

Treat Macs above 8 GiB for Switch 1 and around 24 GiB for Switch 2 as candidate cohorts. Gate on measured buffer limits, actual mapped heap, remaining system headroom, pressure and spikes during transitions. Include smaller Macs and Switch 1 as separate follow-up cells. No RAM-only default. Phone budgets, memory pressure and thermals require separate user-run, unsigned iOS tests. No device deployment from this experiment.

## Scope and invariants

Scratch only. Preserve exact live NVN bounds and offsets. Reject incompatible heap changes in the experiment by ending the diagnostic run before unmapping. Keep the wrap alive for all outstanding submissions. Leave sparse, physical and alias mappings on the normal path. Do not enable the parked guest pager. Coordinate build and run jobs through rq.sh. No release or default changes.

## Pilot runbook

The [scratch patch](flat.patch) applies to the detached OoT parent above. Keep game data outside the repository. The local worktree is `~/Games/OOT/0400486024DEC000-work/t349/flat-main`. Use `git apply` once on a clean copy or inspect the existing diff. [bounds.py](bounds.py) extracts the actual eligibility and split code for eleven C checks with stubbed allocation calls. Run it from the patched tree. These tests exercise range math, including a gap between separate entries, offsets beyond 4 GiB, both pool exclusions, disabled modes and fallback at heap boundaries. They don't exercise GPU access.

The Mac scripts assume the Air's game work folders, T-347 harness, installed venv and external drive. Use the shared runner from the OoT work directory. Queue [build.sh](build.sh) with argument p1 as a build, then [pilot.sh](pilot.sh) with p1 as a run. Use a fresh suffix for any repeat. The build makes a separate locally signed Mac app and writes the checksum after first launch succeeds. The pilot requires that checksum. The app uses the existing external read-only shader image. The local [regression job](regress.sh) checks default behavior against the pinned parent on OoT, Animal Well, TotK, XCDE Switch 2 and DKB. The first four have smoke routes. DKB supplies static coverage. This spans NVN and NVN2 and multiple engines. It does not enable the experiment.

Pilot order is A, A2 (A repeat), R, B0. Each uses 2,400 frames at 1440×810, frame generation off, MetalFX, 60 fps cap, guest files and its own clone of the T-347 A archive. Capture wall and GPU span over frames 1,800–2,099, GPU profiling separately at 2,100–2,339, picture at 2,380. The [checker](check.py) checks the frame window, rows, wraps and table activity, errors, pressure and gross image divergence. Image limits are A/A distance plus 3 dHash bits and 2 mean thumbnail channel levels for pilot triage only. Check new pipelines, detailed pictures, actual workload, pressure, swaps and thermal conditions manually before advancing. A peak sampled map counts address bytes, not access frequency. No claim about shader performance follows from these four runs.

Run `python3 -B -m unittest test_pilot` in this directory. Use the four `runs/t349flat-p1-*/flat-row.tsv` files, game logs, frame and memory traces in the work folder for the review. No wait-after flag is set.

## First pilot results

The [source measurements](p1.txt) can be regenerated with `python3 -B "$TOOL/summary.py" p1` from the OoT work root. Same handheld settings and 300-frame window. Durations are milliseconds. Wired is system-wide MiB at frame 1200.

| Arm | Median frame | P95 | Median GPU span | Median NVN submit and present | Wired | Slow load commits |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| A | 29.376 | 30.760 | 25.677 | 12.670 | 5,887 | none |
| A2 | 29.191 | 30.642 | 25.709 | 12.677 | 5,930 | none |
| R | 29.029 | 30.627 | 25.646 | 12.716 | 11,523 | 145.3, 199.1 |
| B0 | 29.407 | 31.112 | 25.787 | 13.056 | 11,810 | 214.5, 297.5 |

The first run stopped at R because slow residency commits were marked RED. The revised checker reports those specific lines before the frame 1200 memory marker as load stalls and continues to reject later stalls and other RED lines. A, A2 and R passed revalidation. B0 completed independently several hours later under higher background load and about 1.3 GiB swap growth. All four had zero new pipeline lines. Both experimental images passed the pilot tolerance. The range profiler combined many frames and dropped encoders. Discard the aggregate render and main pass columns for this pilot.

B0 routed 735,322,112 of 1,262,309,376 address bytes in its largest sampled map through one heap wrap (58.3%). That gives no measured speed advantage over stock in this pilot. It cannot establish equivalence or attribute a slowdown. A and A2 also differed in draw counts. At frame 2100 B0 still reported 483 vertex lookups per frame. The [B1 follow-up](b1/README.md) tests direct CPU bindings before any shader rewrite.

The original default-path regression report with timestamp 20261215-042723 passed on all five titles, with DKB limited to static checks. This covers the initial patch only.
