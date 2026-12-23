# Full Game Diagnostic Profile (One-Stop Protocol)

A single end-to-end runbook for bringing any built Switch 1 / Switch 2 title into the central corpus ([research/corpus/](corpus/README.md)) across **Frame**, **Shaders**, **Replay / CPU**, **Q2 / Submission**, and **Memory / UMA**.

- **Part 1 (Fast Pass — minutes, one live capture):** Captures route, CPU, GPU/passes, memory, and shader hotset keys/location, then updates all fast corpora and `corpus.db`.
- **Part 2 (Optional Heavy Offline Pass — iMac / background):** Full-library MSL shader census and guest SM86/SM53 SASS decode.

---

## 1. Fast Pass: Live Gameplay Capture Bundle (One Run)

Capture **all** fast runtime diagnostics from a single representative **gameplay** scene (never menu-only or hub-only when gameplay is available):

### Mode & Environment Rules
- **Switch 1 (`0100*`)**: default **Docked (`DM_OPMODE=1`)** to expose real GPU/bandwidth limits.
- **Switch 2 (`0400*`)**: default **Handheld (`DM_OPMODE=0`)** for 16 GB OOM safety (add a separate Docked capture when investigating Docked GPU limits).
- **Clean Replay/Frame settings**:
  - `DM_NVN_ENC_THREAD=1`, `DM_NVN_SUB_MERGE=1`, `DM_PSO_PREPARE=1`, `DM_FPS_TARGET=60`, `DM_FPS_HOLD=off`, `DM_FRAMEGEN=0`, `DM_PRESENT_LINK=0`, `DM_DYNAMIC_RESOLUTION=0`.
  - **Do NOT set `DM_NVN_COUNT=1`** during a `sample.txt` run (it perturbs CPU/frame timing); use `DM_NVN_TSV=<out>/frames.tsv` with `DM_NVN_TSV_CALLS=0` instead.
  - Record host git SHA, `DMSH_CHAIN`, and active `DM_*` flags in `launch.txt`.

### Required Runtime Outputs

| Layer | Artifact(s) | Capture Method | What It Tells You |
|---|---|---|---|
| **Route & Starting Save** | `gameplay.keys`, `README.md`, `save_gameplay/` | `DM_REC=<out>/gameplay.keys` + copy starting save from `save-backups/* start` (or initial `save/`) + document scene/location in `README.md` | Deterministic unattended A/B replays & regressions |
| **Frame & GPU Timing** | `frames.tsv`, `gpustate.tsv`, `thermlog.tsv`, `game.log` | `DM_NVN_TSV` + `gpustate` (1 Hz) + `thermlog.py` (1 Hz) | `@frame_ms`, `@gpu_ms`, `@sub_cpu_ms`, `@sub_instr`, `@passes`, `@rt_load_mb`/`@rt_store_mb`, GPU MHz, P-states, and thermal throttling (`SLOWCLTM`) |
| **CPU Profile** | `sample.txt` | `/usr/bin/sample <pid> 15 1 -file <out>/sample.txt` during steady gameplay (**before** triggering `passdump 1`!) | Host/replay CPU hot spots (`nq_worker` vs `dm-encode` split, PSO lookup, UBO/barrier overhead) |
| **Render-Pass Graph** | `cb/` + `[pass]` lines in `game.log` | `DM_NVN_PASSDUMP_ALL=1`, `DM_NVN_CBDUMP=<out>/cb`, `echo 'passdump 1' >> <out>/ctl.txt` (after `sample.txt`) | Full per-pass RT load/store MB, pass splits, `RP_HOIST` / `RT_TEXU` / `RT_SUB_DEPTH` / `UNBIND_DEFER` / `DeadLoad` opportunities |
| **Memory Footprint & `restop`** | `game.log` memory lines + `restop` snapshot | Built-in `[nvn-mtl] memory up to frame ...` & `[nvn] on-screen ... footprint`, plus `echo 'restop' >> <out>/ctl.txt` | 16 GB OOM headroom, swap pressure, residency-set / pool bloat |
| **PSO Archive & Shader Hotset** | `pso_archive/`, `pso_record.tsv`, `pso_user.tsv`, hotset keys + scene location | `DM_PSO_ARCHIVE`, `DM_PSO_RECORD`, `DM_PSO_USER` (preserved on disk!) + extract top hot shader keys for the captured scene | Warm zero-compile A/Bs (`[PSO-CHECK:CLEAN]`) and per-scene hotset for `fsbench` / `shaderstats` / `sm86` |

*(Optional deeper GPU profiling after initial triage: Metal System Trace `.trace` via [frame-capture](frame-capture/README.md) for true GPU busy vs idle split, [frame-eff](frame-eff/README.md) for pass-close/barrier/residency overhead, and [fsbench](fsbench/README.md) for per-shader microbenchmarking.)*

### Fast Post-Capture Registration & Corpus Update
1. **Register passdump:**
   ```bash
   python3 <external>/testpacks/register_passdump.py \
     --title-id <title_id> --scene <scene> --src <out_dir> --copy \
     --notes "<mode, chain, scene summary>"
   ```
2. **Register route, starting save, and shader hotset into the testpack:**
   - Copy `gameplay.keys`, starting `save_<scene>/`, and `README.md` (exact location/scene/preconditions) into `testpacks/<title_id>/routes/`.
   - Register the scene's hotset shader keys (`pso_user.tsv` / hotset list + scene location) into `testpacks/<title_id>/` (and `catalog.db` when on 2TB).
   - Copy **only the sanitary text files** (`*.keys` + `README.md` — never `save_*` or shaders) into [research/routes/](routes/README.md)`<title_id>/`.
   - Write `testpacks/<title_id>/.t274/gameplay.ok` (`"<tag> <YYYY-MM-DD> <summary>"`).
3. **Refresh the fast corpora & central DB:**
   - Passdump census: `research/passdump-census/summarize.py` → updates `research/passdump-census/corpus/summary.{md,tsv}`
   - Memory census: `research/mem-census/mine_mem_census.py` → updates `research/mem-census/reports/`
   - CPU census: `research/cpu_census.py` → updates `research/corpus/reports/cpu_census.{md,json}`
   - Central DB & coverage matrix:
     ```bash
     python3 research/corpus/corpus.py render --library <external>/LIBRARY.md
     ```
   - Regenerate `LIBRARY.md` on 2TB via `library.py`.

---

## 2. Optional Heavy Offline Pass (Full Shader Corpus & SM86/SM53 Decode)

Run on the iMac or in the background when you want static cross-game shader coverage across every shader in the binary (not required for the fast CPU/GPU/pass/memory pass above):

| Artifact | Canonical Location | How It's Produced | What It Unlocks |
|---|---|---|---|
| **Unpacked build & split shaders** | `<external>/<game>/<id>_build/` + `testpacks/<id>/shaders/` | `scripts/build_ipa_from_nsp.py` + `shader_split.py` | Native `dmhost` execution, manual NVN/MSL inspection & `fsbench` |
| **Built Metal shader library** | `<game>/<id>_build/shader/cache/b-<chain>.img` | `dmsh_build.py` (at current `DMSH_CHAIN`) | Offline AGX compiler stats & MSL census |
| **MSL shader corpus** | `research/census/corpus/summary.{md,tsv}` | [research/census/](census/README.md) (`census_lib.py` + `summarize.py`) | Translator idiom reach, phi locals, FTZ flushes across all shaders |
| **Guest SASS (SM86/SM53) census** | `research/sm86/corpus/summary.{md,tsv}` | [research/sm86/](sm86/README.md) (`decode_sass.py` + `summarize.py`) | Guest register pressure, FP16, lmem, barrier, and AGX-vs-SASS ratios |

After updating either offline summary, re-run `python3 research/corpus/corpus.py render --library <external>/LIBRARY.md` to refresh `corpus.db` and [research/corpus/README.md](corpus/README.md).
