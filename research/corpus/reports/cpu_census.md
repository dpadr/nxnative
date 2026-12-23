# Cross-Game CPU Census (`nq_worker` / Replay & Host Threads)

*Generated 2026-12-22 20:53 by `nxnative-toolkit/research/cpu_census.py` across 13 games (7 modern `nq_worker` + 6 legacy `sync mtl_exec` from `t401-captures`).*

## 1. Games Covered & Capture Provenance (Host SHA, Chain, Settings & Staleness)

| Game | Title ID | Date | Mode | Host Git SHA / Binary | `DMSH_CHAIN` | Settings | `@frame_ms` | `@gpu_ms` | `@sub_cpu_ms` | `@sub_instr` (M) | Ginst/s | Draws | Active / Total Replay | Flags / Staleness |
|---|---|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---|
| **OoT** | `0400486024DEC000` | 2026-12-21 21:58 | `nq_worker` | `86b76570` / `dmhost-perfmega-w1-86b76570` | `c0d9f36b9fdf` | 1920x1080, 60fps, enc=1, qos=1, mtlq2=1, uma=1, cut=64, up=metalfx, headless | 34.15 | 27.78 | 20.83 | 70.8 | 3.35 | 2345 | 1617/2321 (70%) | EXP:perfmega-w1, ARG_UBSNAP_FAST, MTLQ2 |
| **DOOM Eternal** | `0100B1A00D8CE000` | 2026-12-22 20:29 | `nq_worker` | `unknown` / `dmhost-03ac5fcb11a4` | `03ac5fcb11a4` | docked(dir), 1280x720, fps=game-default, enc=1, qos=1, windowed | 54.03 | 24.78 | 20.13 | 246.8 | 12.35 | 4594 | 4151/4899 (85%) | clean |
| **CP2077** | `0400DDB020648000` | 2026-12-22 15:48 | `nq_worker` | `cf3de6958` (`92e124b6f+f80809f12+467cd4138`) / `dmhost` | `6d3e8a560ec9` | 1920x1080, fps=game-default, enc=1, qos=1, cut=64, up=metalfx, headless | 35.29 | 33.64 | 15.35 | 76.6 | 4.90 | 2359 | 1978/2798 (71%) | POST:#4337 |
| **PRAGMATA** | `0400C76024710000` | 2026-12-22 20:49 | `nq_worker` | `unknown` / `dmhost` | `6d3e8a560ec9` | 1920x1080, fps=game-default, enc=1, qos=1, cut=64, up=metalfx, headless | 46.96 | 35.30 | 10.21 | 49.5 | 4.91 | 1311 | 2309/2582 (89%) | clean |
| **Splatoon Raiders** | `0400380020056000` | 2026-12-22 19:41 | `nq_worker` | `unknown` / `dmhost` | `43f8f5171ee2` | handheld(dir), 1920x1080, enc=1, qos=1, cut=64, psplit=256, windowed | 18.38 | 14.70 | 6.49 | 48.8 | 8.15 | 1627 | 2155/2973 (72%) | EXP:ubd-dirty-mask |
| **DK Bananza** | `040074A01BF12000` | 2026-12-22 10:14 | `nq_worker` | `2b8a95c88` / `dmhost` | `4e5fb1704c52` | 1920x1080, fps=game-default, enc=1, qos=1, cut=64, psplit=256, up=metalfx, headless | 16.73 | 14.43 | 6.44 | 69.0 | 10.75 | 8827 | 1489/2903 (51%) | clean |
| **Star Fox** | `-` | 2026-12-17 21:53 | `nq_worker` | `unknown` / `dmhost` | `unknown` | enc=1 | - | - | - | - | - | - | 414/1550 (27%) | NO_LOG, NO_FRAMES_TSV, OLD(2026-12-17) |
| **Mario Kart World** | `0400C3F00006E000` | 2026-12-22 20:51 | `sync_mtl_exec` | `7bccfc88a` / `dmhost-7bccfc88a` | `26dc2fa9477c` | 2560x1440, fps=game-default, enc=1, qos=1, cut=64, up=metalfx, tbdr=0 | 21.82 | 20.76 | 5.09 | 40.0 | 7.97 | 1814 | 1176/1880 (63%) | STALE:pre-nq_worker(sync) |
| **XCDE S2** | `0400FF500E34A001` | 2026-12-22 20:50 | `sync_mtl_exec` | `7bccfc88a` / `dmhost-7bccfc88a` | `26dc2fa9477c` | enc=1, qos=1 | 18.24 | 16.00 | 1.16 | 7.1 | 7.94 | 0 | 664/704 (94%) | STALE:pre-nq_worker(sync) |
| **Bayonetta 3** | `01004A4010FEA000` | 2026-12-22 17:10 | `sync_mtl_exec` | `unknown` / `dmhost-t274` | `e675a6edbfc5` | 1280x720, fps=game-default, enc=1, cut=64, tbdr=0, windowed | 16.67 (log) | - | - | - | - | - | 241/417 (58%) | STALE:pre-nq_worker(sync), NO_FRAMES_TSV |
| **Luigi's Mansion 3** | `0100DCA0064A6000` | 2026-12-22 16:52 | `sync_mtl_exec` | `unknown` / `dmhost-t274` | `e675a6edbfc5` | 1280x720, 60fps, enc=1, cut=64, tbdr=0, windowed | 16.69 (log) | - | - | - | - | - | 2487/3144 (79%) | STALE:pre-nq_worker(sync), NO_FRAMES_TSV |
| **Monster Hunter Rise** | `0100B04011742000` | 2026-12-22 17:16 | `sync_mtl_exec` | `unknown` / `dmhost-t274` | `e675a6edbfc5` | 1280x720, 60fps, enc=1, cut=64, tbdr=0, windowed | 16.67 (log) | - | - | - | - | - | 3206/3233 (99%) | STALE:pre-nq_worker(sync), NO_FRAMES_TSV |
| **Pikmin 4** | `0100B7C00933A000` | 2026-12-22 16:45 | `sync_mtl_exec` | `unknown` / `dmhost-t274` | `e675a6edbfc5` | 1280x720, 60fps, enc=1, cut=64, tbdr=0, windowed | 33.38 (log) | - | - | - | - | - | 2083/2238 (93%) | STALE:pre-nq_worker(sync), NO_FRAMES_TSV |

**Capture paths:**
- **OoT**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t360-oot-ct-perfmega-w1-sample-20261221-215718/sample-replay.txt` (`dmhost-perfmega-w1-86b76570`)
- **DOOM Eternal**: `/Volumes/2TB/nxnative-external/t366-captures/doom-passdump-docked/sample.txt` (`dmhost-03ac5fcb11a4`)
- **CP2077**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-cp77-post4337-sample-20261222-154524/sample.txt` (`dmhost`)
- **PRAGMATA**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-census-pragmata-1222-2048/sample.txt` (`dmhost`)
- **Splatoon Raiders**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-sr-handheld-ubd-mask-1222-1939/sample.txt` (`dmhost`)
- **DK Bananza**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-baseline-dk-1222-1012/sample.txt` (`dmhost`)
- **Star Fox**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t360-starfox-live-fc/sample-replay.txt` (`dmhost`)
- **Mario Kart World**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-census-mkw-1222-2051/sample.txt` (`dmhost-7bccfc88a`)
- **XCDE S2**: `/Users/d/Games/OOT/0400486024DEC000-work/runs/t443-census-xcde-s2-1222-2049/sample.txt` (`dmhost-7bccfc88a`)
- **Bayonetta 3**: `/Volumes/2TB/nxnative-external/t401-captures/bayo3-passdump/sample.txt` (`dmhost-t274`)
- **Luigi's Mansion 3**: `/Volumes/2TB/nxnative-external/t401-captures/lm3-passdump/sample.txt` (`dmhost-t274`)
- **Monster Hunter Rise**: `/Volumes/2TB/nxnative-external/t401-captures/mhr-passdump/sample.txt` (`dmhost-t274`)
- **Pikmin 4**: `/Volumes/2TB/nxnative-external/t401-captures/pikmin4-passdump/sample.txt` (`dmhost-t274`)

## 2. Cross-Game Hotspot Matrix (% of Active Replay Thread)

Cells show **`incl% / excl%`** of active replay samples (and `~ms/f` from `incl% * @sub_cpu_ms` where `frames.tsv` exists). **Inclusive %** counts non-overlapping subtrees (buckets can overlap, e.g. `geo_draw` calling `encode_args`); **Exclusive %** partitions every active sample into its deepest matching bucket (columns sum to 100%).

| Bucket | OoT | DOOM Eternal | CP2077 | PRAGMATA | Splatoon Raiders | DK Bananza | Star Fox | Mario Kart World | XCDE S2 | Bayonetta 3 | Luigi's Mansion 3 | Monster Hunter Rise | Pikmin 4 |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| `encode_args` | 39.1 / 16.6 (8.14ms) | 40.4 / 16.4 (8.12ms) | 29.0 / 18.1 (4.45ms) | 23.6 / 13.7 (2.42ms) | 19.5 / 9.6 (1.26ms) | 26.2 / 11.3 (1.69ms) | 15.7 / 8.9 | 31.6 / 26.3 (1.61ms) | 0.0 / 0.0 | 12.4 / 9.5 | 23.0 / 20.9 | 24.5 / 23.2 | 44.0 / 37.8 |
| `ub_snap` | 5.4 / 5.3 (1.12ms) | 8.5 / 7.8 (1.71ms) | 10.3 / 10.3 (1.58ms) | 24.9 / 24.7 (2.54ms) | 8.2 / 8.0 (0.53ms) | 10.5 / 10.2 (0.68ms) | 5.1 / 5.1 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 1.0 / 0.8 | 0.0 / 0.0 |
| `geo_draw` | 0.0 / 0.0 | 25.0 / 6.9 (5.04ms) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 15.6 / 6.1 (1.01ms) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 2.2 / 1.2 | 0.0 / 0.0 | 0.0 / 0.0 |
| `rp_begin` | 7.4 / 5.4 (1.53ms) | 1.4 / 1.2 (0.29ms) | 8.4 / 7.6 (1.29ms) | 7.4 / 6.3 (0.76ms) | 12.4 / 8.3 (0.81ms) | 10.7 / 5.9 (0.69ms) | 30.9 / 28.0 | 15.6 / 12.8 (0.80ms) | 71.1 / 59.3 (0.83ms) | 38.2 / 32.8 | 19.5 / 14.4 | 5.0 / 4.2 | 10.8 / 9.0 |
| `fb_prepare` | 11.7 / 11.3 (2.43ms) | 10.2 / 3.2 (2.06ms) | 7.2 / 5.5 (1.11ms) | 2.1 / 2.0 (0.22ms) | 8.3 / 6.6 (0.54ms) | 3.6 / 2.6 (0.23ms) | 7.2 / 6.3 | 3.3 / 2.6 (0.17ms) | 14.8 / 12.3 (0.17ms) | 5.4 / 5.0 | 11.8 / 10.7 | 1.0 / 0.7 | 2.9 / 2.3 |
| `mtl_sub_update` | 1.9 / 1.9 (0.40ms) | 7.5 / 7.0 (1.50ms) | 0.6 / 0.6 (0.09ms) | 2.6 / 2.4 (0.27ms) | 17.0 / 15.5 (1.10ms) | 9.9 / 9.7 (0.64ms) | 1.4 / 1.4 | 0.4 / 0.4 | 0.0 / 0.0 | 0.4 / 0.4 | 0.0 / 0.0 | 3.4 / 3.2 | 0.0 / 0.0 |
| `ubd_conflict` | 0.7 / 0.5 (0.14ms) | 11.6 / 4.7 (2.33ms) | 0.1 / 0.1 | 0.0 / 0.0 | 1.9 / 1.7 (0.12ms) | 1.6 / 1.5 (0.10ms) | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 3.5 / 3.5 | 0.0 / 0.0 |
| `mtl_sub_commit_begin` | 32.5 / 17.1 (6.76ms) | 11.3 / 5.2 (2.26ms) | 46.2 / 30.6 (7.08ms) | 41.0 / 20.2 (4.19ms) | 5.9 / 5.4 (0.39ms) | 8.2 / 6.4 (0.53ms) | 5.6 / 5.3 | 6.0 / 5.8 (0.31ms) | 2.9 / 2.9 (0.03ms) | 36.1 / 11.6 | 5.9 / 5.7 | 5.6 / 5.6 | 7.6 / 7.4 |
| `ubo_read` | 1.2 / 1.2 (0.26ms) | 25.0 / 25.0 (5.02ms) | 0.9 / 0.9 (0.14ms) | 1.1 / 1.1 (0.11ms) | 1.3 / 1.3 (0.09ms) | 1.5 / 1.5 (0.10ms) | 0.7 / 0.7 | 0.0 / 0.0 | 0.3 / 0.3 | 0.0 / 0.0 | 0.4 / 0.4 | 1.8 / 0.8 | 0.0 / 0.0 |
| `ad_draw_pso` | 7.1 / 6.9 (1.47ms) | 1.8 / 1.8 (0.36ms) | 2.7 / 2.6 (0.41ms) | 6.2 / 6.1 (0.63ms) | 13.6 / 12.9 (0.89ms) | 3.6 / 3.6 (0.23ms) | 8.7 / 8.7 | 7.1 / 7.1 (0.36ms) | 2.9 / 2.9 (0.03ms) | 0.8 / 0.8 | 7.3 / 7.2 | 2.9 / 2.9 | 4.6 / 4.6 |
| `nvn_ft_poll` | 4.3 / 4.3 (0.90ms) | 2.5 / 2.5 (0.50ms) | 0.5 / 0.5 (0.08ms) | 1.7 / 1.7 (0.18ms) | 0.0 / 0.0 | 0.0 / 0.0 | 4.1 / 4.1 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 | 0.0 / 0.0 |
| `iokit_traps` | 1.7 / 1.7 (0.35ms) | 7.4 / 7.4 (1.49ms) | 3.5 / 3.5 (0.54ms) | 0.4 / 0.4 | 4.5 / 4.5 (0.29ms) | 0.4 / 0.4 | 1.4 / 1.4 | 5.0 / 5.0 (0.26ms) | 1.7 / 1.7 (0.02ms) | 27.4 / 27.4 | 5.9 / 5.9 | 0.9 / 0.9 | 9.0 / 8.9 |
| `other_draw_body` | 15.0 / 15.0 (3.12ms) | 5.4 / 5.4 (1.10ms) | 12.0 / 12.0 (1.85ms) | 12.6 / 12.6 (1.28ms) | 14.4 / 14.4 (0.93ms) | 27.0 / 27.0 (1.74ms) | 16.2 / 16.2 | 27.4 / 27.4 (1.39ms) | 10.1 / 10.1 (0.12ms) | 7.1 / 7.1 | 22.6 / 22.6 | 49.6 / 49.6 | 16.8 / 16.8 |
| `other_mtl_exec` | 12.9 / 12.9 (2.69ms) | 5.5 / 5.5 (1.11ms) | 7.7 / 7.7 (1.18ms) | 8.8 / 8.8 (0.90ms) | 11.9 / 11.9 (0.77ms) | 13.8 / 13.8 (0.89ms) | 13.8 / 13.8 | 12.7 / 12.7 (0.64ms) | 10.5 / 10.5 (0.12ms) | 5.4 / 5.4 | 11.1 / 11.1 | 4.4 / 4.4 | 13.2 / 13.2 |

## 3. Cross-Game Hotspot Ranking (Most General Replay Targets)

Ranked by breadth (**# games >= 3% inclusive active replay**), then mean inclusive %, across **all 13 games** (with modern `nq_worker`-only `7`-game sub-stats shown alongside so stale `dmhost-t274` sync runs cannot skew priorities).

| Rank | Bucket | Games >=3% (All / nq) | Mean Incl% (All / nq) | Mean Excl% (All / nq) | Max Incl% (Game) | Mean Est ms/f (incl/excl) | PR / Task Status |
|---:|---|---:|---:|---:|---|---:|---|
| 1 | `encode_args` | 12/13 (7/7) | 25.3% (27.6%) | 16.3% (13.5%) | 44.0% (Pikmin 4) | 3.46 / 1.70 | Partial: #4297 (bindless UBO) + #4305 (retired views) landed; #4337 (CP2077 img_pool_elem) open; core encode_args/cbuf_slot open (T-449 touches UBO/vbuf) |
| 2 | `rp_begin` | 12/13 (6/7) | 18.4% (11.2%) | 15.0% (9.0%) | 71.1% (XCDE S2) | 0.87 / 0.68 | OPEN (unaddressed; pass setup / ad_note / attach / rp_end) |
| 3 | `mtl_sub_commit_begin` | 12/13 (7/7) | 16.5% (21.5%) | 9.9% (12.9%) | 46.2% (CP2077) | 2.69 / 1.56 | OPEN (unaddressed; mtl_sub_begin/commit, pool_gpu, autorelease, shadow_sync, fence waits) |
| 4 | `fb_prepare` | 10/13 (6/7) | 6.9% (7.2%) | 5.5% (5.3%) | 14.8% (XCDE S2) | 0.87 / 0.61 | OPEN (unaddressed; fb_prepare_slow / rt_dims / tex_mtl_resolve) |
| 5 | `ad_draw_pso` | 8/13 (5/7) | 5.3% (6.2%) | 5.2% (6.1%) | 13.6% (Splatoon Raiders) | 0.55 / 0.54 | OPEN (unaddressed; ad_draw, pso_get_ref_pm, nvn_hm_get) |
| 6 | `ub_snap` | 7/13 (7/7) | 5.7% (10.4%) | 5.5% (10.2%) | 24.9% (PRAGMATA) | 1.02 / 0.99 | Targeted by T-449 (O(1) page table + Tier 2 ub_snap bypass, active proto) |
| 7 | `iokit_traps` | 7/13 (3/7) | 5.3% (2.8%) | 5.3% (2.8%) | 27.4% (Bayonetta 3) | 0.38 / 0.38 | OPEN (Metal/IOKit kernel traps in submit/commit/wait paths) |
| 8 | `mtl_sub_update` | 4/13 (3/7) | 3.5% (5.9%) | 3.3% (5.5%) | 17.0% (Splatoon Raiders) | 0.50 / 0.47 | Partial: ubd_dirty masks in author/t443-ubd-dirty-mask + T-449; sbw_note/rc_change/pend_add/ua_flush OPEN |
| 9 | `geo_draw` | 2/13 (2/7) | 3.3% (5.8%) | 1.1% (1.9%) | 25.0% (DOOM Eternal) | 0.76 / 0.22 | OPEN (unaddressed by #4297/#4305/#4337/#4340/T-449) |
| 10 | `ubd_conflict` | 2/13 (1/7) | 1.5% (2.3%) | 0.9% (1.2%) | 11.6% (DOOM Eternal) | 0.34 / 0.16 | Partial: T-449 dirty masks + ub_snap bypass target UBD conflict path; ubd_conflict_slow/sh still major in DOOM |
| 11 | `nvn_ft_poll` | 2/13 (2/7) | 1.0% (1.9%) | 1.0% (1.9%) | 4.3% (OoT) | 0.21 / 0.21 | OPEN (unaddressed; nvn_ft_poll / ft_hot_changed) |
| 12 | `ubo_read` | 1/13 (1/7) | 2.6% (4.5%) | 2.6% (4.5%) | 25.0% (DOOM Eternal) | 0.72 / 0.72 | Addressed by #4297 (landed) + #4340 (open: pend_last wide + pend-cache, -48.5x on DOOM) |
| - | `other_draw_body` | 13/13 (7/7) | 18.2% (14.7%) | 18.2% (14.7%) | 49.6% (Monster Hunter Rise) | 1.44 / 1.44 | Mixed (draw_body/dispatch glue, state setup, vertex/index/scissor/blend) |
| - | `other_mtl_exec` | 13/13 (7/7) | 10.1% (10.6%) | 10.1% (10.6%) | 13.8% (DK Bananza) | 1.04 / 1.04 | Mixed (mtl_exec opcode dispatch, copy/clear/barrier/misc opcodes) |

### Top 8 Most General Cross-Game CPU Targets

1. **`encode_args`** — >=3% in **12/13** games (**7/7** modern `nq_worker`), mean **25.3%** incl / **16.3%** excl (nq: 27.6%/13.5%), max **44.0%** (Pikmin 4). Status: Partial: #4297 (bindless UBO) + #4305 (retired views) landed; #4337 (CP2077 img_pool_elem) open; core encode_args/cbuf_slot open (T-449 touches UBO/vbuf).
2. **`rp_begin`** — >=3% in **12/13** games (**6/7** modern `nq_worker`), mean **18.4%** incl / **15.0%** excl (nq: 11.2%/9.0%), max **71.1%** (XCDE S2). Status: OPEN (unaddressed; pass setup / ad_note / attach / rp_end).
3. **`mtl_sub_commit_begin`** — >=3% in **12/13** games (**7/7** modern `nq_worker`), mean **16.5%** incl / **9.9%** excl (nq: 21.5%/12.9%), max **46.2%** (CP2077). Status: OPEN (unaddressed; mtl_sub_begin/commit, pool_gpu, autorelease, shadow_sync, fence waits).
4. **`fb_prepare`** — >=3% in **10/13** games (**6/7** modern `nq_worker`), mean **6.9%** incl / **5.5%** excl (nq: 7.2%/5.3%), max **14.8%** (XCDE S2). Status: OPEN (unaddressed; fb_prepare_slow / rt_dims / tex_mtl_resolve).
5. **`ad_draw_pso`** — >=3% in **8/13** games (**5/7** modern `nq_worker`), mean **5.3%** incl / **5.2%** excl (nq: 6.2%/6.1%), max **13.6%** (Splatoon Raiders). Status: OPEN (unaddressed; ad_draw, pso_get_ref_pm, nvn_hm_get).
6. **`ub_snap`** — >=3% in **7/13** games (**7/7** modern `nq_worker`), mean **5.7%** incl / **5.5%** excl (nq: 10.4%/10.2%), max **24.9%** (PRAGMATA). Status: Targeted by T-449 (O(1) page table + Tier 2 ub_snap bypass, active proto).
7. **`iokit_traps`** — >=3% in **7/13** games (**3/7** modern `nq_worker`), mean **5.3%** incl / **5.3%** excl (nq: 2.8%/2.8%), max **27.4%** (Bayonetta 3). Status: OPEN (Metal/IOKit kernel traps in submit/commit/wait paths).
8. **`mtl_sub_update`** — >=3% in **4/13** games (**3/7** modern `nq_worker`), mean **3.5%** incl / **3.3%** excl (nq: 5.9%/5.5%), max **17.0%** (Splatoon Raiders). Status: Partial: ubd_dirty masks in author/t443-ubd-dirty-mask + T-449; sbw_note/rc_change/pend_add/ua_flush OPEN.

## 4. Auxiliary Host Threads (`dm-encode`, `dm-ub-copy`) & Game-Thread Host Overhead

| Game | `dm-encode` Active | `dm-ub-copy` Active | Game `nvn_queue_submit` (mutex) | `nvn_sync_wait` | `nvn_present` | `dm_gate` | Other `nvn_*` |
|---|---:|---:|---:|---:|---:|---:|---:|
| **OoT** | 15.3% (356/2321) | - | 157 (6.8% / mtx 9) | 0 (0.0%) | 64 (2.8%) | 812 (35.0%) | 133 (5.7%) |
| **DOOM Eternal** | 10.3% (506/4899) | 18.1% (888/4899) | 4053 (82.7% / mtx 3983) | 9 (0.2%) | 10 (0.2%) | 145 (3.0%) | 335 (6.8%) |
| **CP2077** | 13.2% (369/2798) | 0.3% (8/2798) | 1784 (63.8% / mtx 1477) | 0 (0.0%) | 17 (0.6%) | 142 (5.1%) | 190 (6.8%) |
| **PRAGMATA** | 21.5% (556/2582) | - | 1582 (61.3% / mtx 1479) | 362 (14.0%) | 13 (0.5%) | 370 (14.3%) | 54 (2.1%) |
| **Splatoon Raiders** | 11.9% (355/2973) | 0.0% (0/2973) | 742 (25.0% / mtx 580) | 783 (26.3%) | 99 (3.3%) | 694 (23.3%) | 276 (9.3%) |
| **DK Bananza** | 15.7% (456/2903) | - | 607 (20.9% / mtx 532) | 0 (0.0%) | 12 (0.4%) | 477 (16.4%) | 142 (4.9%) |
| **Star Fox** | 14.3% (222/1550) | - | 106 (6.8% / mtx 0) | 980 (63.2%) | 11 (0.7%) | 215 (13.9%) | 137 (8.8%) |
| **Mario Kart World** | 20.0% (616/3074) | - | 2987 (97.2% / mtx 1100) | 0 (0.0%) | 27 (0.9%) | 1220 (39.7%) | 235 (7.6%) |
| **XCDE S2** | 13.2% (651/4918) | - | 706 (14.4% / mtx 1) | 3038 (61.8%) | 31 (0.6%) | 248 (5.0%) | 50 (1.0%) |
| **Bayonetta 3** | 4.0% (150/3780) | - | 446 (11.8% / mtx 0) | 1 (0.0%) | 11 (0.3%) | 800 (21.2%) | 153 (4.0%) |
| **Luigi's Mansion 3** | 52.5% (2098/3993) | - | 3167 (79.3% / mtx 8) | 0 (0.0%) | 6 (0.2%) | 350 (8.8%) | 114 (2.9%) |
| **Monster Hunter Rise** | 18.3% (786/4287) | - | 3238 (75.5% / mtx 0) | 0 (0.0%) | 3 (0.1%) | 173 (4.0%) | 135 (3.1%) |
| **Pikmin 4** | 20.3% (649/3197) | - | 2275 (71.2% / mtx 16) | 132 (4.1%) | 11 (0.3%) | 378 (11.8%) | 122 (3.8%) |

*Game-thread host percentages are normalized to single-thread sample count (`game_thread_total_max`), so multi-threaded command recording can sum above 100% across threads.*

## 5. Top 5 Raw Symbol Hotspots per Game (Unbucketed Sanity Check)

Excludes trivial wrappers (`nq_worker`, `mtl_exec`, `draw_body`, `draw`, `dispatch`, `*.cold.*`). Shows `symbol (incl% / self%)` of active replay samples.

- **OoT** (`nq_worker`, active=1617):
  - Top incl: `encode_args_slow` (35.6%/5.6%), `pool_gpu` (22.7%/1.1%), `pool_entry` (17.4%/0.4%), `tex_by_id_ref` (12.7%/0.2%), `nvn_hm_get` (12.0%/10.6%)
  - Top self: `nvn_hm_get` (10.6% self), `encode_args_slow` (5.6% self), `_platform_memmove` (4.9% self), `ft_hot_changed` (4.3% self), `objc_release` (2.9% self)
- **DOOM Eternal** (`nq_worker`, active=4151):
  - Top incl: `encode_args_slow` (30.0%/5.7%), `geo_draw` (25.0%/0.2%), `ubo_read` (23.4%/4.9%), `ubd_conflict_sh` (10.9%/0.0%), `ubd_conflict_sh_` (10.6%/2.0%)
  - Top self: `pend_last` (7.1% self), `iokit_user_client_trap` (6.0% self), `encode_args_slow` (5.7% self), `pc_get` (5.6% self), `ubo_read` (4.9% self)
- **CP2077** (`nq_worker`, active=1978):
  - Top incl: `encode_args_slow` (22.0%/5.2%), `mtl_sub_begin` (19.7%/0.1%), `mtl_sub_commit` (19.1%/0.1%), `nvn_shadow_sync` (16.3%/0.3%), `ubwp_mark` (7.7%/7.7%)
  - Top self: `ubwp_mark` (7.7% self), `nvn_dirty_since_cached` (6.4% self), `gw_put_pages` (5.3% self), `encode_args_slow` (5.2% self), `treg_sparse_notes` (5.2% self)
- **PRAGMATA** (`nq_worker`, active=2309):
  - Top incl: `mtl_sub_commit` (37.0%/0.2%), `encode_args_slow` (22.3%/7.1%), `ubwp_mark` (19.3%/19.3%), `gw_put_pages` (16.0%/16.0%), `rp_begin_ex_` (5.9%/0.2%)
  - Top self: `ubwp_mark` (19.3% self), `gw_put_pages` (16.0% self), `encode_args_slow` (7.1% self), `_platform_memmove` (3.1% self), `ft_hot_changed` (1.7% self)
- **Splatoon Raiders** (`nq_worker`, active=2155):
  - Top incl: `mtl_sub_update` (12.9%/9.1%), `encode_args_slow` (11.1%/4.0%), `encode_args_patch_cb` (8.1%/0.7%), `ub_snap` (7.6%/2.2%), `fb_prepare_slow` (7.0%/2.6%)
  - Top self: `mtl_sub_update` (9.1% self), `nvn_hm_get` (4.2% self), `_platform_memmove` (4.2% self), `encode_args_slow` (4.0% self), `ua_hot_add_locked` (3.2% self)
- **DK Bananza** (`nq_worker`, active=1489):
  - Top incl: `geo_draw` (15.6%/1.1%), `encode_args_slow` (12.4%/4.5%), `ub_snap` (8.6%/2.4%), `geo_mesh_encode` (7.6%/0.4%), `encode_args_full` (7.1%/1.5%)
  - Top self: `encode_args_slow` (4.5% self), `_platform_memmove` (4.4% self), `sbw_note_inner` (4.3% self), `ua_hot_add_locked` (3.0% self), `nvn_hm_get` (2.9% self)
- **Star Fox** (`nq_worker`, active=414):
  - Top incl: `rp_begin_ex_` (21.7%/0.5%), `rp_begin_ex_ref` (20.8%/0.0%), `encode_args_slow` (9.2%/4.6%), `ad_note` (7.5%/0.2%), `draw_samples_rt` (6.5%/6.5%)
  - Top self: `draw_samples_rt` (6.5% self), `nvn_hm_get` (5.3% self), `encode_args_slow` (4.6% self), `ft_hot_changed` (4.1% self), `objc_retain` (3.6% self)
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
| CP2077 | `t443-baseline-cp2077-1222-1015/sample.txt` | 2026-12-22 10:19 | `nq_worker` | 22.49 | 2149/2865 | `encode_args` 46.7%, `mtl_sub_commit_begin` 41.6%, `fb_prepare` 19.8% | clean |
| CP2077 | `t443-cp77-post4337-sample-20261222-154524/sample.txt` | 2026-12-22 15:48 | `nq_worker` | 15.35 | 1978/2798 | `mtl_sub_commit_begin` 46.2%, `encode_args` 29.0%, `ub_snap` 10.3% | POST:#4337 |
| DOOM Eternal | `t443-doom-sample-1222-1751/sample.txt` | 2026-12-22 17:52 | `nq_worker` | 76.82 | 6004/6442 | `ubo_read` 72.5%, `fb_prepare` 33.8%, `encode_args` 28.5% | clean |
| DOOM Eternal | `t443-doom-pend-after-1222-1809/sample.txt` | 2026-12-22 18:11 | `nq_worker` | 20.84 | 4143/4984 | `ubo_read` 38.8%, `encode_args` 31.0%, `geo_draw` 24.3% | POST:#4340(c1) |
| DOOM Eternal | `t443-doom-ubo-read-after-1222-1837/sample.txt` | 2026-12-22 18:39 | `nq_worker` | 14.28 | 3477/4457 | `geo_draw` 31.9%, `encode_args` 29.5%, `ubo_read` 14.9% | POST:#4340(c1+c2) |
| DOOM Eternal | `doom-passdump-docked/sample.txt` | 2026-12-22 20:29 | `nq_worker` | 20.13 | 4151/4899 | `encode_args` 40.4%, `geo_draw` 25.0%, `ubo_read` 25.0% | clean |
| OoT | `t360s-40b04a94-kk-cold/sample-f100.txt` | 2026-12-16 10:29 | `nq_worker` | 14.34 | 11799/11799 | `encode_args` 1.7%, `iokit_traps` 0.0%, `mtl_sub_commit_begin` 0.0% | ENC_THREAD=0, COLD/EARLY, OLD(2026-12-16) |
| OoT | `t360s-40b04a94-kk-cold/sample-f838.txt` | 2026-12-16 10:31 | `nq_worker` | 14.34 | 644/1117 | `encode_args` 29.3%, `mtl_sub_commit_begin` 17.1%, `rp_begin` 11.3% | ENC_THREAD=0, COLD/EARLY, OLD(2026-12-16) |
| OoT | `t360s-40b04a94-kk-warm/sample-f100.txt` | 2026-12-16 10:33 | `nq_worker` | 16.77 | 10817/10817 | `mtl_sub_commit_begin` 0.0%, `encode_args` 0.0%, `ub_snap` 0.0% | ENC_THREAD=0, COLD/EARLY, OLD(2026-12-16) |
| OoT | `t360s-40b04a94-kk-warm/sample-f838.txt` | 2026-12-16 10:34 | `nq_worker` | 16.77 | 227/353 | `encode_args` 35.2%, `mtl_sub_commit_begin` 24.2%, `ub_snap` 9.7% | ENC_THREAD=0, OLD(2026-12-16) |
| OoT | `sample-ct/sample-replay.txt` | 2026-12-21 06:31 | `nq_worker` | - | 718/1000 | `encode_args` 39.6%, `mtl_sub_commit_begin` 38.2%, `rp_begin` 12.1% | ENC_THREAD=0, NO_FRAMES_TSV, MTLQ2 |
| OoT | `t360-oot-ct-perfmega-w1-sample-20261221-190725/sample-replay.txt` | 2026-12-21 19:09 | `nq_worker` | 23.87 | 1572/2361 | `encode_args` 31.0%, `mtl_sub_commit_begin` 29.1%, `rp_begin` 10.7% | ENC_THREAD=0, EXP:perfmega-w1, ARG_UBSNAP_FAST, MTLQ2 |
| OoT | `t360-oot-ct-perfmega-w1-sample-20261221-190725/sample-replay-throttled.txt` | 2026-12-21 19:18 | `nq_worker` | 23.87 | 1300/1631 | `encode_args` 29.2%, `mtl_sub_commit_begin` 26.2%, `rp_begin` 11.6% | ENC_THREAD=0, EXP:perfmega-w1, THROTTLED, ARG_UBSNAP_FAST, MTLQ2 |
| OoT | `t360-oot-ct-perfmega-w1-sample-20261221-215718/sample-replay.txt` | 2026-12-21 21:58 | `nq_worker` | 20.83 | 1617/2321 | `encode_args` 39.1%, `mtl_sub_commit_begin` 32.5%, `fb_prepare` 11.7% | EXP:perfmega-w1, ARG_UBSNAP_FAST, MTLQ2 |
| OoT | `t360-oot-ct-perfmega-w1-sample-20261221-215718/sample-replay-throttled.txt` | 2026-12-21 22:08 | `nq_worker` | 20.83 | 1282/1663 | `encode_args` 38.8%, `mtl_sub_commit_begin` 30.0%, `fb_prepare` 10.8% | EXP:perfmega-w1, THROTTLED, ARG_UBSNAP_FAST, MTLQ2 |
| Splatoon Raiders | `t443-sr-handheld-sample-1222-1737/sample.txt` | 2026-12-22 17:38 | `nq_worker` | 5.91 | 1841/2495 | `encode_args` 21.3%, `rp_begin` 14.4%, `mtl_sub_update` 11.7% | clean |
| Splatoon Raiders | `t443-sr-handheld-ubd-mask-1222-1939/sample.txt` | 2026-12-22 19:41 | `nq_worker` | 6.49 | 2155/2973 | `encode_args` 19.5%, `mtl_sub_update` 17.0%, `ad_draw_pso` 13.6% | EXP:ubd-dirty-mask |
