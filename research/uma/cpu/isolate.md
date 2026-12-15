# T-349 CPU resolution and argument writes

The sampled replay thread offers little direct evidence for a CPU win from segmentation alone. Its largest argument cost in these captures was maintaining texture and sampler tables. The strongest separate buffer-related lead is checking for outstanding writes before taking a uniform snapshot. A different backing layout still needs those checks or equivalent ordering guarantees.

## Historical M2 replay samples

| Disjoint portions of the argument path | Kokiri | Castle Town |
|---|---:|---:|
| Texture or sampler pool (pool_gpu) | 513 | 236 |
| Uniform snapshot (ub_snap), including hazard checks | 71 | 48 |
| Named address resolution (cb_gpu_addr_miss and mtl_gpu_addr_len) | 7 | 4 |
| Render argument setter (enc_r_args) inside argument functions | 1 | 1 |
| Argument function self, including inlined work | 63 | 57 |
| Remaining callees | 112 | 68 |
| **Total argument samples** | **767** | **414** |
| **All replay samples including waits** | **2,135** | **1,962** |

Assuming pool and snapshot work stays unchanged, the rest of the sampled argument path totals 183 and 130 observations (8.57% and 6.63% of replay samples). This is a deliberately broad ceiling on the observations in scope within these functions. It includes unrelated calls, locks and texture handling. It cannot bound frame savings or cover work in other functions and threads. Outside the argument path the parser also found five named address-path observations in each scene and three and two more enc_r_args observations respectively.

The seven and four named address observations include child calls and exclude inline fast paths. The 63 and 57 self observations mix inline lookups, descriptor writes, branching and other work. The setter binds the argument block, so counting setters cannot measure slot writes. Snapshot checks for pending or live writes account for 42 and 27 observations inside ub_snap, versus four and one in named snapshot copy helpers. This is enough to prioritize measuring hazard tests separately. These samples cannot establish the cost of every copy or justify dropping a check.

## Comparator and next measurement

In dm/gfx/nvn/nvn_mtl.m at 50ce70ba9, cb_gpu_addr checks exact and in-range hits before resolving misses (23206–23224). The storage patch path skips clean read-only slots and has a per-stage, per-register range cache (23646–23668). A hit still needs slot updates for changed addresses and write tracking for writable storage (23679–23691). cbuf_slot_u can call ub_snap after resolving the address (23230–23266). bind_args takes the entire argument block address (22471–22476). Segmenting backing memory alone cannot eliminate the changing offset or turn a snapshot into a safe long-lived direct reference.

On the same warmed stationary scene, compare shader-only against shader plus segments. Count exact, range and fallback resolutions, changed slots, copied bytes, skipped and emitted block setters and hazard checks. Sample exclusive per-thread CPU around those phases with nested time subtracted, separating replay and Metal encode workers. Check instrumentation overhead with an uninstrumented control. Keep synchronization, draw counts and images identical. Only credit changes that survive frame pacing and GPU idle measurements.

## Reproduction

Run `python3 -B isolate.py ~/Games/OOT/0400486024DEC000-work` and compare [recorded counts](isolate-results.txt). The script checks the host UUID in both T-298 macOS sample files, subtracts immediate children from every stack node, verifies nonnegative counts and reconciles totals. Each observation goes to a single category. The argument subtotals agree with [the original baseline](README.md).

Both profiles used 084fd8fc0, separate encoding enabled, one route per scene on the M2. The T-298 note reports substantial sampler perturbation. The later 50ce70ba9 comparator is source inspection only. Avoid converting these counts to milliseconds or multiplying by T-301 frame timings.
