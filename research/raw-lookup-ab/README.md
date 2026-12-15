# raw-lookup-ab: did a cheaper raw-VA lookup make shaders cheaper? (T-350, closed)

The record of one experiment, kept for its method and so its numbers can be reproduced. It is not a maintained tool: the scripts carry the paths of the machines it ran on (the OoT work folder on the Air, `~/kit/t350` on the iMac).

**Question.** Shaders that read guest memory through raw virtual addresses call a lookup (`dmsh_raw_find`) at every access site. T-350 tried to make each site cheaper in the translator (`GlobalToStorage` / the raw path): bounds checks grouped per access group, a cheaper search, a small MRU cache of recent hits. Would that cut register spill and GPU time in the shaders that use it?

**Answer: no (falsified).** Even the variant with no MRU slots, which cut the lookup's instructions by 60 %, left the worst vertex shader (`b1f06157`) spilling 704 bytes instead of 720. The hot pixel shader (`5ad65c0e`) stayed flat in fsbench, and one variant made a compute shader (`510c344f`) 2.5 % slower. The spill comes from the lookup being a non-inlined call at all, not from its body, so only removing the call fixes it (T-349, unified memory addressing).

## How it was measured

```
 iMac:  main library ─┐                    ┌─► flat/<game>/main/<key>_b.*
        B3 library  ──┴─ flatten.py ───────┴─► flat/<game>/b3/<key>_b.*  + manifest.tsv (key, stage, same|diff)
                                                  │ copied to the Air
 Air:   compare.py (job.sh: as a quick queue job, no game started)
          1. Apple compiler stats per key and arm (fsbench stats / vstats / cstats / mstats): registers, spill, instructions
          2. pixel bit-exactness: B3 against main and an A/A copy, drawn with a real scene from a capture (fsbench run)
 iMac:  ledger.sh: layer-ledger rows for both arms over the T-348 capture (MSL / AIR / AGX change, SASS / IR / SPIR-V do not)
```

| File | What it does |
|---|---|
| `flatten.py` | On the iMac: for each game, the keys whose `_b.metallib` differs between the main and B3 libraries (plus a forced list), copied into one flat folder per arm, and `manifest.tsv` |
| `compare.py` | On the Air: compiler stats for every differing key in both arms, then pixel bit-exactness on OoT's scene keys; `stats.tsv` and `summary.txt` |
| `job.sh` | The queue wrapper for `compare.py` (paths of the OoT work folder) |
| `ledger.sh` | [layer-ledger](../layer-ledger/README.md) for both arms over the T-348 capture, OoT and PRAGMATA |

To reuse the method for another translator change, copy `flatten.py` and `compare.py` and replace the arm names and paths; the pieces they call ([fsbench](../fsbench/README.md), [layer-ledger](../layer-ledger/README.md)) are general.
