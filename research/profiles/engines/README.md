# Engine Pattern Registry (Placeholder)

Pinboard for recurring **engine-level patterns** discovered during single-game ceiling studies. As we verify patterns on one title, we record them here under their engine family so future titles on the same engine can reuse or test them immediately.

## Template for New Engine Entries

- **Engine / Middleware:** name & known titles
- **Shader Patterns:** uber-shader structure, register-cliff causes, safe FP32 keep-sets vs FP16 narrow-sets, compute spill patterns
- **Frame Patterns:** pass-graph shape, shared depth/shadow merges, split triggers, occlusion-query passes, dead loads/stores
- **Command-Stream Patterns:** descriptor/pool update cadence, `SAMPLES_PASSED` / conditional-render idioms, barrier structure, replay-thread hotspots
- **Candidate Automation / Keying:** what can be detected structurally vs what needs per-game keying

---

## Nintendo `agl` / `Model.Product` *(OoT + cross-title corpus map: SR, DK, MKW, TotK)*

*Corpus titles (`T-476` Analyzer, 2026-12-23): **OoT** (`0400486024DEC000`), **Splatoon Raiders** (`0400380020056000`), **Donkey Kong Bananza** (`040074A01BF12000`), **Mario Kart World** (`0400C3F00006E000`), **TotK** (`0100F2C0115B6000`).*

- **Shader patterns (`374 / 1,028` = 36% of matched hot PS above `104r` across S2 `agl` titles):**
  - DK `70/194`, Splatoon Raiders `156/427`, Mario Kart World `130/328`, OoT `18/79`.
  - **Shared keys do NOT transfer:** only 13 hot keys are shared across titles (`10` DK/MKW, `3` OoT/SR) and all 13 are `4–20r`. Engine profiles must use **structural/IR rules** (detecting natural light loops with loop-carried RGB accumulators + many invariant scalars live across the backedge), not shader-key lists.
  - OoT main PS (`Model.Product.110`, 11 hot keys, `~6.2 ms/f`) share a ~1,300-line light loop with `precise::max(x, eps)` (`eps ∈ {1e-4, 1e-5, 1e-6}`). Offline `fsbench` confirmed `A1`/`A2` (`-10%` to `-26.5%`, `92–116 dB`, `0` spikes) and `A3` pushing toward `≤84r`.
  - Compute diverges by title: OoT CS raw-VA lookup incidence (`17.72%`) is much higher than DK (`0.49%`) and Raiders (`0.34%`) — avoid assuming a uniform `agl` VA path for compute.
- **Frame construction patterns (divergent pass-hoist vs split exposure across `agl`):**
  - **A-B-A pass hoisting (`P3`):** Strongest on OoT (`15` pairs / `210 MB/f`, `perf/rp-hoist-v3` merges `-12.15 passes/f` / `-161.5 MB/f`), moderate on Splatoon Raiders (`5` / `73 MB/f`, where scratch UBO reuse previously blocked `T-441`), minimal on DK (`1` / `17 MB/f`) and MKW (`1 MB/f` out of `1,752 MB/f` total traffic), and `0` in TotK cave.
  - **Same-target splits:** OoT has 4 host `pass_split_try` splits (~40 MB/f), though passdump-census notes an earlier OoT GPU regression when disabling splits globally — keep default and A/B per-scene.
  - Dead stores on OoT Castle Town are negligible (`1.75 MB/f`).
- **Command-stream & replay patterns (`encode_args` is the shared `agl` hotspot!):**
  - **`encode_args` leads replay CPU across OoT, Splatoon Raiders, and Mario Kart World** — making **binding-record / argument-encoding reuse** (keyed by layout, pool identity/generation, descriptor bytes, offsets, and resource lifetimes; invalidated on writes, rebinds, alias reuse, and partial UBO updates) the highest-leverage cross-title `agl` command-stream rule (and the natural entry point for an `agl`-aware **Frame Compiler**).
  - **DK diverges:** `8,827` draws/f with `other_draw_body` leading rather than `encode_args` — needs draw-dispatch throughput work rather than just binding reuse.
  - **Occlusion queries (OoT):** ~1,516 `SAMPLES_PASSED`/f driving ~407 conditional-render skips in Castle Town; naive `write 1` bypass (`VIS_CUT=1`) was confirmed a **net loss** in live Castle Town Q2 A/B (`+3.18 ms` GPU, `+8.07 Minst/f` CPU) from un-culling those draws. Depth-prepass draws (`pass 104096`) are real depth-writing meshes (`dt=1 dw=1`), not pure bbox proxies.
  - **OoT replay floor (`T-475` `02_stack`):** Stacking `T-467` + `T-468` + `T-456` + `T-457` + `T-460` cut `@sub_cpu_ms` `22.15 → 20.76 ms` (`-6.3%`), `@frame_ms` `44.52 → 41.14 ms` (`-3.38 ms`), and whole-process active CPU `-13.1%`; `FT_THROTTLE=1` cut `ft_hot_changed` `-78%`. `@sub_cpu_ms` remains `20.76 ms/f` (`> 16.7 ms`).
- **Held-out validation plan:** Prove rules on OoT first, then validate frozen `agl` structural rules held-out on **Splatoon Raiders** and **Donkey Kong Bananza**, followed by **Mario Kart World** and **TotK**.
