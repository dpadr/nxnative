# Cross-Game Memory Census — Pass 1 (Zero-Run Mining)

Generated: 2026-12-23 14:20 | Script: `/Users/d/GitHub/nxnative-toolkit/research/mem-census/mine_mem_census.py`
Mined 21 target titles (13 Switch 2, 8 Switch 1; 7 with live `restop` breakdown) from `LIBRARY.md`, `game.tsv`, and `game.log` / `frames.tsv`.

## 1. Static Memory Layout & Live Log Residency Summary

| Game | Sw | Opmode | Device | Profile | Reserve / Alias / Pool | Heap / Alias Mapped | Mode1 / Virt | Peak Wired / ResSet / Resident / GPU Alloc (MB) | Pools | Pkg Uploads (1st / Reup / Beside) | Log Date |
|---|---:|---|---|---|---|---|---|---|---:|---|---|
| OoT | 2 | handheld | Apple M2 | prov | 16.50G / 8.00G / 9.00G | 6.20G / +2.00G | M1:138G / - | 2030 / 685 / 4412 / 2438 | 2370 | 1 / 0 / 188 | 12-23 13:02 |
| PRAGMATA | 2 | handheld | Apple M2 | prov | 5.00G / 4.38G / 9.00G | 0.12G / +6.77G | - / - | 3825 / 2960 / 2667 / 2833 | 177 | 11 / 0 / 0 | 12-23 13:03 |
| Cyberpunk 2077 | 2 | handheld | Apple M2 | prov | 5.00G / 4.38G / 9.00G | - / +6.28G | - / - | 4964 / 3733 / 8543 / 3630 | 95 | 281 / 46 / 3906 | 12-23 13:02 |
| Donkey Kong Bananza | 2 | handheld | Apple M2 | repo | 9.75G / 256M / 9.00G | 8.94G / - | - / - | 2061 / 385 / 1894 / 1306 | 468 | 10 / 0 / 274 | 12-23 13:03 |
| Splatoon Raiders | 2 | handheld | Apple M2 | repo | 21.25G / 16.00G / 9.00G | 2.61G / +2.50G | - / - | 2303 / 605 / 4092 / 3141 | 4563 | 14 / 0 / 1 | 12-23 13:02 |
| Mario Kart World | 2 | unknown | Apple M2 | repo | 12.50G / 4.00G / 9.00G | 7.47G / +1.00G | - / - | - / - / 7617 / 7169 | 4923 | 5493 / 0 / 298 | 12-22 20:52 |
| Kirby Air Riders | 2 | handheld | Apple M2 | prov | 21.25G / 16.00G / 9.00G | - / +2.27G | - / - | 2468 / 610 / 2600 / 1384 | 82 | 4 / 0 / 0 | 12-23 13:01 |
| Orbitals | 2 | handheld | Apple M2 | prov | 5.00G / 4.38G / 9.00G | - / +0.25G | - / - | 1723 / 131 / 1361 / 430 | 73 | 0 / 0 / 0 | 12-23 13:03 |
| XCDE S2 | 2 | handheld | Apple M2 | prov | 5.00G / 4.38G / 9.00G | - / +8.75G | - / - | 4248 / 2215 / 3111 / 2403 | 154 | 2853 / 0 / 239 | 12-22 17:07 |
| Red Dead Redemption | 2 | handheld | Apple M2 | prov | 8.75G / 256M / 9.00G | 7.76G / - | - / - | 3326 / 2199 / 3087 / 2765 | 345 | 3195 / 0 / 35610 | 12-21 23:51 |
| FE Fortune's Weave | 2 | handheld | Apple M2 | repo | 21.25G / 16.00G / 9.00G | - / +8.94G | - / - | 4570 / 2329 / 6240 / 4318 | 788 | 1149 / 0 / 30824 | 12-21 23:22 |
| Star Fox | 2 | handheld | Apple M2 | repo | 21.25G / 16.00G / 9.00G | - / +6.76G | - / - | 4399 / 2466 / 8418 / 4274 | 77 | cpu_wr:4 | 12-23 12:52 |
| Fast Fusion | 2 | handheld | Apple M2 | prov | 9.75G / 256M / 9.00G | 8.94G / - | - / - | 7389 / 4979 / 5625 / 5154 | 19 | - | 12-23 12:56 |
| Metroid Prime 4 | 1 | docked | Apple M2 | prov | 4.00G / 256M / 3.21G | 3.14G / - | - / - | 3189 / 1395 / 3617 / 1779 | 135 | 473 / 6500 / 0 | 12-23 13:01 |
| Zelda: TotK | 1 | handheld | Apple M2 | repo | 5.00G / 2.38G / 3.21G | 2.09G / +0.27G | - / - | 2967 / 1079 / 2674 / 1504 | 1569 | 460 / 9 / 5575 | 12-21 15:07 |
| Pikmin 4 | 1 | unknown | Apple M2 | repo | 5.00G / 4.38G / 3.21G | 0.01G / +1.00G | - / - | 3055 / 1335 / 3195 / 1342 | 222 | 3 / 991 / 0 | 12-23 01:48 |
| Bayonetta 3 | 1 | handheld | Apple M2 | repo | 4.00G / 256M / 3.21G | 3.09G / - | - / - | - / - / 2177 / 3448 | 8 | 851 / 2400 / 49 | 12-22 17:11 |
| Luigi's Mansion 3 | 1 | unknown | Apple M2 | repo | 4.00G / 256M / 3.21G | 2.94G / - | - / - | 2996 / 1425 / 2985 / 1426 | 13 | 0 / 0 / 0 | 12-23 01:11 |
| DOOM: Eternal | 1 | handheld | Apple M2 | prov | 5.00G / 4.38G / 3.21G | - / +2.75G | - / - | 5497 / 3051 / 5907 / 3124 | 361 | cpu_wr:4 | 12-22 21:16 |
| Monster Hunter Rise | 1 | handheld | Apple M2 | repo | 4.00G / 256M / 3.21G | 2.88G / - | - / virt:1 | - / - / 3363 / 1958 | 239 | 1737 / 291 / 8 | 12-22 17:17 |
| NieR:Automata | 1 | handheld | Apple M2 | repo | 5.00G / 4.38G / 3.21G | - / +2.95G | - / - | 3889 / 1779 / 2011 / 2303 | 32 | 475 / 21 / 19 | 12-22 00:05 |

## 2. Texture UMA, Upload, Fault & RT Bandwidth Hotspots (`frames.tsv` steady-state med / mean)

| Game | Frames (SS?) | `@upload_ms` (med/mean) | `@upload_gpu_ms` (med/mean) | `@reuploads` (med/mean) | `@faults` (med/mean) | `@mprotect_ms` / `pages` (mean) | `@rt_load` / `store` MB (med) | `@passes` / `@draws` (med) | Alias / CPU-wr / GMem Log Signals |
|---|---|---|---|---|---|---|---|---|---|
| OoT | 2439 (SS) | 0.00/0.08 | 0.00/0.03 | 0.0/0.0 | 0.0/0.1 | 0.00 / 22 | 326.9 / 281.5 | 126 / 2212 | cpu_tex_wr=4, multi_tex=1 (+4, 2M), gmem_pools=1912, stage_swap=1 |
| PRAGMATA | 3647 (SS) | 0.00/0.05 | 0.00/0.01 | 0.0/0.0 | 0.0/0.3 | 0.00 / 5 | 68.5 / 65.9 | 32 / 352 | cpu_tex_wr=4, multi_tex=2 (+2, 1M), gmem_pools=28 |
| Cyberpunk 2077 | 5599 (SS) | 0.00/0.10 | 0.00/0.27 | 0.0/0.2 | 2.0/11.7 | 0.06 / 39 | 130.8 / 124.4 | 104 / 2294 | cpu_tex_wr=4, multi_tex=63 (+263, 415M), gmem_pools=73, stage_swap=4 |
| Donkey Kong Bananza | 3408 (SS) | 0.00/0.01 | 0.00/0.00 | 0.0/0.0 | 0.0/0.7 | 0.00 / 5 | 147.5 / 175.0 | 86 / 8389 | cpu_tex_wr=4, multi_tex=2 (+8, 0M), gmem_pools=2291 |
| Splatoon Raiders | 3404 (SS) | 0.00/0.07 | 0.00/0.19 | 0.0/0.0 | 0.0/0.5 | 0.01 / 25 | 212.8 / 197.9 | 66 / 1502 | multi_tex=0 (+0, 0M), gmem_pools=345 |
| Mario Kart World | 2588 (SS) | 0.00/0.10 | 0.00/0.03 | 0.0/0.0 | 0.0/14.4 | 0.02 / 40 | 421.5 / 465.2 | 114 / 1779 | stage_swap=16 |
| Kirby Air Riders | 625 (SS) | 0.00/0.00 | 0.00/0.00 | 0.0/0.0 | 0.0/0.0 | 0.00 / 0 | 29.9 / 49.7 | 5 / 4 | cpu_tex_wr=4, multi_tex=0 (+0, 0M) |
| Orbitals | 7211 (SS) | 0.00/0.01 | 0.00/0.05 | 0.0/0.0 | 2.0/4.6 | 0.04 / 24 | 193.2 / 239.6 | 41 / 80 | cpu_tex_wr=4, multi_tex=0 (+0, 0M) |
| XCDE S2 | 5575 (SS) | 0.00/0.04 | 0.00/0.02 | 0.0/0.0 | 0.0/15.5 | 0.02 / 38 | 309.3 / 261.9 | 198 / 1057 | stage_swap=7 |
| Red Dead Redemption | - | - | - | - | - | - | - | - | stage_swap=5 |
| FE Fortune's Weave | - | - | - | - | - | - | - | - | stage_swap=8 |
| Star Fox | 7076 (SS) | 0.00/0.09 | 0.00/0.01 | 0.0/0.0 | 0.0/0.3 | 0.00 / 14 | 205.1 / 226.5 | 36 / 591 | cpu_tex_wr=4, gmem_pools=11, stage_swap=38 |
| Fast Fusion | 2848 (SS) | 0.00/0.11 | 0.20/0.19 | 0.0/0.0 | 0.0/0.4 | 0.01 / 67 | 212.6 / 203.4 | 91 / 2145 | stage_swap=51 |
| Metroid Prime 4 | 16868 (SS) | 0.00/0.02 | 0.00/0.16 | 0.0/0.4 | 0.0/0.0 | 0.00 / 2 | 47.2 / 51.6 | 24 / 28 | stage_swap=6 |
| Zelda: TotK | 2766 (SS) | 0.00/0.00 | 0.00/0.00 | 0.0/0.0 | 1.0/3.2 | 0.02 / 9 | 129.9 / 127.0 | 94 / 285 | cpu_tex_wr=4, stage_swap=11 |
| Pikmin 4 | - | - | - | - | - | - | - | - | cpu_tex_wr=4, stage_swap=6 |
| Bayonetta 3 | - | - | - | - | - | - | - | - | stage_swap=4 |
| Luigi's Mansion 3 | - | - | - | - | - | - | - | - | stage_swap=3 |
| DOOM: Eternal | 5178 (SS) | 0.00/0.09 | 0.00/0.02 | 0.0/0.6 | 0.0/2.9 | 0.01 / 12 | 141.8 / 126.5 | 50 / 272 | cpu_tex_wr=4, gmem_pools=183, stage_swap=3 |
| Monster Hunter Rise | - | - | - | - | - | - | - | - | stage_swap=3 |
| NieR:Automata | - | - | - | - | - | - | - | - | cpu_tex_wr=4, stage_swap=1 |

## 3. `DM_CTL restop` / Memory Pressure Census Breakdown

| Game | ResSet / RecWS / GPU (MB) | Textures | Heaps | Shared Bufs | Private Bufs | Multi-Tex Alias (`T-409`) | <=64KB Objs | Double-Held (Mtl/Guest/Wired) | Top Metal Formats (MB) |
|---|---|---|---|---|---|---|---|---|---|
| OoT | 685 / 12124 / 2438 | 129 (368M) | 46 (72M) | 25 (108M) | 13 (135M) | 1 (+4, 2M) | 64 (2218K) | 46 (15/18/1M) | R8Unorm:243M, RGBA8Unorm:63M, RG11B10Float:22M, RGBA8Unorm_sRGB:18M |
| PRAGMATA | 2960 / 12124 / 2786 | 274 (997M) | 234 (982M) | 96 (963M) | 4 (16M) | 2 (+2, 1M) | 80 (2525K) | 11 (17/14/0M) | Depth32Float_Stencil8:344M, RG11B10Float:304M, R32Uint:54M, RGBA16Float:47M |
| Cyberpunk 2077 | 3733 / 12124 / 3492 | 681 (1316M) | 467 (1015M) | 1105 (1209M) | 9 (192M) | 63 (+263, 415M) | 391 (10950K) | 178 (223/74/0M) | RG11B10Float:353M, RGBA8Unorm:212M, R32Uint:187M, RGBA8Unorm_sRGB:70M |
| Donkey Kong Bananza | 385 / 12124 / 1299 | 67 (186M) | 33 (131M) | 32 (55M) | 3 (12M) | 2 (+8, 0M) | 35 (979K) | 10 (1/1/0M) | RGBA8Unorm:81M, RG11B10Float:27M, Depth32Float_Stencil8:23M, Depth16Unorm:16M |
| Splatoon Raiders | 605 / 12124 / 3141 | 107 (320M) | 24 (221M) | 25 (51M) | 3 (12M) | 0 (+0, 0M) | 80 (1990K) | 77 (8/8/0M) | RG11B10Float:177M, RGBA8Unorm:97M, R8Unorm:20M, RGBA16Float:7M |
| Kirby Air Riders | 610 / 12124 / 1384 | 23 (113M) | 4 (48M) | 27 (441M) | 2 (8M) | 0 (+0, 0M) | 14 (166K) | 4 (2/2/0M) | RGBA8Unorm:43M, R8Unorm:22M, RG8Unorm:11M, Depth32Float_Stencil8:10M |
| Orbitals | 131 / 12124 / 430 | 102 (72M) | 8 (18M) | 22 (40M) | 0 (0M) | 0 (+0, 0M) | 70 (470K) | 0 (0/0/0M) | R8Unorm:20M, BGRA8Unorm:16M, R32Float:12M, RGBA8Unorm:7M |

### 3a. Pool Residency (`direct` vs `gmem_map-only`) & Top 5 Largest Resident Objects

- **OoT**: top 5: shared buf +0x303c000 (48M), private buf +0x2000000 (32M), private buf +0x1061b80 (16M), private buf +0x1061b80 (16M), private buf +0x1061b80 (16M)
- **PRAGMATA**: top 5: shared buf +0x10800000 (264M), heap (166 MB) (166M), tex 1024x1024x32 Depth32Float_Stencil8 (162M), shared buf +0x6d60000 (109M), shared buf +0x6710000 (103M)
- **Cyberpunk 2077**: top 5: shared buf +0x7000000 (112M), shared buf +0x3c00000 (60M), shared buf +0x3000000 (48M), shared buf +0x2804000 (40M), tex 2560x1 R32Uint (32M)
- **Donkey Kong Bananza**: top 5: heap (26 MB) (26M), tex 2880x1620 Depth32Float_Stencil8 (23M), heap (20 MB) (20M), tex 2880x1620 RGBA8Unorm (18M), tex 2880x1620 RGBA8Unorm (18M)
- **Splatoon Raiders**: top 5: tex 3840x2160 RGBA8Unorm (31M), tex 3840x2160 RGBA8Unorm (31M), tex 3840x2160 RGBA8Unorm (31M), heap (30 MB) (30M), heap (30 MB) (30M)
- **Kirby Air Riders**: top 5: shared buf +0x8004000 (128M), shared buf +0x4004000 (64M), shared buf +0x4004000 (64M), shared buf +0x4004000 (64M), shared buf +0x1404000 (20M)
- **Orbitals**: top 5: shared buf +0xa00000 (10M), tex 2621440x1 R32Float (10M), heap (8 MB) (8M), tex 1920x1088 BGRA8Unorm (7M), heap (4 MB) (4M)

## 4. Pass 2 Gap Analysis & Capture Readiness

| Priority | Game | Sw | Missing Live Signals | Routes (`.keys`) | Saves | Shader Lib (`b-*.img`) | `dm` / `run.cmd` | Ready for Pass 2? |
|---|---|---:|---|---|---|---|---|---|
| COMPLETE | OoT | 2 | none | castle_loop45k.keys, place_still.keys (+7) | save_castle_town | b-4e5fb1704c52.img | Y / Y | YES |
| COMPLETE | PRAGMATA | 2 | none | gameplay.keys | save_gameplay | b-61b12039b76a.img | Y / Y | YES |
| COMPLETE | Cyberpunk 2077 | 2 | none | gameplay.keys, t360_live_fc.keys | save_gameplay | b-4e5fb1704c52.img | Y / Y | YES |
| COMPLETE | Donkey Kong Bananza | 2 | none | gameplay.keys | save_regress | b-4e5fb1704c52.img | Y / Y | YES |
| COMPLETE | Splatoon Raiders | 2 | none | gameplay_docked.keys, gameplay_handheld.keys (+1) | save_docked, save_handheld | b-df9993844d4f.img | Y / Y | YES |
| OK (restop only) | Mario Kart World | 2 | restop breakdown | smoke.tsv | save_gpuprof_t404 | b-26dc2fa9477c.img | Y / N | YES |
| COMPLETE | Kirby Air Riders | 2 | none | t360_live_fc.keys, t360_live_fc_212940.keys | - | b-de9fa25c6c23.img | Y / Y | YES |
| COMPLETE | Orbitals | 2 | none | gameplay.keys, orbitals_r11_session.keys (+1) | save_gameplay | b-bb7f78957b41.img | Y / Y | YES |
| OK (restop only) | XCDE S2 | 2 | restop breakdown | gameplay.keys | - | b-4e5fb1704c52.img | Y / Y | YES |
| P2 (partial) | Red Dead Redemption | 2 | restop breakdown, frames.tsv | - | - | b-61b12039b76a.img | Y / Y | NO |
| P2 (partial) | FE Fortune's Weave | 2 | restop breakdown, frames.tsv | - | - | b-4e5fb1704c52.img | Y / Y | NO |
| OK (restop only) | Star Fox | 2 | restop breakdown | gameplay.keys | save_gameplay | b-61b12039b76a.img | Y / N | YES |
| OK (restop only) | Fast Fusion | 2 | restop breakdown, pkg upload summary | race.keys | - | b-704fe5a1b6bd.img | Y / N | YES |
| OK (restop only) | Metroid Prime 4 | 1 | restop breakdown | gameplay_docked.keys | save_docked | - | Y / Y | NO |
| OK (restop only) | Zelda: TotK | 1 | restop breakdown | smoke.tsv | - | b-4e5fb1704c52.img | Y / Y | YES |
| P2 (partial) | Pikmin 4 | 1 | restop breakdown, frames.tsv | gameplay.keys, smoke.tsv | save_gameplay | b-d61b579e916b.img | N / N | NO |
| P2 (partial) | Bayonetta 3 | 1 | restop breakdown, frames.tsv | gameplay.keys | save_gameplay | - | N / N | NO |
| P2 (partial) | Luigi's Mansion 3 | 1 | restop breakdown, frames.tsv | gameplay.keys | save_gameplay | b-d61b579e916b.img | N / N | NO |
| OK (restop only) | DOOM: Eternal | 1 | restop breakdown | gameplay.keys | save_gameplay | b-a4b087f5c9cf.img | Y / N | YES |
| P2 (partial) | Monster Hunter Rise | 1 | restop breakdown, frames.tsv | gameplay.keys | save_gameplay | - | Y / N | NO |
| P2 (partial) | NieR:Automata | 1 | restop breakdown, frames.tsv | - | - | b-4e5fb1704c52.img | Y / Y | NO |

## 5. Mined Source Paths & Profile Memory Keys

- **OoT** (`0400486024DEC000`): profile `/Volumes/2TB/nxnative-external/t401-runs/oot/profile/0400486024DEC000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/mem-census-pass2-20261223/oot_0400486024DEC000/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t182-stage-narrow-ab/frames.tsv`
- **PRAGMATA** (`0400C76024710000`): profile `/Volumes/2TB/nxnative-external/t401-runs/pragmata/profile/0400C76024710000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/mem-census-pass2-20261223/pragmata_0400C76024710000/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/p12-prag-ov-B1-20261223-130343/frames.tsv`
- **Cyberpunk 2077** (`0400DDB020648000`): profile `/Volumes/2TB/nxnative-external/Cyberpunk 2077/mac-main5d4_build/profile/0400DDB020648000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/mem-census-pass2-20261223/cyberpunk-2077_0400DDB020648000/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/scratch/ab-cp2077-rp-hoist-direct-20261222/frames.tsv`
- **Donkey Kong Bananza** (`040074A01BF12000`): profile `/Users/d/GitHub/nxnative/dm/games/040074A01BF12000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/mem-census-pass2-20261223/dkb_040074A01BF12000/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/scratch/dk-shfl-14a8aaf3-ab/runs/B2/frames.tsv`
- **Splatoon Raiders** (`0400380020056000`): profile `/Users/d/GitHub/nxnative/dm/games/0400380020056000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/mem-census-pass2-20261223/splatoon-raiders_0400380020056000/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t456-t457-sr-ab-1222-2347/t457/frames.tsv`
- **Mario Kart World** (`0400C3F00006E000`): profile `/Users/d/GitHub/nxnative/dm/games/0400C3F00006E000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-census-mkw-1222-2051/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-census-mkw-1222-2051/frames.tsv`
- **Kirby Air Riders** (`040077201BE50000`): profile `/Volumes/2TB/nxnative-external/Kirby Air Riders/040077201BE50000_build/runprofile/040077201BE50000/game.tsv` (extra keys: `tex_flush_upload=on`, `tex_dirty_upload=on`) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/mem-census-pass2-20261223/kirby-air-riders_040077201BE50000/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/mem-census-pass2-20261223/kirby-air-riders_040077201BE50000/frames.tsv`
- **Orbitals** (`040032B023CA4000`): profile `/Volumes/2TB/nxnative-external/t401-runs/orbitals/profile/040032B023CA4000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/mem-census-pass2-20261223/orbitals_040032B023CA4000/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/scratch/ab-orbitals-rt-sub-depth-v2-20261222/frames.tsv`
- **XCDE S2** (`0400FF500E34A001`): profile `/Volumes/2TB/nxnative-external/XCDE S2/0400FF500E34A001_build/runprofile/0400FF500E34A001/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/scratch/ab-xcde-s2-rp-hoist-direct-20261222/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-interactive-xcde-s2-1222-1702/frames.tsv`
- **Red Dead Redemption** (`040000B0196AA000`): profile `/Volumes/2TB/nxnative-external/Red Dead Redemption/040000B0196AA000_build/runprofile/040000B0196AA000/game.tsv` (extra keys: none) | log: `/Volumes/2TB/nxnative-external/t401-captures/rdr-passdump/game.log` | frames: `-`
- **FE Fortune's Weave** (`04007EF01F8AE000`): profile `/Users/d/GitHub/nxnative/dm/games/04007EF01F8AE000/game.tsv` (extra keys: none) | log: `/Volumes/2TB/nxnative-external/t401-captures/fe-fw-passdump/game.log` | frames: `-`
- **Star Fox** (`0400E88025B1A000`): profile `/Users/d/GitHub/nxnative/dm/games/0400E88025B1A000/game.tsv` (extra keys: none) | log: `/Volumes/2TB/nxnative-external/t401-captures/starfox-passdump/game.log` | frames: `/Volumes/2TB/nxnative-external/t401-captures/starfox-passdump/frames.tsv`
- **Fast Fusion** (`040041E0212AE000`): profile `/Volumes/2TB/nxnative-external/Fast Fusion/040041E0212AE000_build/profile/040041E0212AE000/game.tsv` (extra keys: none) | log: `/Volumes/2TB/nxnative-external/Fast Fusion/040041E0212AE000-work/capture-race/game.log` | frames: `/Volumes/2TB/nxnative-external/Fast Fusion/040041E0212AE000-work/capture-race/frames.tsv`
- **Metroid Prime 4** (`010019A01E2F2000`): profile `/Volumes/2TB/nxnative-external/Metroid Prime 4/010019A01E2F2000_build/runprofile/010019A01E2F2000/game.tsv` (extra keys: none) | log: `/Volumes/2TB/nxnative-external/t401-captures/mp4-passdump/game.log` | frames: `/Volumes/2TB/nxnative-external/t401-captures/mp4-passdump/frames.tsv`
- **Zelda: TotK** (`0100F2C0115B6000`): profile `/Users/d/GitHub/nxnative/dm/games/0100F2C0115B6000/game.tsv` (extra keys: `tex_flush_upload=on`, `tex_dirty_upload=on`) | log: `/Volumes/2TB/nxnative-external/t432-captures/totk-passdump/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t409-totk-xfmt-ab-7b3f95b5-20261221-175319/arm3_xfmt0/frames.tsv`
- **Pikmin 4** (`0100B7C00933A000`): profile `/Users/d/GitHub/nxnative/dm/games/0100B7C00933A000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t451-p4-gp-nobar/game.log` | frames: `-`
- **Bayonetta 3** (`01004A4010FEA000`): profile `/Users/d/GitHub/nxnative/dm/games/01004A4010FEA000/game.tsv` (extra keys: `mem_used=0x7400000`) | log: `/Volumes/2TB/nxnative-external/t401-captures/bayo3-passdump/game.log` | frames: `-`
- **Luigi's Mansion 3** (`0100DCA0064A6000`): profile `/Users/d/GitHub/nxnative/dm/games/0100DCA0064A6000/game.tsv` (extra keys: `mem_used=0x4600000`) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t451-lm3-ab/game.log` | frames: `-`
- **DOOM: Eternal** (`0100B1A00D8CE000`): profile `/Volumes/2TB/nxnative-external/DOOM Eternal/0100B1A00D8CE000_build/runprofile/0100B1A00D8CE000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-doom-submit-unlock-1222-2114/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t446-doom-mst-docked-1222-1941/frames.tsv`
- **Monster Hunter Rise** (`0100B04011742000`): profile `/Users/d/GitHub/nxnative/dm/games/0100B04011742000/game.tsv` (extra keys: `tex_flush_upload=on`, `tex_dirty_upload=on`, `mem_used=0x14800000`) | log: `/Volumes/2TB/nxnative-external/t401-captures/mhr-passdump/game.log` | frames: `-`
- **NieR:Automata** (`0100B8E016F76000`): profile `/Users/d/GitHub/nxnative/dm/games/0100B8E016F76000/game.tsv` (extra keys: `tex_flush_upload=on`, `tex_dirty_upload=on`) | log: `/Volumes/2TB/nxnative-external/t401-captures/nier-passdump/game.log` | frames: `-`
