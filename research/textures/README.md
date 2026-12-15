# T-356 Texture backing and residency

## Baseline

Main febc16b15, dm/gfx/nvn/nvn_mtl.m, linear_fit and tex_linear already create buffer views for mapped linear, 2D, one-level, single-sample textures with compatible formats and alignment. There is a separate texture-buffer path. gmem_map already skips some texture-only virtual segments. [Apple's buffer texture API](https://developer.apple.com/documentation/metal/mtlbuffer/maketexture%28descriptor%3Aoffset%3Abytesperrow%3A%29) shares storage and can limit texture optimizations. A linear view cannot directly reinterpret guest block-linear bytes.

## Offline coverage

Run python3 -B t356/census.py from the OoT work directory. [Census](census.txt) covers 900 historical frames, counting distinct handle/format/size tuples per frame. These are render attachments only. Views can alias. Number 92 is RG11B10Float, frequent in all three games. The memory samples come from separate runs. Metal allocated bytes and guest resident memory can overlap. Neither summing nor subtracting them measures potential savings. Cyberpunk lacks a matched memstat file.

## Probe

Job 20261214-105115-codex-t356-linear. Queue only. Local working copy in t356. bash run.sh smoke checks the parser with synthetic data. The GPU job tests RGBA8Unorm and RG11B10Float at 480×270, 640×360 and 1440×810. Two CPU patterns, independent expected pixels, a GPU clear read back from the buffer, and 12 paired private / linear / private timing rounds per case. Times include compute output writes, exclude upload, and use integer coordinates with no filtering. The source buffer stays live for both paths. Allocation sizes are not measured savings.

## Next measurement

Instrument allocation and retirement by guest range and root Metal allocation. Track pool mapping generation, texture layout, aliasing, use flags, fallback reason, guest read/write after upload, private bytes and resident guest pages over matching intervals. Separate live linear views from duplicated backing. Deduplicate physical aliases before calculating reclaimable bytes and preserve readback, sparse remaps and synchronization. Report block-linear textures separately. Require matched correctness, peak footprint and GPU timing before proposing any change.

## Apple M2 results, 2026-12-14

Job 20261214-105115-codex-t356-linear exited 0. All 223 [sample file](m2-samples.txt) lines matched the queue log in order, including six verification records and 216 timings. Reproduce [the timing summary](m2-review.txt) with python3 review.py m2-samples.txt. The checker now reports both private controls and maximum repeat variation.

All six shared textures referenced the original buffer. Both CPU-written patterns produced the expected GPU output in private and shared modes. Every shared render clear was visible in the CPU buffer after completion. These checks cover the tested patterns and command ordering only.

| Format | Size | Private µs | Linear µs | Median paired change vs first private | Slower than both controls |
|---|---|---:|---:|---:|---:|
| RGBA8Unorm | 480×270 | 7.81 | 8.59 | +9.57% | 12/12 |
| RGBA8Unorm | 640×360 | 11.25 | 13.46 | +22.58% | 11/12 |
| RGBA8Unorm | 1440×810 | 46.48 | 80.11 | +71.14% | 12/12 |
| RG11B10Float | 480×270 | 2.68 | 5.47 | +104.08% | 12/12 |
| RG11B10Float | 640×360 | 3.80 | 6.66 | +75.43% | 11/12 |
| RG11B10Float | 1440×810 | 50.94 | 88.49 | +72.38% | 12/12 |

Times are medians per dispatch, with eight dispatches per timing. Percentages use the median of within-round ratios. All samples retained. Private repeats differed by as much as 47.96% and 198.49% in the two 640×360 cases. Using the mean of both controls per round still gives positive median penalties in every case, including +22.03% and +62.16% respectively. The magnitude is workload-sensitive.

Keep private storage as the default for frequently read textures. Test sharing selectively where avoided conversions or uploads can outweigh read cost. The synthetic test excludes upload time and does not establish net memory savings, filtered sampling performance, in-game frame cost or iOS behavior. Next quantify simultaneous resident guest and Metal backing, including aliases and guest accesses after upload.
