# T-349 after T-350 — Kokiri raw reads

Keep the two-entry register cache as the control. Test a contiguous segment on a miss with the original row bounds and fallback. Compare with the same cache over existing backing. A larger backing allocation alone does not merge logical rows.

Run `python3 "$TOOL/audit.py"` from the OoT work root with TOOL set to this directory. Optional run folders replace the three historical counter inputs. [Results](results.txt) include the four pinned source checks. The historical counters predate T-350 and measure stages of entire passes. They cannot attribute the A/B regression to a shader or establish a cache hit rate.

## Compute 510c344f

Main lines 1194–1386 select a pointer from storage based on the sign of an index. In the ordinary non-wrapping case, for pointer P and index I the record starts at S = P + 64 I + 2080. The five lookups in order are

1. A word at S + 48 giving V.
2. A dependent word at P + 32 + 4 (V & 65535).
3. Three 16-byte groups at S + 32, S + 16 and S.

The last three and the first word occupy 52 bytes. All five precede both loops (6192 and 6199). No repeated pool search inside those loops explains the slowdown. A candidate can check the full 52-byte interval once, retain the dependent read separately and preserve original handling on a split. Verify arithmetic including the translated 32-bit shifts, carries, alignment, invalid reads and split accesses before considering a translator change.

For an initially empty two-entry FIFO, aligned 16-byte starts, fully mapped equal rows and independent uniform low 16 bits of V, the sweep gives 3.002 hits of five at 4 KiB and 3.754 at 512 KiB. At most three distinct rows are needed. For 4 KiB rows just 3 of 256 start residues split the record. This model varies logical row size. It assumes no holes or wrapping and counts first probes only. T-191sc2's constant dumps do not supply the two pointed-to storage payloads and live raw map needed to measure the distribution. The next capture should record actual row indices and hits for these five sites, including splits, separately from timing.

## Fragment 5ad65c0e

Main lines 1505–4291 divide 106 map call sites between two mutually exclusive branches. Each has 32 scalar, 19 vector and two grouped probes, at most 53 per lane before secondary searches. Neither loop encloses these probes. Divergent lanes may execute both paths. Counting just calls to dmsh_raw_base misses 102 sites.

In T-301-42 Kokiri the pass with this fragment key averaged 0.060, 1.006 and 0.106 ms/frame in stages a, b and f. Stage b had a duration-weighted ALU limiter of 28.88 and buffer read limiter of 0.87. Compute c for 510c344f averaged 1.844 ms/frame with 14.55 and 4.11 respectively. The denominator includes every observed frame. These baseline limiter readings alone do not establish dependent-load latency. Compare per-stage deltas with the matched T-350 captures before attributing the regression.
