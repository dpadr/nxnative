# passdump-census: offline render-pass split & load/store census

Zero-dependency Python 3.9+ stdlib tool that parses `[pass]` lines from nxnative passdump `game.log` captures and quantifies render-pass split and attachment load/store traffic (in `MB/f`, decimal megabytes per frame, using exact `MTLPixelFormat` bytes-per-pixel × width × height × samples × layers, counting load + store).

It is completely offline: no game runs, no GPU, and no hardcoded paths.

## Usage

```bash
# Auto-discover all <root>/*/passdumps/*/game.log
python3 research/passdump-census/passdump_census.py --root /path/to/testpacks

# Specific passdump directories, TSV or JSON output
python3 research/passdump-census/passdump_census.py /path/to/passdump_a /path/to/passdump_b --format tsv
python3 research/passdump-census/passdump_census.py --root /path/to/testpacks --format json --top-unexplained 10

# Or via environment variable
PASSDUMP_ROOT=/path/to/testpacks python3 research/passdump-census/passdump_census.py

# Synthetic unit tests (no game files, no GPU)
python3 research/passdump-census/tests/test_passdump_census.py
```

## Metrics

Each row reports per-frame counts and attachment load+store traffic (`MB/f`) for:

- **`A→B→A` Hoist (`DM_NVN_RP_HOIST`)**: pairs of passes with identical render-target sets separated by `1..N` intervening passes `B`.
  - **Phase 1**: clean draw-only hoistable (`nS <= 8`, all `B` have draws, no compute/copy/barrier/`OP_END`/`UPDATE_UB`, no attachment data hazard).
  - **Phase 3**: clean except intervening compute (`OP_DISPATCH`), copy (`OP_COPY_*`), or barrier (`OP_BARRIER`).
  - **Phase 4**: clean except crossing an `OP_END` / `mtl_sub_commit` boundary.
  - **Hazard**: true attachment data hazard (RAW/WAR/WAW between `A1`, `B`, and `A2`).
  - **Blockers** (in JSON): per-blocker breakdown (`0draw`, `COPY`, `nS>8`, `OP_END`, `DISP`, `UPDATE_UB`).
- **`RT_TEXU` (`DM_NVN_RT_TEXU`)**: direct consecutive `A→op→A` splits, separated into splits blocked by unknown/buffer-texture handles (`target=9` / non-real bindings) vs clean splits.
- **`[C]↔[C,D]` Depth Continuation (`DM_NVN_RT_SUB_DEPTH`)**: consecutive passes sharing the same non-empty color set `C` where depth is either preattached (`[C]→[C,D(load)]`) or dropped (`[C,D]→[C]`), split into clean (hoistable, no blocking ops between them) vs blocked.
- **Dead Stores (`DM_NVN_DEAD_STORE`)**:
  - **`DdClr`**: attachment stored by a pass and then cleared before any read within the frame/submission.
  - **`DdEOFd`**: depth/stencil attachment stored by a pass and never read before end of frame/submission.
- **Parked / Conditional Directions** (monitored so new games immediately signal when a parked idea becomes worth reviving):
  - **`OP_END` direct `A→OP_END→A`**: consecutive identical-RT passes separated by `OP_END` / `mtl_sub_commit`.
  - **`mdx_mask`**: splits closed by `indirect-count multi-draw masking` (with `OP_REPORT_COUNTER`/`report_value` tracking).
  - **`pass_split`**: splits closed by `pass_split_try`.
  - **`Z-Prepass / HSR`**: depth-only prepasses sharing the main color pass's depth attachment, split by `inter_reads=NONE` (`clean_draws`) vs intermediate depth reads (`read_draws`).
- **Top Remaining Unexplained Split Reasons**: top `--top-unexplained N` (default 5) normalized `E`/`M` pass-close reasons ranked by `MB/f` after subtracting the categorized splits above.

## Directions Not Taken (Closed vs. Deferred / Parked)

### Closed (Proven Negative)

1. **`T-441` (`RD_UPDATE_UB` deferral in `DM_NVN_RP_HOIST`)** — Passed 69/69 Metal unit tests, but live Splatoon Raiders combat (`found=11.27/f`) yielded `proved=0.00/f` because `M` and `S` ping-pong the exact same 80B scratch UBO (WAR hazard).
2. **`DM_NVN_PASS_SPLIT=0` vs `256`** — OoT Castle Town ABBA (`4/4 PSO-CHECK:CLEAN`) saved only `-1.13 passes/f` (`-6.7 MB/f`) while regressing `gpu_p50 +1.08 ms`. Keep `256`.
3. **Phase 5 (Framebuffer Fetch)** — Audit showed 99.9% of OoT's remaining true-hazard traffic (`63.8–266.5 MB/f`) and 88.5% across 9 games is multi-draw or cross-resolution (not same-pixel framebuffer-fetchable).

### Deferred / Parked (Still Viable, Tracked by Census)

These directions remain viable under the right workload and are tracked directly by the census so any new game that lights them up will surface immediately:

1. **Z-Prepass / HSR** — Orbitals (`1,578d`), Cyberpunk 2077 (`302d`), PRAGMATA (`101d`), and Kirby Air Riders (`22d`) have `inter_reads=NONE` and remain tracked for future evaluation; DOOM Eternal (`4,390d`) is load-bearing (`st1` reads depth twice before the color pass).
2. **`mdx_mask` lookahead past `OP_REPORT_COUNTER` / `OP_REPORT_VALUE`** — Only hit Mario Kart World (`58.1 MB/f`); parked until a second game shows material `mdx_mask` `MB/f` in the census.
3. **Phase 4 (`DM_NVN_SUB_COALESCE` / `DM_NVN_EV_COALESCE` — `OP_END` / submission-boundary coalescing)** — OoT Castle Town popped `5.0/f` `NQ_EVENT`s (`MTLQ2=0`) / `2.0/f` (`MTLQ2=1`), cutting `mtl_sub_commit` RP-ends `8.73→3.77/f`, but merged `0.0 passes` (`0 MB/f`) because the next `NQ_COMMANDS` immediately switched render targets. Tracked for any new game that lights up `A→OP_END→A`.
