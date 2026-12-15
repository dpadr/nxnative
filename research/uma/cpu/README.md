# T-349 CPU command baseline on Apple M2

Prioritize a stationary Kokiri capture to test CPU submission latency, with Castle Town as a control. Cyberpunk is the high CPU workload. Pragmata is the GPU-heavy control. The evidence supports further measurement only. It does not establish savings from common backing.

## T-301 observations

| Capture | Frames | Submit CPU median / p95 ms | Submit wall median ms | GPU gap attributed to CPU encoding, mean ms | Frames with that gap | Full argument encodes / patches / reuses, median per frame |
|---|---:|---:|---:|---:|---:|---:|
| Pragmata | 150 | 11.31 / 12.40 | 11.34 | 0 | 0/150 | 2617 / 17 / 13 |
| Cyberpunk 2077 | 150 | 30.55 / 35.96 | 31.16 | 0.251 | 7/150 | 2480.5 / 1139.5 / 985 |
| OoT Kokiri | 300 | 12.38 / 13.58 | 12.76 | 1.636 | 299/300 | 1486.5 / 2764 / 304 |
| OoT Castle Town | 300 | 13.02 / 14.46 | 13.33 | 0.002 | 1/300 | 1841.5 / 1717.5 / 391.5 |

[Detailed output](results.txt) includes the capture IDs, frame ranges, frame cadence, synchronization, uploads, encoder spans, draw and dispatch counts and commit gaps. To reproduce with the original inputs on the Air, run `python3 baseline.py ~/Games/OOT/0400486024DEC000-work`. No GPU or game run is involved.

For each capture, join frames.tsv, passes.tsv and dispatches.tsv to the exact frame IDs in frames_attr.tsv. Use per-frame distributions with nearest-rank p95. All 900 frames had zero new pipeline and library counters. These are individual historical capture windows with different loads, routes and modes, not matched repeats. Capture overhead and instrumentation can change bottlenecks.

- The submit counters cover the replay worker excluding present. See the T-310 source snapshot under dm/gfx/nvn, specifically nvn_queue.inc nq_cost_begin/end and hle_nvn.c. The worker's thread CPU clock excludes blocked time. The accumulated wall timer includes that time. Worker CPU excludes other threads, including a separate dm-encode thread if active.
- Frame-capture attribution classifies a GPU gap when the next encoder was still being recorded or encoded as earlier GPU work finished. This is a timing heuristic. No fraction is isolated to guest memory lookup. Do not add these gaps, wall spans or waits to worker CPU. The union of cpu_enc_b..cpu_enc_e avoids double-counting overlapping elapsed intervals.
- Full, patched and reused argument records are activity counts. Even a reuse path can call bind_args. A binding can reference resources outside the compact allocation. In the T-310 nvn_mtl.m snapshot mtl_use_stats writes two constant zeros. Those values cannot measure actual useResource calls or residency work.

## What is inside the argument path?

Two independent T-298 sample profiles on an earlier host provide a check on scope. Count each sampled stack once per function family at its outermost occurrence. In Kokiri 767/2135 replay-thread samples passed through encode_args functions, including 513 under pool_gpu. In Castle Town the counts were 414/1962, including 236 under pool_gpu. The denominator includes waits. These are inclusive sample shares, not CPU milliseconds. Sampling perturbed this workload heavily per notes/T-298-record-cost.md. Do not apply the shares to the T-301 times.

In nvn_mtl.m, pool_gpu calls pool_walk for texture and sampler tables. Those tables remain necessary under the proposed buffer layout. Even the rest of the argument family includes unrelated work. The full argument path is a poor proxy for address resolution.

## Next measurements and decision gate

1. Profile the current host with paired warmed, stationary Kokiri and Castle Town windows. Keep the replay and encode threading configuration fixed. Use the existing DM_NVN_CPUPROF=1 inclusive CPU/wall phase report for orientation and retain a no-profiler control. Its nested phases overlap and it excludes the separate encode worker.
2. Split out exclusive thread CPU for guest decoding, address resolution and descriptor writes, buffer offset changes, texture or sampler work, residency updates, copies, draw dispatch and commit. Count requested, skipped and emitted setters plus staged bytes. Record submission timestamps and separate worker CPU if applicable. Reconcile against uninstrumented submit times and hold draw counts fixed.
3. Only after the shader feasibility gate, compare resolution alone, binding consolidation alone and the combination against the same trace. Retain resource lifetimes, alias handling, synchronization and output checks. Check GPU idle gaps and frame cadence alongside CPU time. A large submit CPU number alone is insufficient evidence for a command processor change.

See [T-353 texture and sampler pool analysis](pool/README.md) for the sample breakdown and list reuse experiment.
