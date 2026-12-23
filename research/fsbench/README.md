# fsbench: one translated pixel shader, timed alone

fsbench times a translated fragment shader and variants of its source, one at a time, on a single full-screen draw. It reports the time of each, checks each variant's output against the first, and prints Apple's compiler statistics. It runs offline, with no game: a scene file describes the draw.

Use it to find what a translation choice costs in one hot shader before changing the chain. Then confirm the result in game with `DM_NVN_SHADER_ALT` and `DM_AB` ([GPU measurement](../../docs/development.md#gpu-measurement)).

## Commands

```bash
python3 research/fsbench/fsbench.py tool [--bin <path>]                 # build the fsbench binary (default: beside this file; FSBENCH_BIN)
python3 research/fsbench/fsbench.py fetch <image> <key> <dir>          # <key>_b.metal / .json / .metallib from a build's shader image
python3 research/fsbench/fsbench.py scene --log game.log --frame F --pass P --key K --json K_b.json --msl K_b.metal --cb DIR [--draw N] [--fill rich|zero] [--lights N] --out scene.json
python3 research/fsbench/fsbench.py variants <base.metal> <dir> nobs nonan nobs+nonan …   # source variants (VARIANTS in fsbench.py), "+" combines
python3 research/fsbench/fsbench.py compile <in.metal> <out.metallib>  # the chain's Metal flags (dmsh_build.MAC_METAL)
fsbench stats <lib.metallib> [fn] [colour MTLPixelFormat] [--msl <file>]   # registers, spill, instruction mix of the fragment stage; its interpolants come from
                                                                           # <lib>.metal beside the library or --msl, and stats stops without one
fsbench run <scene.json> <out dir> <lib.metallib>…                         # time of each library; output of each against the first
python3 research/fsbench/fsbench.py cscene --log game.log --frame F --key K --json K_b.json --msl K_b.metal [--cb DIR] [--draw N] --out scene.json   # a compute dispatch's scene
fsbench cstats <lib.metallib> [fn]                                         # a compute kernel's statistics, threadgroup memory, threads a threadgroup
fsbench crun <scene.json> <out dir> <lib.metallib>…                        # a compute kernel: time a dispatch; written resources against the first library
fsbench mstats <mesh lib> <fragment lib>|- [object lib]                    # a mesh pipeline's statistics (Metal reports the fragment stage only); "-" = a null fragment
fsbench vstats <lib.metallib> [fn]                                         # a vertex function's statistics beside a null fragment (the "Vertex Shader" row)
fsbench stats-batch <list>                                                 # many stats / cstats / vstats lines in one process (format below)
```

`stats-batch`: each line of `<list>` is `mode <TAB> lib [<TAB> fn|-] [<TAB> extra]...`; an extra `NAME=value` (`FSBENCH_FC=...`, `FSBENCH_MAXTG=...`) sets that variable for the line only, any other extra is one more argument. Each line prints `@@begin <TAB> i <TAB> lib`, the mode's own output, then `@@end <TAB> i <TAB> rc=<n> <TAB> ms=<t>`. An error ends the line, not the batch; a line still compiling after `FSBENCH_ITEM_TIMEOUT` seconds (default 120) prints `rc=124 timeout` and ends the process (Metal's compile cannot be cancelled), so the caller restarts at the next line.

A fragment that writes depth or stencil gets a depth / stencil attachment in `stats` (Depth32Float, Stencil8, or both: the host's real format is the bound target's, which the shader does not name); its line then carries `depthfmt=` / `stencilfmt=`. Multi-RT fragments declaring `[[color(k)]]` outputs (`k = 0..7`) automatically populate `colorAttachments[0..max_k]` (using the colour format arg, default `BGRA8Unorm`) so Metal does not DCE `color(1..7)`; its line carries `rts=<N>` when `N > 1`.

`run` takes a per-library direct-binding plan: `<lib>.direct.txt` beside `<lib>.metallib` (same format as `FSBENCH_DIRECT`; empty = no direct slots) replaces `FSBENCH_DIRECT` for that library only, so arms whose plans differ are timed in one process.

On every launch, `fsbench` prints a single host-pin banner to `stderr` (leaving `stdout` TSV output untouched):
`fsbench: host-pin <commit> (chain=<chain>, host-fc=<defaults>, active-fc=<effective>)`.
`stats`, `run`, `mstats`, `vstats`, and `cstats` automatically apply the pinned steady-state host function-constant defaults (`216=1,217=0,218=1,219=1,221=0,223=1,236=0`) to every constant declared by the shader (matching each constant's declared Metal type: `bool`, `uint`, `int`). `FSBENCH_FC` overrides individual keys (e.g. `FSBENCH_FC=217=3`); set `FSBENCH_FC=raw` or `FSBENCH_HOST_FC=0` to opt out of the host defaults.

`crun` compares each written buffer or image in place, and where words differ, also as a multiset of 32-bit words. Some kernels differ from themselves between dispatches (atomic appends in a scheduling order, racing writes), so judge a variant against the first library run against a copy of itself: Ocarina of Time's foliage kernels 510c344f and e855420a differ from themselves in 8–17 words of millions, as many by value as in place.

`run` prints one `output` line for the first library and a `diff` line for each of the others: bit-exact, or the share of pixels that differ and by how much. It ends with a `time` table: the median ms of a pass with its IQR, the net ms after subtracting a null shader, and the change against the first library. The output images and float dumps go to the out dir.

Environment:
- `FSBENCH_R` sets the rounds (default 40) and `FSBENCH_P` the passes in a command buffer (default 20).
- `FSBENCH_CAPTURE=<path>.gputrace` writes a capture of one draw per library, which Xcode's shader profiler can replay (needs `MTL_CAPTURE_ENABLED=1`).
- `FSBENCH_PERFSTATE=<n>` asks for a GPU performance state; this needs an entitlement that a tool usually lacks.
- `FSBENCH_REMARKS=1` prints the compiler's remarks with `stats` and `cstats`.
- `FSBENCH_TIMING=1` prints device, load and compile times to stderr with `stats`.
- `FSBENCH_MAXTG=<n>` (`cstats`): the kernel's real threadgroup size, given to Metal as `maxTotalThreadsPerThreadgroup` so register planning sees it. `FSBENCH_MAXTG_MESH`, `FSBENCH_MAXTG_OBJ` and `FSBENCH_PAYLOAD` (`mstats`): the mesh / object threads and payload bytes the host sets. Unset: the plain pipeline, as before.

## Inputs from a run

A scene needs one dumped draw of the shader:
- `DM_NVN_PASSDUMP=<frame>` with `DM_NVN_PASSDUMP_ALL=1`, which records the draw's `K`, `B` and `d` lines and its pass's `P` lines.
- `DM_NVN_CBDUMP=<dir>`, which saves its uniform blocks. `DM_NVN_CBDUMP_KEY=<key>` limits the dump to that shader.

A block that was not dumped falls back to the same slot of another dumped draw of the pass, or failing that of the frame, and `scene` says which file it used. Game data (logs, dumps, scenes, shader sources) stays in the game's work folder, never in this repository.

> **Note:** Do not use `DM_NVN_CAPTURE` for `fsbench` scenes — `DM_NVN_CAPTURE` targets full-frame `nvn_replay`, and its format 1 rejects games that submit on multiple logical NVN queues (such as PRAGMATA / RE Engine). `DM_NVN_PASSDUMP` + `DM_NVN_PASSDUMP_ALL=1` + `DM_NVN_CBDUMP` works across single- and multi-queue games for both `fsbench.py scene` (PS) and `fsbench.py cscene` (CS).

## The scene file

`scene.json` is written by `fsbench.py scene`. It can also be written by hand.

| field | meaning |
|---|---|
| `key`, `frame`, `pass`, `draw` | where the draw came from (information only) |
| `w`, `h` | the render target size |
| `color` | the colour attachments' `MTLPixelFormat` values |
| `msl`, `fn` | the shader source and its fragment entry point (the base library's own) |
| `fill` | `rich` (textures and synthetic buffers filled so that optional paths run) or `zero` |
| `lights` | the light count a cluster cell gets in a synthetic light grid (`rich`) |
| `vary` | optional: how each interpolant varies over the screen (the generated vertex function makes them linear in the screen position) |
| `args` | one entry for each argument-buffer slot, by its `id` |

Each `args` entry has an `id` (the `[[id(n)]]` of `spvDescriptorSet0`) and a `kind`:

| kind | fields |
|---|---|
| `buffer` | `size`, and either `file` (raw bytes, such as a uniform dump) or `hex` |
| `tex` | `type` (`2d`, `2da`, `cube`, `3d`; taken from the shader's declaration), `fmt` (`MTLPixelFormat`), `w`, `h`, `d` (depth or layers), `mips`. The contents are random: finite values below 1 for float formats, random bits otherwise |
| `samp` | `min`, `mag` (linear or not), `mip` (0 none, 1 nearest, 2 linear), `wrap` (three of: 0 repeat, 1 mirrored repeat, 2 clamp to edge, 3 clamp to border, 4 mirror clamp to edge), `aniso`, `lodmin`, `lodmax`, `cmp` (optional: an `MTLCompareFunction` for `sample_compare` / `gather_compare`) |
| `texpool`, `samppool` | `n` entries of one `tex` or `samp`, laid out as the host's bindless pools (`{uint n; ulong seen; T e[n]}`) |

## Reading the numbers

- Time comes from the GPU's own clock, after warm-up rounds. Compare variants within one `run`, where they share the scene and the clock, rather than across runs.
- The ratio between variants carries over to the game better than the absolute time. A scene's random textures can send a shader down a cheaper path than the game's: one that discards or returns early on sky depth runs much faster on random depth.
- A variant that is not bit-exact changes behaviour. Read its `diff` line before taking its time.

## Function constants: `fsbench_fc.py`, `fsbench_fc.sh`

The function constants `FSBENCH_FC` must carry to time what a game runs: `IN_GAME_FC = "216=1,218=1,219=1"` (border off, pool mark off, sparse off: the host's specialization on the common non-sparse path), and `FALLBACK_FC = "216=1"` (only the unspecialized fallback pipeline; say so in the output if you use it). One copy: import it or source it, never hardcode an FC string; the module docstring says why (216=1 alone keeps code the game removes) and when to re-check it (a change to the specialization in `dm/gfx/nvn/nvn_mtl.m`). Reads, prints and writes nothing.

```sh
. research/fsbench/fsbench_fc.sh; FSBENCH_FC=$IN_GAME_FC fsbench stats <lib.metallib>
python3 -c 'import sys; sys.path.insert(0, "research/fsbench"); from fsbench_fc import IN_GAME_FC; print(IN_GAME_FC)'
```

## Pair runner: `pairbench.py`

Times two chains' libraries of the same fragment shaders straight from two library images (no translation or compile), on scenes built from a run's pass dump (T-191, T-269).

```
pairbench.py <run name>[,<run name>...] <out dir> [--max N] [--var DIR TAG] [--keys FILE]
```

For each fragment shader drawn at frame `PAIR_FRAME` of the named runs (most draws first), whose MSL differs between the base and R2 images: copies `<key>_b.{metallib,metal,json}` of both into `<out dir>/<key[:8]>/`, builds the scene (`fsbench.py scene`, base reflection, the run's `cb/` dumps), runs the reference once under Metal API + shader validation (a failure is written, not timed), then `fsbench run` in both arm orders (seeded random order). A reference that renders one constant value is skipped as a degenerate scene. `--var DIR TAG` instead compares the R2 image against `DIR/<key>.TAG.metallib` (+ `.metal`, and `DIR/<key>.TAG.direct.txt` as a direct-binding plan when present); `--keys` keeps only the listed keys (first column); `--max` stops after N timed shaders. Keys already in `summary.tsv` are skipped (resumable).

Writes (appends) `<out dir>/summary.tsv`: `key, run, draws, change order 1, change order 2, diff order 1, diff order 2, rf|vf` (columns 4/5 are always variant vs reference; column 8 `rf` = reference ran first in column 4's order), or a reason (`no scene`, `validation`, `constant reference`) in column 4. Prints a line per timed shader and `<n> timed into <out dir>/summary.tsv`.

Inputs: each run folder `PAIR_RUNS/<name>/` holds `game.log` from a run with `DM_NVN_PASSDUMP=<frame> DM_NVN_PASSDUMP_ALL=1` and the CB dump (`cb/`), as for `fsbench.py scene`.

| Variable | Default | Meaning |
|---|---|---|
| `PAIR_REF` | required | base library image (`b-<chain>` folder or `.img`); in `--var` mode the reference |
| `PAIR_R2` | `PAIR_REF` | the second image (the original tool always used `PAIR_REF` for both, so only `--var` compared anything; set this for a base vs R2 pass) |
| `PAIR_RUNS` | required | folder holding the run folders |
| `PAIR_FRAME` | required | the pass-dump frame (OoT example: `2400`) |
| `PAIR_FB` | required | the `fsbench` binary built from `fsbench.m` |
| `PAIR_SHADER_LIB` | `<repo>/dm/tools` | folder holding nxnative's `shader_lib.py` (its `view()` reads a library image) |
| `PAIR_PY` | this Python | interpreter for `fsbench.py scene` |
| `PAIR_FC` | `216=1` | `FSBENCH_FC` for every run; pass `$IN_GAME_FC` (above) to time the game's specialization (the default is kept from the original for its old callers) |
| `PAIR_MODE` | empty | `spec`: every arm as `<lib>@spec` (an MTL4 base with open colour state, then specialized) |
| `PAIR_SEED` | `1202` | seed of the arm-order shuffle |

```sh
PAIR_REF=<app>/Contents/Resources/msl/b-<chain> PAIR_RUNS=<work>/runs PAIR_FRAME=2400 PAIR_FB=<fsbench> \
PAIR_FC=$IN_GAME_FC python3 research/fsbench/pairbench.py <run> <out> --var <variant dir> N3 --max 20
```

Tests: `python3 research/fsbench/tests/test_merged_tools.py` (FC constants, shell copy, pairbench's env check and its nothing-to-time path with a stub `shader_lib`).
