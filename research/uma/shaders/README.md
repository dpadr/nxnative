# UMA-5 and UMA-6 pilot on Apple M2

Keep the raw address lookup experiment separate from packing already bound
buffers. Only the former reduced temporary registers in this sample.

| Shader | Change | Temporary registers | Spilled bytes | Instructions |
|---|---|---:|---:|---:|
| Cyberpunk 2077 ac98a7118f294869 | Replace raw lookup with a bounded span | 16 → 12 | 32 → 0 | 186 → 46 |
| Pragmata e585afe0f1015ab3 | Replace raw lookup with a bounded span | 40 → 24 | 32 → 0 | 420 → 228 |
| OoT 1e4d2630d24846d0 | Pack four read-only storage buffers | 128 → 128 | 288 → 288 | 4513 → 4526 |

These are fsbench compiler counters. The 32-byte value may include a
baseline stack frame. It cannot establish register spill traffic.
Occupancy, stalls and in-game performance were not measured.

## Compute with controlled inputs

The kernel appears in 150 rows of the T-301 Cyberpunk dispatch log.
Each variant clears tiles in a 2048 × 256 float texture with 192 × 32
groups of 8 × 8 threads. Both read the same 256-byte tile array. The
original resolves a mapped address through an 8192-entry table. The
variant reads a compact allocation with a base and length header.
The descriptor count stays fixed. A CPU mask checks every output pixel,
including untouched tiles, before timing. This tests aligned valid reads
within a single allocation. It does not exercise virtual pools or holes.

| Original lookup | Original µs | Single µs | Median paired speedup |
|---|---:|---:|---:|
| Tag hit | 44.02 | 25.87 | 1.70× |
| Forced fallback | 78.10 | 21.63 | 3.61× |

[Four runs](compute.txt) each have two warmup pairs and 24 measured pairs
per lookup mode, alternating order. Columns give hit flag, pair number,
variant (0 original, 1 single), and GPU command time divided by 32
dispatches in microseconds. The table uses medians. Clocks were unlocked
and hit mode always ran first. Compare within pairs only. This controlled
distribution cannot predict the frequency of misses or frame-time gains.

## Fragment captures

The T-301 Pragmata live trace and hot list identify e585afe0 at 37 draws
per frame. The compiler model assumes aligned reads in one contiguous
readable span with a valid multiple-of-four length. The capture supplied
shader code and draw counts. I found no matching replay scene with the
underlying address table and pointee data. Output equivalence and timing
remain open. Obtain those inputs before using these numbers for integration.

T-279 frame 2400 replay scenes use captured buffers and fsbench rich fills.
The shared shader appears in 211 Kokiri draws and 32 town draws in the
bench summary. It has no raw lookup. B packs slots 9–12 into slot 9 with
fixed offsets and reserves the other descriptor positions as padding.
Removing the fields outright changed every pixel in the first Kokiri run.
That run was discarded. Retaining the byte layout restored bit-exact output.
A reads its first buffer from the same prefix and the others separately.
Both use the same scene, so this measures shader access only and excludes
host packing costs and any binding savings.

All four pairs per location matched bit for bit. Median paired net GPU
time rose 1.39% in Kokiri and 0.86% in town. Small changes over four pairs
are inconclusive. [Raw fragment results](fragment.txt) list scene, pair,
order, A and B net milliseconds, then output comparison. These are full
screen benchmark draws, not game frames.

## Reproduction

Run from an empty directory under the game work folder. Keep generated
game files there. Put metal and metallib on PATH. Set TOOL to this folder,
FB to fsbench (measured with fsbench-t230p), ROOT to the T-310
agx-eval/base directory and FULL to the T-279 bench/full directory.
The scripts verify source digests. The original shader inputs and capture
paths must be available locally.

```sh
python3 "$TOOL/variants.py" "$ROOT"/cp2077/*/ac98a7118f294869_b.metal
"$FB" cstats pool.metallib
"$FB" cstats single.metallib
clang -O2 -fobjc-arc "$TOOL/bench.m" -framework Foundation -framework Metal -o bench
for i in 1 2 3 4; do ./bench || exit 1; done
python3 "$TOOL/scenes.py" "$FULL" "$ROOT"/pragmata/*/e585afe0f1015ab3_b.metal "$FB"
```

Prioritize a replay of a raw-address shader with real mappings. The
results support testing compact active spans and keeping a fallback for
other addresses. They give no reason to pack every OoT storage binding.
