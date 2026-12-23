# Memory Census (`research/mem-census`)

Cross-game memory layout, UMA/residency, texture aliasing, and `DM_CTL restop` / memory pressure census miner (T-349 / T-409).

Reads static `game.tsv` profiles, `LIBRARY.md`, and `game.log` / `frames.tsv` outputs — never launches a game.

## Usage

### Cross-game report (Pass 1 or Pass 2)
```bash
# Pass 1 (mine existing logs & frames.tsv)
python3 research/mem-census/mine_mem_census.py \
  --out research/mem-census/reports/memory_census_pass1.md

# Pass 2 (prioritize a dedicated capture directory + emit JSON)
python3 research/mem-census/mine_mem_census.py \
  --extra-dir /Users/d/Games/OOT/0400486024DEC000-work/runs/mem-census-pass2-20261223 \
  --title "Cross-Game Memory Census — Pass 2 (Live restop)" \
  --out research/mem-census/reports/memory_census_pass2.md \
  --json research/mem-census/reports/memory_census_pass2.json
```

### Single-log ad-hoc inspection
```bash
python3 research/mem-census/mine_mem_census.py --log /path/to/game.log
```

## What it parses
- **Static profile (`game.tsv`)**: `mem_reserve`, `mem_alias`, `app_pool`, and UMA/texture/pool keys.
- **Live memory & residency (`game.log`)**: heap/alias mapped GB, Mode 1 / virtual pools, peak wired / residency set / resident / GPU allocated MB, pool counts, packaged texture uploads (1st / re-upload / beside).
- **Full `DM_CTL restop` / `memory pressure census`**:
  - Residency set totals (`textures`, `heaps`, `shared buffers`, `private buffers`, Metal recommended working set).
  - `textures by Metal format:` decoded to `MTLPixelFormat` names (from macOS Metal SDK headers).
  - `storage addresses with several Metal textures` (multi-texture aliasing count & extra MB).
  - `residency objects of 64 KB or less` (small-object fragmentation count & KB).
  - `resident memory pools:` (`direct` vs `gmem_map-only` vs `non-resident`) and `gmem_map-only pools:` reasons (`vbuf`, `vtouch`, `partial-vtex`, `no-vtex`).
  - `double-held textures (guest + Metal)` & `single-stored textures`.
  - Top 5 largest resident objects per game.
- **Steady-state frame hotspots (`frames.tsv`)**: `@upload_ms`, `@upload_gpu_ms`, `@reuploads`, `@faults`, `@mprotect_ms`/`@mprotect_pages`, `@rt_load_mb`/`@rt_store_mb`, `@passes`/`@draws`.

## Tests
```bash
python3 research/mem-census/tests/test_mine_mem_census.py
```
