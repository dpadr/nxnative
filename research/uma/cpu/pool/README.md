# T-353 texture and sampler pool maintenance

**Offline, inconclusive on current performance.** Kokiri favors a narrow transient-list experiment. Castle Town favors profiling patch entry resolution. Neither cost can be credited to segmented guest buffers.

| T-298 M2 replay samples | Kokiri | Castle Town |
|---|---:|---:|
| All replay samples including waits | 2135 | 1962 |
| All pool_gpu | 513 | 237 |
| Transient list filter +6088 | 64 | 0 |
| Transient list insertion +6156 | 264 | 6 |
| Patch entry resolution +6404 | 153 | 189 |
| Whole build entry resolution +3092 | 9 | 23 |
| Spare buffer patch take +6536 | 4 | 2 |
| Other pool_gpu | 19 | 17 |

The last six rows partition pool_gpu. One Town sample occurs outside encode_args. These offsets apply only to the UUID checked in [pool.py](pool.py), 084fd8fc0. The T-298 disassembly notes map the call sites. At +6088 the host loads the next ID from the transient list before its liveness tests. Sample perturbation and different builds rule out converting shares into current milliseconds. The stack alone cannot separate all sampler and texture activity. Transient views here are texture work.

## Current source and prior work

Local origin/main f8f3ba90f and T-350 50ce70ba9 share dm/gfx/nvn/nvn_mtl.m blob 4ae64548cd68ed72eb8eeefa81b90470b21eea73. Lines 21657–21698 still filter and reinsert every retained transient ID before resolving patch candidates. Of the 264 Kokiri insertion samples, 189 landed in ids_add and 62 in ids_push, leaving only 13 under allocation and copy helpers. Reusing allocation capacity alone misses most of this site.

T-305, parked by the user on December 8, already tried persistent membership, buffer reuse and candidate deduplication. See 71127afb4 and the pre-loop compaction correction 8632950bc. Its A/B was invalid and the one clean pair showed no win (12.66 to 13.16 ms replay). Leave it parked. Pass deferral was a separate switch. Preserve newer allocation rollback, texture buffer lead updates and sparse notes.

## Narrow candidate

Keep pre-loop liveness filtering exact. When the snapshot list is known unique, non-overflowed, non-stale and all entries survive, borrow it unchanged. Delay building a new list until the first transient insertion. At that point seed a temporary list from the prevalidated IDs without rechecking liveness after pool_entry side effects. Fall back to existing construction whenever uniqueness is uncertain, especially after pool_seen_scan directly pushes IDs at line 21249. Preserve order, overflow fallback, submission tracking and the old snapshot on patch allocation failure. Do not skip or reorder pool_entry calls. Only the insertion site is directly targeted. The model tests list results only, with no Metal or host validation.

## Measurement gate

mtl_pool_stats at 21350 and hle_nvn.c at 2934 report whole builds, patched and kept tables, stale and pool changes, spare replay and copies. At the T-301 interval ending frame 2400 Kokiri logged 37.19 patched and 119.80 kept per frame versus 14.46 and 50.16 in Town. Even a kept table runs list maintenance. The 0.067 and 0.033 ms figures time spare acquisition and replay only. Entries written into a spare do not measure candidate resolves.

Count nonempty all-live unique lists with zero additions and their total retained IDs before implementing. Separate list CPU, entry CPU, fallback frequency, candidate IDs versus changes, and comparable texture versus sampler counts. If the path rarely qualifies, stop. Verify exact list order and output before any paired timing. Keep Town as control. No jobs scheduled.

Run `python3 -B pool.py ~/Games/OOT/0400486024DEC000-work` to reproduce [results](results.txt), including 20,000 seeded model comparisons and the 8192-ID boundary.
