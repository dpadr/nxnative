# T-349 incremental shader benefit, 2026-12-14

The cleanest test already queued is **D/C in the OoT stack replay**. C eliminates the sparse fallback on verified dense inputs, D adds packed storage. Compare paired duration changes against E/A noise per scene after validation. D/A also credits the dense specialization already available on current main. These are replay letters. The proposed integrated host test separately labels its optimized baseline B.

## Coverage

Grouped the 114 distinct keys in the OoT work folder's `t349/inventory.tsv` by game and presence of a call to `dmsh_raw_find` using the definition in `t349/sweep.py:112–139`. This tests presence in generated source. It gives no dynamic search frequency or GPU weight.

| Input set | Raw helper present | Absent | Interpretation |
| --- | ---: | ---: | --- |
| OoT fragment | 0 | 21 | 18 keys have replay data across 23 key/scene pairs. These isolate packed storage on dense inputs. |
| Pragmata | 49 | 3 | Includes 8e182922 and 49360958 as raw candidates, 10e0a286 as a nonraw control. |
| Cyberpunk | 25 | 16 | The controlled tile kernel exercises helper variants. Whole-shader comparisons are compiler models. |

**Gap.** The OoT T-350 targets 77e64b1d (compute) and b1f06157 (vertex) are absent. Each has 69 searches in the T-350 analysis. Prioritize b1f06157 for a separate matched vertex test in Town and Kokiri. The T-326 census found 770 of 802 raw OoT vertex shaders with the same 69-site count. Pin the translation chain before comparing, since older sources can differ for the same key. Avoid extrapolating the fragment results to these stages.

## What segmentation could still save

* **T-350 B3, proposed.** Removes two register cache slots and probes the 2 MiB hint inline. A fitting hint still needs an entry read, containment check and address translation. Collisions and ambiguous chunks still need a fallback. A predictable segment index and offset could avoid the hint-to-entry dependency and fallback for fully covered, directly mapped ranges. If the same index can point to existing host chunks, test that table on the current layout first. Only gains that require changing backing ranges count toward segmentation. Preserve holes, cross-boundary accesses, writable aliases, zero reads, dropped writes and write logging. A faster search does little for already coalesced members. For example, 8e182922 has 28 searches plus 266 members across 10 groups. Replacing the lookup alone leaves member checks.
* **T-351.** Main uses FC 219 for dense bindings. The older OoT replay simulates this by checking dense descriptors and disabling its sparse helper. Its packed variant uses literal offsets into a preassembled blob, which excludes assembly costs and runtime offset loads. Mixed sparse pages still require exact mapping semantics. 10e0a286 also lacks sparse helpers per T-351.
* **T-352, parked.** All five quad candidates (ecf0b0a9, 2ae3de25, 980ba615, fabce160, a3ba2e76) are raw-positive Pragmata keys. Quad exchange addresses a different operation. Hold its setting fixed in both arms if later verified. Shared registers and scheduling can affect the combined timing.

The queued raw model substitutes a single contiguous span inside the lookup helper. It leaves the caller path in place and does not implement B3 or a segmented host. For the next comparison, use verified B3 or the fastest correct current variant, then test direct indexing on existing chunks, then change backing layout only where needed. Record lookup misses and ambiguous ranges alongside matched GPU time. No live performance conclusion follows from the inventory.

## Evidence

* nxnative local origin/main f8f3ba90f, `dm/gfx/nvn/nvn_mtl.m:12622,18691,22513–22559` and `dm/gfx/tests/test_dmsh_raw_last.py:95–108`.
* OoT work folder, `t349/stack/stack.py:42–111,122–154,201–224`, `notes/.specs/T-350-raw-lookup-{per-base,cost}.md`, `notes/T-348-ledger-20261213.md`, `notes/T-348-shuffles-analyzer-20261213.md`, `notes/T-326-raw-census.md:29,52`, and ctx_query tasks T-349 through T-352.
