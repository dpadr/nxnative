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

1. **Inputs (already produced by `nxnative-toolkit`):**
   - `shaderstats` / `sm86` / `census` / `fsbench` AGX stats (register cliffs, spill, live-across-loop pressure, denominator/taint structure)
   - `passdump-census` + `frame-capture` + `frame-eff` (pass DAG, RT load/store traffic, RAW/WAR edges, split reasons, barrier counts, occlusion-query behavior)
   - `cpu_census` / replay samples (replay-thread hot loops, command-stream bottlenecks)
2. **Candidate synthesized outputs:**
   - **Shader precision/rewrite recipe:** automatic hotset selection (top-N keys covering 80–90% of GPU busy) + static FP32 taint analysis + offline `fsbench` AGX-cliff and PSNR/spike verification → emits a verified per-game `half_want` / rewrite manifest.
   - **Frame & command-stream plan:** static/trace analysis of the frame DAG to identify safe pass merges, `DontCare` attachments, static-pool fast paths, or eventually a **specialized command-stream translator** that lowers recurring engine command patterns directly to compact Metal 4 encoding.

## 3. Open Questions (To Answer After Milestone 1 & 2)

- **Replay-thread ceiling:** On a thermally throttled M2 Air, how low can incremental replay + frame optimizations push CPU/submit time on OoT? If the floor is still > `16.7 ms`, what minimal command-stream/frame rewrite breaks through it?
- **Visual safety gate:** Offline `fsbench` uses synthetic textures/lights; what lightweight in-game frame-diff / dHash / specular-spike gate is sufficient to validate precision-relaxed profiles automatically?
- **Update resilience:** How stable are shader fingerprints (structural/IR hashes vs raw keys) and frame-graph signatures across game patches?
