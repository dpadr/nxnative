# Research tools

Tools for finding out where time, memory and code go when nxnative runs a Switch game on a Mac, and for checking whether a change helps before it goes upstream. They measure; they do not ship. None of them is part of the nxnative build, and the host changes some of them need are kept here as patches instead of on `main`.

Each folder has its own README and tests (`python3 research/<tool>/tests/test_*.py`). Paths are arguments or environment variables; no tool has a default path into a game folder. Python 3.9+ and the standard library unless a README says otherwise.

## Start from the question

| You want to know | Use | Reads |
|---|---|---|
| Everything needed to bring a new game to full diagnostic readiness (keys, passdump, census, CPU, GPU, memory) | [full-game-profile.md](full-game-profile.md) | ROM/NSP + live capture run |
| Unified cross-game snapshot database, coverage matrix, gaps, and SQL queries across all research censuses | [corpus](corpus/README.md) | committed census TSV/JSON/MD snapshots (+ optional `LIBRARY.md` / `catalog.db`) |
| Sanitary text input routes (`*.keys`) per game for reproducible captures and passdumps | [routes](routes/README.md) | `research/routes/<title_id>/*.keys` (paired with local `save_*`) |
| How many shaders a translator change would touch, in which games and stages (plus texture-format census) | [census](census/README.md) | a built shader library |
| How much bigger the translation is than the guest code, N-arm hotset comparisons, and bit-exact MSL bloat passes | [shaderstats](shaderstats/README.md), [layer-ledger](layer-ledger/README.md) | library + guest packages (+ a capture for layer-ledger) |
| What guest Switch 2 (SM86) and Switch 1 (SM53) SASS looks like across games (opcodes, regs, raw-mem, FP16, barriers) | [sm86](sm86/README.md) | guest shader packages (`BTCDBTCD`) + `shader_map.tsv` |
| What a change costs in one hot shader, stratified corpus sampling, and whether its output is identical | [fsbench](fsbench/README.md) | one shader from a library + a scene |
| Whether a vertex-output strip rule is exact, and what it reaches | [outscan](outscan/outscan.py) | a library (docstring) |
| What dmhost asks Metal for, draw by draw, without changing the host | [mtlshim](mtlshim/README.md) | a running dmhost |
| Where every GPU nanosecond of a frame goes, pass by pass | [frame-capture](frame-capture/README.md) | a capture run (host patches) |
| Why render passes end, how often `MTLStageAll` barriers fire, and what residency commits cost | [frame-eff](frame-eff/README.md) | a capture run (host probe) |
| How much indexed geometry, visibility coverage, and render-pass bandwidth a frame spends | [gpu-work](gpu-work/README.md) | a capture run (host probe) |
| Which render-pass splits and load/store optimizations reach which games (MB/frame) | [passdump-census](passdump-census/README.md) | passdump `game.log` captures |
| Where `nq_worker`, encode, and host CPU time go across games | [cpu_census.py](cpu_census.py) | macOS `sample` + `frames.tsv` / `game.log` |
| Whether B beat A in game, with an interval | [abstats](abstats/README.md) | run folders |
| How hard the GPU worked, at what clock, power and heat, and what else was going on | [gpustate](gpustate/README.md) | run folder + Metal System Trace |
| Where the process's memory is, and what the pager or residency sets cost | [memstats](memstats/README.md) | run folder |
| How memory layout, residency sets, texture aliasing, and uploads compare across games | [mem-census](mem-census/README.md) | `game.tsv` + `game.log` / `frames.tsv` |
| Which files are taking the disk space | [diskscan](diskscan/README.md) | folders you name |

## How they fit together

A shader idea usually goes through these steps, each cheaper than the next and each a gate:

```
 idea ──► census ──────────► shaderstats / layer-ledger ──► fsbench ───────────► in-game A/B ───────────► PR
          how far it         how the code changes,          what it costs in      abstats verdict,
          reaches (static,   layer by layer                 the hot shaders,      gpustate conditions,
          every shader)                                     output bit-exact      frame-capture for where
```

A frame-time question starts at the other end: a run, then frame-capture (which passes), gpustate (was the GPU busy, at what clock), memstats (paging), then the shader tools for the passes that matter.

## Folders

### Shaders, offline (no game runs)

| Folder | What it does |
|---|---|
| [corpus](corpus/README.md) | Central SQLite corpus DB & CLI (`corpus.py`) joining MSL census, SM86/SM53 SASS, passdump traffic, frame-eff, CPU, memory, and routes snapshots |
| [routes](routes/README.md) | Sanitary text-only input scripts (`*.keys`) and route notes per title ID (paired with local `save_*` folders) |
| [census](census/README.md) | Counts translator idioms in every shader of a library (including phi locals and FTZ flushes), library key extraction (`imgx.py`, `stagemap.py`), texture-format census (`tex_format_census.py`), and the per-game corpus summary |
| [shaderstats](shaderstats/README.md) | Static size and shape: AIR instructions per guest instruction, SASS mix against MSL idioms, raw-lookup tags, N-arm hotset comparator (`compare_arms.py`), and bit-exact IB-1..4 MSL passes (`dmsh_ibloat.py`) |
| [sm86](sm86/README.md) | Batch offline SM86 (Ampere) and SM53 (Maxwell) SASS census decoder, AGX stats joiner, and cross-game corpus summary |
| [layer-ledger](layer-ledger/README.md) | One row per shader and layer, SASS → Ryujinx IR → SPIR-V → MSL → AIR → AGX, to see where a shader grows; IR dump patch for a research copy of the translator |
| [fsbench](fsbench/README.md) | Compiles and times one translated shader alone on a full-screen draw; compiler stats (pixel, vertex, compute, mesh), stratified corpus sampler (`stratified_sample.py`), variants checked for identical output |
| [outscan](outscan/outscan.py) | Static reach of an exact vertex-output strip rule |

### Runs on the Mac host

| Folder | What it does |
|---|---|
| [frame-capture](frame-capture/README.md) | `DM_NVN_CMDLOG` capture of a frame window: every command-buffer operation, GPU timestamps per encoder, CPU encode and submit, GPU counters; joined into a per-pass timeline. Host side as patches |
| [frame-eff](frame-eff/README.md) | Lightweight `instrument.py` + `eff.inc` host probe for multi-frame render-pass close reasons, `MTLStageAll` barrier rates, encoder/commit counts, and `MTLResidencySet` commit latency |
| [gpu-work](gpu-work/README.md) | Per-frame host probe (`instrument.py`) and readers for indexed geometry reuse, Metal visibility sample counts, depth-elimination A/B, and uncompressed load/store/resolve bandwidth |
| [passdump-census](passdump-census/README.md) | Offline render-pass split and load/store traffic census (MB/frame) over passdump `game.log` captures: `A→B→A` hoist, `RT_TEXU`, `[C]↔[C,D]` depth continuation, dead stores, parked directions, and top unexplained close reasons |
| [cpu_census.py](cpu_census.py) | Cross-game CPU census over macOS `sample` captures and sibling `frames.tsv` / `game.log` files, ranking `nq_worker`, `dm-encode`, `dm-ub-copy`, and game-thread host hotspots |
| [abstats](abstats/README.md) | A/B verdicts from host runs: separate-run blocks, in-run toggles (`DM_AB`), the window model, clock gates |
| [gpustate](gpustate/README.md) | GPU busy from Metal System Trace, clock, watts and energy per arm, run conditions (paging, heat, power, other load) |
| [memstats](memstats/README.md) | Guest pager census, process memory by kind, residency-set churn |
| [mem-census](mem-census/README.md) | Cross-game memory layout, UMA/residency, texture aliasing, and `DM_CTL restop` / memory pressure census miner over `game.tsv`, `game.log`, and `frames.tsv` |
| [mtlshim](mtlshim/README.md) | A dylib inserted into an unmodified dmhost: per-draw pipeline state and pipeline recipes |

### Machines

| Folder | What it does |
|---|---|
| [diskscan](diskscan/README.md) | The largest files under the folders you name, ranked within seconds; read-only |
| [rq_progress.py](rq_progress.py) | Lightweight atomic JSON progress writer (`RQ_PROGRESS` / `DMSH_PROGRESS`) shared by long-running research scripts |

### Studies (Experiment records)

Preserved under `research/studies/` for their standalone probes, method, and M2 numbers; not actively maintained.

| Folder | Question and answer |
|---|---|
| [studies/uma](studies/uma/README.md) | Does sharing guest memory improve frame time? The [OoT pilot](studies/uma/performance/README.md) showed no measurable speedup with flat backing while system-wide wired memory nearly doubled (T-349); T-350 also showed a cheaper raw-VA lookup body does not cut spill because the non-inlined call itself is the cost |
| [studies/textures](studies/textures/README.md) | How fast are buffer-backed textures? Linear views had higher median dispatch times relative to the paired private controls in all six M2 test cases (T-356) |

## Conventions

- **Read, don't run.** Most tools read what a run, a build or a capture already wrote. The ones that start something say so at the top of their README (fsbench draws on the GPU; mtlshim loads into dmhost).
- **Host patches** are `git format-patch` files named with the base commit they apply to. Rebase them when the base moves; never commit them to `main`.
- **Chains.** Anything that reads translated shaders depends on the chain the library was built with (`b-<chain>`). Record it with the results; compare arms built from one chain.
- **Task IDs** (`T-###`) in commit messages and READMEs point to the investigation a tool came from. Tool and folder names say what they do.
- **Tests** use small synthetic inputs and run without a game, a GPU capture or the network.
