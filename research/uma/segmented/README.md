# T-349 segmented backing probe

Run `bash run.sh` on an idle Mac with Metal. Run `python3 analyze.py /path/to/samples.txt` on the file under the temporary directory printed by the script.

## What changes

The NVN host's gmem_map_gpu builds a whole-pool wrap for large pools and registers every pool in the residency set. The 16 MiB stride for ordinary large-pool lookups does not describe that raw path. This test compares a single 128 MiB no-copy buffer with eight 16 MiB no-copy buffers over the same pages. The segment creation order is permuted. The header records how often adjacent segments actually have discontinuous GPU addresses.

Both arms use one Metal pipeline, the same 64 KiB logical rows, two cached translations per thread, and the same five lookups from the [Kokiri audit](../kokiri/README.md). On a miss the kernel indexes a dense table. It omits the host's sorted search and handles only aligned, fully mapped reads within rows. Each thread reads a word, uses it to select another word, and loads three vectors. Every batch checks all four output words per thread against an independent CPU calculation. Only the final dispatch output in a batch is visible to the check.

- Local repeats each index eight times in the first segment.
- Striped reads the same index across eight segments in consecutive lanes.
- Random hashes the index and segment per lane.

Each segment uses at most its first 259 KiB. Both wrappers coexist and all pages are CPU initialized. This design isolates GPU read timing with warmed data. It cannot measure cold residency, total wired memory, CPU encoding cost, or gains from selectively mapping guest memory. Splitting into smaller buffers while registering all of them does not reduce the number of pages requested for residency.

## Measurement

Each pattern runs three warmup rounds and 18 measured rounds. All six orders of whole, segmented and a repeated whole control occur three times. Each measurement divides the command buffer GPU duration by the batch size (128 dispatches in the final source) of 65,536 threads. The paired change compares segmented time to the mean of the two controls in each round. Noise is the absolute difference between controls divided by their mean. Report medians across rounds. Smaller durations are better.

## Map capacity

Run `python3 "$TOOL/capacity.py" runs/t350c-kk-{A,B}/game.log runs/t191sc2-*/game.log` from the OoT work directory for [observed indices](capacity.txt). These are lower bounds from logged stores across different generations. The first table count is not a peak. T-350's host c0c465fae uses 8192 entries and gates whole-pool creation on addr_meets. The local nxnative checkout uses 4096 entries and constructs whole buffers for every large pool in gmem_map_gpu. Do not combine capacity assumptions across versions.

An illustrative 2432 MiB pool mapped as one row would need 152 rows at 16 MiB if split evenly. At 64 KiB it would need 38,912, exceeding either table even alone. The probe's logical rows are synthetic. Any integration must preserve mapping capacity, split access behavior, write tracking and residency through completion.

## Apple M2 result

Both jobs exited successfully. All 378 command buffers matched the CPU reference and all seven segment boundaries broke GPU address continuity in each run. Recompute with `python3 analyze.py m2-1.txt m2-2.txt`. The [pilot](m2-1.txt) used Batch=12. The [repeat](m2-2.txt) changed only Batch to 128.

| Pattern | Pilot change | Pilot A/A | Repeat change | Repeat A/A | Repeat faster than both controls |
|---|---:|---:|---:|---:|---:|
| Local | −0.77% | 2.35% | +0.21% | 1.84% | 4/18 |
| Striped | −1.70% | 11.67% | −1.23% | 4.76% | 5/18 |
| Random | +1.73% | 10.20% | −0.26% | 5.77% | 5/18 |

Every paired change was smaller than the corresponding control variation. This gives no evidence for segmenting solely to improve warmed GPU read time. It does not establish equivalence. Compare only within runs, since batch size materially changes absolute time. The next useful test is separate-process residency for a sparse working set, with identical logical addresses, active pages and output. Any host proposal would also need to establish how to identify the reachable pages before submission.
