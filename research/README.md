# Research tools

Measurement, capture and analysis tools for nxnative hosts. They are not part of the upstream build. Each folder has its own README and tests (`python3 research/<tool>/tests/test_*.py`). Host-side patches are kept as format-patch files together with their base commit.

| Folder | What it does |
|---|---|
| [abstats](abstats/README.md) | A/B statistics for host runs: block reports, in-run toggles, model fit, clock gates |
| [census](census/README.md) | Whole-library shader census: idiom counts per translated shader (incl. phi locals), F1 reach, the t200 driver and the per-game corpus summary |
| [frame-capture](frame-capture/README.md) | DM_NVN_CMDLOG frame capture (host patches), GPU counter and shader-profiler joins, per-pass timeline and pass census |
| [diskscan](diskscan/README.md) | Disk use net of APFS clones: what can be freed, clone families, holds; never deletes |
| [fsbench](fsbench/README.md) | One translated shader compiled and timed alone: stats, vstats, cstats, mstats, stats-batch, run; in-game function constants; pair runner |
| [gpustate](gpustate/README.md) | GPU busy from Metal System Trace, clock, power, heat and run conditions |
| [memstats](memstats/README.md) | Guest pager census, frame-bundle memory, resource churn |
| [mtlshim](mtlshim/README.md) | Metal interposer for an unmodified dmhost: per-draw pipeline recipes |
| [outscan](outscan/outscan.py) | Static reach of an exact vertex-output strip rule (docstring) |
| [shaderstats](shaderstats/README.md) | Static shader size and shape, guest code against its translation |

Paths are arguments or environment variables, documented in each README. No tool has a default path that points into a game folder.
