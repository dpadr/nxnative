# Per-frame GPU work probes

See [the four phases and acceptance gates](SPEC.md). These are experimental Mac diagnostics. Capture one frame at a time. The three readers share the same pass and draw numbers.

## Capture

Set TOOL to this folder and HOST to a **disposable** nxnative checkout with the desired game profile. Run from that checkout. The generator checks the host's draw sites and fails on an unfamiliar layout. It supports the inline draw path and the toolkit's split draw_issue path. Never redirect its output into its input file.

```bash
cd "$HOST"
src=dm/gfx/nvn/nvn_mtl.m
python3 "$TOOL/instrument.py" "$src" > "$src.new" && mv "$src.new" "$src"
make -C dm/host GAME="$GAME"
```

Use the built host in the game's regular queued diagnostic route. Pass the following environment to the host. WORK is the game's external work directory. Choose a fresh file for each run. Omit any unwanted feature variable entirely. The presence of a variable enables it.

```bash
export DM_WORK_OUT="$WORK/frame-1900.work" DM_WORK_FRAME=1900
export DM_WORK_INDEX=1 DM_WORK_VIS=1 DM_WORK_BYTES=1
```

Run beyond the selected frame and let GPU completion handlers drain. Check the host log for command buffer errors. Reject any failed submissions. Only analyze a finished file. The end marker is emitted at the next instrumented call in a later frame. Samples may arrive later. Keep raw dumps outside git, including index data and resource addresses. Hex encoding and GPU queries perturb timing.

```bash
python3 "$TOOL/geometry.py" "$DM_WORK_OUT"
python3 "$TOOL/visibility.py" "$DM_WORK_OUT" --require-complete --target 9b1e86f3
python3 "$TOOL/bandwidth.py" "$DM_WORK_OUT"
```

* Geometry reports requested direct indexed work before primitive conversion. A prior draw means identical index bytes, width, primitive, base vertex and instance range in another pass. The distinct count sums unique indices per instance. Use --restart only when all selected draws use the all-ones restart sentinel. Private, unmapped, known pending-write and over-8-MiB streams show as missing. GPU-written data can be stale. Verify vertex bindings, transforms and buffer versions before attributing reuse. Neither column measures hardware invocations.
* Visibility reports samples passing Metal visibility tests. Zero can include an indirect draw with no work. A zero alone cannot justify deleting a draw. Depth, stencil, side effects and later uses still matter. On the selected frame, each actively counted draw gets a fresh host slot. The probe reads that slot at completion and leaves guest aggregation to the host. This consumes guest slots faster and can change pass boundaries. Chained indirect draws use the ordinary path during capture. Inactive draws use 8192 reserved slots after the guest range or 4096 private slots per encoder. Mesh, geometry and internal draws can bypass the hooks. Use these captures for sample counts only, without inferring timings or fragment shader invocations.
* Replace the example shader prefix with a VS or FS prefix from your capture, repeat `--target` for multiple shaders or omit it for overall coverage. The summary reports measured draws and known index references separately. `--require-complete` rejects empty reports, absent targets and any unavailable query across all hooked draws. Missing index streams are reported separately. Unmatched pending queries always fail analysis.
* Bandwidth estimates uncompressed load, store and resolve payloads from render descriptors at encoder creation, before any late store overrides. It reports unknown actions and formats separately. Packed depth/stencil uses logical aspect sizes. The store list matches the same texture ID, aspect, mip, layer range and plane when the next recorded use clears or discards. Sampling, compute, aliases and intervening writes may invalidate any candidate. Repeated buffer copies match both addresses, offsets and size through enc_b_copy_buffer. Texture copies and other copy paths are outside that count. No physical traffic or savings are implied.

## Validation

From this directory run the offline tests with Python 3.9 or newer. Use the shared quick lane for both shell checks on a Metal 4 Mac. The syntax check generates a temporary profile header from the selected host tree. The synthetic GPU test exercises the probe includes on four passes. It compares an unsplit guest query against the sum of visible, clipped and indirect draws and checks private and shared buffers.

```bash
python3 -B -m unittest discover tests
bash tests/check.sh "$HOST" "$GAME"
bash tests/metal.sh
```

The generated source is for a disposable build only. Use a clean host for timing, and compare against the capture-off build before interpreting a game's results.

### Investigating zero-sample passes

Run `python3 visibility_passes.py work` for JSON lines ranked by known zero-sample index references. Add `--dump game.log --pass-id N` to join a pass to its own run's `DM_NVN_PASSDUMP=<frame> DM_NVN_PASSDUMP_ALL=1` output. A join requires the measured shader sequence to match the logged draws. Both ends must match the logged span. Internal draw ID gaps appear in `unmeasured_draws` and are excluded from counts and state summaries. Only hooked draws count. Later sampled reads match attachment serials within the frame and may include overwritten textures. Missing reads cannot establish dead output. Pass splits can change between runs. Compare state, targets and shader mix before associating a timing with a group of draws.

Use `python3 visibility_warnings.py FRAME CONTROL_LOG PROBE_LOG` to review both logs. Only freeze and slow residency warnings followed by a pre-capture GPU profile marker qualify as startup noise. New warning categories in the probe, unbounded warnings and other errors require review. Check screenshots separately.

### In-game depth elimination A/B

Build a throwaway host from the same revision as the captures. Generate its NVN source outside the repository. For each input, choose a pass with complete visibility and index coverage and check the state with visibility_passes.py. This diagnostic targets the split draw_issue host path and the observed depth-only state (depth compare 2, writes enabled, no stencil, color writes or blending).

```sh
python3 elimination.py "$NVN/nvn_mtl.m" --size 1440 810 \
  --capture "$WORK1" "$PASS1" --capture "$WORK2" "$PASS2" > "$OUT/probe.m"
python3 elimination_report.py "$RUN"
```

Link probe.m in place of nvn_mtl.m. Use DM_NVN_ENC_LABEL=1 and DM_AB_DEPTH=1 with serial replay, a stationary camera, no visibility instrumentation and a run past frame 2640. Frames 1680–2639 alternate 120-frame blocks in ABBA ABBA order. A issues matched draws and B omits them. Inspect screenshots at switches and compare matched counts. The report excludes block edges and five frames around each screenshot. Positive paired differences mean lower times during B. Frame times include unrelated work.

This deliberately changes rendering and can change guest counters. Matching draw parameters cannot identify object transforms, buffers or side effects. Do not distribute this host or use the signatures as a production optimization.
