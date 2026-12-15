# census: every translated shader of a game, counted

The census reads a built shader library (`b-<chain>.img`: one translated `<key>_b.metal` per guest shader) and writes one row per shader: its stage, its source family, and how often each translator idiom appears in its MSL. A second pass counts the FTZ flushes the chain emits and how many of them could go (F1). The rows of many games together make the **corpus**, which answers "how widespread is this idiom, in which games and stages?" before anyone changes the translator.

It is static: no game runs, nothing is compiled, no GPU is used. A whole library takes seconds to minutes of CPU.

```
python3 census_lib.py <library> <shader_map.tsv> <out.tsv> --patterns patterns.tsv
python3 f1reach.py --lib <library> [<nxnative>/dm/tools] > <out.f1.tsv>
zsh census_game.sh <name> <library> <shader_map.tsv> <out dir>          # both, here or on another Mac
python3 summarize.py <corpus dir> <out dir>                       # per-game summary
python3 tests/test_census_lib.py && python3 tests/test_summarize.py
```

Python 3.9+, standard library only. The library readers (`shader_lib.py`) come from this repo's `dm/tools`, or from the checkout `CENSUS_TOOLS` names.

## Files

| File | What it does |
|---|---|
| `census_lib.py` | One row per shader: `key, stage, family, variants`, built-in counts (lines, loops, half packs, precise, isnan, select, atomics, simd, sample/read/write/gather, idiv, cb/ssbo, border, derivatives, discard, …), compile status, and a `p_<name>` column per pattern. Its docstring defines every column. |
| `patterns.tsv` | The idiom regexes, `name<TAB>Python regex` (multiline), counted per occurrence in the translated body. |
| `f1reach.py` | Per shader: FTZ flushes (`bool c = abs(x) < FLT_MIN; float f = c ? 0.0 : x;`), how many are removable (every use is `* + -`, an fma argument or a compare) and how many must stay. |
| `census_game.sh` | Driver for one game: census + F1 into `<out>/<name>.tsv` and `<name>.f1.tsv`. With `CENSUS_REMOTE=<ssh host>` it copies the library to that Mac, runs there, pulls the tables back and deletes the copy (header lists the variables). |
| `summarize.py` | Turns the per-shader tables into `summary.tsv` (long format: game, title id, name, chain, stage, metric, shaders, hits) and `summary.md` (one table per game). |
| `corpus/` | The summary of the current corpus. The per-shader tables themselves (~80 MB for 10 games) are not kept in git. |

## The patterns

Each line of `patterns.tsv` names one thing the translator writes. They come in four groups:

| Group | Examples | Why they are counted |
|---|---|---|
| NaN and compare handling | `isnan`, `n3_unordered_cmp`, `n3_or_chain`, `n1_coord_nan_guard` | Maxwell/Ampere compare semantics the chain reproduces; candidates for cheaper exact forms |
| Float formulation | `ftz_flush_abs_flt_min`, `precise_clamp`, `fast_plain_clamp_saturate`, `rcp_1_0_x`, `fma`, `rsqrt` | Where an exact but cheaper Metal formulation might exist (T-200 op catalog) |
| Data movement | `half_unpack_as_type_half2`, `h2_packed_half_pack`, `as_type_bitcast`, `extract_bits_insert_bits`, `d1_guarded_cb_index`, `d4_word_index_2d` | Packing and indexing the guest's register and memory model costs |
| Control and memory | `r2_goto_flag_decl`, `s1_discard`, `b1_border_wrapper`, `raw_lookup`, `raw_base`, `atomic`, `simd_quad` | Structure the translator adds: goto flags, border wrappers, raw pool lookups |
| Phi locals | `phi_var_decl` | Uninitialized Function-scope locals (`float _2729;`). Ryujinx lowers IR phis to such locals before SPIR-V (SPIR-V has no `OpPhi`), and spirv-cross writes them without a value, unlike SSA temps (`T _n = …;`). Approximates where PhiElimination (T-335) acts; other uninitialized locals count too, so it is not an on/off diff |

A pattern added later only appears in tables made after it; `summarize.py` leaves it out for older games instead of writing zero.

## Pipeline

```
 game NSP / NUP
      │ shader_split.py
      ▼
 pkg/ (guest SASS records)  +  profile tables (shader_map, shader_facts, shader_pairs, …)
      │
      │ dmsh_build.py  ◄── DMSH_CHAIN: the translator and dmsh_* tools (one version for every game)
      ▼                    + the profile's inputs (in each shader's cache key)
 library b-<chain>.img   (<key>_b.metal, .json, .metallib per shader)
      │
      ├──► census_lib.py + patterns.tsv ──► <game>.tsv      one row per shader, idiom counts
      ├──► f1reach.py ────────────────────► <game>.f1.tsv   FTZ flushes per shader
      │         (census_game.sh runs both, here or on the iMac)
      │
      ▼
 corpus dir: <game>.tsv, <game>.f1.tsv, <game>.chain, sources.tsv
      │
      ├──► Q corpus (OoT harness ctx_query: reads the TSVs directly; there is no database)
      └──► summarize.py ──► corpus/summary.tsv, summary.md
```

## How it differs from the other shader tools

| | census | [shaderstats](../shaderstats/README.md) | [fsbench](../fsbench/README.md) | hot-set idiom counts |
|---|---|---|---|---|
| Input | Every shader's MSL in a library | Guest SASS and its MSL, for a sample or a hot set | One shader and a scene file | A game's hot shaders, weighted by frame-time share |
| Method | Regexes on text | Compiles MSL to LLVM IR (`expansion.py`), compares with SASS | Compiles and times one draw on the GPU | Regexes, weighted |
| Answers | How widespread: how many shaders, how many times | How much the translation expands the guest code | What one change costs in one shader | What is worth optimizing first |
| Cost | Seconds to minutes, CPU | One compile per shader | One GPU run per variant | Seconds, needs a frame capture |

The census says how far a change would reach. Whether the shaders it reaches are drawn, and what they cost, comes from frame captures, fsbench and in-game A/Bs.

## Chains

The census counts the text the translator wrote, so its numbers belong to one chain:

```
 chain A ──dmsh_build──► b-A.img ──census──► counts(A)
 chain B ──dmsh_build──► b-B.img ──census──► counts(B)      a translator change moves the counts:
                                                            PhiElimination on drives phi_var_decl toward 0
```

- **Comparing games**: the corpus mixes libraries built on different chains (the `Chain` column of `corpus/summary.md`; `?` where it was not recorded). That is fine for "is this idiom common", not for exact numbers.
- **Measuring a change**: build two libraries from one chain, the change off and on, and census both; or compare the translator's output per shader directly, as the T-335 reach scan did.
- **Reading a library**: `shader_lib.py` must understand the library's format. Use an nxnative checkout at or near the library's commit (`CENSUS_TOOLS`, or `CENSUS_REMOTE_TOOLS` on another Mac).
- **Recording the chain**: the per-shader tables do not carry it. `summarize.py` takes it from `<game>.chain` (first word: the chain hash) or from the last `sources.tsv` row for the game (`name<TAB>library path<TAB>date`; the hash is the `b-<hash>` in the path). Write one of them when you add a game.

## Adding a game

1. Build or find its library and the `shader_map.tsv` it was built with (`<build>/shader/<dir>/profile/<id>/` or `<build>/runprofile/<id>/`).
2. `zsh census_game.sh <title id> <library> <shader_map.tsv> <corpus dir>`; for a large library on a Mac with little disk, run it on another one with `CENSUS_REMOTE`.
3. Record the chain (`<corpus dir>/<title id>.chain`), add the name to `GAMES` in `summarize.py` if missing, and rerun `summarize.py <corpus dir> corpus`.
