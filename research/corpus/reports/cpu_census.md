# Cross-Game CPU Census (`nq_worker` / Replay & Host Threads)

*Generated 2026-12-23 13:13 by `nxnative-toolkit/research/cpu_census.py` across 15 games (9 modern `nq_worker` + 6 legacy `sync mtl_exec` from `t401-captures`).*

## 1. Games Covered & Capture Provenance (Host SHA, Chain, Settings & Staleness)

| Game | Title ID | Date | Mode | Host Git SHA / Binary | `DMSH_CHAIN` | Settings | `@frame_ms` | `@gpu_ms` | `@sub_cpu_ms` | `@sub_instr` (M) | Ginst/s | Draws | Active / Total Replay | Flags / Staleness |
|---|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| **OoT** | `0400486024DEC000` | 2026-12-23 12:45 | `nq_worker` | `unknown` / `dmhost_oot` | `b8e43bbd5791` | 1920x1080, 60fps, enc=1, qos=1, cut=64, up=metalfx, headless | 45.99 | 28.55 | 22.44 | 75.7 | 3.38 | 2350 | 989/1110 (89%) | clean |
| **CP2077** | `0400DDB020648000` | 2026-12-22 15:48 | `nq_worker` | `cf3de6958` (`92e124b6f+f80809f12+467cd4138`) / `dmhost` | `6d3e8a560ec9` | 1920x1080, fps=game-default, enc=1, qos=1, cut=64, up=metalfx, headless | 35.29 | 33.64 | 15.35 | 76.6 | 4.90 | 2359 | 1978/2798 (71%) | POST:#4337 |
| **DOOM Eternal** | `0100B1A00D8CE000` | 2026-12-22 21:16 | `nq_worker` | `unknown` / `dmhost.bin` | `03ac5fcb11a4` | 1280x720, fps=game-default, enc=1, qos=1, windowed | 27.93 | 16.85 | 14.21 | 181.6 | 12.74 | 4638 | 4017/4195 (96%) | clean |
| **PRAGMATA** | `0400C76024710000` | 2026-12-23 12:48 | `nq_worker` | `unknown` / `dmhost_prag` | `6d3e8a560ec9` | 1920x1080, fps=game-default, enc=1, qos=1, mtlq2=1, cut=64, up=metalfx, headless | 46.65 | 43.75 | 11.20 | 44.0 | 3.96 | 1311 | 1345/1578 (85%) | MTLQ2 |
| **Splatoon Raiders** | `0400380020056000` | 2026-12-22 23:55 | `nq_worker` | `unknown` / `dmhost_base` | `43f8f5171ee2` | 1920x1080, enc=1, qos=1, cut=64, psplit=256, windowed | 21.27 | 15.25 | 7.99 | 44.2 | 5.82 | 1576 | 1289/1655 (78%) | clean |
| **Fast Fusion** | `040041E0212AE000` | 2026-12-23 12:55 | `nq_worker` | `unknown` / `dmhost` | `704fe5a1b6bd` | 1280x720, fps=game-default, enc=1, cut=64, windowed | 32.97 | 14.17 | 7.19 | 35.9 | 5.36 | 2209 | 1140/1964 (58%) | clean |
| **DK Bananza** | `040074A01BF12000` | 2026-12-22 10:14 | `nq_worker` | `2b8a95c88` / `dmhost` | `4e5fb1704c52` | 1920x1080, fps=game-default, enc=1, qos=1, cut=64, psplit=256, up=metalfx, headless | 16.73 | 14.43 | 6.44 | 69.0 | 10.75 | 8827 | 1489/2903 (51%) | clean |
| **Metroid Prime 4** | `010019A01E2F2000` | 2026-12-23 13:00 | `nq_worker` | `unknown` / `dmhost` | `10a16563458b` | 1600x900, fps=game-default, enc=1, cut=64, windowed | 16.67 | 12.67 | 1.90 | 11.3 | 6.01 | 529 | 1856/4185 (44%) | clean |
| **Star Fox** | `0400E88025B1A000` | 2026-12-23 12:52 | `nq_worker` | `unknown` / `dmhost` | `61b12039b76a` | 3840x2160, fps=game-default, enc=1, cut=64, windowed | 16.71 | 11.74 | 1.48 | 7.8 | 5.45 | 601 | 502/1597 (31%) | clean |
| **Mario Kart World** | `0400C3F00006E000` | 2026-12-22 20:51 | `sync_mtl_exec` | `7bccfc88a` / `dmhost-7bccfc88a` | `26dc2fa9477c` | 2560x1440, fps=game-default, enc=1, qos=1, cut=64, up=metalfx, tbdr=0 | 21.82 | 20.76 | 5.09 | 40.0 | 7.97 | 1814 | 1176/1880 (63%) | STALE:pre-nq_worker(sync) |
| **XCDE S2** | `0400FF500E34A001` | 2026-12-22 20:50 | `sync_mtl_exec` | `7bccfc88a` / `dmhost-7bccfc88a` | `26dc2fa9477c` | enc=1, qos=1 | 18.24 | 16.00 | 1.16 | 7.1 | 7.94 | 0 | 664/704 (94%) | STALE:pre-nq_worker(sync) |
| **Bayonetta 3** | `01004A4010FEA000` | 2026-12-22 17:10 | `sync_mtl_exec` | `unknown` / `dmhost-t274` | `e675a6edbfc5` | 1280x720, fps=game-default, enc=1, cut=64, tbdr=0, windowed | 16.67 (log) | - | - | - | - | - | 241/417 (58%) | STALE:pre-nq_worker(sync), NO_FRAMES_TSV |
| **Luigi's Mansion 3** | `0100DCA0064A6000` | 2026-12-22 16:52 | `sync_mtl_exec` | `unknown` / `dmhost-t274` | `e675a6edbfc5` | 1280x720, 60fps, enc=1, cut=64, tbdr=0, windowed | 16.69 (log) | - | - | - | - | - | 2487/3144 (79%) | STALE:pre-nq_worker(sync), NO_FRAMES_TSV |
| **Monster Hunter Rise** | `0100B04011742000` | 2026-12-22 17:16 | `sync_mtl_exec` | `unknown` / `dmhost-t274` | `e675a6edbfc5` | 1280x720, 60fps, enc=1, cut=64, tbdr=0, windowed | 16.67 (log) | - | - | - | - | - | 3206/3233 (99%) | STALE:pre-nq_worker(sync), NO_FRAMES_TSV |
| **Pikmin 4** | `0100B7C00933A000` | 2026-12-22 16:45 | `sync_mtl_exec` | `unknown` / `dmhost-t274` | `e675a6edbfc5` | 1280x720, 60fps, enc=1, cut=64, tbdr=0, windowed | 33.38 (log) | - | - | - | - | - | 2083/2238 (93%) | STALE:pre-nq_worker(sync), NO_FRAMES_TSV |

**Capture paths:**
- **OoT**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t464-pr4298-reprofile-20261223-124252/01_oot_ct/sample.txt` (`dmhost_oot`)
- **CP2077**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-cp77-post4337-sample-20261222-154524/sample.txt` (`dmhost`)
- **DOOM Eternal**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-doom-submit-unlock-1222-2114/sample.txt` (`dmhost.bin`)
- **PRAGMATA**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t464-pr4298-reprofile-20261223-124252/02_pragmata/sample.txt` (`dmhost_prag`)
- **Splatoon Raiders**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t456-t457-sr-ab-1222-2347/base2/sample.txt` (`dmhost_base`)
- **Fast Fusion**: `/Volumes/2TB/nxnative-external/Fast Fusion/040041E0212AE000-work/capture-race/sample.txt` (`dmhost`)
- **DK Bananza**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-baseline-dk-1222-1012/sample.txt` (`dmhost`)
- **Metroid Prime 4**: `/Volumes/2TB/nxnative-external/t401-captures/mp4-passdump/sample.txt` (`dmhost`)
- **Star Fox**: `/Volumes/2TB/nxnative-external/t401-captures/starfox-passdump/sample.txt` (`dmhost`)
- **Mario Kart World**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-census-mkw-1222-2051/sample.txt` (`dmhost-7bccfc88a`)
- **XCDE S2**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-census-xcde-s2-1222-2049/sample.txt` (`dmhost-7bccfc88a`)
- **Bayonetta 3**: `/Volumes/2TB/nxnative-external/t401-captures/bayo3-passdump/sample.txt` (`dmhost-t274`)
- **Luigi's Mansion 3**: `/Volumes/2TB/nxnative-external/t401-captures/lm3-passdump/sample.txt` (`dmhost-t274`)
- **Monster Hunter Rise**: `/Volumes/2TB/nxnative-external/t401-captures/mhr-passdump/sample.txt` (`dmhost-t274`)
- **Pikmin 4**: `/Volumes/2TB/nxnative-external/t401-captures/pikmin4-passdump/sample.txt` (`dmhost-t274`)

## 2. Cross-Game Hotspot Matrix (% of Active Replay Thread)

Cells show **`incl% / excl%`** of active replay samples (and `~ms/f` from `incl% * @sub_cpu_ms` where `frames.tsv` exists). **Inclusive %** counts non-overlapping subtrees (buckets can overlap, e.g. `geo_draw` calling `encode_args`); **Exclusive %** partitions every active sample into its deepest matching bucket (columns sum to 100%).

| Bucket | OoT | CP2077 | DOOM Eternal | PRAGMATA | Splatoon Raiders | Fast Fusion | DK Bananza | Metroid Prime 4 | Star Fox | Mario Kart World | XCDE S2 | Bayonetta 3 | Luigi's Mansion 3 | Monster Hunter Rise | Pikmin 4 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `encode_args` | 39.5 / 29.5 (8.87ms) | 29.0 / 21.0 (4.45ms) | 29.4 / 13.0 (4.17ms) | 38.9 / 23.1 (4.35ms) | 19.9 / 9.9 (1.59ms) | 14.1 / 11.0 (1.02ms) | 26.2 / 11.3 (1.69ms) | 21.3 / 14.9 (0.40ms) | 17.1 / 11.0 (0.25ms) | 31.6 / 26.3 (1.61ms) | 0.0 / 0.0 | 12.4 / 9.5 | 23.0 / 20.9 | 24.5 / 23.2 | 44.0 / 37.8 |
| `ub_snap` | 6.0 / 5.8 (1.34ms) | 10.3 / 10.3 (1.58ms) | 10.0 / 9.5 (1.42ms) | 10.7 / 10.4 (1.20ms) | 8.1 / 7.8 (0.65ms) | 1.8 / 1.8 (0.13ms) | 10.5 / 10.2 (0.68ms) | 6.2 / 6.0 (0.12ms) | 5.4 / 5.4 (0.08ms) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 1.0 / 0.8 | 0.0 / 0.0 |
| `geo_draw` | 0.0 / 0.0 | 0.0 / 0.0 | 34.1 / 8.0 (4.85ms) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 15.6 / 6.1 (1.01ms) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 2.2 / 1.2 | 0.0 / 0.0 | 0.0 / 0.0 |
| `rp_begin` | 10.4 / 8.3 (2.34ms) | 8.4 / 7.6 (1.29ms) | 1.8 / 1.3 (0.26ms) | 14.3 / 12.1 (1.60ms) | 11.5 / 8.4 (0.92ms) | 29.9 / 24.9 (2.15ms) | 10.7 / 5.9 (0.69ms) | 28.6 / 25.7 (0.54ms) | 26.9 / 24.1 (0.40ms) | 15.6 / 12.8 (0.80ms) | 71.1 / 59.3 (0.83ms) | 38.2 / 32.8 | 19.5 / 14.4 | 5.0 / 4.2 | 10.8 / 9.0 |
| `fb_prepare` | 6.4 / 6.2 (1.43ms) | 7.2 / 5.5 (1.11ms) | 8.8 / 3.0 (1.25ms) | 4.1 / 3.9 (0.46ms) | 7.7 / 6.3 (0.61ms) | 8.3 / 6.8 (0.60ms) | 3.6 / 2.6 (0.23ms) | 7.0 / 6.0 (0.13ms) | 4.0 / 3.4 (0.06ms) | 3.3 / 2.6 (0.17ms) | 14.8 / 12.3 (0.17ms) | 5.4 / 5.0 | 11.8 / 10.7 | 1.0 / 0.7 | 2.9 / 2.3 |
| `mtl_sub_update` | 2.7 / 2.3 (0.61ms) | 0.6 / 0.6 (0.09ms) | 10.4 / 10.0 (1.48ms) | 5.2 / 4.8 (0.58ms) | 15.6 / 14.1 (1.25ms) | 4.3 / 4.2 (0.31ms) | 9.9 / 9.7 (0.64ms) | 1.5 / 1.5 (0.03ms) | 2.6 / 2.0 (0.04ms) | 0.4 / 0.4 | 0.0 / 0.0 | 0.4 / 0.4 | 0.0 / 0.0 | 3.4 / 3.2 | 0.0 / 0.0 |
| `ubd_conflict` | 0.6 / 0.6 (0.14ms) | 0.1 / 0.1 | 13.1 / 6.6 (1.86ms) | 0.0 / 0.0 | 2.0 / 1.8 (0.16ms) | 0.0 / 0.0 | 1.6 / 1.5 (0.10ms) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 3.5 / 3.5 | 0.0 / 0.0 |
| `mtl_sub_commit_begin` | 6.5 / 5.6 (1.45ms) | 39.2 / 27.7 (6.01ms) | 6.2 / 4.5 (0.88ms) | 6.2 / 5.5 (0.70ms) | 4.1 / 4.0 (0.33ms) | 4.0 / 4.0 (0.29ms) | 8.2 / 6.4 (0.53ms) | 2.0 / 2.0 (0.04ms) | 5.4 / 4.0 (0.08ms) | 6.0 / 5.8 (0.31ms) | 2.9 / 2.9 (0.03ms) | 36.1 / 11.6 | 5.9 / 5.7 | 5.6 / 5.6 | 7.6 / 7.4 |
| `ubo_read` | 0.8 / 0.8 (0.18ms) | 0.9 / 0.9 (0.14ms) | 16.8 / 16.8 (2.39ms) | 2.4 / 2.4 (0.27ms) | 1.6 / 1.6 (0.12ms) | 0.2 / 0.2 | 1.5 / 1.5 (0.10ms) | 0.6 / 0.6 (0.01ms) | 0.2 / 0.2 | 0.0 / 0.0 | 0.3 / 0.3 | 0.0 / 0.0 | 0.4 / 0.4 | 1.8 / 0.8 | 0.0 / 0.0 |
| `ad_draw_pso` | 7.8 / 7.7 (1.75ms) | 2.7 / 2.6 (0.41ms) | 2.0 / 2.0 (0.28ms) | 3.9 / 3.9 (0.44ms) | 17.5 / 16.4 (1.39ms) | 8.2 / 8.2 (0.59ms) | 3.6 / 3.6 (0.23ms) | 8.4 / 8.4 (0.16ms) | 7.8 / 7.8 (0.12ms) | 7.1 / 7.1 (0.36ms) | 2.9 / 2.9 (0.03ms) | 0.8 / 0.8 | 7.3 / 7.2 | 2.9 / 2.9 | 4.6 / 4.6 |
| `nvn_ft_poll` | 5.0 / 5.0 (1.11ms) | 0.5 / 0.5 (0.08ms) | 2.1 / 2.1 (0.30ms) | 3.6 / 3.6 (0.40ms) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 4.0 / 4.0 (0.06ms) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 |
| `iokit_traps` | 3.8 / 3.8 (0.86ms) | 3.5 / 3.5 (0.54ms) | 9.9 / 9.9 (1.41ms) | 1.2 / 1.2 (0.13ms) | 4.0 / 4.0 (0.32ms) | 2.8 / 2.8 (0.20ms) | 0.4 / 0.4 | 0.7 / 0.7 (0.01ms) | 1.8 / 1.8 (0.03ms) | 5.0 / 5.0 (0.26ms) | 1.7 / 1.7 (0.02ms) | 27.4 / 27.4 | 5.9 / 5.9 | 0.9 / 0.9 | 9.0 / 8.9 |
| `other_draw_body` | 12.2 / 12.2 (2.75ms) | 12.0 / 12.0 (1.85ms) | 7.0 / 7.0 (0.99ms) | 17.9 / 17.9 (2.01ms) | 12.6 / 12.6 (1.01ms) | 18.0 / 18.0 (1.29ms) | 27.0 / 27.0 (1.74ms) | 21.0 / 21.0 (0.40ms) | 18.7 / 18.7 (0.28ms) | 27.4 / 27.4 (1.39ms) | 10.1 / 10.1 (0.12ms) | 7.1 / 7.1 | 22.6 / 22.6 | 49.6 / 49.6 | 16.8 / 16.8 |
| `other_mtl_exec` | 12.2 / 12.2 (2.75ms) | 7.7 / 7.7 (1.18ms) | 6.4 / 6.4 (0.91ms) | 11.3 / 11.3 (1.27ms) | 13.0 / 13.0 (1.04ms) | 18.2 / 18.2 (1.31ms) | 13.8 / 13.8 (0.89ms) | 13.2 / 13.2 (0.25ms) | 17.7 / 17.7 (0.26ms) | 12.7 / 12.7 (0.64ms) | 10.5 / 10.5 (0.12ms) | 5.4 / 5.4 | 11.1 / 11.1 | 4.4 / 4.4 | 13.2 / 13.2 |

## 3. Cross-Game Hotspot Ranking (Most General Replay Targets)

Ranked by breadth (**# games >= 3% inclusive active replay**), then mean inclusive %, across **all 15 games** (with modern `nq_worker`-only `9`-game sub-stats shown alongside so stale `dmhost-t274` sync runs cannot skew priorities).

| Rank | Bucket | Games >=3% (All / nq) | Mean Incl% (All / nq) | Mean Excl% (All / nq) | Max Incl% (Game) | Mean Est ms/f (incl/excl) | PR / Task Status |
|---:|---|---:|---:|---:|---|---:|---|
| 1 | `encode_args` | 14/15 (9/9) | 24.7% (26.2%) | 17.5% (16.1%) | 44.0% (Pikmin 4) | 2.58 / 1.67 | Partial: #4297 (bindless UBO) + #4305 (retired views) landed; #4337 (CP2077 img_pool_elem) open; core encode_args/cbuf_slot open (T-449 touches UBO/vbuf) |
| 2 | `rp_begin` | 14/15 (8/9) | 20.2% (15.8%) | 16.7% (13.1%) | 71.1% (XCDE S2) | 1.07 / 0.87 | OPEN (unaddressed; pass setup / ad_note / attach / rp_end) |
| 3 | `mtl_sub_commit_begin` | 13/15 (8/9) | 9.7% (9.1%) | 6.8% (7.1%) | 39.2% (CP2077) | 0.97 / 0.74 | OPEN (unaddressed; mtl_sub_begin/commit, pool_gpu, autorelease, shadow_sync, fence waits) |
| 4 | `fb_prepare` | 13/15 (9/9) | 6.4% (6.3%) | 5.1% (4.8%) | 14.8% (XCDE S2) | 0.57 / 0.42 | OPEN (unaddressed; fb_prepare_slow / rt_dims / tex_mtl_resolve) |
| 5 | `ad_draw_pso` | 10/15 (7/9) | 5.8% (6.9%) | 5.7% (6.7%) | 17.5% (Splatoon Raiders) | 0.52 / 0.51 | OPEN (unaddressed; ad_draw, pso_get_ref_pm, nvn_hm_get) |
| 6 | `iokit_traps` | 8/15 (4/9) | 5.2% (3.1%) | 5.2% (3.1%) | 27.4% (Bayonetta 3) | 0.35 / 0.35 | OPEN (Metal/IOKit kernel traps in submit/commit/wait paths) |
| 7 | `ub_snap` | 8/15 (8/9) | 4.7% (7.7%) | 4.5% (7.5%) | 10.7% (PRAGMATA) | 0.65 / 0.63 | Targeted by T-449 (O(1) page table + Tier 2 ub_snap bypass, active proto) |
| 8 | `mtl_sub_update` | 6/15 (5/9) | 3.8% (5.9%) | 3.5% (5.5%) | 15.6% (Splatoon Raiders) | 0.46 / 0.43 | Partial: ubd_dirty masks in author/t443-ubd-dirty-mask + T-449; sbw_note/rc_change/pend_add/ua_flush OPEN |
| 9 | `nvn_ft_poll` | 3/15 (3/9) | 1.0% (1.7%) | 1.0% (1.7%) | 5.0% (OoT) | 0.18 / 0.18 | OPEN (unaddressed; nvn_ft_poll / ft_hot_changed) |
| 10 | `geo_draw` | 2/15 (2/9) | 3.5% (5.5%) | 1.0% (1.6%) | 34.1% (DOOM Eternal) | 0.53 / 0.14 | OPEN (unaddressed by #4297/#4305/#4337/#4340/T-449) |
| 11 | `ubd_conflict` | 2/15 (1/9) | 1.4% (1.9%) | 0.9% (1.2%) | 13.1% (DOOM Eternal) | 0.21 / 0.12 | Partial: T-449 dirty masks + ub_snap bypass target UBD conflict path; ubd_conflict_slow/sh still major in DOOM |
| 12 | `ubo_read` | 1/15 (1/9) | 1.8% (2.8%) | 1.8% (2.8%) | 16.8% (DOOM Eternal) | 0.29 / 0.29 | Addressed by #4297 (landed) + #4340 (open: pend_last wide + pend-cache, -48.5x on DOOM) |
| - | `other_draw_body` | 15/15 (9/9) | 18.7% (16.3%) | 18.7% (16.3%) | 49.6% (Monster Hunter Rise) | 1.26 / 1.26 | Mixed (draw_body/dispatch glue, state setup, vertex/index/scissor/blend) |
| - | `other_mtl_exec` | 15/15 (9/9) | 11.4% (12.6%) | 11.4% (12.6%) | 18.2% (Fast Fusion) | 0.96 / 0.96 | Mixed (mtl_exec opcode dispatch, copy/clear/barrier/misc opcodes) |

### Top 8 Most General Cross-Game CPU Targets

1. **`encode_args`** — >=3% in **14/15** games (**9/9** modern `nq_worker`), mean **24.7%** incl / **17.5%** excl (nq: 26.2%/16.1%), max **44.0%** (Pikmin 4). Status: Partial: #4297 (bindless UBO) + #4305 (retired views) landed; #4337 (CP2077 img_pool_elem) open; core encode_args/cbuf_slot open (T-449 touches UBO/vbuf).
2. **`rp_begin`** — >=3% in **14/15** games (**8/9** modern `nq_worker`), mean **20.2%** incl / **16.7%** excl (nq: 15.8%/13.1%), max **71.1%** (XCDE S2). Status: OPEN (unaddressed; pass setup / ad_note / attach / rp_end).
3. **`mtl_sub_commit_begin`** — >=3% in **13/15** games (**8/9** modern `nq_worker`), mean **9.7%** incl / **6.8%** excl (nq: 9.1%/7.1%), max **39.2%** (CP2077). Status: OPEN (unaddressed; mtl_sub_begin/commit, pool_gpu, autorelease, shadow_sync, fence waits).
4. **`fb_prepare`** — >=3% in **13/15** games (**9/9** modern `nq_worker`), mean **6.4%** incl / **5.1%** excl (nq: 6.3%/4.8%), max **14.8%** (XCDE S2). Status: OPEN (unaddressed; fb_prepare_slow / rt_dims / tex_mtl_resolve).
5. **`ad_draw_pso`** — >=3% in **10/15** games (**7/9** modern `nq_worker`), mean **5.8%** incl / **5.7%** excl (nq: 6.9%/6.7%), max **17.5%** (Splatoon Raiders). Status: OPEN (unaddressed; ad_draw, pso_get_ref_pm, nvn_hm_get).
6. **`iokit_traps`** — >=3% in **8/15** games (**4/9** modern `nq_worker`), mean **5.2%** incl / **5.2%** excl (nq: 3.1%/3.1%), max **27.4%** (Bayonetta 3). Status: OPEN (Metal/IOKit kernel traps in submit/commit/wait paths).
7. **`ub_snap`** — >=3% in **8/15** games (**8/9** modern `nq_worker`), mean **4.7%** incl / **4.5%** excl (nq: 7.7%/7.5%), max **10.7%** (PRAGMATA). Status: Targeted by T-449 (O(1) page table + Tier 2 ub_snap bypass, active proto).
8. **`mtl_sub_update`** — >=3% in **6/15** games (**5/9** modern `nq_worker`), mean **3.8%** incl / **3.5%** excl (nq: 5.9%/5.5%), max **15.6%** (Splatoon Raiders). Status: Partial: ubd_dirty masks in author/t443-ubd-dirty-mask + T-449; sbw_note/rc_change/pend_add/ua_flush OPEN.

## 4. Auxiliary Host Threads (`dm-encode`, `dm-ub-copy`) & Game-Thread Host Overhead

| Game | `dm-encode` Active | `dm-ub-copy` Active | Game `nvn_queue_submit` (mutex) | `nvn_sync_wait` | `nvn_present` | `dm_gate` | Other `nvn_*` |
|---|---:|---:|---:|---:|---:|---:|---:|
| **OoT** | 21.9% (243/1110) | - | 145 (13.1% / mtx 2) | 0 (0.0%) | 22 (2.0%) | 252 (22.7%) | 70 (6.3%) |
| **CP2077** | 13.2% (369/2798) | 0.3% (8/2798) | 1784 (63.8% / mtx 1477) | 0 (0.0%) | 17 (0.6%) | 142 (5.1%) | 190 (6.8%) |
| **DOOM Eternal** | 15.4% (647/4195) | 27.6% (1156/4195) | 109 (2.6% / mtx 0) | 2278 (54.3%) | 4 (0.1%) | 122 (2.9%) | 1243 (29.6%) |
| **PRAGMATA** | 29.8% (470/1578) | - | 991 (62.8% / mtx 901) | 17 (1.1%) | 24 (1.5%) | 343 (21.7%) | 50 (3.2%) |
| **Splatoon Raiders** | 14.4% (239/1655) | 0.0% (0/1655) | 405 (24.5% / mtx 331) | 330 (19.9%) | 60 (3.6%) | 427 (25.8%) | 155 (9.4%) |
| **Fast Fusion** | 23.0% (451/1964) | - | 195 (9.9% / mtx 38) | 725 (36.9%) | 11 (0.6%) | 198 (10.1%) | 180 (9.2%) |
| **DK Bananza** | 15.7% (456/2903) | - | 607 (20.9% / mtx 532) | 0 (0.0%) | 12 (0.4%) | 477 (16.4%) | 142 (4.9%) |
| **Metroid Prime 4** | 27.8% (1163/4185) | - | 1978 (47.3% / mtx 1570) | 513 (12.3%) | 40 (1.0%) | 242 (5.8%) | 113 (2.7%) |
| **Star Fox** | 15.6% (249/1597) | - | 99 (6.2% / mtx 4) | 1035 (64.8%) | 17 (1.1%) | 292 (18.3%) | 169 (10.6%) |
| **Mario Kart World** | 20.0% (616/3074) | - | 2987 (97.2% / mtx 1100) | 0 (0.0%) | 27 (0.9%) | 1220 (39.7%) | 235 (7.6%) |
| **XCDE S2** | 13.2% (651/4918) | - | 706 (14.4% / mtx 1) | 3038 (61.8%) | 31 (0.6%) | 248 (5.0%) | 50 (1.0%) |
| **Bayonetta 3** | 4.0% (150/3780) | - | 446 (11.8% / mtx 0) | 1 (0.0%) | 11 (0.3%) | 800 (21.2%) | 153 (4.0%) |
| **Luigi's Mansion 3** | 52.5% (2098/3993) | - | 3167 (79.3% / mtx 8) | 0 (0.0%) | 6 (0.2%) | 350 (8.8%) | 114 (2.9%) |
| **Monster Hunter Rise** | 18.3% (786/4287) | - | 3238 (75.5% / mtx 0) | 0 (0.0%) | 3 (0.1%) | 173 (4.0%) | 135 (3.1%) |
| **Pikmin 4** | 20.3% (649/3197) | - | 2275 (71.2% / mtx 16) | 132 (4.1%) | 11 (0.3%) | 378 (11.8%) | 122 (3.8%) |

*Game-thread host percentages are normalized to single-thread sample count (`game_thread_total_max`), so multi-threaded command recording can sum above 100% across threads.*

## 5. Top 5 Raw Symbol Hotspots per Game (Unbucketed Sanity Check)

Excludes trivial wrappers (`nq_worker`, `mtl_exec`, `draw_body`, `draw`, `dispatch`, `*.cold.*`). Shows `symbol (incl% / self%)` of active replay samples.

- **OoT** (`nq_worker`, active=989):
  - Top incl: `encode_args_slow` (36.5%/3.7%), `pool_gpu` (16.3%/0.7%), `nvn_hm_get` (11.6%/9.9%), `pool_entry` (9.2%/0.4%), `rp_begin_ex_ref` (7.9%/0.0%)
  - Top self: `nvn_hm_get` (9.9% self), `ft_hot_changed` (5.0% self), `encode_args_slow` (3.7% self), `nvn_deswizzle_pick` (3.3% self), `_platform_memmove` (2.8% self)
- **CP2077** (`nq_worker`, active=1978):
  - Top incl: `encode_args_slow` (22.0%/5.2%), `mtl_sub_begin` (19.7%/0.1%), `mtl_sub_commit` (19.1%/0.1%), `nvn_shadow_sync` (16.3%/0.3%), `ubwp_mark` (7.7%/7.7%)
  - Top self: `ubwp_mark` (7.7% self), `nvn_dirty_since_cached` (6.4% self), `gw_put_pages` (5.3% self), `encode_args_slow` (5.2% self), `treg_sparse_notes` (5.2% self)
- **DOOM Eternal** (`nq_worker`, active=4017):
  - Top incl: `geo_draw` (34.1%/0.2%), `encode_args_slow` (18.9%/5.0%), `ubo_read` (15.4%/7.5%), `ubd_conflict_sh` (11.9%/0.0%), `ubd_conflict_sh_` (11.8%/2.5%)
  - Top self: `iokit_user_client_trap` (9.3% self), `ubo_read` (7.5% self), `encode_args_slow` (5.0% self), `sbw_note` (4.6% self), `pc_get` (3.9% self)
- **PRAGMATA** (`nq_worker`, active=1345):
  - Top incl: `encode_args_slow` (37.8%/9.0%), `rp_begin_ex_` (11.4%/0.2%), `ub_snap` (10.7%/5.1%), `rp_begin_ex_ref` (10.7%/0.1%), `mesh_tasks_draw` (5.4%/0.1%)
  - Top self: `encode_args_slow` (9.0% self), `ub_snap` (5.1% self), `_platform_memmove` (3.9% self), `ft_hot_changed` (3.6% self), `pool_seen_scan` (2.8% self)
- **Splatoon Raiders** (`nq_worker`, active=1289):
  - Top incl: `mtl_sub_update` (12.7%/8.0%), `encode_args_slow` (11.5%/3.5%), `encode_args_patch_cb` (8.4%/0.8%), `pso_get_ref_pm` (8.1%/0.2%), `ub_snap` (7.9%/1.6%)
  - Top self: `mtl_sub_update` (8.0% self), `_platform_memmove` (5.9% self), `ad_draw` (3.9% self), `encode_args_slow` (3.5% self), `nvn_hm_get` (3.1% self)
- **Fast Fusion** (`nq_worker`, active=1140):
  - Top incl: `rp_begin_ex_` (22.8%/0.7%), `rp_begin_ex_ref` (22.2%/0.0%), `encode_args_slow` (10.6%/2.4%), `attach` (9.7%/0.1%), `bcp_wrote` (8.0%/0.0%)
  - Top self: `nvn_fmt_bpb` (5.4% self), `_platform_memcmp` (3.1% self), `objc_release` (2.7% self), `nvn_hm_get` (2.7% self), `ua_hot_add_locked` (2.5% self)
- **DK Bananza** (`nq_worker`, active=1489):
  - Top incl: `geo_draw` (15.6%/1.1%), `encode_args_slow` (12.4%/4.5%), `ub_snap` (8.6%/2.4%), `geo_mesh_encode` (7.6%/0.4%), `encode_args_full` (7.1%/1.5%)
  - Top self: `encode_args_slow` (4.5% self), `_platform_memmove` (4.4% self), `sbw_note_inner` (4.3% self), `ua_hot_add_locked` (3.0% self), `nvn_hm_get` (2.9% self)
- **Metroid Prime 4** (`nq_worker`, active=1856):
  - Top incl: `encode_args_slow` (17.9%/9.5%), `rp_begin_ex_ref` (17.1%/0.0%), `rp_begin_ex_` (17.0%/0.8%), `draw_samples_rt` (9.6%/4.4%), `pso_get_ref_pm` (7.1%/0.3%)
  - Top self: `encode_args_slow` (9.5% self), `nvn_hm_get` (4.5% self), `ubq_find_clean` (4.4% self), `draw_samples_rt` (4.4% self), `objc_retain` (3.8% self)
- **Star Fox** (`nq_worker`, active=502):
  - Top incl: `rp_begin_ex_ref` (14.3%/0.0%), `rp_begin_ex_` (14.1%/1.0%), `encode_args_slow` (9.2%/4.8%), `encode_args_patch_cb` (7.8%/3.8%), `draw_samples_rt` (7.6%/7.2%)
  - Top self: `draw_samples_rt` (7.2% self), `encode_args_slow` (4.8% self), `nvn_hm_get` (4.6% self), `ft_hot_changed` (4.0% self), `encode_args_patch_cb` (3.8% self)
- **Mario Kart World** (`sync_mtl_exec`, active=1176):
  - Top incl: `encode_args_` (24.0%/6.1%), `encode_args` (17.7%/0.3%), `tex_by_id` (14.6%/0.3%), `rp_begin_ex` (12.6%/0.1%), `rp_begin_ex_` (12.1%/0.8%)
  - Top self: `encode_args_` (6.1% self), `state_op` (5.3% self), `objc_retain` (4.5% self), `objc_release` (4.4% self), `nvn_hm_get` (3.3% self)
- **XCDE S2** (`sync_mtl_exec`, active=664):
  - Top incl: `rp_begin_ex` (65.1%/0.3%), `rp_begin_ex_` (64.0%/3.5%), `tex_mtl` (14.2%/0.0%), `tex_mtl_` (12.8%/1.1%), `attach` (9.3%/0.5%)
  - Top self: `objc_release` (8.6% self), `objc_retainAutoreleasedReturnValue` (5.0% self), `rp_end` (5.0% self), `DYLD-STUB$$objc_release` (3.6% self), `objc_retain` (3.5% self)
- **Bayonetta 3** (`sync_mtl_exec`, active=241):
  - Top incl: `rp_begin_ex` (34.0%/0.0%), `rp_begin_ex_` (34.0%/2.9%), `lc_land` (32.4%/0.0%), `mtl_sub_commit` (31.5%/2.1%), `up_flush` (25.3%/0.0%)
  - Top self: `iokit_user_client_trap` (23.2% self), `objc_retain` (3.7% self), `rp_begin_ex_` (2.9% self), `mtl_sub_commit` (2.1% self), `nvn_hm_get` (2.1% self)
- **Luigi's Mansion 3** (`sync_mtl_exec`, active=2487):
  - Top incl: `encode_args` (23.0%/0.3%), `encode_args_` (22.2%/9.5%), `rp_begin_ex` (18.2%/0.1%), `rp_begin_ex_` (17.7%/1.1%), `tex_mtl` (11.5%/0.0%)
  - Top self: `encode_args_` (9.5% self), `objc_retain` (6.5% self), `nvn_hm_get` (5.0% self), `iokit_user_client_trap` (4.9% self), `objc_release` (4.1% self)
- **Monster Hunter Rise** (`sync_mtl_exec`, active=3206):
  - Top incl: `encode_args_` (23.9%/10.1%), `encode_args` (23.8%/0.2%), `vconv_bind` (8.2%/0.2%), `vconv_fill` (6.3%/6.3%), `tex_by_id` (4.5%/0.1%)
  - Top self: `encode_args_` (10.1% self), `vconv_fill` (6.3% self), `ubd_hits` (4.3% self), `objc_retain` (3.9% self), `mtl_gpu_addr` (3.6% self)
- **Pikmin 4** (`sync_mtl_exec`, active=2083):
  - Top incl: `encode_args_` (43.3%/7.3%), `encode_args` (42.9%/0.3%), `tex_by_id` (22.3%/0.9%), `tex_mtl` (22.3%/0.1%), `tex_mtl_` (21.7%/0.1%)
  - Top self: `encode_args_` (7.3% self), `objc_retain` (5.4% self), `nvn_hm_get` (4.8% self), `objc_release` (3.9% self), `mtl_gpu_addr` (3.5% self)

## 6. Multi-Capture Comparison (Baseline vs Post-PR / Variants)

| Game | Capture Dir / File | Date | Mode | `@sub_cpu_ms` | Active | Top 3 Inclusive Buckets | Flags |
|---|---|---|---|---:|---:|---|---|
| CP2077 | `t443-baseline-cp2077-1222-1015/sample.txt` | 2026-12-22 10:19 | `nq_worker` | 22.49 | 2149/2865 | `encode_args` 46.7%, `mtl_sub_commit_begin` 32.0%, `fb_prepare` 19.8% | clean |
| CP2077 | `t443-cp77-post4337-sample-20261222-154524/sample.txt` | 2026-12-22 15:48 | `nq_worker` | 15.35 | 1978/2798 | `mtl_sub_commit_begin` 39.2%, `encode_args` 29.0%, `ub_snap` 10.3% | POST:#4337 |
| DOOM Eternal | `t443-doom-sample-1222-1751/sample.txt` | 2026-12-22 17:52 | `nq_worker` | 76.82 | 6004/6442 | `ubo_read` 72.5%, `fb_prepare` 33.8%, `encode_args` 28.5% | clean |
| DOOM Eternal | `t443-doom-pend-after-1222-1809/sample.txt` | 2026-12-22 18:11 | `nq_worker` | 20.84 | 4143/4984 | `ubo_read` 38.8%, `encode_args` 31.0%, `geo_draw` 24.3% | POST:#4340(c1) |
| DOOM Eternal | `t443-doom-ubo-read-after-1222-1837/sample.txt` | 2026-12-22 18:39 | `nq_worker` | 14.28 | 3477/4457 | `geo_draw` 31.9%, `encode_args` 29.5%, `ubo_read` 14.9% | POST:#4340(c1+c2) |
| DOOM Eternal | `doom-passdump-docked/sample.txt` | 2026-12-22 20:29 | `nq_worker` | 20.13 | 4151/4899 | `encode_args` 40.4%, `geo_draw` 25.0%, `ubo_read` 25.0% | clean |
| DOOM Eternal | `t443-doom-submit-unlock-1222-2114/sample.txt` | 2026-12-22 21:16 | `nq_worker` | 14.21 | 4017/4195 | `geo_draw` 34.1%, `encode_args` 29.4%, `ubo_read` 16.8% | clean |
| OoT | `t360s-40b04a94-kk-cold/sample-f100.txt` | 2026-12-16 10:29 | `nq_worker` | 14.34 | 11799/11799 | `encode_args` 1.7%, `iokit_traps` 0.0%, `mtl_sub_commit_begin` 0.0% | ENC_THREAD=0, COLD/EARLY, OLD(2026-12-16) |
| OoT | `t360s-40b04a94-kk-cold/sample-f838.txt` | 2026-12-16 10:31 | `nq_worker` | 14.34 | 644/1117 | `encode_args` 29.3%, `rp_begin` 11.3%, `ad_draw_pso` 11.2% | ENC_THREAD=0, COLD/EARLY, OLD(2026-12-16) |
| OoT | `t360s-40b04a94-kk-warm/sample-f100.txt` | 2026-12-16 10:33 | `nq_worker` | 16.77 | 10817/10817 | `mtl_sub_commit_begin` 0.0%, `encode_args` 0.0%, `ub_snap` 0.0% | ENC_THREAD=0, COLD/EARLY, OLD(2026-12-16) |
| OoT | `t360s-40b04a94-kk-warm/sample-f838.txt` | 2026-12-16 10:34 | `nq_worker` | 16.77 | 227/353 | `encode_args` 35.2%, `mtl_sub_commit_begin` 14.1%, `ub_snap` 9.7% | ENC_THREAD=0, OLD(2026-12-16) |
| OoT | `sample-ct/sample-replay.txt` | 2026-12-21 06:31 | `nq_worker` | - | 718/1000 | `encode_args` 39.6%, `rp_begin` 12.1%, `mtl_sub_commit_begin` 11.4% | ENC_THREAD=0, NO_FRAMES_TSV, MTLQ2 |
| OoT | `t360-oot-ct-perfmega-w1-sample-20261221-190725/sample-replay.txt` | 2026-12-21 19:09 | `nq_worker` | 23.87 | 1572/2361 | `encode_args` 31.0%, `mtl_sub_commit_begin` 12.5%, `rp_begin` 10.7% | ENC_THREAD=0, EXP:perfmega-w1, ARG_UBSNAP_FAST, MTLQ2 |
| OoT | `t360-oot-ct-perfmega-w1-sample-20261221-190725/sample-replay-throttled.txt` | 2026-12-21 19:18 | `nq_worker` | 23.87 | 1300/1631 | `encode_args` 29.2%, `rp_begin` 11.6%, `mtl_sub_commit_begin` 10.9% | ENC_THREAD=0, EXP:perfmega-w1, THROTTLED, ARG_UBSNAP_FAST, MTLQ2 |
| OoT | `t360-oot-ct-perfmega-w1-sample-20261221-215718/sample-replay.txt` | 2026-12-21 21:58 | `nq_worker` | 20.83 | 1617/2321 | `encode_args` 39.1%, `fb_prepare` 11.7%, `mtl_sub_commit_begin` 10.1% | EXP:perfmega-w1, ARG_UBSNAP_FAST, MTLQ2 |
| OoT | `t360-oot-ct-perfmega-w1-sample-20261221-215718/sample-replay-throttled.txt` | 2026-12-21 22:08 | `nq_worker` | 20.83 | 1282/1663 | `encode_args` 38.8%, `fb_prepare` 10.8%, `mtl_sub_commit_begin` 9.6% | EXP:perfmega-w1, THROTTLED, ARG_UBSNAP_FAST, MTLQ2 |
| OoT | `01_oot_ct/sample.txt` | 2026-12-23 12:45 | `nq_worker` | 22.44 | 989/1110 | `encode_args` 39.5%, `rp_begin` 10.4%, `ad_draw_pso` 7.8% | clean |
| PRAGMATA | `t443-census-pragmata-1222-2048/sample.txt` | 2026-12-22 20:49 | `nq_worker` | 10.21 | 2309/2582 | `mtl_sub_commit_begin` 39.2%, `ub_snap` 24.9%, `encode_args` 23.6% | clean |
| PRAGMATA | `t443-pragmata-gw-commit-20261222-223909/sample.txt` | 2026-12-22 22:42 | `nq_worker` | 6.00 | 2395/3577 | `encode_args` 38.2%, `ub_snap` 12.7%, `rp_begin` 10.6% | clean |
| PRAGMATA | `01_base/sample.txt` | 2026-12-23 00:27 | `nq_worker` | 8.51 | 2034/2262 | `mtl_sub_commit_begin` 46.1%, `ub_snap` 27.8%, `encode_args` 20.7% | clean |
| PRAGMATA | `02_t459/sample.txt` | 2026-12-23 00:29 | `nq_worker` | 7.89 | 2223/2567 | `mtl_sub_commit_begin` 40.4%, `ub_snap` 25.7%, `encode_args` 23.6% | clean |
| PRAGMATA | `03_base/sample.txt` | 2026-12-23 00:32 | `nq_worker` | 8.73 | 2219/2482 | `mtl_sub_commit_begin` 44.9%, `ub_snap` 28.4%, `encode_args` 20.5% | clean |
| PRAGMATA | `01_base/sample.txt` | 2026-12-23 01:34 | `nq_worker` | 7.79 | 2057/2353 | `mtl_sub_commit_begin` 39.0%, `encode_args` 25.5%, `ub_snap` 24.4% | clean |
| PRAGMATA | `02_t459v2/sample.txt` | 2026-12-23 01:36 | `nq_worker` | 8.36 | 2369/2733 | `mtl_sub_commit_begin` 44.1%, `ub_snap` 29.9%, `encode_args` 20.3% | clean |
| PRAGMATA | `03_base/sample.txt` | 2026-12-23 01:38 | `nq_worker` | 8.58 | 1828/2023 | `mtl_sub_commit_begin` 40.3%, `ub_snap` 27.5%, `encode_args` 24.5% | clean |
| PRAGMATA | `01_base/sample.txt` | 2026-12-23 01:51 | `nq_worker` | 8.81 | 2255/2558 | `mtl_sub_commit_begin` 43.9%, `ub_snap` 27.5%, `encode_args` 20.6% | clean |
| PRAGMATA | `02_t459v21/sample.txt` | 2026-12-23 01:53 | `nq_worker` | 8.50 | 2206/2471 | `mtl_sub_commit_begin` 43.0%, `ub_snap` 29.5%, `encode_args` 21.5% | clean |
| PRAGMATA | `03_base/sample.txt` | 2026-12-23 01:56 | `nq_worker` | 8.12 | 2345/2754 | `mtl_sub_commit_begin` 42.9%, `ub_snap` 28.5%, `encode_args` 23.4% | clean |
| PRAGMATA | `02_pragmata/sample.txt` | 2026-12-23 12:48 | `nq_worker` | 11.20 | 1345/1578 | `encode_args` 38.9%, `rp_begin` 14.3%, `ub_snap` 10.7% | MTLQ2 |
| Splatoon Raiders | `t443-sr-handheld-sample-1222-1737/sample.txt` | 2026-12-22 17:38 | `nq_worker` | 5.91 | 1841/2495 | `encode_args` 21.3%, `rp_begin` 14.4%, `mtl_sub_update` 11.7% | clean |
| Splatoon Raiders | `t443-sr-handheld-ubd-mask-1222-1939/sample.txt` | 2026-12-22 19:41 | `nq_worker` | 6.49 | 2155/2973 | `encode_args` 19.5%, `mtl_sub_update` 17.0%, `ad_draw_pso` 13.6% | EXP:ubd-dirty-mask |
| Splatoon Raiders | `t443-sr-ad-note-mask-1222-2242/sample.txt` | 2026-12-22 22:43 | `nq_worker` | 6.54 | 2003/2712 | `encode_args` 22.1%, `mtl_sub_update` 16.0%, `ad_draw_pso` 11.6% | clean |
| Splatoon Raiders | `base1/sample.txt` | 2026-12-22 23:50 | `nq_worker` | 6.85 | 1305/1663 | `encode_args` 21.4%, `mtl_sub_update` 15.8%, `rp_begin` 13.9% | clean |
| Splatoon Raiders | `t456/sample.txt` | 2026-12-22 23:52 | `nq_worker` | 7.05 | 1282/1610 | `encode_args` 18.5%, `mtl_sub_update` 15.4%, `rp_begin` 14.5% | clean |
| Splatoon Raiders | `t457/sample.txt` | 2026-12-22 23:53 | `nq_worker` | 6.96 | 1205/1416 | `encode_args` 18.5%, `mtl_sub_update` 17.5%, `rp_begin` 13.3% | clean |
| Splatoon Raiders | `base2/sample.txt` | 2026-12-22 23:55 | `nq_worker` | 7.99 | 1289/1655 | `encode_args` 19.9%, `ad_draw_pso` 17.5%, `mtl_sub_update` 15.6% | clean |
| Star Fox | `t360-starfox-live-fc/sample-replay.txt` | 2026-12-17 21:53 | `nq_worker` | - | 414/1550 | `rp_begin` 30.9%, `encode_args` 15.7%, `ad_draw_pso` 8.7% | NO_LOG, NO_FRAMES_TSV, OLD(2026-12-17) |
| Star Fox | `starfox-passdump/sample.txt` | 2026-12-23 12:52 | `nq_worker` | 1.48 | 502/1597 | `rp_begin` 26.9%, `encode_args` 17.1%, `ad_draw_pso` 7.8% | clean |
