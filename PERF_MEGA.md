# `perf/mega` — Combined Performance Branch

- **Base:** `origin/main` @ `f1cc3fddc` (includes `35a2ca5a4` `DM_NVN_LAZY_SW=1` default-on lossless compression)
- **`DMSH_CHAIN`:** `c0d9f36b9fdf`
- **Status:** Local unified performance branch (not pushed). Holds shader lowering passes + UMA v2 + Q2 + `DM_NVN_POOL_HEAP` for play builds and combined ceiling testing while lean upstream MVPs (UMA `T-349`, Q2 `T-366`) land on `main`.

## Commits on `perf/mega`

| Commit | Component | Default / Switch | Summary |
|---|---|---|---|
| `e7b19ac26` | `dmsh_agx.py` (PR 1) | ON (`DMSH_AGX=0` to disable) | AGX target lowering (`R1` VS/CS bounds-spec, `T-314` `M1`, `dmsh_rewrite`/`dmsh_fetch` fixes) |
| `501506d7c` | `dmsh_idioms.py` (PR 2) | ON | Native Metal subgroup idioms |
| `cc4832009` | `dmsh_loop.py` (PR 3) | ON | Slimmed `R11`-only post-loop live-range sinking |
| `2492a4b37` | `dmsh_rewrite.py` (`T-413`) | ON | Lower `spvMulExtended` carry chains to native `ulong` |
| `a106be470` | `dmsh_half_storage.py` | ON (`DMSH_HALF_STORAGE=0` to disable) | General storage-only `half` PS register compression (`v4_carbon`, 0 extra tex, `>= 85 dB` PSNR) |
| `753e0c07c` | `dmsh_ifblock_sink.py` | ON (`DMSH_IFBLOCK_SINK=0` to disable) | Pure read-only `if`-block sinking (`R11-if-block`) across heavy skinning regions |
| `0dc66ecb9` | `nvn_mtl.m` (`5df832123`, #4272) | ON | Lazy ShaderWrite integer-format (`NVN_DPF_FLOAT` Uint/Sint) + `g_alias` sweep fix |
| `ee020f65b` | `nvn_mtl.m` / `nvn_queue.inc` (`T-366` Q2) | Opt-in (`DM_NVN_MTLQ2=1`) | Second Metal 4 command queue for async compute (`WAITALL=q0all`) |
| `8a989ee79..ff30c065d` | `T-349` UMA v2 (`263590acd`) | `FC 236=1` (Mode 1) / `236=2` (Mode 2) | Production GPU UMA (Mode 1 `g_heap`, Mode 2 2-level table, U2 RW raw-VA, Mode 0 `noinline` `dmsh_raw_find`, branchless Mode 2 `select`) |
| `72395fe66` | `nvn_mtl.m` (`d16061f88`, PR #4282) | Opt-in (`DM_NVN_POOL_HEAP=1`) | Generalized placement `MTLHeap` aliasing (`-1.6 GiB` OoT / `-408..751 MiB` CP2077) |

---

## 9-Game Combined `UMA v2` + `perf/mega` M2 AGX Shader Stats

Measured on Apple M2 Air (`cryptex Metal v27.2.47.0`, `-c -std=metal3.2 -O1 -fpreserve-invariance -fwrapv -fmetal-math-mode=relaxed -w`) using canonical MRT-aware `fsbench` (`stats --msl` PS, `cstats` CS; true `regs=` parsed).
- **Combined arm:** Unified single-tree `perf/mega` @ `72395fe66` (`DMSH_CHAIN=c0d9f36b9fdf`) with **`FC 236=1`** (`DMSH_UMA_MODE_FC`, Mode 1) and **`FC 236=2`** (Mode 2) for PRAGMATA
- **Baseline (`Base AGX`):** `catalog.db` (`arm="base"`, `machine="air"`), pre-UMA
- **Compile pass rate:** **56/56 (100%)** across 9 games (`MKW` 6 shaders skipped: `shader/pkg` mismatch with `shader_map.tsv`); **0 regressions across 7 of 9 games**, **`<= 104r` smashed `13 → 19` (+6)**, avg PS/CS `-6.5r`, `-22 B` spill, `-829i`

> **Measurement notes:**
> 1. VS rows are omitted from the tables below because `fsbench vstats` pairs with an empty dummy FS that dead-varying-strips VS bodies to `4r/7i`.
> 2. `catalog.db` Base AGX was collected with the older 1-RT `fsbench`, whereas canonical `fsbench` attaches all MRTs — explaining the apparent spill increase vs. `catalog.db` on multi-RT PRAGMATA (4-RT) and SR (multi-RT) shaders marked `*`.

### Per-Game PS+CS Rollup (`catalog.db` Base AGX → Unified `perf/mega @ 72395fe66`)

| Game | N | `<=104r` Base→Mega | Avg Reg Δ | Best/Worst Δ | Avg Spill Δ (B) | Avg Instr Δ | Regress (`>+4r`/`>+64B`) |
|---|---:|---:|---:|---:|---:|---:|---:|
| **CP2077** | 3 | `2 → 2` | `-5.3` | `-12 / +0` | `-75` | `-535` | `0` |
| **DKB** | 6 | **`0 → 3` (+3)** | `-11.3` | `-28 / +0` | `-19` | `-110` | `0` |
| **KAR** | 4 | `1 → 1` | `-8.0` | `-20 / +0` | `+0` | `-718` | `0` |
| **MP4** | 2 | `2 → 2` | `-10.0` | `-12 / -8` | `+0` | `-140` | `0` |
| **OoT** | 5 | **`0 → 2` (+2)** | **`-17.6`** | **`-36 / -4`** | **`-224`** | **`-2540`** | `0` |
| **Orbitals** | 3 | `2 → 2` | `-2.7` | `-12 / +4` | `+0` | `-306` | `0` |
| **PRAGMATA** | 6 | **`0 → 1` (+1)** | `-0.7` | **`-20 / +16`** | `+72`* | **`-903`** | `4`* |
| **SR** | 6 | `1 → 1` | `-2.7` | `-16 / +0` | `+37`* | `-585` | `4`* |
| **XCDE S2** | 6 | `5 → 5` | `-2.7` | `-4 / +0` | `-16` | `-1000` | `0` |
| **ALL (PS+CS)** | **41** | **`13 → 19` (+6)** | **`-6.5`** | **`-36 / +16`** | **`-22`** | **`-829`** | **`8`** *(7/9 games at 0)* |

### Per-Shader PS+CS Whale Table

| Game | Key | Stage | ms/f | SM86 (`r/i/t`) | Base AGX (`r/sp/i`) | `UMAv2+Mega` (`r/sp/i/w`) | Δ (`regs / spill / instr`) |
|---|---|---|---:|---|---|---|---|
| **OoT** | `1e4d2630` | ps | — | `91/1760/18` | `128r / 272B / 4628i` | **`104r / 0B / 2278i / 23w`** | **`-24r / -272B / -2350i`** *(512 thr)* |
| **OoT** | `774e5025` | ps | 0.66 | `95/1664/12` | `128r / 160B / 3588i` | **`92r / 0B / 2096i / 28w`** | **`-36r / -160B / -1492i`** *(512 thr)* |
| **OoT** | `f2ea38de` | ps | 0.66 | `126/1816/21` | `128r / 240B / 3963i` | **`116r / 0B / 2260i / 33w`** | **`-12r / -240B / -1703i`** |
| **OoT** | `c7727299` | ps | 0.66 | `115/1904/13` | `128r / 144B / 3735i` | **`116r / 0B / 2412i / 26w`** | **`-12r / -144B / -1323i`** |
| **OoT** | `dc9bb120` | cs | 0.12 | `147/1336/2` | `128r / 912B / 9625i` | **`124r / 608B / 3791i / 275w`** | **`-4r / -304B / -5834i (-61%)`** |
| **DKB** | `59f79e6a` | ps | 2.58 | `93/1552/19` | `112r / 0B / 2084i` | **`104r / 0B / 2011i / 34w`** | **`-8r / 0B / -73i`** *(512 thr)* |
| **DKB** | `6d1b1109` | ps | 2.05 | `96/2240/34` | `128r / 80B / 3154i` | **`124r / 0B / 3013i / 53w`** | **`-4r / -80B / -141i`** *(0 spill)* |
| **DKB** | `6f9fd9cb` | ps | 0.82 | `96/2232/33` | `128r / 64B / 3129i` | **`128r / 32B / 3023i / 55w`** | **`0r / -32B / -106i`** |
| **DKB** | `40ffe424` | ps | 0.04 | `96/1616/18` | `124r / 0B / 2154i` | **`96r / 0B / 2053i / 34w`** | **`-28r / 0B / -101i`** *(512 thr)* |
| **DKB** | `c3631a60` | ps | 0.02 | `96/1640/20` | `124r / 0B / 2196i` | **`96r / 0B / 2091i / 36w`** | **`-28r / 0B / -105i`** *(512 thr)* |
| **DKB** | `14a8aaf3` | cs | 16.55 | `80/3032/12` | `124r / 0B / 13157i` | **`124r / 0B / 13020i / 9w`** | **`0r / 0B / -137i`** *(unused NDSR)* |
| **KAR** | `407c69ae` | ps | 3.47 | `64/1920/24` | `128r / 0B / 2968i` | **`108r / 0B / 2178i / 66w`** | **`-20r / 0B / -790i`** |
| **KAR** | `661bff6e` | ps | 2.98 | `72/2104/30` | `120r / 0B / 3316i` | **`108r / 0B / 2347i / 78w`** | **`-12r / 0B / -969i`** |
| **KAR** | `b3384a40` | ps | 6.36 | `64/1840/27` | `108r / 0B / 3148i` | **`108r / 0B / 2135i / 77w`** | **`0r / 0B / -1013i (-32%)`** |
| **KAR** | `c57885ca` | cs | 7.28 | `144/1496/28` | `104r / 0B / 6000i` | **`104r / 0B / 5900i / 17w`** | **`0r / 0B / -100i`** *(512 thr!)* |
| **Orbitals** | `7d5d50be` | ps | 11.14 | `72/2816/22` | `92r / 0B / 3303i` | **`80r / 0B / 3054i / 20w`** | **`-12r / 0B / -249i`** |
| **Orbitals** | `2620e647` | ps | 9.90 | `48/1152/17` | `64r / 0B / 935i` | `68r / 0B / 1194i / 19w` | `+4r / 0B / +259i` |
| **CP2077** | `7c323321` | ps | 1.28 | `128/1888/19` | `128r / 192B / 3847i` | **`128r / 0B / 3512i / 78w`** | **`0r / -192B / -335i`** *(0 spill)* |
| **CP2077** | `6c577f29` | ps | 1.51 | `56/616/2` | `64r / 32B / 1690i` | **`60r / 0B / 1048i`** | **`-4r / -32B / -642i (-38%)`** *(0 spill)* |
| **CP2077** | `0b9b3d4f` | cs | 1.58 | `26/64/0` | `28r / 32B / 295i` | **`20r / 0B / 116i`** | **`-8r / -32B / -179i (-61%)`** *(0 spill)* |
| **SR** | `17cbef32` | ps | 0.24 | `79/1256/10` | `128r / 496B / 3445i` | **`112r / 0B / 1863i / 55w`** | **`-16r / -496B / -1582i`** *(0 spill)* |
| **SR** | `6a5b76a6` | ps | 1.18 | `16/72/3` | `16r / 0B / 196i` | **`12r / 0B / 73i / 5w`** | **`-4r / 0B / -123i`** |
| **SR** | `9e62d6c1` *(+3 MRT)* | ps | 0.20 | `93/1424/17` | `128r / 576B / 3630i`* | `128r / 752B / 3080i / 479w` | `-550i` *(multi-RT vs 1-RT base\*)* |
| **PRAGMATA** | `10e0a286` | ps | 1.94 | `80/3496/37` | `124r / 0B / 7371i` | **`104r / 0B / 4731i`** | **`-20r / 0B / -2640i (-36%)`** *(512 thr!)* |
| **PRAGMATA** | `5cdf5e78` | ps | 0.23 | `95/7592/67` | `128r / 400B / 19512i`* | **`128r / 352B / 13264i`** | **`-48B / -6248i (-32%)`** *(4-RT)* |
| **PRAGMATA** | `dbfcd2`/`ecf0b0`/`a97066` | ps | 0.06–0.56 | `96–255r` | `128r / 496–592B`* | `128r / 592–768B` | *(4-RT Mode 2 vs 1-RT base\*)* |
| **PRAGMATA** | `8e182922` | ps | 1.12 | `128/3184/14` | `112r / 32B / 8811i`* | `128r / 144B / 9317i` | *(Mode 0: `7926i`, `noinline` fixed)* |
| **XCDE S2** | `af4f5e6f` | cs | 6.18 | `56/1624/42` | `128r / 288B / 14557i` | **`124r / 224B / 9775i`** | **`-4r / -64B / -4782i (-33%)`** |
| **XCDE S2** | `2d30276d` *(+4 PS)* | ps | 0.05–0.62 | `28–72r` | `28–80r / 0–32B` | **`24–80r / 0B`** | **0 spill, `-4r` on 3/5 PS** |
| **MP4** | `1ce6f1e6` / `fbb22b50` | ps | 0.90/0.64 | `40r` | `80r / 84r` | **`72r / 72r`** | **`-8r / -12r`, `-140i`** |

---

## OoT `1e4d2630` Offline M2 GPU Timing & Visual Verification

Real non-zero Castle Town scene (`1440×810`, 20 passes/CB, 40 rounds, order-swapped `fwd` / `rev`, identical output mean `(0.79187, 0.71142, 0.61988)`, `0 NaN / 0 Inf`):

| Scene / ABI | Arm | Regs | Fwd Net ms (`Δ`) | Rev Net ms (`Δ`) | PSNR | `0-LSB / <=1-LSB` |
|---|---|---:|---:|---:|---:|---:|
| **UMA46** (`FC 223=1`) | `uma_base` | `124r` | `4.0001 ms` (`+0.0%`) | `4.5759 ms` (`+0.0%`) | ref | `100% / 100%` |
| **UMA46** (`FC 223=1`) | `uma_pr13` | `124r` | `4.0293 ms` (`+0.7%`) | `4.6539 ms` (`+1.7%`) | `inf` | `100% / 100%` |
| **UMA46** (`FC 223=1`) | **`uma_v4carbon`** | **`104r`** | **`3.0281 ms` (`-24.3%`)** | **`3.4169 ms` (`-25.3%`)** | **`85.06 dB`** | **`98.56% / 100%`** |
| **Scene47** (non-UMA) | `H0_base` | `128r` | `2.4236 ms` (`+0.0%`) | `2.6106 ms` (`+0.0%`) | ref | `100% / 100%` |
| **Scene47** (non-UMA) | `scene_pr13` | `128r` | `2.2675 ms` (`-6.4%`) | `2.4420 ms` (`-6.5%`) | `inf` | `100% / 100%` |
| **Scene47** (non-UMA) | `H3_0tex` (hand) | `112r` | `2.0730 ms` (`-14.5%`) | `2.2252 ms` (`-14.8%`) | `81.92 dB` | `97.96% / 100%` |
| **Scene47** (non-UMA) | **`scene_v4carbon`** | **`112r`** | **`1.9816 ms` (`-18.2%`)** | **`2.1125 ms` (`-19.1%`)** | **`85.06 dB`** | **`98.56% / 100%`** |

---

## Remaining Work & Open Items

- **Full-game baseline & shader PR ablation** on unified `perf/mega` (`DMSH_CHAIN=c0d9f36b9fdf`) starting with OoT & PRAGMATA.
- **Remaining hot spillers:** PRAGMATA 4-RT PS (`144–768 B`), SR 4-RT PS (`752–880 B`), OoT CS `dc9bb120` (`608 B`, down from `912 B`), XCDE S2 CS `af4f5e6f` (`224 B`, down from `288 B`).
