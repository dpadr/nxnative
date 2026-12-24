# Profile Generalization & Architecture Ideas

Working notes on how single-game ceiling discoveries might generalize beyond one title. **Nothing here is committed to `nxnative` yet** — we capture hypotheses as we measure real games so the eventual abstraction is driven by evidence, not speculation.

## 1. Engine-Group Profiles (Minimal Per-Game Keying)

Games built on the same engine typically share:
- **Shader families & uber-shader structure:** identical lighting-loop skeletons, material unpacks, denominator guards, and post-process/compute passes (e.g. Nintendo's `agl` + `Model.Product` across Zelda/first-party titles).
- **Frame-graph structure:** predictable G-buffer/forward/shadow/bloom pass ordering, depth prepass patterns, and occlusion-query usage.
- **Command-stream idioms:** identical UBO/ring-buffer update patterns, pool/descriptor layouts, and synchronization barriers.

**Hypothesis:** An **engine profile** can encode the structural rules (precision-narrowing taint policies, known read-only descriptor/pool patterns, pass-merge rules, query/barrier policies), while a **per-game overlay** supplies only thin keys (hotset shader IDs/fingerprints, specific RT formats or pass signatures, build-specific guards) — potentially capturing 90%+ of the single-game ceiling with minimal per-game maintenance.

## 2. Automated Profile Synthesis (Profile-Guided / Auto-Profiling)

Instead of hand-authoring per-game rules, an offline analyzer could ingest a game's existing toolkit artifacts and emit an optimal profile automatically:

### 2A. Passdump-Guided Observed-Usage Shader Specialization
Today the translator compiles every shader in a vacuum for **worst-case theoretical usage** (`texture2d<float>`, `float4` outputs, all 24 varying lanes, all 40 uber-shader branches, defensive sparse/border/bounds guards). An intermediary **passdump-guided optimizer** can infer **actual observed usage** per shader/pass across 2–3 captures and safely collapse shaders automatically:
- **Observed texture & RT formats:** Rewrite non-depth `UNORM8`/`ASTC`/`BC`/`RG11B10Float`/`FP16` slots to `texture2d<half>` (halving texture-return GPRs right at the fetch) and `[[color(0)]]` outputs to `half4` when the bound RT is `RG11B10Float`/`RGBA8Unorm`.
- **Observed PS↔VS pairings:** Intersect VS outputs with the union of paired PS inputs to strip dead varying lanes and pack TBDR Parameter Buffer traffic (`96 B → ≤48 B/vtx`).
- **Observed depth/blend/HSR state:** Prove early-Z / HSR eligibility (`dt=1, dw=0, blend=off`) and drop unused alpha-test/blend paths.
- **Observed CB invariants with safe fallback:** Fold engine/pass-constant CB flags (eliminating dead branches & unused texture taps); at PSO-bind time, dispatch the specialized variant when the live format/VS/flag signature matches, and fall back to the general shader if an unseen draw ever deviates — guaranteeing **100% safety** even from partial passdump coverage.

### 2B. Full-Pipeline Inputs & Synthesized Outputs
1. **Inputs (already produced by `nxnative-toolkit`):**
   - `shaderstats` / `sm86` / `census` / `fsbench` AGX stats (register cliffs, spill, live-across-loop pressure, denominator/taint structure)
   - `passdump-census` + `frame-capture` + `frame-eff` (pass DAG, RT load/store traffic, RAW/WAR edges, split reasons, barrier counts, occlusion-query behavior)
   - `cpu_census` / replay samples (replay-thread hot loops, command-stream bottlenecks)
2. **Candidate synthesized outputs:**
   - **Shader precision/rewrite recipe:** automatic hotset selection (top-N keys covering 80–90% of GPU busy) + static FP32 taint analysis + offline `fsbench` AGX-cliff and PSNR/spike verification → emits a verified per-game `half_want` / rewrite manifest.
   - **Frame & command-stream plan:** static/trace analysis of the frame DAG to identify safe pass merges, `DontCare` attachments, static-pool fast paths, or eventually a **specialized command-stream translator** that lowers recurring engine command patterns directly to compact Metal 4 encoding.

## 3. The Frame Compiler Hypothesis *(Architectural Note)*

Even after stacking all current Replay/host optimizations (`T-475` `02_stack`), OoT Castle Town's replay thread still spends **`20.76 ms/f`** (`@sub_cpu_ms`, above the `16.7 ms` 60 fps budget — and worse under sustained M2 Air thermal throttling).

If incremental per-op replay optimization cannot push `@sub_cpu_ms` well below `16.7 ms`, the architectural implication is a **frame compiler** (or compiled frame-graph / command-stream lowering):
- Instead of re-interpreting thousands of NVN commands, hazard checks, descriptor lookups, and ObjC/Metal encoder state transitions from scratch every frame, analyze/recognize the recurring frame structure (pass graph, static draw/descriptor templates, barrier schedule, attachment lifetimes) and **compile** it into a specialized, minimal-overhead Metal 4 encoding plan (or reusable indirect/encoded templates updated only by per-frame dynamic deltas: uniforms, matrices, instance counts, visibility).
- **Why per-engine / per-game profiles make this tractable:** A general frame compiler for arbitrary unknown NVN streams is a massive project, whereas an engine-aware frame compiler (e.g. for `agl`'s predictable pass/pool/UBO structure) only has to recognize and lower a small set of recurring patterns.
- **Trigger to build:** Defer until Milestone 1 (shader ceiling) + Milestone 2 (replay-thread floor) confirm the exact gap between incremental replay and `16.7 ms`.

## 4. Open Questions (To Answer After Milestone 1 & 2)

- **Replay-thread ceiling:** On a thermally throttled M2 Air, how low can incremental replay + frame optimizations push CPU/submit time on OoT? If the floor is still > `16.7 ms`, what minimal command-stream/frame rewrite breaks through it?
- **Visual safety gate:** Offline `fsbench` uses synthetic textures/lights; what lightweight in-game frame-diff / dHash / specular-spike gate is sufficient to validate precision-relaxed profiles automatically?
- **Update resilience:** How stable are shader fingerprints (structural/IR hashes vs raw keys) and frame-graph signatures across game patches?
