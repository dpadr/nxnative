# Engine Pattern Registry (Placeholder)

Pinboard for recurring **engine-level patterns** discovered during single-game ceiling studies. As we verify patterns on one title, we record them here under their engine family so future titles on the same engine can reuse or test them immediately.

## Template for New Engine Entries

- **Engine / Middleware:** name & known titles
- **Shader Patterns:** uber-shader structure, register-cliff causes, safe FP32 keep-sets vs FP16 narrow-sets, compute spill patterns
- **Frame Patterns:** pass-graph shape, shared depth/shadow merges, split triggers, occlusion-query passes, dead loads/stores
- **Command-Stream Patterns:** descriptor/pool update cadence, `SAMPLES_PASSED` / conditional-render idioms, barrier structure, replay-thread hotspots
- **Candidate Automation / Keying:** what can be detected structurally vs what needs per-game keying

---

## Nintendo `agl` / `Model.Product` *(initial notes from OoT `0400486024DEC000`)*

*Candidate sibling titles to check later: TotK, BotW, other EPD/Nintendo `agl` titles.*

- **Shader patterns (preliminary, `T-476` Milestone 1):**
  - Main surface pixel shaders (`Model.Product.110`, ~11 hot keys in Castle Town) share a ~1,300-line `do { } while (true)` light loop with 56–81 loop-invariant floats live across the loop plus 6–12 RGB light accumulators.
  - Denominator guards use `precise::max(x, eps)` with `eps ∈ {1e-4, 1e-5, 1e-6}` feeding `1.0 / x` and `rsqrt(x)`.
  - First offline AGX gate (`20261223-204215`) confirmed broad FP32-taint-guarded `half` narrowing crosses M2 AGX register cliffs (`f14f0f88` `104r → 84r`, `774e5025` `112r → 88r` `-14.0%`, `f2ea38de` `128r → 96r`, `c7727299` `128r → 100r` `-20.5%`, `b41a4c84` `128r → 100r`). NaN/spike guards on `c7727299` still need refinement.
- **Frame patterns (preliminary, `T-476` Lever 2 scout):**
  - `perf/rp-hoist-v3` merges the 14 independent shadow/light A-B-A pairs (`-12.15 passes/f`, `-161.5 MB/f`).
  - Remaining same-target main-RT splits include `pass_split_try` (`DM_NVN_PASS_SPLIT=0` removes 4 splits, 3 on `1440x810`, ~40 MB/f, worth A/B).
  - Dead stores on OoT Castle Town are negligible (`1.75 MB/f`).
- **Command-stream patterns (preliminary, `T-476` + Replay `T-475`):**
  - Heavy `SAMPLES_PASSED` query volume (~1,516/f) driving ~407 conditional-render skips in Castle Town; naive `write 1` bypass (`VIS_CUT=1`) was confirmed a **net loss** in live Castle Town Q2 A/B (`+3.18 ms` GPU, `+8.07 Minst/f` CPU) from un-culling those draws.
  - Depth-prepass draws wrapped in queries (`pass 104096` / rel 36) are real depth-writing meshes (`dt=1 dw=1`), not pure bbox proxies.
  - Replay host stack (`T-475` `02_stack`: `T-467` + `T-468` + `T-456` + `T-457` + `T-460`) cut Castle Town `@sub_cpu_ms` `22.15 → 20.76 ms` (`-6.3%`), `@frame_ms` `44.52 → 41.14 ms` (`-3.38 ms`), and whole-process active CPU `-13.1%`; `FT_THROTTLE=1` cut `ft_hot_changed` `-78%`. Notably, `@sub_cpu_ms` remains `20.76 ms/f` (`> 16.7 ms`), establishing the current replay-thread wall for Milestone 2.
