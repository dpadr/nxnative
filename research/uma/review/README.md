# T-349 phased review

## Phase 1 — Existing evidence

**Prioritize Pragmata.** Compare the frequent shader b13ce6e71c5713e0
(25 historical draws/frame, 128 temporary registers, 48 spill bytes)
with a3ba2e76dfe13139 (131 draws, 48 registers, 32 bytes), and the
expensive but infrequent ecf0b0a94fc6bfe3 and a97066b9b7a8942a
(one draw each, 864 and 816 bytes). Draw counts alone cannot rank GPU cost.

All 52 T-337 fragment libraries matched their T-323 base binaries byte
for byte. Only two translated sources matched the legacy T-310 sweep.
24 keys changed their raw address helper call counts, including the
pilot e585afe0. Both queued scripts now use b-97977ce15a1e in the actual
T-337 bundle. The [manifest](audit.tsv) ties the compiler inputs to that
bundle. Its historical pass names and frequencies come from T-301,
a different capture. Calls are static source occurrences.

### Pressure and cheaper alternatives

- [Source and compiler comparison](pressure.txt) shows 49/52 keys with
  raw lookup, of which 15 reported over 32 spill bytes. One shader with
  no raw lookup, 10e0a286, also exceeded that threshold. All 16 reported
  128 temporary registers. A 32-byte value can reflect a stack frame.
- Among raw shaders, the groups above and at or below 32 spill bytes
  had the same median of two lookup call sites. The higher group had
  larger guest programs (2240 vs 1116 median instructions) and more
  guest registers (96 vs 64). These are associations. The decoder left
  1625 of 86856 guest operations unclassified. No live range, dynamic
  spill traffic or occupancy measurement is implied.
- [Historical comparison](comparison.txt) covers the T-323 experiments.
  T-326 coalesced same-base accesses with different dynamic offsets.
  It reduced summed instruction counts by 11166 across 52 keys, reduced
  spill bytes on none, and raised them on one. The two largest spill
  counts were unchanged. Do not infer current UMA performance from the
  historical arm called stack. It combined different translator changes.
- First compare guarded single-range lookup with the existing path.
  If register allocation stays unchanged, examine values live across
  address resolution at the call site. Try shortening those lifetimes
  before changing backing storage. Preserve bounds, unmapped behavior,
  write permissions and cache invalidation. Compare identical inputs
  and require matching output before collecting performance evidence.

### OoT address cache

In five T-191sc2 frames, 3695 of 3711 hot fragment storage records
repeated the immediately preceding range for that register. In the
[offline model](cache.txt), four scenes have no hot range collisions in
the checkout's page hash. In House, five ranges map to four slots. When
feeding all recorded constant and storage bindings the model counted
13 hot misses there and none elsewhere. T-337's second, wider index
avoided those modeled misses. Columns after each model name are last,
wide, page, recent and miss counts.

The model checks exact address and length equality, assumes one ordered
stream and omits generation changes, unrelated lookups and actual pool
coverage. The host caches containing spans and skips some argument work.
Pass dumping itself changes reuse. These are sensitivity checks, not
runtime hit rates. Prioritize measuring generation invalidations and
exclusive time in address resolution before adding a cache. Keep the
[compute overlap](../layout/README.md) in mind.

## Phase 2 — Read queued results

Run from this directory on the Air.

```sh
work=~/Games/OOT/0400486024DEC000-work
python3 -B -m unittest test_analyze
python3 -B analyze.py "$work"
```

The analyzer returns 2 while inputs are pending, 1 on failed or excluded
measurements and 0 for a complete readout. It checks stored source hashes,
function constants, baseline counters, arm identities, pixel comparisons
and timings. In-game constants at submission were 216=1,218=1,219=1.
The older OoT sources lack FC 219. The dense arm models its effect on
frames with zero sparse descriptors. Arm A is the reference, B packed,
C dense, D combined and E a duplicate reference. Negative percentages
mean shorter GPU duration. Compare D/C with E/A noise and inspect all
pairs before interpreting a small change. The controlled tile kernel
uses synthetic inputs. Compiler counters alone cannot establish runtime
speed. Count a shared Pragmata encoder once and retain all shader keys.

## Phase 3 — Decide on further experiments

Require a verified GPU improvement in a representative replay, acceptable
memory cost and tests for writable aliases before integration. If a pass
contains multiple shaders, obtain per-draw evidence before assigning a
gain to one shader. The next CPU test should isolate address resolution
and resource binding from texture and sampler work in Kokiri and town.

To reproduce the offline inputs, run audit.py, pressure.py, compare.py and
cache.py individually with the same work root argument. They read the
local T-349 inventory, T-315 decoder, historical worktrees and captures,
and the mounted 2TB drive. They print reports without extracting assets.

## Individual comparison on the M2, 2026-12-14

[Verified output](individual-results.txt) from 20261213-195606-codex-t349-uma. Exit 0, failures 0, no exclusions. Function constants 216=1,218=1,219=1. The analyzer returned 2 because the stacked and Pragmata pass jobs were outstanding. All five analyzer tests passed.

- **OoT packed storage.** All 23 scene/key replays (18 fragment shaders) passed bit-exact comparison. Median of the 23 paired duration changes was +0.16% (slower), with 17 within ±1%. Range −1.63% to +3.23%. Key 185d371b slowed by 3.19% in Kokiri and 3.23% in Town. Four measured pairs per scene, no repeat-baseline arm here. Check D/C against E/A in the stacked job. This excludes packing costs and does not test the raw vertex or compute path.
- **Controlled tile kernel.** For two raw helper forms, single-range access ran 1.70× and 1.68× as fast on hint hits and 3.51× as fast for both on fallback. The kernel uses controlled inputs. This does not measure whole-game speed or the incremental gain over T-350 B3.
- **Compiler-only single-range model.** All 49 Pragmata and 25 Cyberpunk shaders had fewer instructions (median reductions 148 and 130). Spill bytes were unchanged on 70 of 74. Pragmata a97066b9 fell from 848 to 624 bytes and 47,962 to 45,581 instructions at 128 registers. Prioritize it for replay if the pass is hot. Pragmata 8e182922, 49360958 and c907e79c each gained 16 spill bytes. The model assumes one valid range. It has no whole-shader runtime or correctness result on these games.

## Stacked job 20261213-200418-codex-t349-stack

**Exit 1, partial results.** [Per-scene results and exclusions](stack-results.txt). The analyzer now reports failed diff rows when a replay stops before writing verified.json. All six analyzer tests pass. It still exits 1 for this failed job.

- Kokiri 35a02875e7820e9a passed the validation-layer round. The first ordinary timed round differed at 303 of 1,166,400 pixels (295 beyond 1/512 relative, max relative 0.596). Saved RGBA32F images match byte for byte within A/B/E and within C/D. The only source change A→C and B→D was replacing the sparse address helper with zero. Rechecked c27 bytes 256–511 are zero. The mismatch tracks dense specialization. The lower-level cause is unresolved. Prior T-269 results concern a different variant and do not prove this cause. Exclude the scene. Repeating the same job would not repair the discrepancy.
- 22 of 23 key/scene pairs (17 distinct fragment shaders) passed all comparisons. Across these, median paired duration fell 48.35% for dense alone versus original and 46.67% for dense plus packing versus original. These old T-279 sources predate FC 219. Current main already specializes the common dense path, so do not credit those gains to segmentation.
- Incremental packing D/C **increased** median duration 0.85%. 18 of 22 were slower. Twelve slowdowns and one speedup exceeded their respective maximum absolute E/A repeat differences. This is a descriptive noise check with four pairs per scene. For 185d371b D/C was +1.66% in Kokiri and +1.71% in Town. No broad benefit from packing on dense inputs.
- The two controlled tile forms achieved 1.67× on hits and 3.50–3.52× on fallback. All 91 compiler comparisons completed. Instruction count fell on 49/50 Pragmata and 8/41 Cyberpunk models. These are controlled or compiler-only results. Neither measures whole-game timing.

A targeted diagnostic would compare original and dense output at the differing pixels using instrumented storage reads and intermediate values. Preserve strict bit-exact checks. No production change or full-suite retry is justified by this result.

## Pragmata frame 4200, job 20261213-200821-codex-t349-prag-f4200

Exit 0. The route reached frame 4500. The 1920×1080 screenshot shows gameplay with the Thrusters tutorial. Reconstructed all five candidate rows from game.log and matched pass-times.tsv exactly. [Verified hot keys](pragmata-f4200.txt) exclude the missing-fragment marker from unique shader counts. This correction changes two counts only. Seven analyzer tests pass. Aggregate exit 1 remains due to the earlier Kokiri mismatch.

| Pass | Draws | Unique fragment keys | Encoder ms |
|---|---:|---:|---:|
| 239847 | 102 | 5 | 0.3140 |
| 239848 | 256 | 27 | 14.0258 |
| 239849 | 286 | 13 | 1.0694 |
| 239851 | 14 | 12 | 11.3997 |

47 of 52 hot keys occurred in timed passes. Pass 239870 had three draw records for 10e0a286 and 3738b06c but no matching GPU duration. Three other keys were absent (c7158934, 56bcea24, b9a987ba). No missing timing was treated as zero.

Prioritize a matched replay of 640×360 pass 239851. It contains one draw each for a97066b9 and 49360958 and two for 8e182922. The single-range compiler model reduced a97066b9 spill by 224 B. This one shared encoder measurement cannot isolate fragment cost or establish any speedup. Compare against B3 with identical inputs and verify images before judging timing.

The run logged float blend clamp semantics, one 161.1 ms residency commit and unsupported texture atomics for compute key 26166d37. Their effect on the captured frame is unknown. No new pipeline lines were reported. The screenshot alone cannot establish rendering correctness.
