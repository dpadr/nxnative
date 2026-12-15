# T-349 guest memory layout on the M2

**Keep separate ranges for the first prototype.** The M2 reported a
9,093.125 MiB per-buffer limit. A flat mapping preserving every observed
OoT buffer address would exceed it in all five scenes. The first GPU use
of a [1 GiB test mapping](../README.md) brought the entire mapping into
residency. Large gaps also cost memory even when the span fits.

## OoT frame 2400

The T-191sc2 pass dumps record constant and storage buffer bindings at
every stage. Merge overlapping and repeated ranges by address within
each frame, then round out to 16 KiB pages. All sizes below are MiB.

| Scene | Bound bytes | Pages covered | Span including gaps | Largest pass by pages | Hot fragment keys |
|---|---:|---:|---:|---:|---:|
| Kokiri | 78.68 | 84.58 | 9710.55 | 56.55 | 12 |
| Castle Town | 71.11 | 75.77 | 10079.30 | 49.56 | 10 |
| Zora | 71.27 | 74.80 | 9556.28 | 49.36 | 13 |
| Dodongo | 22.01 | 24.14 | 9586.86 | 17.38 | 7 |
| House | 75.06 | 77.97 | 9712.44 | 56.55 | 8 |

These are declared extents. Some pages may never be read. Textures,
vertex/index streams, raw pointer targets and other frames in flight
can add memory. Virtual aliases can name the same physical storage.
This analysis cannot determine peak simultaneous GPU residency.

### Hot fragment storage

18 of the 21 OoT hot fragment keys appear across these captures. In each
scene the matching draws reuse five distinct storage ranges. They total
15.78 MiB, or 15.86 MiB of pages, spanning 3323.56 MiB. Bridging just
the smallest gap to use four ranges would require 25.94–26.03 MiB.
Five separate page-aligned spans avoid that extra allocation.

Compute bindings marked writable overlap 10.19 MiB of these ranges in
every scene. This establishes possible aliasing. The logs cannot tell which
bytes were written. Preserve the same backing for compute and fragment
accesses and retain synchronization. The packed replay tests use snapshots
and cannot validate cross-pass coherence or include repacking costs.

For the first test, reuse the five live spans and measure whether the same
addresses, offsets and lifetimes persist across frames. Check actual
compute writes against later reads before considering any copied layout.
The host already allocates chunks on demand for large pools. Compare with
the existing path, including its lookup sizes and residency lifetime.

### Independent pool check

The archived lkg2400 NVNCAP v1 contains 37 submit lists, each with 4562
registered pool entries covering 3807.81 MiB of pages. Their address span
is 11963.97 MiB. This is a separate capture with its own addresses and
includes idle storage. Never add it to the binding totals above.

## Other games

Pragmata's historical host log includes a virtual mapping end of 1024 MiB
and up to 926 mapping runs. Neither number gives physical occupancy.
T-349's already queued Pragmata pass dump supplies another input once its
pass-times.tsv is present. Cyberpunk's log identifies a 2816 MiB chunked
pool. No matching per-binding dump or scripted gameplay route was found
for Cyberpunk. The T-301 command logs lack the binding extents needed here.
Whole-process RSS and device allocations overlap and must not be added.
The available logs do not justify a contiguous-buffer budget for either title.

## Reproduce

Run from this folder on macOS with the local T-349 inventory. The second
argument is optional. The script only decodes metadata from the capture.
The two user-library logs rotate, so their endpoint summaries may change.

```sh
python3 -m unittest test_layout
python3 layout.py ~/Games/OOT/0400486024DEC000-work /Volumes/2TB/oot-air-archive/capture/lkg2400.nvncap
```

[Recorded results](results.txt) include per-key coverage. The best4 and
best16 columns subtract the largest three or fifteen page gaps from the
span. These are mathematical minima for up to that many intervals if the
intervening bytes could all be mapped. The grid columns round each binding
to a fixed aligned cell size and count each cell once. Neither model
simulates the host allocator or establishes that any gap is safe to wrap.
