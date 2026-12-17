# Ocarina of Time on the M2 Air: dashboard

**Last updated: 11/13 23:20** · Architecture: [OoT](oot-render-architecture.md), [SR](sr-render-architecture.md)

| Disk free | Thermal | Swap |
|---|---|---|
| ~37 GB (34 old apps deleted 11-13) | fair | ~2.4 GB |

## Blockers (the user, 11-13: all work focuses on these until cleared)

**2026-11-15: both pass on cut9** (`OoT cut9-5074ae99.app` = main 0def324d + #2715 #2574 #2573 #2640 #2635 #2545, `DM_RES_CB=1` via env.txt). Awaiting the user's greenlight.

| # | Blocker | cut9 result | State |
|---|---|---|---|
| 1 | Kernel-submit stall / cap 30 doesn't hold | long run, 25 min at cap 30 past the load: fps 29.9, p50 33.3 / p95 34.4 ms, **0 stall episodes**, 0.1 % of frames > 50 ms, 99.3 % on screen 30–37 ms (Clove T-001 PASS) | passed, close at the greenlight |
| 2 | Main's slowdown (#2213, #2751) | gate 1 at cap 60: **0 / 44 slow windows** in both runs, p50 25.7 / 27.5 ms (old main ~10 %, ~32 ms; main + #2715 alone 28.4 ms) | passed, close at the greenlight |

Root causes: the launch-wide residency state (#2715 fixes it) and 356a7132's exact HMMA in OoT's upscaler networks (MetalFX covers them since #1459). Details: notes/FINDINGS.md, notes/main-slowdown-report-2026-11-14.md.

## LKG

What to expect, handheld:

| Render scale | 3D scene | Frame p50 | fps |
|---|---|---|---|
| full (dynamic off) | 1440x810 | ~29.5 ms cool; **35–40 ms hot** (CPU 1.7–2.0 GHz, sustained play) | ~34 cool / ~25–29 hot |
| 0.75 | 1098x618 | 29–30 ms | ~34 (locked 30 at the 30 cap) |
| dynamic on | 854x480 floor | ~26 ms | ~38 |

Docked full size is 1536x864 at ~40 ms (~25 fps).

**Known issues:**
- **LKG = cut7 (promoted by the user 11/11 ~11:00):** cut6 + #1929 + main #1846 / HMMA B / 2x2 gather / plain-load pool marks + #1930 + #1824 + #2024 + #2255 (+#1953); chain bf6035002b98. Matched-scene gate vs cut6: main pass −3.1 ms standing / −2.6 walking, frame p50 ≈ −1.7 to −2.1 (noise); user picture check good (movies smoother with small hitches; the Link's house drop was paging, gone with DM_GUEST_FILE=1). `OoT LKG.app` = APFS clone of `OoT sF.rd-hH.bar.cut7.app` (dmhost 1e1ffe9b); cut6 apps deleted 11/12 at the user's word. Manifests: LKG.md = cut7, LKG-cut6.md, LKG-cut5b.md (LKG.md had stayed cut5b's through cut6).
- (previous) **LKG = cut6 (promoted by the user 11/10 16:40):** cut5b.O2 + #1952 + 2f131edc (pipeline-base miss cache) + fd8188c9 (one allocator a frame). Gate: correctness over 11 pairs, speed unmeasured (clocks never matched); user's picture check good; user play 29.6–30.9 ms frame p50, GPU 27.5–28.6 (not like for like with LKG). `OoT LKG.app` = APFS clone of `OoT sF.rd-hH.bar.cut6.app` (dmhost 80fa8cbf); the previous LKG is kept as `OoT LKG-cut5b.app`.
- *Previous:* **LKG = cut5b (promoted 11/10):** sF.rd-hH (#1833 + movie timing + #1902/#1897) + cut line (early commit on, #2065, #1751, frame lag off) + cut4 (Metal memory fix 6f50de00, Kokiri-entry #2091, prewarm) + main's host-only OoT fixes (terrain strips, streamed scenery, texture re-upload, prewarm) + vc2 view reuse. Previous: `OoT LKG-prev.app` (sF.rd-hH). env.txt `DM_TEX_RELEASE=0`.
- Launch gate on the new LKG: **passed** (0 hangs / red, #1833 active).
- One known `[RED]` texture-type line per run (harmless).
- The culling-hang workaround (MTK split) is on; the root cause is open.

## Recommendations

| Kind | Candidate | Why | Status |
|---|---|---|---|
| Main update | not yet | a888e668 (early fragment tests) reaches only 3 of 246 shaders in OoT's frame (~0.1–0.3 ms; none writes memory), 697 agl + 2 game shaders in SR. The NDSR chain items don't run with MetalFX. Host-only parts (6f50de00 memory, #2091, dbf84998 prewarm) are being ported without a rebuild | take the chain items with the next main update; no rebuild of their own |
| LKG | sF.rd-hH | −3.27 ms | **promoted 11/9** |
| LKG | **cut5b** | correctness bundle + vc2; paging −60 % | **promoted 11/10**; gate run queued |

## Waiting on you

- **11/12 state:**
  - **#2213 bisect:** rf02, rab41 and r25c were all slow. r25c ran under memory pressure, so it gets a retest after the reboot (queued, held). If it's clean → cut8.2 (#2487 + signal cut; library on the iMac). If not → your call; cut7 stays the base.
  - **Queue:** held until the reboot. Pepper is adding run aborts: high swap, sustained 400 ms frames, and a start gate under ~18 GB free (DM_GUEST_FILE falls back to anonymous memory under 13 GB).
  - **E2 (Caraway):** the A/B hung at frame 834 (likely its cross-queue wait). The hang check is written; 4 short hang runs are queued.
  - **Storage:** the .nup is being copied to the iMac (~/storage/oot), to go offline after the checksum. A USB drive would take whole app families (they expand when copied).

- **CPU-gain PRs (planned):** vc2 (branch `dpadr:vc2-finalized-views`, waiting on its tests), then the lookup cuts if their A/B wins. Both carry the burn controls as evidence (~0.6 ms per M cycles at ~2 GHz). For your OK before opening.

- Open the noinline mesh fix as a draft PR? (branch `dpadr:raw-lookup-noinline`)
- Comment on #1891? The hang issue draft (skipped)? (The ea0c98df report is posted to [#2112](https://github.com/seedds/nxnative/issues/2112#issuecomment-6759349238).)
- Delete Pepper's unused `nxnative-buildSF` worktree?
- Bring back any of the lost C PRs (#1543 game step, #1331, #1446, #1503, #1575)?
- Empty the Trash (9 old apps).

## Promising PRs

| PR | What | Why it's interesting | Status for us |
|---|---|---|---|
| [#1833](https://github.com/seedds/nxnative/pull/1833) | Raw memory at Metal's own addresses (OoT key) | The only lead on OoT's GPU cost (pool lookups) | **In LKG** (−3.27 ms on the M2); our data posted as a [comment](https://github.com/seedds/nxnative/pull/1833#issuecomment-6748759308); cut9q port (−10 % GPU cycles, in the cut9r play build) [posted 11-19](https://github.com/seedds/nxnative/pull/1833#issuecomment-7015827811) |
| [#1377](https://github.com/seedds/nxnative/pull/1377) / [#1379](https://github.com/seedds/nxnative/pull/1379) | AV1 parallel decode, movie by its clock | Movies in real time | In test (`sE-hH.tm`) |
| [#1902](https://github.com/seedds/nxnative/pull/1902) / [#1897](https://github.com/seedds/nxnative/pull/1897) | HFMA2 / HMMA rounding as Ampere does | Correctness (movie and upscaler networks) | For the sF rebuild |
| [#1749](https://github.com/seedds/nxnative/pull/1749) | Merge queue chunks into one command buffer | ~2.5 ms of GPU idle on fast GPUs | Little gain on the Air; needs a port |
| [#1894](https://github.com/seedds/nxnative/pull/1894) | Movie network as host kernels | Movies 36 → 11 ms | Already in LKG (opt-in) |
| [#1891](https://github.com/seedds/nxnative/pull/1891) | Raw-load quads | Forms 0 quads on main's helper | Skip; comment drafted |


**Queue priority (user, 11/10 23:10, "for now"):** Nutmeg and Saffron are priority clients; their jobs queue at the front (ids 14l0g0zw9n… / 14l0g0zw9s…), ahead of Pepper and Paprika's cut7 build. cut7's rebuild still releases at 01:00 but runs after them.

**Hot-shader program, first in-game proof (11-11 00:20, Nutmeg 14l0g0zw9n2, in-run DM_NVN_SHADER_ALT_AB):** border emulation removed from 1e4d2630, 19f99e92, bd75f296, 087ef21b: GPU p50 −0.49 / −1.06 / −0.85 ms, frame mean −0.52 / −1.06 / −0.91 ms (3 runs, 20 phase pairs each). The all-shader version is #1929 in cut7 (14l0g7 BORDER_KEEP=ab).

## Upstream work in our area

Open PRs that overlap what the team is doing (checked 11/9 17:48). Workers check here and on GitHub before starting anything new.

| PR | Author | What | Overlaps | Our stance |
|---|---|---|---|---|
| [#1752](https://github.com/seedds/nxnative/pull/1752) | deanpektas27 | Mesh shader raw loads resolve the pool once a run; OoT's 11 colour-pass mesh shaders 5.8 ms geometry (M3 Max) | Cumin, #1833 | moot if #1833 works; fallback otherwise |
| [#1751](https://github.com/seedds/nxnative/pull/1751) | deanpektas27 | `DM_NVN_GPUPROF_GEOM`: each pass split into geometry and pixels | Pepper | ported into Pepper's profiler tree |
| [#1933](https://github.com/seedds/nxnative/pull/1933) | crypt0dj | OoT per-pass profile on an M1 Max (main pass 36 % of encoder time) | Pepper, Salt | reference |
| [#1686](https://github.com/seedds/nxnative/pull/1686) | mmkzer0 | `gpuprof.py --ab-paired`: A/B within each cycle of phases | Pepper's harness | reuse, don't duplicate |
| [#1709](https://github.com/seedds/nxnative/pull/1709) | oliverames | `DM_GPU_CANARY`: a fixed dispatch that shows GPU clock drops | our noise floor | candidate for the harness |
| [#1802](https://github.com/seedds/nxnative/pull/1802) | uncraftablexd | Mesh-stage system values (correctness, same file as our mesh work) | Cumin | build on it |
| [#1917](https://github.com/seedds/nxnative/pull/1917) / [#1866](https://github.com/seedds/nxnative/pull/1866) | FifteenPen / robandstuff | Pass ends where a draw samples its own depth | Salt | pass merging must keep these splits |
| [#1970](https://github.com/seedds/nxnative/pull/1970) | AdyaGMD | Draw passes overlap again while image heaps are alive | Paprika (task 14) | tested: active but **no gain** on the M2; [comment posted](https://github.com/seedds/nxnative/pull/1970#issuecomment-6748759862) |
| [#2116](https://github.com/seedds/nxnative/pull/2116) | stephenschloesser | GPU signals stay in the command segment instead of ending it (ea0c98df regression): BioShock passes 189 → 89, submit CPU 7.1–8.4 → 4.7 ms | Paprika (CB boundaries, CPU per draw); our 11-08 ea0c98df report matches | **little for OoT** (< 0.3 ms): 19 of 37 segments end at a signal, but each is the last command in its list, and none falls inside a pass; correct, releases waiters later |
| [#2096](https://github.com/seedds/nxnative/issues/2096) (issue) | Fantaly | OoT, M4 Pro: next frame's recordings parked behind the end-of-frame event, translated only after it (worker idle ~10 ms; GPU starves ~2.9 ms). Encode-ahead prototype 18.9 → 17.3 ms, correctness unproven | Paprika (encode-late gap, cut2, frame lag) | **confirmed in our traces** (replay idle ~17 ms a frame, released 0.27 ms after the GPU finishes; 61–66 % of GPU idle follows). The prototype isn't sound (encode reads uniforms, bindless handles and indirect args the game may still be writing; the watchdog hides a deadlock). Next: release counter, then measure safe pre-work (parse/plan/compile) |
| [#2093](https://github.com/seedds/nxnative/pull/2093) / [#2090](https://github.com/seedds/nxnative/pull/2090) / [#2091](https://github.com/seedds/nxnative/pull/2091) | Xipzer / oliverames / cocoman93 | Game barriers: full only after an aliasing write; 32 command allocators in flight; frame step after loading | Paprika | reviewing |
| [#2092](https://github.com/seedds/nxnative/pull/2092) | Xipzer | Same-pass feedback: the opening draw reads the tile too | Salt | reviewing |
| [#2094](https://github.com/seedds/nxnative/pull/2094) | Xipzer | GPUPROF_SPLIT: time groups of n draws, named by shader | Pepper | reviewing |
| [#2078](https://github.com/seedds/nxnative/pull/2078) | uncraftablexd | Uniform copy thread without a mutex (submit-thread CPU) | Cumin | reviewing |
| [#2073](https://github.com/seedds/nxnative/pull/2073) / [#2074](https://github.com/seedds/nxnative/pull/2074) | uncraftablexd | Frame-lag pacing: a frame starts once the GPU finished the work k presents back | Paprika (encode-late), Butter (SR acquire) | **build on** after cut2 (LAG=0 + EARLY=4 A/B) |
| [#2065](https://github.com/seedds/nxnative/pull/2065) | Raymon82777 | OoT 230 ms camera-turn hitch (vertex library layer entry points) | Paprika (LKG) | **port** (host-only, applies to LKG's chain); LKG candidate |
| [#1929](https://github.com/seedds/nxnative/pull/1929) | FeReuss | Border-colour corrections (`dm_bs`) compiled out via function constant `dm_border_off` when a draw binds no twinned sampler (OoT binds none); `DM_NVN_BORDER_KEEP=ab`. M4 Air 1080p: −1.27 ms GPU span, −1.37 ms frame. Chain change; CONFLICTING with main | Nutmeg (fsbench: nobs −20 to −41 % per hot shader, est. 0.5–1 ms in-game); missed by earlier sweeps | **in cut7 bundle** (Paprika, branch oot/paprika-cut7 b288626a, chain b5c7eb625992): #1929 + main's #1846 early-Z, HMMA SIMD-group B, 2x2 gather, plain-load pool marks + #1930 + #1824 + #2024 + #2255 (+#1953 host). Shader rebuild held until 01:00 11/11 (user), then in-run BORDER_KEEP=ab and cut7 vs cut6 ABAB. Nutmeg confirmed OoT binds no twinned sampler on our routes | M2 evidence posted 11-11 ([comment](https://github.com/seedds/nxnative/pull/1929#issuecomment-6791141778)): 4 shaders −0.85 ms in-run.
| [#2279](https://github.com/seedds/nxnative/pull/2279) (ours, draft) | dpadr (seedds commits) | Scratch frame generation for OoT from pre-HUD scene depth + the game's camera (`DM_FRAMEGEN`, off by default); only compile-checked on main; played on cut6 (45–53 shown fps, game +6–7 ms GPU) | Saffron; vs #2241 | opened 11/10 on the user's OK; next: in-play cost split, then overlap on a second queue |
| [#2315](https://github.com/seedds/nxnative/pull/2315) (ours, draft) | dpadr (seedds commits) | `DM_NVN_SHADER_ALT` in-run shader-variant A/B + fsbench offline shader bench | Nutmeg | opened 11-11 on the user's OK |
| [#2316](https://github.com/seedds/nxnative/issues/2316) (ours, issue) | dpadr | OoT hot pixel shaders at the 128-register cap; border emulation ~0.85 ms a frame on M2 (in-run) | Nutmeg | posted 11-11, links #2315 and #1929 |
| [#2320](https://github.com/seedds/nxnative/pull/2320) (ours) | dpadr (seedds commit) | Thread-policy log line reads the declaring (acquire) thread: OoT's "real-time policy not in effect" was a reporting bug; acquire thread runs at priority 97 | Cumin | opened 11-11 on the user's OK |
| [#2250](https://github.com/seedds/nxnative/pull/2250) | FifteenPen | Compute dispatches ordered by the game's own barriers (`dispatch_barriers game`, `DM_NVN_DISPATCH_BARRIER=ab`): Kirby particle encoder 6.6–9.8 → 0.4–1.2 ms | Paprika (same `nvn_mtl.m` path as SCOPED_BAR); OoT compute 3.7 ms, ~33 µs/dispatch | **nothing for OoT** (Paprika 11/10, notes/paprika-2250.md): LKG's `dispatch_overlap on` already overlaps ~half the dispatches; the rest follow the game's own barriers; 0 of 110–116 dispatches have only copies between. Not ported; 15c8b pass dump confirms on cut6 |
| [#2255](https://github.com/seedds/nxnative/pull/2255) | cashcon57 | Shader build in worker processes, ~1.9× faster on M3 Max, byte-identical (chain version changes) | next shader build, Nutmeg variants | use at the next shader build; nothing tied to it now |
| [#2067](https://github.com/seedds/nxnative/pull/2067) / [#2061](https://github.com/seedds/nxnative/pull/2061) / [#2062](https://github.com/seedds/nxnative/pull/2062) | Know-It-All-Brother | HMMA exactness (f16 outside compute was 34 % off); chain | Paprika (LKG carries #1897) | skip: OoT's 16,620 HMMAs are f16 in compute, unchanged by these |
| [#2071](https://github.com/seedds/nxnative/pull/2071) / [#2072](https://github.com/seedds/nxnative/pull/2072) | oliverames | OoT frame ratio; movie player up to 2 pictures a calc | Paprika (movie fix in LKG) | #2071 hold (next repack); #2072 skip (draft) |
| [#2036](https://github.com/seedds/nxnative/pull/2036) | socram03 | Pending depth clears applied before feedback snapshots | Salt (lazy clears) | build on, with #1995's port |
| [#2030](https://github.com/seedds/nxnative/pull/2030) / [#2075](https://github.com/seedds/nxnative/pull/2075) | humanperzeus / sleepyeyedjoe | OoT white clouds (NaN at alpha 0); dark scenery for a frame on texture swap | Salt (correctness for LKG) | #2030 needs a shader rebuild (next chain move); #2075 onto Paprika's tree with #2022 |
| [#2037](https://github.com/seedds/nxnative/pull/2037) / [#2035](https://github.com/seedds/nxnative/pull/2035) | vivashka / Know-It-All-Brother | Parallel translation (on #1847); shader build as worker processes | Butter | #2037 skip; #2035 for the next build |
| [#2241](https://github.com/seedds/nxnative/pull/2241) | Mars-Mah3r | Frame generation: MetalFX interpolator on present snapshots, 30 fps shown at 60 (optical flow, no depth/motion; port of cheemu21's OoT fork) | Saffron | compare with our design, cost + triplets side by side |
| [#2240](https://github.com/seedds/nxnative/pull/2240) | SailorSnoW | Video decode on its own thread, dav1d frame threads: OoT movie stutter fixed (15.4 → 7.1 ms a packet) | Paprika | cut6b candidate after the gate; check vs #1377/#1379 |
| [#2197](https://github.com/seedds/nxnative/pull/2197) | akratch | DM_NVN_CPUPROF reports from the replay thread (was empty) | Cumin, Pepper | diagnostics for the lookup work |
| [#1952](https://github.com/seedds/nxnative/pull/1952) | AdyaGMD | Compute hoisted ahead of scene passes past occlusion queries / conditional rendering (OoT M1: 19 % GPU in gaps) | Paprika (idle), Salt | **candidate** after #1970 |
| [#1995](https://github.com/seedds/nxnative/pull/1995) | scoofz | A draw sampling the depth it writes draws into a copy (OoT snow blocks) | Salt | pass splits must respect it |
| [#1994](https://github.com/seedds/nxnative/pull/1994) | Mkhurana3 | OoT Saria-cutscene GPU hang on an M2 Air (#1326, workaround #1842) | LKG known issue | watch |
| [#2022](https://github.com/seedds/nxnative/pull/2022) | sleepyeyedjoe | OoT large models black for a frame when textures stream (pool chunks) | correctness | test later |
| [#2008](https://github.com/seedds/nxnative/pull/2008) | bquilty25 | Memory watchdog sized from RAM (24 GB cap was wrong on 16 GB), view cache, upload batching | 16 GB memory | test later |
| [#1997](https://github.com/seedds/nxnative/pull/1997) | Zard-Studios | `pack_app.py --host-only`: swap dmhost in an app in < 0.1 s | host test apps | tooling |
| [#2002](https://github.com/seedds/nxnative/pull/2002) | Amost- | OoT test saves that load Link at a chosen place | repeatable routes | useful for A/B |
| [#1928](https://github.com/seedds/nxnative/pull/1928) / [#1942](https://github.com/seedds/nxnative/pull/1942) | FeReuss / uncraftablexd | Encode on its own thread; frame step on late frames | CPU / pacing | not tested yet |

## Tasks

The master list is [notes/tasks.md](/Users/d/Games/OOT/0400486024DEC000-work/notes/tasks.md) (scheduled, priority order), with [notes/backlog.md](/Users/d/Games/OOT/0400486024DEC000-work/notes/backlog.md) for unscheduled work and notes/FINDINGS.md for closed work. The stale 11-10 table that stood here was retired; its still-open items are backlog rows T-035, T-036 and T-054.

## Results board

Newest first; only results checked against their manifest.

| Date | Change | Result | Verdict |
|---|---|---|---|
| 11-19 | **T-128 closed: E2 flash hazard** (gm3/gm4, 3 rounds) | write-after-read race (queue 0 overwrites what an in-flight queue-1 piece reads); range-keyed waits fail (q0w 11 flags, q0uxw 9 flashes); q0all 0 real flashes | **q0all ships** (default in the E2 PR); tracker stays a diagnostic |
| 11-19 | **T-089 closed: #1833 on cut9q** (rdab2) | about −10 % GPU cycles a frame, smoke clean | **in the cut9r play build**; results posted on #1833 |
| 11-10 | **Salt: pass merge (clears wait), in-run A/B** (20 pairs, 3.1 GHz) | clears wait 4.6 / taken 3.6 a frame, clear tests pass; submit −0.39 M cycles [−1.75, +0.94], GPU p50 −0.20 ms, render encoders −0.9: all noise. Expected ~0.01 M cycles / ~0.14 ms, below resolution | **no gain**: cleanup candidate only, not LKG |
| 11-10 | **GPU-side retests at full clock** (in-run, B phases with A neighbours ≥ 2.7 GHz) | lag + cut idle: GPU p50 +0.00 [−0.06, +0.17] (submit −1.15 M cycles, hidden); scoped barriers: noise (4 pairs); #1952 (8 pairs at 3.0 GHz): GPU p50 −0.05 ms [−0.09, −0.035], frame −0.035 (small but real); its own test fails as posted (fixed locally) | **no GPU gain at play clock** from pacing or overlap; #1952 slightly positive → into cut6 |
| 11-10 | **-O2 host** (cut5b.O2 vs LKG, 6+6) | submit instructions −5.3 % a frame at equal draws, but cycles +0.4 % (noise): fewer instructions, same time; no clock-matched pair for frame | **safe, no measured gain on the M2**; kept as cut6's base because main builds that way |
| 11-10 | **Low-clock positive control** (burn 6 M + 2 background spinners, in-run, 40 pairs) | at ~2.1 GHz frame **+3.42 ms** (+0.57 ms per M, the model's 0.6 confirmed); at 2.3 GHz +0.73 (29 %); at 3.07 GHz +0.10 (5 %) | **two regimes confirmed**: at the user's play clock (2.85–3.08 GHz) the frame is GPU-bound, so GPU work comes first; CPU cuts pay ~0.6 ms per M only in dips (background load or heat). GPU-side retests at full clock queued |
| 11-10 | **Frame-gen measurements** (Saffron) | MetalFX interpolation on the M2: **8.06 ms** a generated frame at 1080p output, **4.96 ms** at 1440x810 (pre-upscale); OoT's camera block matches #301's layout exactly (plus the previous frame's view at floats 84–95) | cost + camera conditions met; full res cool = 33–37 ms (over by 0–4 ms); offline test (triplets for your review) next |
| 11-10 | Your own play logs (Pepper) | CPU 2.8–3.1 GHz once warm; frame within 0.4–2.5 ms of the GPU span | **your play is GPU-bound**: GPU-side work matters for you; CPU cuts help only during dips |
| 11-10 | Positive control **hot attempt** (DM_BURN=6, in-run, 40 phase pairs, on battery) | the Mac stayed at ~3.07 GHz (29 of 40 phases ≥ 2.5 GHz): burn 1.9 ms → frame p50 +0.10, mean +0.26 (86–95 % hidden); frame = 21.4 + 24.8/clock, frame − span ≈ 2 ms down to 2.1 GHz | **low-clock claim still untested**; this morning no throttling at all, which suggests the night's dips were mostly background load. Next: burn with a deliberate 2-core background load |
| 11-10 | Instruction bisect (Paprika, 2 passes per host) | ~40–44k instructions a draw on every host on disk (sE-hE → cut5), within ±8 % pass-to-pass; the 26k → 43k rise predates sE-hE | no regression in our ports; going further needs long rebuilds (build D). **LKG hung on the GPU in pass 2** (watchdog twice, a compute-only command buffer, 5 [RED]); cut5b didn't hang in 6 gate runs |
| 11-10 | Lookup memo sizing (Cumin, clean Time Profiler trace) | lookups 12.1 % of the submit thread (~4.2 M cycles a frame) | three low-risk items, ~1.2–1.5 M; approved for build |
| 11-10 | **Positive control** (Salt, DM_BURN=3 in-run, 20 pairs, CPU **3.14 GHz**) | submit +3.77 M cycles [+3.34, +4.22]; frame **+0.10 ms [+0.02, +0.16]** for ~0.94 ms of burn: ~90 % hidden (GPU-bound at full clock) | **the in-run instrument works** (resolves ~0.1 ms). At full clock CPU cuts don't show in frame time; the hot (low-clock) claim is still untested, so a hot repeat is queued |
| 11-10 | Metal HUD on/off (pooled 3 pairs) | 30.9 vs 30.7 ms medians; matched pairs ±1 ms | **no measurable cost**: keep it on |
| 11-10 | **Walking soak, LKG** (32 min, B closes dialogs, hot) | walking **30.7 ms p50** at full clock (clean minutes 29.9–32.7, p95 33–35), no thermal drift; 13 clock dips (~15 of 32 min below 2.3 GHz, down to 1.26 GHz) = frame 32–39 ms. Dips line up with **macOS background work** (Spotlight's corespotlightd, Photos' mediaanalysisd: other processes ~184 % CPU vs 72 %) and our own xctrace | many "thermal" clock drops were **background processes**, not heat alone; fix: exclude `/Users/d/Games` from Spotlight (your call) |
| 11-10 | Repeat probe v2 (Cumin) | resource IDs repeat 6–10 %, pipeline 12–16 %, combined 0 %; ~2,500–3,000 argument blocks encoded a frame, only 3–4 % identical to the previous one | **argument-block reuse dropped** (~0 gain): blocks really change per draw; next, make each encode cheaper (lookup memo, per-binding resolution) |
| 11-10 | **Windowed vs headless** (LKG, route4, ABAB N=4, same scene: ~1,630 draws both) | frame 31.9 vs 32.2 ms, GPU span 28.7 vs 28.8, submit cycles 32.9 vs 31.9 M: all noise; low GPU perf state on both sides = the GPU waiting on the CPU | **the window makes no difference**: headless verdicts stand, CPU-bound holds; Metal HUD pair queued |
| 11-10 | **Hot soak, LKG** (31 min windowed, gameplay; Link held in Saria's dialog from minute 5: a fixed ~1,385-draw scene) | steady **29.7 ms p50 (~34 fps)** at ~2.6 GHz, p99 33–36, no slow drift; clock dips to 1.6–2.2 GHz at minutes 3–5, 10, 16 and 21 cause most slow frames (350–1,360 a minute over 33 ms) | sustained baseline; the dips (every ~5–10 min) are what the player feels; walking soak queued |
| 11-10 | **cut5b vs LKG** (6+6 ABAB on route4, hot) | frame 33.15 → 30.42 ms (−2.73 [−4.82, +0.57], tie leaning better); swap-ins a second 96 → 35 below 2.15 GHz; footprint unchanged; 0 [RED] | passes the gate; correctness build plus vc2 |
| 11-10 | Geometry/pixel split (`3geom`, #1751) | geometry ends at ~10 % of the main passes and totals ~3.5 ms a frame | **the GPU frame is pixel-bound**, not geometry-bound; the GPU-side lever is fragment and pass work (after the CPU term falls) |
| 11-10 | Encode thread (`encthr2`, clock-matched pairs, hot) | submit thread −6.3 M cycles a frame, but +7–15 M on the encode thread (more total CPU, more heat); frame p50 35.41 → 34.73 (noise) | **no gain**; stays off. Its fewer encoders (GPU encoder sum −9 ms) are worth a look |
| 11-09 | **vc2 texture-view reuse** (Cumin, hot in-run, 20 pairs) | **submit −1.72 M cycles a frame [−1.91, −1.49]** (−5.4 M instructions); ~0.6–1.0 ms depending on clock; frame p50 −0.17 (noise); views made 330 → 38 a frame (finalized textures were remade every submission) | **win**: first measured CPU cut; into the LKG candidate (cut5b) |
| 11-09 | **What limits the hot frame** (Pepper, 144 windows from the in-run A/Bs) | frame ≈ 20.0 + 32.5/clk ms: ~20 ms of GPU work plus the submit thread's fixed ~30–36 M cycles a frame (11 ms at 2.9 GHz, 21 ms at 1.7), mostly in series within the frame | **CPU cycles on the submit path are the main lever hot**: each M cycles ≈ 0.35–0.6 ms. Cumin leads cycle reduction; Paprika tests the encode thread hot |
| 11-09 | **Hot in-run A/Bs** (21 phase pairs each, CPU 1.7–2.7 GHz) | frame pacing −0.57 ms, lag+cut −0.40 (GPU p50 −0.23, 0.6 fewer passes), cut idle −0.13, scoped barriers −0.96 (span unchanged): all noise | **none adopted**; cut idle stays on, the rest off. Hot frames don't respond to GPU-feed / overlap changes: checking whether hot OoT is CPU-bound |
| 11-09 | **Boundary audit + frame graph + seambench** (Paprika) | 142 encoders: 73 target changes, 43 compute↔render alternations, ~24 host-inserted (10 MTK split); a graph schedule needs 109 (−23 %); critical path 79 % of node time; **each boundary costs a fixed 43–47 µs** on the M2 (~7 ms a frame, more than the visible gaps); **M2 overlaps independent work ~40 %**; #1970 raised overlap only 0.02 → 0.39 ms because compute/copy encoders still open and close with full barriers | next: **dependency-scoped barriers on compute↔render** (2–4 ms, Paprika); host boundaries (~1 ms, Salt); graph reorder (~1.5 ms) after |
| 11-09 | Saffron addendum 2 checks (Pepper, existing data) | **frame pipelining bound 5.8–6.4 ms** (frame − span 2.70 + encode-late 3.06–3.67; CPU 15.3 vs GPU 23.4 ms busy); depth prepass ≈ 1.1 ms (9 no-colour passes) | #2073/#2074 move up (into cut2's build); "drop the prepass" dead; after pipelining the floor is GPU work ~23 ms |
| 11-09 | GPU clock residency (existing traces, Saffron A4) | fed runs hold Maximum 98–99 % (barAB-BT 82 %); only CPU-starved runs drop (cutAB: 33–73 %) | **A4 doesn't hold** for normal runs; per-pass times are at full clock; starved runs now excluded from per-pass metrics too; clock keeper only matters in the hot state (soak) |
| 11-09 | Main-pass fragment knockouts (LKG, encoder time; only round 1 at full clock) | 1e4d2630 ≈ 0.55–0.65 ms, 19f99e92 ≈ 0.4–0.5, bd75f296 ≈ 0.3 of a 4.5 ms main pass (≈1.3–1.45 ms together, the ceiling); pm1 (lean pool mark) noise | modest: a leaner translation might save a few tenths of a ms; variants of 1e4d2630 queued |
| 11-09 | **#1970** barrier relax (`sF.rd-hH.bar` vs LKG, N 4/3 at clock + trace) | active (~26k barriers saved / 300 frames, was 0), but frame p50 30.10 → 30.20, GPU span 27.41 → 27.71, busy 67.6 → 65.3 %: noise; 0 hangs | **no gain on the M2**: the seams are a ~15–20 µs fixed cost per encoder/pass, not barriers |
| 11-09 | Mesh stage on LKG (m2 / mC probes, GPU per pass) | mesh body ×2 adds ~50 µs to the 720x405 pass; the 9-draw mesh pass unreadable in-game; mC within noise; ~5 runs in, the CPU clock falls below 2.9 GHz (no frame result) | mesh stage small where measured; the main mesh pass needs the replay; harness needs thermal gating |
| 11-09 | Compute pool fallback (7 shaders) | **false positive**: 0 of 272 frame shaders still use #1833's pool lookup; the count matched ordinary storage-buffer helpers (byte loads, range checks, #1833's direct store) | nothing to fix; 83df46a0's 0.71 ms needs per-dispatch timing |
| 11-09 | **Frame profile (LKG, 66 frames)** | encoder time 19.95 ms in a ~28 ms GPU span (**~8 ms, 27 %, idle between encoders**); 1440x810 main family 54 % (main pass 5.5 ms); compute 18 %; fragment shaders expand 1.6–3.6× with 0 raw lookups left after #1833; 7 compute shaders still use the pool fallback | targets set |
| 11-09 | Window-crop rule (`sE-hH.crop`) | window pass 28.8 → 16.2 MB a frame; frame time unchanged; load skip never engaged (cause open) | **keep** crop area; drop load skip. `sE-hH.pass` built, not run (old base) |
| 11-09 | **#1833 raw direct** (`sF.rd-hH` vs LKG, N 5 / 7) | frame p50 32.72 → 29.45 ms (−3.27 [−4.51, −2.63]), p95 −3.84, GPU span −3.58; +0.04 GiB; stale-pointer runs clean | **win**; LKG candidate |
| 11-09 | Movie timing `sE-hH.tm` (#1377 + #1379) | movie 99.10 s by timestamps / 99.16 s wall, 6.5 % late frames skipped; play 32.5–34 ms, 10.27 GB, 0 hangs / red | **pass**; LKG candidate |
| 11-09 | Mesh/task study (t4 / m2 / m0 probes, 3 rounds) | OoT's ~7 ms mesh path: task stage ≈ 0, mesh stage ≈ 2.7 ms, raster + fragment ≈ 4.3 ms | task de-emulation **dropped** (≤ 0.3 ms); foliage fragment is the bigger target |
| 11-09 | A/A: sE-hH vs itself, 3+3 at 1440x810 | B−A frame +1.39 ms, 95 % CI [−7.45, +3.75]; clock dropped in 4 of 8 runs (one at 48 ms) | game-route floor ≈ 2 ms even at full clock; N ≥ 5 + `MINCLK=2.9`; replay A/B is the fix |
| 11-08 | #1903 render scale 0.75 | 1098x618 for +2.5 ms, visibly sharper | **keep** |
| 11-08 | #1901 dispatch overlap | ≤ 1 ms | noise; kept (harmless) |
| 11-08 | #1459 MetalFX upscaler back | upscale 2.50 → 1.31 ms, frame −1.5 to −2.5 ms | **keep**; issue #1911 filed |
| 11-08 | #1887 compute ranges / #1842 task isolation | none / +2 ms and +1 GB | drop |
| 11-08 | host F PRs (#1879 #1880 #1876 #1888) | warm starts already ~2 s; no frame change | keep |
| 11-08 | allocator cap 16 / 24 vs 48 | no memory or speed difference at equal clock | keep 48 |
| 11-08 | dead attachment traffic | 21–29 MB a frame dead (~0.1–0.2 ms) | small; window crop in test |
| 11-08 | mesh mA / mC on sE | cold compiles 4× faster, frame unchanged | PR draft ready |
| 11-09 | #1447 texture release (`sE-hH.tex`) | breaks Kokiri Forest's picture | **broken** with `DM_TEX_RELEASE=2`; picture correct at `=0` (Paprika's tm runs) |

Noise floor (A/A, 11-09): about 2 ms between run medians at full clock; differences under 2 ms on the game route are unresolved.

