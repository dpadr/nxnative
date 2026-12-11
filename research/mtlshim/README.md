# mtlshim: what dmhost asks Metal for, without a host change

mtlshim is a dylib you insert into an unmodified dmhost with `DYLD_INSERT_LIBRARIES`. It swizzles the Objective-C classes behind the host's Metal 3 and Metal 4 calls. It records each render pipeline's *recipe* when the pipeline is created, and it logs per-draw state for a window of frames.

- **Per-draw probe** (`MTLSHIM_OUT`): one row per draw in the window, with the encoder label, the bound pipeline's vertex and fragment function names (for example `main0` or `main0_u`), the library, every function-constant value the host set, the inferred build path, alpha-to-coverage, sample count, colour attachments (format, blending, write mask, blend factors) and depth-stencil state.
- **Recipe recorder** (`MTLSHIM_RECIPES`): one row per pipeline created, with the API, the base (for specializations), compile ms, functions and constants, and descriptor state. A later fsbench replays these rows (T-341).

It loads only into a binary that dyld allows to take inserted libraries. The dmhost in the Mac apps qualifies: it is ad-hoc signed (`codesign -dvv`: `flags=0x2(adhoc)`), with no hardened runtime, no library validation and no entitlements. Never re-sign a play app to make it load.

## Build and test

```bash
make            # build/mtlshim.dylib (arm64, no ARC)
make test       # build/t_mtlshim (a small Metal 4 program shaped like the host) run with the shim; tests/check_draws.py checks the rows; build/test.ok = the passing dylib's sha256
```

`make test` needs an Apple GPU with Metal 4 (the Air; the iMac only compiles).

## Use

```bash
DYLD_INSERT_LIBRARIES=<abs>/build/mtlshim.dylib MTLSHIM_FRAMES=1900:2 MTLSHIM_OUT=draws.tsv MTLSHIM_RECIPES=recipes.tsv MTLSHIM_LOG=shim.log <dmhost ...>
```

With route4.sh, put the variables on the run line among the `DM_*` words: route4 hands them to `env` before dmhost. Without `MTLSHIM_OUT`, `MTLSHIM_RECIPES` and `MTLSHIM_LOG`, the shim loads but hooks nothing.

- `MTLSHIM_FRAMES=<first>:<count>` sets the window in the host's own frame numbers. The shim uses `g_cur_frame`, the frame the encoding thread is on. `DM_NVN_PASSDUMP`'s `F` numbers use the same counter, so a pass dump of the same frames lines up. The variable is static, but `mtl_set_frame` is exported, and the shim finds the variable by decoding the `adrp / add / stlr x0` at the head of that function. If the decode fails, the shim falls back to `dm_nvn_frame_count()`, the game's present count, which can lead the encoder by a frame. The shim log says which source it used. The shim cannot count presents or commits instead: a headless run never presents, and there are about 27 commits a frame.
- `MTLSHIM_LOG` lists each hooked class with its selectors, the frame source, and at the end of the window the counts: draws, draws whose pipeline has no recipe, draws whose fragment constants were never seen, and pipelines recorded. Without it the log goes to stderr (game.log).

## Columns

`draws.tsv`: `frame enc label draw kind prim count instances recipe api base vs vs_lib vs_fc fs fs_lib fs_fc path a2c samples colors depth_cmp:write:stencil_front:back`

- `label` is the encoder's label at `endEncoding`. With `DM_NVN_ENC_LABEL=1` the host labels each pass `p<NN> <W>x<H> <fragkey8> d<draws>` just before it ends the pass.
- `kind` is one of `draw`, `indexed`, `indirect`, `indexed-indirect`, `mesh`, `mesh-threads`, `mesh-indirect` or `icb`. `count` is the vertex or index count (threadgroups for mesh); indirect draws show 0.
- `api` is how the pipeline was made: `mtl4c` (MTL4Compiler), `mtl4c-spec` (a specialization of the unspecialized base in `base`), `mtl4arch` (an MTL4Archive lookup), or `mtl3` (MTLDevice). Async variants end in `-async`.
- `vs_lib` / `fs_lib` give the library's name from the host's own tags: the file name (`g_lib_file`), else the content digest (`g_lib_tag`). The shim reads both keys from dmhost's symbol table. Without them it gives the library's pointer.
- `fs_fc` holds the constants as `index=value` sorted by index (bools 0/1, uints ≥ 0x10000 as `x…`). After `|` comes the history of values that a later set changed (`218:0>1;`). The shim copies the history with the values object (`copyWithZone:`), because the host copies one to make its variants.
- `path` is the host's builder, inferred from the fragment's constants (nvn_mtl.m @4558d6a9, dmsh_abi.h: 216 border, 217/221 blend words, 218 pool mark, 219 sparse off):
  - `direct`: fn_load's base, 218=0 and 219=0 set once (:10858-10859).
  - `pre_fn`: the pair archive's specialization, a new values object with 216=1, 218=0, 219=1 (:16963-16967).
  - `fn_off`: fn_load's per-draw variant, a copy of the base with 216, 218 or 219 turned on, so a changed value appears in the history (:10919-10933).
  - `nofc`: none of 216, 218 or 219 is set.
  - `unknown`: the values object was never seen.
  - `norecipe`: the pipeline was made by a call the shim does not hook.
- `a2c` is the Metal 4 `MTL4AlphaToCoverageState` (0 off, 1 on) or the Metal 3 bool.
- `samples` is `rasterSampleCount`. Metal has no dynamic sample mask: a shader `[[sample_mask]]` output lives in the function, not in the pipeline.
- `colors` holds `index:pf<MTLPixelFormat>:<off|on|unspec>:m<writeMask>[:srcRGB.dstRGB.opRGB/srcA.dstA.opA]` per attachment.
- `depth_cmp:write:stencil_front:back` holds the MTLCompareFunction, depth write, and the stencil compare/write mask per face (`-` when unset), or `none` when no depth-stencil state is bound.

`recipes.tsv`: `recipe api ok ms base label vs vs_lib vs_fc fs fs_lib fs_fc path a2c samples colors`

## Cost

Outside the window, a draw costs one load and a compare, and creation hooks run once per pipeline. Inside the window, each draw takes a lock and formats a row. Never use a shim run as a timing.

## Hooks

The shim interposes `MTLCreateSystemDefaultDevice` and `MTLCopyAllDevices`, then hooks classes as it meets objects:

- **Device:** compiler, archive, library, command buffer, queue and depth-stencil creation, and Metal 3 pipeline creation.
- **MTLFunctionConstantValues:** the setters, `copyWithZone:` and `dealloc`.
- **MTL4Compiler:** render pipelines, synchronous and async, including specialization.
- **MTL4Archive:** render pipelines.
- **MTLLibrary:** `newFunctionWithName:constantValues:error:`.
- **Command buffers (Metal 4, and Metal 3 through its queues):** render encoders.
- **Render encoders:** `setRenderPipelineState:`, `setDepthStencilState:`, every draw selector, and `endEncoding`.

Each replacement captures its class's original IMP, and a thread-local guard keeps a subclass + superclass pair from recording twice. Compute pipelines are not recorded yet; use 2 will add them.
