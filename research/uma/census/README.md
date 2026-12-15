# OoT memory and texture census

## Findings

The [flat buffer experiment](../flat/README.md) wired 6,354 MiB at first GPU use. OoT requested a 6.20 GiB heap. The historical roughly 10 GiB figure was Metal allocation accounting, a different quantity. Retain selective GPU mapping. These scenes show substantial room for guest pages to leave RAM while Metal resources stay allocated.

Each row below comes from the [direct probe](direct-pages.txt) in a second pair of runs. Sizes in MiB. The last two columns are subsets of guest resident. Modified and BC/ASTC can overlap.

| Scene | Frame marker | Metal uploads allocated | Guest pages | Guest resident | Modified resident | BC/ASTC resident |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Castle Town | 1513 | 827.4 | 692.0 | 283.8 | 9.1 | 280.0 |
| Castle Town | 2863 | 828.1 | 692.5 | 246.3 | 9.1 | 242.5 |
| Castle Town | 4355 | 829.9 | 693.8 | 193.8 | 9.1 | 189.9 |
| Kokiri | 1501 | 801.4 | 687.2 | 362.6 | 120.5 | 325.5 |
| Kokiri | 2853 | 804.8 | 690.2 | 254.7 | 57.8 | 217.5 |
| Kokiri | 4351 | 838.6 | 719.8 | 99.6 | 57.8 | 62.5 |

Late guest residency was 28% and 14% of the page spans. The query had no unknown pages. The host pool overlap stayed at 1 and 49.7 MiB. It misses resident pages outside those pools. Neither measurement proves that the Metal bytes are simultaneously in RAM, that both encodings are identical, or that reclaiming a guest page reduces footprint. These runs saw swap activity. The fall in residency is an observation without a controlled cause. See [diagnostic counters](direct-report.txt), [timeline](direct-timeline.txt) and [descriptor bounds](direct-overlap.txt). Median diagnostic footprints were 3,794 and 3,758 MiB. All four runs finished with zero RED lines.

A narrower candidate is the [4096×4096 pair](pairs.txt) in all six baseline snapshots. Metal formats 252 and 55 shared a guest start with allocations of 64.5 and 64 MiB. Check write and read lifetimes, depth versus color usage and synchronization across transitions before considering reuse. The smaller allocation is a possible target, with no savings demonstrated. For guest pages, repeat the direct probe on a traversal with scans disabled and record subsequent use before changing eviction.

## Baseline on the 16 GB M2

Two still scenes at 4,800 frames each, on the same c0c465fae host. All sizes below are MiB. The [timeline](timeline.txt) gives medians over approximately frames 1,500–4,700. The last VM walk, dirty scan and texture request occur at different times. See the [aggregate readings](baseline.txt).

| Measurement | Castle Town | Kokiri |
| --- | ---: | ---: |
| Process physical footprint, median | 3,807 | 3,690 |
| Graphics ledger, median | 2,428.5 | 2,365 |
| Internal, median | 493 | 437 |
| Compressed, median | 881 | 884 |
| Metal allocations, median | 4,543.5 | 4,541 |
| Guest resident, last VM walk | 3,024 | 3,996 |
| Dirty guest file, last scan | 1,457 | 1,502 |
| All-zero portion of dirty pages | 469 | 480 |
| Uploaded base textures, Metal allocation at last request | 840.9 | 833.0 |
| Corresponding merged guest ranges | 697.4 | 710.5 |
| Overlap with host pools marked resident | 1.0 | 49.7 |

About 32% of late dirty guest bytes were zero in each scene. Applying this percentage to the entire heap or Metal allocation would use the wrong denominator. A zero-filled page can still be resident and required by the game. The much larger historical Metal total and earlier zero-page counts came from different configurations.

The [descriptor cross-check](overlap.txt) found 1,525 and 1,733 MiB of registered texture spans in the 2,432 MiB pool. A short buffer access trace alone cannot establish that this pool is unused. Registered spans also cannot establish current demand.

## Direct page probe

The diagnostic build applies [instrument.py](instrument.py) to a scratch archive of the same commit. It calls mincore on the union of ordinary guest ranges associated with uploaded roots, rounded outward to 16 KiB pages. The physical row denotes this address class. Its resident column counts MINCORE_INCORE, which [Apple's XNU implementation](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/kern/kern_mman.c) derives from page presence. Modified is a subset of resident. Failed calls are unknown. Each category is merged independently. The compressed row refers to BC and ASTC texture formats, unrelated to macOS memory compression. The astc5 row selects NVN 0x7b only. The query reads page status without fetching texture contents. The separate guest-file scans and other rendering activity may affect cache residency.

## How to reproduce

The diagnostic runs use an existing Mac app at host c0c465fae, its own shader library and a clone of the warmed T-347 A archive. The [runner script](capture.sh) uses local paths for the OoT work folder, game, archive, saves and queue harness. It requires the specific assets on the Air. A preflight uses `DRY=1 zsh capture.sh ct` or `kk`. The second positional argument selects a fresh run suffix. Run through rq.sh on the run lane. The original save and warm archive are kept separate from each run. The script requests handheld 1440×810, 60 fps cap, MetalFX, guest files, fixed resolution, no frame generation. These are diagnostic runs. The scans themselves take time and make the results unsuitable for comparing frame times.

From the OoT work root, set TOOL to this directory and run

```sh
python3 -B "$TOOL/report.py" runs/t155c-census-{castle,kokiri} runs/t349census-{ct,kk}-1
python3 -B "$TOOL/timeline.py" runs/t349census-{ct,kk}-1
python3 -B "$TOOL/overlap.py" runs/t349census-{ct,kk}-1
(cd "$TOOL" && python3 -B -m unittest test_readers)
```

For direct measurements, queue build.sh on the build lane and then measure.sh ct and measure.sh kk on the run lane, each via zsh. The first measurement clones and signs a scratch Mac app. These scripts reuse the local build and clone if present. Start from fresh output paths when changing the instrumentation. Run pages.py, report.py, timeline.py and overlap.py separately with runs/t349census-{ct,kk}-pages as inputs.

## What was measured

- The host samples process physical footprint, graphics ledger, internal memory, compressed memory and Metal allocations roughly once per second. The per-class VM walk runs every 30 iterations and cached class values repeat between walks. Guest triples are virtual, resident and charged MiB. Guest file pages can be resident without being charged to the footprint. Neither Metal allocation nor guest residency should be added to process footprint.
- The guest-file scanner checks dirty pages using pread every 30 seconds, including BSS on this build. It reports all-zero pages by region. It cannot identify a writer or establish reclaimability. The [earlier zero-page report](../residency/zero.md) used another build and no separate BSS count.
- At three frame thresholds the controller issues restop, then texlist for all 11 NVN targets. The recorded frame is the last complete timing marker before requesting the snapshot. These counters are close in time, not an atomic snapshot. The timing marker and memstat have independent process-relative clocks.
- The host census reads texture origin metadata. It counts base textures, charges a shared placement heap once and assigns no extra Metal bytes to a buffer-backed texture. Its double-held category combines packaged uploads and textures initialized from guest bytes. It merges guest ranges and counts intersections with pools marked resident under the pool lock. The log calls this wired. It is a host membership estimate, not a per-page OS measurement. Sparse virtual ranges do not contribute to that wired count. Physical aliases with different guest addresses may remain. Contents may have changed since upload.
- The independent descriptor list includes registered views and can include retired entries, GPU-only targets and multiple interpretations of one address. Its merged storage ranges cover descriptors, not necessarily the double-held subset. The repeated range comparison is exact on address and length, without assuming stable identity or contents. A 90-second VM region dump can bound residency for covered pages of those repeated ranges. Region sizes and resident counts truncate to MiB. The bounds allow up to one MiB minus a page of uncertainty per field and omit unreported tails and small regions. The dump is not synchronized to any texture list.

## Earlier guest pager evidence

T-155c used age probes in another host configuration. Across all ten-second samples starting at 120 seconds, including transitions, median eligible cold pools were 2,897 MiB at Castle Town and 3,231.5 MiB at Kokiri. Median percentages of sampled cold pages in memory were 1% and 0% (integer reports). Castle Town later touched as much as 318 MiB of long-cold eligible pools in one window. This undermines both counting all cold bytes as recoverable RAM and assuming cold data will never be reused.

See the [dirty zero and texture follow-up](origin/README.md) for the M2 control and pool history. The T-155c runs explicitly enabled the parked pager. All four census runs here used guest files.
