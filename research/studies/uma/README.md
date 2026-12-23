# Standalone guest memory probe (UMA-1 through UMA-4)

From the repository root on macOS with Xcode and access to Metal, run

```sh
make -C research/studies/uma -k A B C
```

Use a single target to isolate one case. Plain make only builds.
Each case runs in its own process and exits nonzero on failure, including
a rejected wrap. The -k flag lets C run if B fails.

## First run

Apple M2, 16 GiB unified memory, macOS 27.0 (26A428), 16 KiB pages.
Metal reported maxBufferLength of 9,534,832,640 bytes.

| Case | Reserved | Writable and touched | RSS increase after allocation | Shared no-copy wrap | Visibility |
| --- | ---: | ---: | ---: | --- | --- |
| A | 1 MiB | 1 MiB | 1 MiB | accepted | 32/32 |
| B | 256 MiB | 1 MiB | 1 MiB | returned nil | no dispatch |
| C | 256 MiB | 256 MiB | 256 MiB | accepted | 32/32 |

Each allocation starts as an anonymous PROT_NONE mapping. The probe makes
the prefix writable and touches each page once. Pages can still be evicted.
The Metal request covers the entire reservation. All sampled system pressure
levels were 1. RSS rose by another 16 KiB immediately after each successful
wrap. Later samples include shader compilation and queue setup.

Each round writes eight CPU words spanning the start, a page boundary and
the end of the writable prefix. The GPU inverts them in shared storage.
The CPU checks each result after waitUntilCompleted. No shader index
addresses the protected tail.

Case B rules out this protected-tail layout on the tested configuration.
It leaves open whether a fully writable, demand-paged mapping would remain
sparsely resident when wrapped. Measure that next, then repeat under game
load before drawing conclusions about guest-scale memory or shader speed.

## UMA-4 — First GPU use and residency

On the same M2, both runs made a 1 GiB anonymous reservation fully
readable and writable, touched only its first 1 MiB on the CPU and
dispatched the same shader against eight words in that prefix.

| Metal buffer length | After wrap | After encoding | First completion | After 32 rounds and 2 s | Visibility |
|---|---:|---:|---:|---:|---:|
| D, whole 1 GiB | 1 MiB | 1 MiB | 1024 MiB | 1024 MiB | 32/32 |
| S, first 1 MiB | 1 MiB | 1 MiB | 1 MiB | 1 MiB | 32/32 |

Values are resident bytes across the entire reservation from mincore.
[Raw M2 results](m2-residency.txt) include process RSS, physical footprint
and system counters. During D, system wired pages rose by 65,699 between
encoding and first completion (16 KiB pages), then fell back while the
mapping stayed resident. System counters include other activity and can
be cached. Process footprint alone missed the increase.

Reproduce on macOS with enough free memory for the full range.

```sh
make -C research/studies/uma
research/studies/uma/build/probe S 1
research/studies/uma/build/probe D 1
```

The size argument is GiB (1, 2, 4, 6 or 8). The probe checks initial
pressure, which cannot guarantee sufficient headroom. D can consume the
entire requested size on first use. Runs above 1 GiB were deferred because
the observed free memory was below 2 GiB and residency reached 100%.

For this workload, budget for the full bound range at submission.
Test compact contiguous allocations or separately wrapped active ranges
before considering a whole guest address space. S covers one active
segment only. Multiple segments, game load, virtual pools and shader
performance remain untested.

## Raw-VA lookup body vs call overhead (T-350, closed)

T-350 tested whether a cheaper raw-VA lookup body (`dmsh_raw_find` with grouped bounds checks, a simpler search, or an MRU cache) cuts register spill and GPU time. **Falsified:** even a 60% smaller lookup body left the worst vertex shader (`b1f06157`) spilling 704 B instead of 720 B, while hot pixel shader `5ad65c0e` stayed flat and compute shader `510c344f` regressed 2.5%. The non-inlined call itself drives the spill, not the lookup body — motivating direct UMA addressing (T-349).

## Five-shader benchmark suite

Historical Apple GPU compiler counters below come from the OoT work notes T-326 (paired vertex bounds test) and T-348 (shader ledger). Search counts follow T-350's static per-base analysis. These are build-specific reference points. They do not measure per-shader occupancy or dynamic searches per frame.

| Game | Stage | Shader key | Raw searches | Registers | Spill bytes | Purpose |
|---|---|---|---:|---:|---:|---|
| OoT | Vertex | `b1f06157308e3b22` | 69 | 128 | 736 | Register pressure and raw lookups. Pair with pixel shader `5684f5e658eda176`. |
| OoT | Compute | `77e64b1d8200eac3` | 69 | 128 | 912 | Raw lookups plus storage buffer accesses. |
| OoT | Pixel | `1e4d2630d24846d0` | 0 | 128 | 272 | Negative control for raw lookup. Check sparse specialization separately. |
| Pragmata | Pixel | `8e182922f004db85` | 34 | 128 | 32 | Grouped raw loads with many member accesses. |
| Pragmata | Pixel | `4936095844d04532` | 34 | 128 | 32 | Second grouped-load case with a different instruction count. |

See the [segmented backing benchmark](segmented/README.md) for M2 no-copy gather timings with fixed lookup and cache behavior.

See the [selective residency tests](residency/README.md) and [Castle Town zero-page measurements](residency/zero.md) for the difference between Metal allocation, wired memory and guest data.

See the [single-buffer heap test](flat/README.md) for 6.20 GiB addressing, residency and alias coverage.

See the [performance-first flat UMA spec and Mac pilot](performance/README.md) and [Kokiri direct UMA findings](performance/findings.md) for the decision criteria and Mac gameplay/compiler measurements.
