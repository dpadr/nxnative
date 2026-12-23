# Full Game Diagnostic Profile (One-Stop Protocol)

A self-contained, single-Mac runbook for bringing any built Switch 1 / Switch 2 title into the central corpus ([research/corpus/](corpus/README.md)) so its **CPU**, **GPU / render-pass**, **memory**, and **shader** hotspots are immediately visible and shareable.

- **Step 1 (Fast Pass — minutes, one live capture):** Capture route, CPU, GPU/passes, memory, and shader hotset keys/location on your Mac, then update the fast corpora.
- **Step 2 (Optional Offline Pass — on your Mac when ready):** Full-library MSL shader census and guest SM86/SM53 SASS decode.
- **Step 3 (Submit to the Corpus):** Regenerate `research/corpus/README.md` and submit only the sanitary text summaries + `.keys` route.

---

## 1. Fast Pass: Live Gameplay Capture Bundle (One Run)

Capture **all** fast runtime diagnostics from a single representative **gameplay** scene (avoid menu-only or hub-only captures when gameplay is available):

### Mode & Environment Rules
- **Switch 1 (`0100*`)**: default **Docked (`DM_OPMODE=1`)** to expose real GPU/bandwidth limits.
- **Switch 2 (`0400*`)**: default **Handheld (`DM_OPMODE=0`)** for 16 GB memory safety (add a separate Docked capture when investigating Docked GPU limits).
- **Clean Replay/Frame settings**:
  - `DM_NVN_ENC_THREAD=1`, `DM_NVN_SUB_MERGE=1`, `DM_PSO_PREPARE=1`, `DM_FPS_TARGET=60`, `DM_FPS_HOLD=off`, `DM_FRAMEGEN=0`, `DM_PRESENT_LINK=0`, `DM_DYNAMIC_RESOLUTION=0`.
  - **Do NOT set `DM_NVN_COUNT=1`** during a `sample.txt` run (it perturbs CPU/frame timing); use `DM_NVN_TSV=<out>/frames.tsv` with `DM_NVN_TSV_CALLS=0` instead.
  - Record host git SHA, `DMSH_CHAIN`, and active `DM_*` flags in `<out>/launch.txt`.

### Required Runtime Outputs

| Layer | Artifact(s) | Capture Method | What It Tells You |
|---|---|---|---|
| **Route & Starting Save** | `gameplay.keys`, `README.md`, `save_gameplay/` | `DM_REC=<out>/gameplay.keys` + copy starting save from before the run + document scene/location in `README.md` | Deterministic unattended A/B replays & regressions |
| **Frame & GPU Timing** | `frames.tsv`, `gpustate.tsv`, `thermlog.tsv`, `game.log` | `DM_NVN_TSV` + `gpustate` (1 Hz) + `thermlog.py` (1 Hz) | `@frame_ms`, `@gpu_ms`, `@sub_cpu_ms`, `@sub_instr`, `@passes`, `@rt_load_mb`/`@rt_store_mb`, GPU MHz, P-states, thermal throttling |
| **CPU Profile** | `sample.txt` | `/usr/bin/sample <pid> 15 1 -file <out>/sample.txt` during steady gameplay (**before** triggering `passdump 1`!) | Host/replay CPU hotspots (`nq_worker` vs `dm-encode` split, PSO lookup, UBO/barrier overhead) |
| **Render-Pass Graph** | `cb/` + `[pass]` lines in `game.log` | `DM_NVN_PASSDUMP_ALL=1`, `DM_NVN_CBDUMP=<out>/cb`, `echo 'passdump 1' >> <out>/ctl.txt` (after `sample.txt`) | Per-pass RT load/store MB, pass splits, `RP_HOIST` / `RT_TEXU` / `RT_SUB_DEPTH` / `UNBIND_DEFER` / `DeadLoad` opportunities |
| **Memory Footprint & `restop`** | `game.log` memory lines + `restop` snapshot | Built-in `[nvn-mtl] memory up to frame ...` & `[nvn] on-screen ... footprint`, plus `echo 'restop' >> <out>/ctl.txt` | Memory headroom, swap pressure, residency-set / pool bloat |
| **PSO Archive & Shader Hotset** | `pso_archive/`, `pso_record.tsv`, `pso_user.tsv`, hotset keys + scene location | `DM_PSO_ARCHIVE`, `DM_PSO_RECORD`, `DM_PSO_USER` + record the top hot shader keys and scene/location for the captured run | Warm zero-compile A/Bs (`[PSO-CHECK:CLEAN]`) and per-scene hotset for `fsbench` / `shaderstats` / `sm86` |

*(Optional deeper GPU profiling after initial triage: Metal System Trace `.trace` via [frame-capture](frame-capture/README.md) for GPU busy vs idle split, [frame-eff](frame-eff/README.md) for pass-close/barrier/residency overhead, and [fsbench](fsbench/README.md) for per-shader microbenchmarking.)*

### Update the Fast Corpora
1. **Add the sanitary route** (`*.keys` + `README.md` describing the location/scene/save preconditions — **never** `save_*` or game assets) into [research/routes/](routes/README.md)`<title_id>/`.
2. **Keep the non-sanitary capture artifacts local** in your game work/testpack folder (`save_<scene>/`, `cb/`, `pso_archive/`, `pso_user.tsv` hotset keys + scene location).
3. **Run the fast corpus miners:**
   - Passdump census: [research/passdump-census/](passdump-census/README.md) → updates `research/passdump-census/corpus/summary.{md,tsv}`
   - Memory census: [research/mem-census/](mem-census/README.md) → updates `research/mem-census/reports/`
   - CPU census: [research/cpu_census.py](cpu_census.py) → updates `research/corpus/reports/cpu_census.{md,json}`

---

## 2. Optional Offline Pass (Full Shader Corpus & SM86/SM53 Decode)

Run locally on your machine whenever you want static cross-game coverage across every shader in the binary (not required for Step 1):

| Layer | Output in Toolkit | Tool | What It Unlocks |
|---|---|---|---|
| **MSL shader corpus** | `research/census/corpus/summary.{md,tsv}` | [research/census/](census/README.md) (`census_lib.py` + `summarize.py`) | Translator idiom reach, phi locals, FTZ flushes across all shaders in a built `b-<chain>.img` |
| **Guest SASS (SM86/SM53) census** | `research/sm86/corpus/summary.{md,tsv}` | [research/sm86/](sm86/README.md) (`decode_sass.py` + `summarize.py`) | Guest register pressure, FP16, lmem, barrier, and AGX-vs-SASS ratios from split shader packages |

---

## 3. Rebuild the Central Corpus & Submit

1. **Rebuild `corpus.db` and `research/corpus/README.md`:**
   ```bash
   python3 research/corpus/corpus.py render
   ```
   *(If you maintain a local game inventory `LIBRARY.md`, pass `--library <path/to/LIBRARY.md>` to also diff against your local builds.)*
2. **Inspect your game's unified profile & remaining gaps:**
   ```bash
   python3 research/corpus/corpus.py game <title_id>
   python3 research/corpus/corpus.py gaps
   ```
3. **Submit only sanitary files** (updated `summary.{md,tsv}`, `reports/`, `research/routes/<title_id>/{*.keys,README.md}`, and regenerated `research/corpus/README.md`). Never commit ROMs, shaders, `save_*` files, `.trace` captures, or `corpus.db`.
