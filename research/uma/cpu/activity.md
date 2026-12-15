# CPU sensitivity to argument work

Run `python3 -B activity.py ~/Games/OOT/0400486024DEC000-work` alongside baseline.py. [Output](activity.txt) sums historical T-301 records over 900 frames. The last columns divide a hypothetical 500,000 ns CPU saving per frame by mean eligible records per frame. This illustrates scale. It sets no threshold and predicts no savings.

| Scene | Records/frame | Reuse | Patch | ns needed per full or patched record | ns needed per full record alone |
|---|---:|---:|---:|---:|---:|
| Kokiri | 4569 | 6.6% | 61.0% | 117 | 338 |
| Castle Town | 3953 | 10.1% | 43.5% | 141 | 272 |
| Pragmata | 2661 | 0.6% | 0.6% | 189 | 190 |
| Cyberpunk | 4611 | 21.5% | 24.8% | 138 | 202 |

If only a quarter of full records benefit, multiply the last column by four. A record may contain many addresses or no eligible address. Net savings must include table maintenance and fallback costs. A worker CPU reduction need not shorten the frame.

In the T-310 snapshot and T-350 worktree at 50ce70ba9 the patch counter combines constant buffer patches with geometry patches that can resolve storage addresses. Both can copy a block. A reuse still requests a bind. The fragment setter can suppress redundant addresses. In checkout 7bccfc88a the kept counter overlaps encodes and cannot substitute for patches.

See 50ce70ba9 dm/gfx/nvn/nvn_mtl.m around 2607 (cached resolution before lock), 3543 (setter suppression), 22498 (raw table reused by generation), 23552–23695 (reuse and both patch paths), 24164 (full encode). The CPU already reuses the raw lookup table across draws until generation changes.

Measure full, constant patch, geometry patch and reuse separately. Within each count constant and storage lookups, misses, generation changes, block bytes copied and requested, suppressed and emitted setters. Compare resolution on existing backing first with identical block construction and setter policy. Try any block reuse or setter optimization independently on that layout.
