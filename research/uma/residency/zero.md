# How much of the roughly 10 GiB is data?

There are three different quantities here. The older Castle Town captures give two useful breakdowns. They cannot give an exact all-zero percentage of the entire Metal allocation.

## Guest file scan

Run `python3 "$TOOL/zero.py" runs/t163p1/game.log` from the OoT work directory to reproduce the [12 scans](zero.txt) from T-163. The host (cut9s.1, 48d55cfd) reported a 6.20 GiB heap inside an 8 GiB region. Its guest files were sparse and unlinked when opened. No complete contents survived for a retrospective scan.

| Castle Town sample | Dirty guest MiB | All-zero MiB | Other dirty MiB | Zero fraction |
|---|---:|---:|---:|---:|
| Initial scan | 3398 | 914 | 2484 | 26.9% |
| Median of scans 2–11 | 2490 | 724.5 | 1767.5 | 29.1% |
| Late load | 3888 | 736 | 3152 | 18.9% |

The middle ten scans exclude the initial and late load. Medians are by column, with the percentage calculated per scan. Within the heap alone the median dirty and zero counts were 1031.5 and 724.5 MiB. The alias region supplied most of the remaining dirty pages. For example, the scan after frame 15900 had 719 MiB of zero pages among 1032 MiB dirty heap, 1454 MiB dirty alias and 5 MiB dirty stack. The preceding GPU allocation report was 9606 MiB.

The scanner in dm/host/hle_svc.c counted MINCORE_MODIFIED pages by region and used pread to check each entire page for zeros. The log reports rounded MiB. Other dirty pages include any short or failed reads, which the scanner did not separately count. One nonzero word is sufficient to classify an entire page as other. The scan was concurrent, excluded clean pages and did not record individual page identities or writers. It cannot distinguish host clearing from game clearing. Repeated counts do not prove the same pages stayed zero.

## Metal accounting

The historical T-158 Castle census (mc2 at frame 3000) reported 9870 MiB allocated. Its residency breakdown included 2527 MiB of shared buffers over guest pages, 2477 MiB of heaps, 1360 MiB of textures and 279 MiB of private buffers. About 3.2 GiB fell outside the set, including overlapping wrappers and command objects. The process footprint was 5128 MiB at that point. A second census (T-172 hc1) estimated about 3.5 GiB of guest wrappers within its 9.6 GiB Metal allocation. Wrappers reuse guest storage but can cause it to become wired. Neither census inspected private texture contents.

These builds and runs differ. Subtracting the 724.5 MiB from the Metal total would mix unrelated counters. Similarly the roughly 10 GiB binding span in the [layout study](../layout/README.md) includes gaps between addresses.

## Measurement needed before reclaim

At matched frame boundaries count unique backing pages once, resolving aliases and overlapping wrappers. Split untouched holes, allocated zero pages, pages containing data and unreadable pages, separately for clean and dirty memory. Cross-tabulate Metal membership, pending submissions and reuse after area transitions. Measure host-owned textures and heaps separately. Zero contents alone do not authorize eviction or hole punching. The largest useful number is the stable zero population outside pending GPU and CPU accesses with a safe mechanism for detecting reuse.
