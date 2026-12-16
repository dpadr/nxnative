# T-349 · Direct UMA in Kokiri, 16 December 2026

**Keep testing direct raw reads in the scratch host. Defer a production memory overhaul.** The strongest evidence is the paired vertex result. Direct addressing eliminated spill in all eight tested spilling vertex shaders. The gameplay result is promising but only one run order yielded qualifying blocks. A separate simplification for ordinary storage reads had much wider reach and a small, inconsistent effect.

## What ran in gameplay

The [B1 host](b1/README.md) wraps the guest heap and handles eligible CPU bindings. Both timing arms use it. A runs stock shaders. B replaces raw lookup, range cache and split fallback throughout selected base shaders with a common address delta and physical bounds check. Out-of-heap reads select a 32-byte zero block. Writes and auxiliary libraries stay stock. The earlier [page directory](b2/README.md) retained fallback. The [two-shader trial](inrun/p8-results.txt) measured a 1.76% frame reduction across six qualifying quartets.

[P9](wide/README.md) audited stock reads before timing. Each shader needed observed alternate binding, successful reads at frames 1850, 1950 and 2050, matching late snapshots and zero recorded violations. Only recovered pre-1200 loading watchdog events were classified separately in untimed launches. The timed checks stayed strict. This establishes sampled route coverage only. Different mappings can introduce holes, aliases or split reads inside physical bounds.

| Scene | Compiled read candidates | Admitted | Sampled helper calls covered | Timing |
| --- | ---: | ---: | ---: | --- |
| Kokiri | 50 | 37 | 23,329,670 / 24,298,706 (96.01%) | Both orders completed |
| Castle Town | 145 | 48 | 52,371,904 / 52,781,812 (99.22%) | Warm-up stopped |

The denominators count successful audited helper calls across three samples. A grouped read counts once. They exclude uninstrumented shaders and do not measure bytes or GPU time. One raw writer per scene was excluded. Castle Town hit a 10.137 s frame at 1081 with 25 new pipelines and queue waits. The guard ended warm-up before timing. The exact cause remains open.

### Kokiri timing

The [P9 block report](wide/p9.txt) uses 120-frame phases from frame 1920, dropping the first 30 frames of each. Only three of eight quartets passed, all BAAB. One ABBA quartet built eight pipelines. Power limiting affected the other four rejected quartets. Qualifying clocks averaged 1392.3 and 1392.5 MHz, with 0.42% more draws under B. All 37 selected keys switched. Image checks passed.

| Metric | Stock | P9 | Change |
| --- | ---: | ---: | ---: |
| Frame time | 29.298 ms | 28.472 ms | −2.82% |
| GPU span | 25.855 ms | 24.858 ms | −3.86% |
| Estimated active GPU cycles | 40.29 M | 39.17 M | −2.79% |
| GPU busy | 97.34% | 97.65% | +0.31 pp |
| Shared vertex-heavy pass | 5.940 ms | 5.656 ms | −4.79% |
| Single-draw fragment pass | 0.872 ms | 0.625 ms | −28.27% |
| Sampled one-to-four-draw pass sum | 10.722 ms | 10.361 ms | −3.36% |

The frame reductions were 0.738, 0.910 and 0.830 ms. Passes can overlap and include multiple stages. These timings cannot isolate vertex cost, occupancy or the cost of tile boundaries. P8 and P9 were separate experiments.

## How much spill could disappear?

[P10](spill/README.md) combined 618 distinct prefixes across the historical T333 KK4 trace with additional P9 keys, for 631 unique shaders across many frames. Of 53 containing raw lookup, 50 had P9 models. Render draw coverage in the older trace was 2.39% for the selected set, 3.26% for the 50 models, 3.32% for all raw keys and 46.86% for ordinary storage candidates. Those percentages omit compute dispatches and mesh/object identities.

[Compiler totals](spill/p10.txt) sum reported spill bytes once per shader, retaining stock values for unmodified keys. Each vertex uses its most frequent recorded fragment partner and a fixed test descriptor. Fragment and compute values use standalone reflection. The 12 mesh and one object keys lacked usable stage counters in all three arms. All 518 paired measurements completed. The totals exclude those 13 keys and do not weight by invocations or predict frame time.

| Stage | Keys | Stock | P9 gameplay selection | All offline direct models | Dense storage alone |
| --- | ---: | ---: | ---: | ---: | ---: |
| Vertex | 245 | 7,312 | 1,728 | 1,728 | 7,024 |
| Fragment | 302 | 19,424 | 19,424 | 14,576 | 19,296 |
| Compute | 71 | 5,248 | 4,544 | 4,544 | 4,784 |
| **Total bytes** | **618** | **31,984** | **25,696** | **20,848** | **31,104** |
| **Reduction** | | | **19.7%** | **34.8%** | **2.8%** |

All 4,848 additional bytes of offline direct savings are in fragment shaders outside the timed selection. Dense storage is an independent compile-only experiment that assumes valid dense backing while retaining raw translation. Its savings overlap with direct UMA. Across 208 standalone fragment comparisons, 33 improved and 35 regressed. Avoid rolling it out wholesale.

### Vertex and bone reads

Standalone vertex reflection reported zero spill even for known spilling keys. With real partners, ten vertex keys spilled. Eight fell from 128 registers to 100–120 and from 5,584 combined spill bytes to zero. Their representative pairs account for 12,537 of 13,075 draws (95.9%) **among the ten spilling pairs**. Other partner combinations remain unmeasured. The two untested keys account for the remaining 1,728 bytes.

The [bone study](radix/README.md) classified 64 of 69 raw sites in b1f06157 as palette reads. P9 rewrites all 69. Its audit counted 3,015,576 helper calls across three samples, aggregated by helper class. It did not measure per-bone reuse.

Four fragment shaders in historical 128×128 passes account for all 969,036 sampled calls outside the Kokiri selection. They share the 64-site palette pointer dependency pattern. Each recorded reads at 1850 and 2050 but none at 1950. No violation was recorded. Nine other excluded candidates recorded no sampled calls.

| Prefix | Uncovered calls | Follow-up |
| --- | ---: | --- |
| 178b4138 | 864,708 | 128 → 112 registers, 672 → 0 spill bytes offline |
| 183428b7 | 100,326 | 704 spill bytes persisted |
| d3bcaa28 | 3,036 | Confirm intermittent use |
| eac11c81 | 966 | Confirm intermittent use |

## Next experiments

1. Repeat Kokiri with clean ABBA and BAAB blocks. Finish Castle Town with the 48 admitted shaders. Trace the frame 1081 stall and verify warm archive reuse before retrying. Retain the run guard and timed error checks.
2. Extend the audit across active and inactive frames of the four intermittent fragment shaders. Start with 178b4138. Check alternate bindings and images, then time incremental benefit against P9. Measure palette reuse separately.
3. Compile e963ef22 with b0bfb2d3 and fe056d18 with 1c8c557b against their stock controls. Their current spill is 928 and 800 bytes respectively. Require live route evidence before enabling either.
4. Recover mesh/object counters and collect a current all-stage trace. Rank remaining fragment spills by observed GPU cost, then test individual causes with the shader A/B tool. Keep the encode thread experiment separate.

## Reproduction and handoff

The research branch is `research/toolkit`. The detached scratch host is `~/Games/OOT/0400486024DEC000-work/t349/flat-main` at `c0c465fae` plus the local experiment. [The cumulative patch](wide/p9-host.patch) reproduces its two tracked source changes on the clean parent. Use it once instead of layering earlier host patches. The external shader image is chain `802d58183c87`. Keep shaders, logs and app bundles in game storage.

From the OoT work root with `P=/Users/d/GitHub/nxnative-toolkit/research/uma/performance`, regenerate the saved summaries with `python3 -B "$P/wide/interpret.py" kk` and `python3 -B "$P/spill/totals.py"`. Inputs are `runs/t349p9-kk-{abba,baab}/t349phases.tsv`, `runs/t333-kk4/progs.tsv` and `t349/b3/p10/`. The [audit gate](wide/gate.py) reads the scene audit logs and manifests under `t349/b3/p9/`. Use fresh run names for repeats.
