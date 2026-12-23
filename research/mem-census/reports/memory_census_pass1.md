# Cross-Game Memory Census — Pass 1 (Zero-Run Mining)

Generated: 2026-12-23 10:44 | Script: `/Users/d/GitHub/nxnative-toolkit/research/mem-census/mine_mem_census.py`
Mined 20 target titles (12 Switch 2, 8 Switch 1; 0 with live `restop` breakdown) from `LIBRARY.md`, `game.tsv`, and `game.log` / `frames.tsv`.

## 1. Static Memory Layout & Live Log Residency Summary

| Game | Sw | Profile | Reserve / Alias / Pool | Heap / Alias Mapped | Mode1 / Virt | Peak Wired / ResSet / Resident / GPU Alloc (MB) | Pools | Pkg Uploads (1st / Reup / Beside) | Log Date |
|---|---:|---|---|---|---|---|---:|---|---|
| OoT | 2 | prov | 16.50G / 8.00G / 9.00G | 6.20G / +2.50G | M1:138G / - | 6073 / 3636 / 3639 / 3710 | 3772 | cpu_wr:4 | 12-23 03:15 |
| PRAGMATA | 2 | prov | 5.00G / 4.38G / 9.00G | 0.12G / +7.26G | - / - | 4947 / 3104 / 4856 / 3161 | 634 | cpu_wr:4 | 12-23 01:56 |
| Cyberpunk 2077 | 2 | prov | 5.00G / 4.38G / 9.00G | - / +6.28G | - / - | 8900 / 6592 / 13495 / 7141 | 101 | 4674 / 1190 / 285554 | 12-22 17:49 |
| Donkey Kong Bananza | 2 | repo | 9.75G / 256M / 9.00G | 8.94G / - | - / - | 4128 / 1749 / 5770 / 2894 | 3093 | 866 / 0 / 1684 | 12-22 10:15 |
| Splatoon Raiders | 2 | repo | 21.25G / 16.00G / 9.00G | 2.61G / +5.27G | - / - | 9332 / 7337 / 13689 / 11369 | 7941 | - | 12-23 01:02 |
| Mario Kart World | 2 | repo | 12.50G / 4.00G / 9.00G | 7.47G / +1.00G | - / - | - / - / 7617 / 7169 | 4923 | 5493 / 0 / 298 | 12-22 20:52 |
| Kirby Air Riders | 2 | prov | 21.25G / 16.00G / 9.00G | - | - | - | - | - | - |
| Orbitals | 2 | prov | 5.00G / 4.38G / 9.00G | - / +2.50G | - / - | 4553 / 2492 / 5869 / 4147 | 851 | cpu_wr:4 | 12-22 00:25 |
| XCDE S2 | 2 | prov | 5.00G / 4.38G / 9.00G | - / +8.75G | - / - | 4248 / 2215 / 3111 / 2403 | 154 | 2853 / 0 / 239 | 12-22 17:07 |
| Red Dead Redemption | 2 | prov | 8.75G / 256M / 9.00G | 7.76G / - | - / - | 3326 / 2199 / 3087 / 2765 | 345 | 3195 / 0 / 35610 | 12-21 23:51 |
| FE Fortune's Weave | 2 | repo | 21.25G / 16.00G / 9.00G | - / +8.94G | - / - | 4570 / 2329 / 6240 / 4318 | 788 | 1149 / 0 / 30824 | 12-21 23:22 |
| Star Fox | 2 | repo | 21.25G / 16.00G / 9.00G | - / +6.76G | - / - | 4649 / 2447 / 8331 / 4267 | 77 | cpu_wr:4 | 12-17 21:54 |
| Metroid Prime 4 | 1 | prov | 4.00G / 256M / 3.21G | 3.14G / - | - / - | 3938 / 2020 / 4179 / 2423 | 140 | 824 / 7365 / 3 | 12-16 23:03 |
| Zelda: TotK | 1 | repo | 5.00G / 2.38G / 3.21G | 2.09G / +0.27G | - / - | 2967 / 1079 / 2674 / 1504 | 1569 | 460 / 9 / 5575 | 12-21 15:07 |
| Pikmin 4 | 1 | repo | 5.00G / 4.38G / 3.21G | 0.01G / +1.00G | - / - | 3055 / 1335 / 3195 / 1342 | 222 | 3 / 991 / 0 | 12-23 01:48 |
| Bayonetta 3 | 1 | repo | 4.00G / 256M / 3.21G | 3.09G / - | - / - | - / - / 2177 / 3448 | 8 | 851 / 2400 / 49 | 12-22 17:11 |
| Luigi's Mansion 3 | 1 | repo | 4.00G / 256M / 3.21G | 2.94G / - | - / - | 2996 / 1425 / 2985 / 1426 | 13 | 0 / 0 / 0 | 12-23 01:11 |
| DOOM: Eternal | 1 | prov | 5.00G / 4.38G / 3.21G | - / +2.75G | - / - | 5497 / 3051 / 5907 / 3124 | 361 | cpu_wr:4 | 12-22 21:16 |
| Monster Hunter Rise | 1 | repo | 4.00G / 256M / 3.21G | 2.88G / - | - / virt:1 | - / - / 3363 / 1958 | 239 | 1737 / 291 / 8 | 12-22 17:17 |
| NieR:Automata | 1 | repo | 5.00G / 4.38G / 3.21G | - / +2.95G | - / - | 3889 / 1779 / 2011 / 2303 | 32 | 475 / 21 / 19 | 12-22 00:05 |

## 2. Texture UMA, Upload, Fault & RT Bandwidth Hotspots (`frames.tsv` steady-state med / mean)

| Game | Frames (SS?) | `@upload_ms` (med/mean) | `@upload_gpu_ms` (med/mean) | `@reuploads` (med/mean) | `@faults` (med/mean) | `@mprotect_ms` / `pages` (mean) | `@rt_load` / `store` MB (med) | `@passes` / `@draws` (med) | Alias / CPU-wr / GMem Log Signals |
|---|---|---|---|---|---|---|---|---|---|
| OoT | 2439 (SS) | 0.00/0.08 | 0.00/0.03 | 0.0/0.0 | 0.0/0.1 | 0.00 / 22 | 326.9 / 281.5 | 126 / 2212 | cpu_tex_wr=4, gmem_pools=1916, stage_swap=12 |
| PRAGMATA | 3654 (SS) | 0.00/0.03 | 0.00/0.01 | 0.0/0.0 | 0.0/0.4 | 0.00 / 6 | 78.7 / 72.0 | 45 / 364 | cpu_tex_wr=4, gmem_pools=133, stage_swap=7 |
| Cyberpunk 2077 | 5599 (SS) | 0.00/0.10 | 0.00/0.27 | 0.0/0.2 | 2.0/11.7 | 0.06 / 39 | 130.8 / 124.4 | 104 / 2294 | cpu_tex_wr=4, gmem_pools=72, stage_swap=50 |
| Donkey Kong Bananza | 3408 (SS) | 0.00/0.01 | 0.00/0.00 | 0.0/0.0 | 0.0/0.7 | 0.00 / 5 | 147.5 / 175.0 | 86 / 8389 | cpu_tex_wr=4, gmem_pools=2291, stage_swap=4 |
| Splatoon Raiders | 3725 (SS) | 0.00/0.05 | 0.00/0.20 | 0.0/0.0 | 0.0/0.5 | 0.01 / 23 | 341.7 / 230.9 | 68 / 1563 | gmem_pools=345, stage_swap=14 |
| Mario Kart World | 2588 (SS) | 0.00/0.10 | 0.00/0.03 | 0.0/0.0 | 0.0/14.4 | 0.02 / 40 | 421.5 / 465.2 | 114 / 1779 | stage_swap=16 |
| Kirby Air Riders | - | - | - | - | - | - | - | - | - |
| Orbitals | 7211 (SS) | 0.00/0.01 | 0.00/0.05 | 0.0/0.0 | 2.0/4.6 | 0.04 / 24 | 193.2 / 239.6 | 41 / 80 | cpu_tex_wr=4, stage_swap=11 |
| XCDE S2 | 5575 (SS) | 0.00/0.04 | 0.00/0.02 | 0.0/0.0 | 0.0/15.5 | 0.02 / 38 | 309.3 / 261.9 | 198 / 1057 | stage_swap=7 |
| Red Dead Redemption | - | - | - | - | - | - | - | - | stage_swap=5 |
| FE Fortune's Weave | - | - | - | - | - | - | - | - | stage_swap=8 |
| Star Fox | 9364 (SS) | 0.00/0.05 | 0.00/0.01 | 0.0/0.0 | 0.0/0.6 | 0.00 / 11 | 205.1 / 226.5 | 36 / 603 | cpu_tex_wr=4, gmem_pools=11, stage_swap=41 |
| Metroid Prime 4 | 17837 (SS) | 0.00/0.03 | 0.00/0.14 | 0.0/0.4 | 0.0/0.0 | 0.00 / 2 | 47.2 / 51.6 | 24 / 28 | stage_swap=16 |
| Zelda: TotK | 2766 (SS) | 0.00/0.00 | 0.00/0.00 | 0.0/0.0 | 1.0/3.2 | 0.02 / 9 | 129.9 / 127.0 | 94 / 285 | cpu_tex_wr=4, stage_swap=11 |
| Pikmin 4 | - | - | - | - | - | - | - | - | cpu_tex_wr=4, stage_swap=6 |
| Bayonetta 3 | - | - | - | - | - | - | - | - | stage_swap=4 |
| Luigi's Mansion 3 | - | - | - | - | - | - | - | - | stage_swap=3 |
| DOOM: Eternal | 5178 (SS) | 0.00/0.09 | 0.00/0.02 | 0.0/0.6 | 0.0/2.9 | 0.01 / 12 | 141.8 / 126.5 | 50 / 272 | cpu_tex_wr=4, gmem_pools=183, stage_swap=3 |
| Monster Hunter Rise | - | - | - | - | - | - | - | - | stage_swap=3 |
| NieR:Automata | - | - | - | - | - | - | - | - | cpu_tex_wr=4, stage_swap=1 |

## 3. `DM_CTL restop` / Memory Pressure Census Breakdown

_No `DM_CTL restop` / `memory pressure census` blocks found in mined logs yet (collected in Pass 2)._

## 4. Pass 2 Gap Analysis & Capture Readiness

| Priority | Game | Sw | Missing Live Signals | Routes (`.keys`) | Saves | Shader Lib (`b-*.img`) | `dm` / `run.cmd` | Ready for Pass 2? |
|---|---|---:|---|---|---|---|---|---|
| OK (restop only) | OoT | 2 | restop breakdown | castle_loop45k.keys, place_still.keys (+7) | save_castle_town | b-4e5fb1704c52.img | Y / Y | YES |
| OK (restop only) | PRAGMATA | 2 | restop breakdown | gameplay.keys | save_gameplay | b-61b12039b76a.img | Y / Y | YES |
| OK (restop only) | Cyberpunk 2077 | 2 | restop breakdown | gameplay.keys, t360_live_fc.keys | save_gameplay | b-4e5fb1704c52.img | Y / Y | YES |
| OK (restop only) | Donkey Kong Bananza | 2 | restop breakdown | gameplay.keys | save_regress | b-4e5fb1704c52.img | Y / Y | YES |
| OK (restop only) | Splatoon Raiders | 2 | restop breakdown, pkg upload summary | gameplay_docked.keys, gameplay_handheld.keys (+1) | save_docked, save_handheld | b-df9993844d4f.img | Y / Y | YES |
| OK (restop only) | Mario Kart World | 2 | restop breakdown | smoke.tsv | save_gpuprof_t404 | b-26dc2fa9477c.img | Y / N | YES |
| P1 (ready) | Kirby Air Riders | 2 | no game.log, frames.tsv | t360_live_fc.keys, t360_live_fc_212940.keys | - | b-de9fa25c6c23.img | Y / Y | YES |
| OK (restop only) | Orbitals | 2 | restop breakdown | gameplay.keys, orbitals_r11_session.keys (+1) | save_gameplay | b-bb7f78957b41.img | Y / Y | YES |
| OK (restop only) | XCDE S2 | 2 | restop breakdown | gameplay.keys | - | b-4e5fb1704c52.img | Y / Y | YES |
| P2 (partial) | Red Dead Redemption | 2 | restop breakdown, frames.tsv | - | - | b-61b12039b76a.img | Y / Y | NO |
| P2 (partial) | FE Fortune's Weave | 2 | restop breakdown, frames.tsv | - | - | b-4e5fb1704c52.img | Y / Y | NO |
| OK (restop only) | Star Fox | 2 | restop breakdown | - | - | b-61b12039b76a.img | Y / N | NO |
| OK (restop only) | Metroid Prime 4 | 1 | restop breakdown | - | - | - | Y / Y | NO |
| OK (restop only) | Zelda: TotK | 1 | restop breakdown | smoke.tsv | - | b-4e5fb1704c52.img | Y / Y | YES |
| P2 (partial) | Pikmin 4 | 1 | restop breakdown, frames.tsv | gameplay.keys, smoke.tsv | save_gameplay | b-d61b579e916b.img | N / N | NO |
| P2 (partial) | Bayonetta 3 | 1 | restop breakdown, frames.tsv | gameplay.keys | save_gameplay | - | N / N | NO |
| P2 (partial) | Luigi's Mansion 3 | 1 | restop breakdown, frames.tsv | gameplay.keys | save_gameplay | b-d61b579e916b.img | N / N | NO |
| OK (restop only) | DOOM: Eternal | 1 | restop breakdown | gameplay.keys | save_gameplay | b-a4b087f5c9cf.img | Y / N | YES |
| P2 (partial) | Monster Hunter Rise | 1 | restop breakdown, frames.tsv | gameplay.keys | save_gameplay | - | Y / N | NO |
| P2 (partial) | NieR:Automata | 1 | restop breakdown, frames.tsv | - | - | b-4e5fb1704c52.img | Y / Y | NO |

## 5. Mined Source Paths & Profile Memory Keys

- **OoT** (`0400486024DEC000`): profile `/Volumes/2TB/nxnative-external/t401-runs/oot/profile/0400486024DEC000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t182-stage-narrow-ab/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t182-stage-narrow-ab/frames.tsv`
- **PRAGMATA** (`0400C76024710000`): profile `/Volumes/2TB/nxnative-external/t401-runs/pragmata/profile/0400C76024710000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t459-v21-pragmata-ab-20261223-014859/03_base/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t459-v21-pragmata-ab-20261223-014859/03_base/frames.tsv`
- **Cyberpunk 2077** (`0400DDB020648000`): profile `/Volumes/2TB/nxnative-external/Cyberpunk 2077/mac-main5d4_build/profile/0400DDB020648000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/scratch/ab-cp2077-rp-hoist-direct-20261222/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/scratch/ab-cp2077-rp-hoist-direct-20261222/frames.tsv`
- **Donkey Kong Bananza** (`040074A01BF12000`): profile `/Users/d/GitHub/nxnative/dm/games/040074A01BF12000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-baseline-dk-1222-1012/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/scratch/dk-shfl-14a8aaf3-ab/runs/B2/frames.tsv`
- **Splatoon Raiders** (`0400380020056000`): profile `/Users/d/GitHub/nxnative/dm/games/0400380020056000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t459-diag-sr-20261223-010051/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-sr-ad-note-mask-1222-2242/frames.tsv`
- **Mario Kart World** (`0400C3F00006E000`): profile `/Users/d/GitHub/nxnative/dm/games/0400C3F00006E000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-census-mkw-1222-2051/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-census-mkw-1222-2051/frames.tsv`
- **Kirby Air Riders** (`040077201BE50000`): profile `/Volumes/2TB/nxnative-external/Kirby Air Riders/040077201BE50000_build/runprofile/040077201BE50000/game.tsv` (extra keys: `tex_flush_upload=on`, `tex_dirty_upload=on`) | log: `-` | frames: `-`
- **Orbitals** (`040032B023CA4000`): profile `/Volumes/2TB/nxnative-external/t401-runs/orbitals/profile/040032B023CA4000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/scratch/ab-orbitals-rt-sub-depth-v2-20261222/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/scratch/ab-orbitals-rt-sub-depth-v2-20261222/frames.tsv`
- **XCDE S2** (`0400FF500E34A001`): profile `/Volumes/2TB/nxnative-external/XCDE S2/0400FF500E34A001_build/runprofile/0400FF500E34A001/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/scratch/ab-xcde-s2-rp-hoist-direct-20261222/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-interactive-xcde-s2-1222-1702/frames.tsv`
- **Red Dead Redemption** (`040000B0196AA000`): profile `/Volumes/2TB/nxnative-external/Red Dead Redemption/040000B0196AA000_build/runprofile/040000B0196AA000/game.tsv` (extra keys: none) | log: `/Volumes/2TB/nxnative-external/t401-captures/rdr-passdump/game.log` | frames: `-`
- **FE Fortune's Weave** (`04007EF01F8AE000`): profile `/Users/d/GitHub/nxnative/dm/games/04007EF01F8AE000/game.tsv` (extra keys: none) | log: `/Volumes/2TB/nxnative-external/t401-captures/fe-fw-passdump/game.log` | frames: `-`
- **Star Fox** (`0400E88025B1A000`): profile `/Users/d/GitHub/nxnative/dm/games/0400E88025B1A000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t378-starfox-20261217-215033/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t378-starfox-20261217-215033/frames.tsv`
- **Metroid Prime 4** (`010019A01E2F2000`): profile `/Volumes/2TB/nxnative-external/Metroid Prime 4/010019A01E2F2000_build/runprofile/010019A01E2F2000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t373-mp4-20261216-225756/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t373-mp4-20261216-225756/frames.tsv`
- **Zelda: TotK** (`0100F2C0115B6000`): profile `/Users/d/GitHub/nxnative/dm/games/0100F2C0115B6000/game.tsv` (extra keys: `tex_flush_upload=on`, `tex_dirty_upload=on`) | log: `/Volumes/2TB/nxnative-external/t432-captures/totk-passdump/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t409-totk-xfmt-ab-7b3f95b5-20261221-175319/arm3_xfmt0/frames.tsv`
- **Pikmin 4** (`0100B7C00933A000`): profile `/Users/d/GitHub/nxnative/dm/games/0100B7C00933A000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t451-p4-gp-nobar/game.log` | frames: `-`
- **Bayonetta 3** (`01004A4010FEA000`): profile `/Users/d/GitHub/nxnative/dm/games/01004A4010FEA000/game.tsv` (extra keys: `mem_used=0x7400000`) | log: `/Volumes/2TB/nxnative-external/t401-captures/bayo3-passdump/game.log` | frames: `-`
- **Luigi's Mansion 3** (`0100DCA0064A6000`): profile `/Users/d/GitHub/nxnative/dm/games/0100DCA0064A6000/game.tsv` (extra keys: `mem_used=0x4600000`) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t451-lm3-ab/game.log` | frames: `-`
- **DOOM: Eternal** (`0100B1A00D8CE000`): profile `/Volumes/2TB/nxnative-external/DOOM Eternal/0100B1A00D8CE000_build/runprofile/0100B1A00D8CE000/game.tsv` (extra keys: none) | log: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-doom-submit-unlock-1222-2114/game.log` | frames: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t446-doom-mst-docked-1222-1941/frames.tsv`
- **Monster Hunter Rise** (`0100B04011742000`): profile `/Users/d/GitHub/nxnative/dm/games/0100B04011742000/game.tsv` (extra keys: `tex_flush_upload=on`, `tex_dirty_upload=on`, `mem_used=0x14800000`) | log: `/Volumes/2TB/nxnative-external/t401-captures/mhr-passdump/game.log` | frames: `-`
- **NieR:Automata** (`0100B8E016F76000`): profile `/Users/d/GitHub/nxnative/dm/games/0100B8E016F76000/game.tsv` (extra keys: `tex_flush_upload=on`, `tex_dirty_upload=on`) | log: `/Volumes/2TB/nxnative-external/t401-captures/nier-passdump/game.log` | frames: `-`
