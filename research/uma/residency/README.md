# T-349 selective residency on Apple M2

Run `bash run.sh` for the short test and `bash run.sh --wire` for the short system counter test. Run `bash run.sh --settle` for the longer observation period. Each prints a temporary directory containing samples.txt. Use `python3 analyze.py /path/to/samples.txt`. The scripts exit on a failed command, incorrect output or a non-normal pressure reading. They do not induce memory pressure.

A fresh process maps 512 MiB of anonymous writable memory and initializes the first and last word of each of 32 segments of 16 MiB. This touches 64 pages, 1 MiB on this M2. A queue-attached Metal residency set backs indirect GPU reads and writes. A single sparse window reaches four segments, spaced 128 MiB apart. Each dispatch reads the eight boundary words, returns their old values and adds 17 in place. The CPU checks both outputs after completion. The test repeats the first window, visits seven other windows, then revisits the first and checks all 64 final values. The previous command completes before any allocations leave the set.

| Mode | Metal buffers | Set membership |
|---|---|---|
| whole | One 512 MiB wrap | Entire mapping |
| all | 32 wraps | All 32 |
| grow | 32 wraps | All segments visited so far |
| rotate | 32 wraps | Only four in the current window |
| release | Wrap on demand and release old references | Only four in the current window |

The [pilot](m2.txt) used the first four modes and retained wrapper references through the removed sample. The [short follow-up](m2-wire.txt) adds release, clears wrapper references before the removed sample, and samples system counters three times at 0.5-second intervals before each selected mapping observation. The [longer test](m2-settle.txt) samples nine times over 4.5 seconds and uses the last three readings. All tests use forward and reverse process order.

## Reading the data

Each data row gives mode, step, phase, resident mapping bytes from mincore, process physical footprint, Metal set allocatedSize, elapsed nanoseconds, and pressure level. Commit timing includes membership changes and any wrapper creation or release that occurs there. Done timing is command buffer submission through completion. Wire sampling delays are outside both timers. The analyzer reports medians for transitions to unseen windows (steps 2 through 8). The first dispatch includes cold driver work.

Wired lines contain mode, step, host wired pages and compressor pages. Deltas compare the median of the final three system samples with the post-wrap baseline from the same process. These counters include unrelated activity and may lag. Metal set bytes describe requested allocations. Resident pages include unwired memory. None of these measures alone gives exact bytes pinned by the process.

## OoT binding coverage

From the OoT work directory run `python3 "$TOOL/windows.py" --vertices runs/t191sc2-{kokiri,town,zora,dodongo,house}`. The [vertex-inclusive analysis](vertices.txt) adds logged vertex extents to the [constant and storage analysis](windows.txt), reproduced by omitting --vertices. The latter matches the earlier [layout report](../layout/README.md) after page rounding. Run `python3 test_windows.py` for grouping, boundary and parser checks.

| Frame 2400 | Pages (MiB) | 1 MiB cells | 4 MiB cells | 16 MiB cells | 16 MiB added across groups |
|---|---:|---:|---:|---:|---:|
| Kokiri | 146.45 | 296 | 512 | 1040 | 4912 |
| Castle Town | 189.75 | 388 | 708 | 1344 | 6336 |
| Zora | 99.66 | 202 | 372 | 800 | 3840 |
| Dodongo | 59.86 | 141 | 288 | 704 | 2816 |
| House | 94.66 | 194 | 368 | 848 | 3632 |

All columns are MiB, including the unions rounded out to fixed guest-address cells. The last column sums cells newly required relative to the preceding group, starting empty and dropping absent cells immediately. Groups use the logged pass ID in first-seen order. A cell returning after a gap counts again. This models membership churn, not transfers, true submission boundaries, or a safe eviction schedule. The host's actual large-pool chunks can overlap.

None of these declared extents intersected the logged 2432 MiB interval in these five frames. Interval sizes use the integer MiB printed at registration. These logs omit raw targets, texture backing, other input streams and concurrent frames. Pool lifetimes and aliases are unresolved. In particular this cannot prove that a large pool is unused. The local host's gmem_map_gpu can make full pools resident when building a raw map. Before changing that path, record ranges reached by raw loads and stores, and compare with live bindings and completed submission fences. A prior frame's access list alone cannot prove the next frame's addresses.

## Findings

See [how much of the roughly 10 GiB is data](zero.md) for the separate guest-file scan and Metal allocation accounting.

Across the pilot and both idle runs, the initial CPU writes occupied 1 MiB and wrapping alone added no resident mapping pages. Whole and all reached 512 MiB on first GPU use. Grow, rotate and release (when tested) reached 64.875 MiB, including 0.875 MiB of initial pages outside the first window. The mapping was 512 MiB resident in every mode after all windows. Rotate and release held 64 MiB in the set at that point. Clearing the set did not immediately evict mapping pages.

The pilot's first submission through completion took 12.1–15.5 ms for whole and all versus 1.93–2.26 ms for grow and rotate. The latter moved work into later transitions. Median membership update and commit for a fresh 64 MiB window took 1.43–1.48 ms per pilot process. The no-change control was below 1 microsecond. This is a cold sparse test with serialized completion. No gameplay timing follows from it.

Idle sampling was misleading. In one rotate run the system wire count at step 8 fell from 155,140 pages at 0.5 seconds to 126,711 at 1.5 seconds. Even whole showed little increase over baseline by the last three samples of the 4.5-second window. The system counts are too noisy to estimate a process-specific saving while idle.

## Active comparison

Run `bash run.sh --active`. At steps 0 and 8, each of five samples follows 25 additional verified submissions spaced by 20 ms sleeps. At baseline and after removal each sample instead follows a 0.5 second idle interval. The other modes were measured before the harness gained this option. Reproduce summaries with `python3 analyze.py m2.txt m2-wire.txt m2-settle.txt m2-active.txt`.

[All 2,600 active-test dispatches](m2-active.txt) passed. Below are system wired MiB after visiting every window, relative to the same process's post-wrap baseline. Columns follow forward and reverse order. The last column uses the subsequent removed reading as an alternative baseline to check for drift.

| Mode | Forward | Reverse | Active minus removed, both runs |
|---|---:|---:|---:|
| whole | 520.8 | 516.4 | 511.7, 517.2 |
| all | 524.3 | 497.1 | 513.7, 540.1 |
| grow | 522.8 | 488.3 | 529.5, 497.3 |
| rotate | −101.4 | 89.1 | 56.8, 88.7 |
| release | 55.3 | 50.7 | 56.9, 43.0 |

The negative rotate result reflects system drift. Its removed delta was −158.2 MiB. With either baseline, membership limited to the active window showed much lower system wiring than retaining all visited segments. This supports testing selective residency where reachability is known. It gives no evidence that destroying and recreating the wrappers is necessary. The 448 MiB reduction in set membership is exact for this synthetic workload. Savings for a game and behavior under pressure remain unmeasured.
