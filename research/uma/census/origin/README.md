# OoT dirty zeroes and shared texture storage

## Findings on the M2

In both [control trials](wire.txt), a CPU read left all 2,048 pages clean. A CPU zero store per page marked all 2,048 modified. Wrapping the mapping and committing the residency set left zero pages resident or modified. After submitting work against a separate buffer, all 2,048 pages of the unused 32 MiB mapping were resident and marked modified. Reading four bytes on the GPU or using write-combined caching produced the same counts. Thus a dirty zero page need not imply an explicit zero store. Disk allocation was still zero at the immediate check. These samples cannot predict later writeback.

Both 4,800-frame runs exited successfully with zero RED lines. Final heap scans in MiB from [the two traces](results.txt) follow.

| Dirty all-zero pages | Castle Town | Kokiri |
| --- | ---: | ---: |
| Resident | 471.30 | 482.00 |
| Also dirty and zero one scan earlier | 471.30 | 481.98 |
| Clean at first pool registration | 471.27 | 481.45 |
| In residency set with direct lookup | 222.31 | 221.95 |
| In residency set without direct lookup | 226.95 | 237.55 |
| Outside tracked pool entries | 22.03 | 22.50 |
| Heap stores by guest_zero, cumulative | 0 | 0 |

About 95% overlapped pools in the residency set in each scene. GPU submission is sufficient to produce this effect in isolation. The in-game overlap cannot identify individual writers. Prioritize tracing shader address reachability and actual GPU accesses in the 227–238 MiB without direct lookups before narrowing residency. Do not discard a live page based on a zero sample.

Both 4096² formats (NVN 0x34 and 0xa) resolved in the same load frame, 880 in Castle Town and 811 in Kokiri. The same-start, same-length descriptor pair remained visible. Metal depth format 252 appeared four and three times respectively. No 4096² color attachment zero was logged. The host excludes depth from its ordinary uncompressed color alias path (ua_kind_desc) and its multisample storage pair path (pair_shape). The observations leave shader and transfer lifetimes open. There is no demonstrated 64 MiB saving.

These probes use the original app shader library and a standalone Metal blit control. They are independent of the T-350 shader hypothesis.

## Which guest memory system ran?

The four [census](../README.md) runs and the follow-up here use DM_GUEST_FILE=1 on c0c465fae. Each census log reports 139 sparse files mapped shared. macOS manages page residency. The parked pager is absent from this build. The T-155c runs used for historical comparison explicitly report DM_GUEST_PAGER on, anonymous guest memory and an override of DM_GUEST_FILE. Their cold-page percentages describe a different configuration. Neither set of runs is a controlled comparison between those systems.

## Method

From the OoT work root, use the shared runner with the same inputs as the census. Queue zsh build.sh as a build, then zsh measure.sh ct and zsh measure.sh kk as runs. These reuse scratch paths if already present. Use fresh paths when changing the probe. Queue zsh wire.sh separately for the small synthetic control. In the shell below TOOL points at this directory.

```sh
python3 -B "$TOOL/read.py" runs/t349census-{ct,kk}-origin
```

- [Instrumentation](instrument.py) modifies a scratch archive. At the first observed nonvirtual NVN pool registration covering each heap page, it samples MINCORE_MODIFIED before the host adds that pool. Clean means this flag was clear. Earlier writes could have been flushed. A 16 KiB page can include a partial pool or a later reuse. The first observation follows the heap address across reuse.
- During guest-file scans it records the original page status before the existing pread zero check. The previous column means the same address was dirty and zero at both scans. Intermediate contents are unknown. The counter for guest_zero sums heap stores by this specific host routine in 4 KiB units.
- Under the pool mutex it marks pages intersecting g_pools ranges, preferring resident entries with a recorded non-texture lookup over resident entries without one. A lookup may be historical. Absent includes unwrapped parts of large pools. A queued shader address map can refer to a buffer without a direct lookup. Membership, dirty flags and contents are sampled at different instants. The [matrix](results.txt) crosses current pool class (rows) with first registration status (columns).
- The 4096² probe records texture resolver calls by NVN format and pass starts by Metal format for depth and color attachment zero. It logs the first eight and every hundredth occurrence per category. Counts of eight can represent eight through 99. It does not trace every shader read, compute image store, copy or cached binding. The descriptor check independently compares starts and extents. A format count may include other objects of that shape.
- The [control](wire.m) uses fresh sparse 32 MiB shared file mappings. CPU controls touch one byte per page. Queue controls attach the Metal buffer to the residency set and submit a blit targeting a separate four-byte buffer. Only read4 includes a copy from the test mapping. The other GPU submissions fill the separate buffer, leaving the test buffer unreferenced by commands. No writes to the test buffer are encoded. The WC variant uses write-combined CPU caching. Disk allocation is a snapshot with no forced flush.
