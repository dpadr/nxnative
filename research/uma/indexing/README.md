# T-354 Direct lookup on existing backing

T-350 B3 probes a tagged hint for a 2 MiB address region, then uses the result to load the exact pool entry. T-354 tests whether fetching one complete candidate directly is worth the bandwidth. This changes lookup metadata alone. The underlying Metal buffers, guest addresses and canonical sorted map stay unchanged.

Proposed side table per immutable map snapshot: 8192 records of 32 bytes (256 KiB extra per live table). Each holds a 32-bit region tag, 32-bit original map index (zero invalid), and 64-bit start, exclusive end and delta. Build from final split rows. For the offline variant the last candidate wins. Probe by low 13 bits of region number. On high address, invalid entry, tag mismatch or failed containment use the existing exact search. Shared regions can hit one candidate. Missing a candidate does not establish that an address is unmapped. Keep original entry bounds for every member access and the original index for write tracking.

[model.py](model.py) checks 30,000 synthetic start addresses against an independent linear scan, including holes, adjacent entries, collisions and addresses beyond 40 bits. Run with python3 model.py. This tests row selection only. It measures neither GPU speed nor representative hit rate.

## Decision

Compare the fastest correct current lookup including T-350 when available against this side table on identical inputs. Prioritize OoT b1f06157 vertex and 77e64b1d compute when matched stage inputs are available. Include raw Pragmata and Cyberpunk keys. Measure misses, register use, spills, GPU time, CPU table build time and live table bytes. Check vector edges, stores, atomics, aliasing, sparse remaps and submission lifetime before integration. If this wins on existing chunks, credit indexing alone. Only then compare changing backing.

[Closed PR 1833](https://github.com/seedds/nxnative/pull/1833) instead exposed Metal GPU addresses for opt-in games. Its M2 results used an earlier baseline. Preserve guest-visible addresses and compare against current main. Do not infer a speedup from that PR.

## T-354 experiments

See the [five-shader suite](../README.md#five-shader-benchmark-suite). The [compiler harness](stats.py) pins main 5038545491a5 and B3 33a566376852 inputs by [SHA-256](pins.json). The [MSL generator](variant.py) changes the first lookup helpers on B3 and preserves the original straddle search. Its output assumes 8192 extra records in the map buffer. Never load it in an unmodified host.

The working copies live in the OoT work folder under t354. Run `python3 -B t354/stats.py dry` there to check transformations and regenerate the local pins before submission. The queued run checks those hashes. Keep game inputs and generated shader outputs in the respective game work folders. Use rq for all compilation and GPU work.

From this directory `bash gpu/run.sh --offline` checks both packed table paths against a bisect-based oracle for 196,608 synthetic queries. [Recorded CPU results](gpu/offline.txt) agree on original index, translated address and remaining span. The mixed case uses deliberately selected collisions and gaps. Its fast-path counts do not predict game coverage. The GPU harness uses a simplified binary fallback and compares B3, direct and repeated B3 in balanced order. It does not dereference the translated addresses or validate game stores, atomics, remap lifetime or actual occupancy.

Queued on the Air: 20261214-004521-codex-t354-stats (AGX counters) and 20261214-004418-codex-t354-lookup (synthetic GPU validation and timings). No measured GPU conclusion yet.

## AGX results, 2026-12-14

Job 20261214-004521-codex-t354-stats exited 0. Verified all 16 compiled input sources against pins, and all 14 [counter rows](agx-results.json) against compiler outputs and the job log. Function constants 216=1,218=1,219=1. Use these matched runs for comparisons. Historical reference numbers in the suite use different builds.

| Key | Main / B3 / direct instructions | Direct vs B3 | B3 → direct registers | B3 → direct spill bytes | Extra load instructions |
|---|---|---:|---|---|---:|
| OoT VS b1f06157 | 6569 / 4943 / 6044 | +22.3% | 128 → 128 | 720 → 720 | 199 |
| OoT CS 77e64b1d | 10472 / 8839 / 9921 | +12.2% | 128 → 128 | 832 → 800 | 207 |
| Pragmata PS 8e182922 | 8927 / 8081 / 8545 | +5.7% | 112 → 112 | 32 → 32 | 82 |
| Pragmata PS 49360958 | 7904 / 7035 / 7473 | +6.2% | 120 → 124 | 32 → 32 | 84 |
| OoT PS 1e4d2630 control | 2960 / 2960 / — | — | 128 both | 144 both | — |

B3 has the smallest instruction count on all four raw shaders. Direct records add loads and branches while retaining an exact fallback. Only compute spill improves, by 32 bytes. There is no evidence here that direct indexing relieves vertex register pressure. Keep B3 as the comparator. Static counts do not measure runtime latency, occupancy, or image correctness. Job 20261214-004418-codex-t354-lookup remains pending for synthetic timings.

## Final M2 lookup results, 2026-12-14

Job 20261214-004418-codex-t354-lookup completed with exit 0, superseding the pending status above. The verification and timed runs both passed the CPU oracle for index, translated address and remaining span. All 162 [sample rows](gpu/m2-samples.txt) matched the job log exactly and covered every scene, round and arm once.

| Pattern | B3 µs | Direct µs | Paired duration change | Maximum absolute B3 repeat change |
|---|---:|---:|---:|---:|
| Local | 31.53 | 32.50 | +3.17% | 2.17% |
| Scattered | 66.59 | 84.86 | +27.44% | 3.40% |
| Mixed | 69.93 | 81.20 | +16.12% | 3.59% |

Times are medians per 65,536 queries. Changes are medians of 18 within-round ratios per pattern. Direct took longer than both B3 runs in all 54 rounds. Using the mean of the two B3 times per round gives +3.14%, +27.41% and +16.16%. Both paths hit on every local and scattered query, so fallback misses cannot explain those slowdowns.

Keep B3 for further comparisons. This 32-byte direct record design has no measured advantage on the M2. The synthetic kernels use simplified fallback and do not dereference the result. Whole-shader GPU time, occupancy, other devices and segmented backing remain untested here.
