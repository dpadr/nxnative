# T-367 post-main spill and near-104r census

Compiler statistics (registers, spill, instructions, compute threads) for the hot shaders of a current-main OoT library, ranked by GPU pass time, with each shader tagged for the guest-memory (UMA) paths so the remaining spill can be told apart. The method follows T-349 P10 (`../../uma/performance/spill`) without its direct/dense arms.

Steps (chain 78da4208e6ca, main 8cd1c1e91b):
1. iMac: `imgx.py ls <b-chain.img> names.txt`, then `imgx.py x <img> keys.txt <dir>` extracts only the chosen keys (their `.metal`, `.json` and libraries, without `_bp` pulling libraries) instead of copying the whole image. `stagemap.py <img> stages.tsv`: each key's stage, `pc_paired` and mesh stage, used for pairing mesh shaders. Both need the repo's `dm/tools/romfs.py` beside them.
2. Hot list: the T-333 Kokiri (`runs/t333-kk4`) and Castle Town (`runs/t333-ct`) programs. A program's weight is the per-frame ms of the `counters_pass` stage a+c passes that name it (a pass counts for its vs and its ps), so weights rank shaders and don't add up. `meshpairs.py` pairs P10's 12 mesh and 1 object shaders with `stats_chain.mesh_pairs` and the profile's `shader_pairs.tsv`.
3. Air (the queue's run lane): `run.sh check`, then `run.sh stats`. `measure.py` runs own-stage stats (ps `stats`, vs `vstats`, cs `cstats` with the shader_facts local size, ms/ts `mstats`) and each vertex shader with its most frequent fragment partner (`vpair_stats`). FC = `IN_GAME_FC`. It resumes from `stats.jsonl` / `pairs.jsonl`. `T367_ROOT`, `T367_ONLY` and `T367_PAIRS` are knobs for smoke tests.
4. `report.py` writes `stats.tsv`, `spill.tsv`, `cliff.tsv` (regs 105-120 / 85-96 / 65-72 at spill 0), `pairs.tsv`, `helpers.tsv` and `summary.txt`.

UMA tags in `helpers.tsv`:
- `uma_live`: calls to `dmsh_raw_find` (noinline), `dmsh_raw_base`, `dmsh_raw_last` and `dmsh_storage_offset`.
- `raw_cache_refs`: the range-cache registers passed by reference into `dmsh_raw_base`.
- `sparse_dead`: sparse storage paths, compiled out under FC 219=1.
- Not UMA: `spvUnsafeArray` thread arrays, plus `dm_atomic_add_f32` and `dm_lg_read_abort`, the other noinline helpers.

A tag shows a shader contains a UMA path; it doesn't prove that path causes the spill. Proving it takes a direct-addressing arm, as in P10.

Limits:
- Metal reports only the fragment stage of a mesh pipeline, so mesh and object shaders get no counters of their own.
- AGX numbers need an Apple GPU, so the stats step runs on the Air. The iMac's Metal toolchain can compile M2 binaries offline (`applegpu-nt -arch applegpu_g14g`), but their `__GPU_STATS_MD` section came out empty (open).
