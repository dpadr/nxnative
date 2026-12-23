# T-349 single-buffer heap feasibility

## Can one buffer cover the main heap?

OoT reports a 6.20 GiB SetHeapSize request rounded to two decimal places, inside an 8 GiB reservation. The M2 test uses 6354 MiB, rounded up from the upper edge of the reported interval. The anonymous mapping is writable throughout. This isolates the device limit and residency cost of the heap alone. There are no game assets, shaders, textures or guest-file mappings in the Metal test.

Run `bash run.sh` on an idle Mac. It checks normal memory pressure and estimates whether wired, anonymous and compressor usage leave room for the buffer and a further 2 GiB before first use. This coarse check does not guarantee absence of paging. A single queue-attached residency set holds one shared no-copy buffer. Each of 126 completed dispatches toggles 16 CPU-initialized words, including the last word below and first word above every GiB boundary. The CPU checks every result. Active samples run with 20 ms pauses. The process reports mincore residency of the mapping separately from the system-wide wire count. The first command timing includes submission and blocking for completion.

## Which guest addresses fit?

Run from the OoT work directory with TOOL set to this folder. The reader uses the [residency study](../residency/README.md) parser. It checks both 6343 and 6354 MiB cutoffs to cover rounding uncertainty.

```sh
python3 "$TOOL/heap_ranges.py" runs/t191sc2-{kokiri,town,zora,dodongo,house}
python3 "$TOOL/budget.py" runs/t191sc2-{kokiri,town,zora,dodongo,house} runs/t350c-kk-{A,B} runs/t163p1
```

[Frame 2400 coverage](coverage.txt), rounded to 16 KiB pages and deduplicated. Columns for MiB include constant, storage and logged vertex buffer extents. The final column counts unique heap extents reaching past a 4 GiB offset from heap base.

| Scene | Heap MiB | Alias MiB | Groups entirely in heap | Mixed groups | Beyond 4 GiB |
|---|---:|---:|---:|---:|---:|
| Kokiri | 82.72 | 63.73 | 79 | 32 | 283 |
| Castle Town | 73.30 | 116.45 | 87 | 45 | 202 |
| Zora | 72.27 | 27.39 | 69 | 33 | 215 |
| Dodongo | 25.64 | 34.22 | 74 | 13 | 211 |
| House | 78.05 | 16.61 | 73 | 27 | 147 |

The alias interval in Castle Town spans 3378 MiB after rounding endpoints outward to MiB. The logs also name raw store rows outside the heap in four runs. Those rows are reported across each run, separately from frame 2400. A row hit does not imply the entire row was written. Extents and group counts do not measure dynamic shader reads. Raw read targets, textures and index streams remain unresolved.

One no-copy buffer could only cover accessible, contiguous backing. Separate handling remains necessary for alias mappings, shrinking heaps and inaccessible pages. Keep the logical bounds of each mapping for raw accesses even when the backing is contiguous. A byte offset needs more than 32 bits. The test does not validate the translator, access rights, sparse updates or in-flight buffer lifetime.

## M2 result and decision

[One standalone run](m2.txt) on the 16 GiB M2 passed 2,016 CPU checks. The device reported a maximum buffer length of 9,534,832,640 bytes. CPU initialization dirtied 14 pages (0.219 MiB). Committing the set left the resident mapping at that size. The first GPU submission through completion took 159.918 ms and brought all 6354 MiB into RAM. All six active observations remained at 6354 MiB. System wired memory rose from 2036.6 MiB before the test to 8320.5–8400.8 MiB during activity. Pressure remained normal in this isolated process. The final sample follows unmapping, so the mapping counter there is zero by construction. System wiring returned to 2004.9 MiB.

[Historical memory budgets](budget.txt) show 1453–2143 MiB peak sampled guest residency across the five T-191sc2 scenes. Even using the entire guest class as a comparison, the single active wrap was 4211–4901 MiB larger. The file-backed T-350 Kokiri captures give smaller gaps of 2041 and 2598 MiB. These are differences between separate measurements, not predictions of incremental RAM or FPS. The guest class includes other mappings, and file backing, compression and host allocations vary between builds.

Historical Castle Town texture copies accounted for about 1.0–1.7 GiB in the [separate host census](../residency/zero.md). Eliminating every copy would still leave a large gap against T-191sc2. The [zero-page measurements](../residency/zero.md) cannot simply be subtracted, since even untouched pages became resident under this wrap.

Keep selective residency for memory-constrained systems. The M2 can address the main heap with one buffer, but a blanket wrap eliminates demand residency for that heap during active use. Before any adoption, require matched in-game memory, frame pacing, pressure and image checks with real guest backing. A future experiment should isolate contiguous address arithmetic from the cost of making backing resident and preserve fallback for addresses outside verified live ranges.
