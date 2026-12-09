# DM_NVN_SHADER_ALT host patch

Pinned base: `f2b1d20fc10081b0a59e911f79eea9c84036e4e4` (origin/main, 2026-12-09).
Apply: `git checkout -b alt f2b1d20fc && git am research/fsbench/patches/0001-*.patch` (`git apply --check` first).

**What it does** (diagnostic, off by default): `DM_NVN_SHADER_ALT=<dir>` makes any shader key with `<key>.metallib`
in `<dir>` draw with that variant instead of the game's. `DM_NVN_SHADER_ALT_AB=ab` (also `ab:<k>/<n>`; `=0` loads
but never draws; default always on) alternates variant/game with the `DM_AB` phases (phase 0 = game's), so both
run in one process. Variants keep the game's reflection json; one with other side libraries (`_bx _bf _bp _bv`),
entry points or argument-buffer size is refused with a `[RED]` line. Variant pipelines are never written to
prewarm lists or the user's record. Pairs with fsbench / `mk_probe_libs.py` for producing variants.

**Files touched:** `dm/gfx/nvn/nvn_mtl.m` (NvShader `altdir/alt/alt_tried`, NvProg `alt/alt_state`, `shader_load_zd`,
`sh_dir`/`sh_alt`, `alt_dir/alt_get/prog_alt`, `prog_get_base` split, record guards), `dm/gfx/tests/Makefile`,
new `dm/gfx/tests/t_shader_alt.m`.

**Port notes vs the old branch (6 commits squashed into one):** upstream now has multi-library `msl_dir_at(msl_lib)`
(side libs use `sh_dir`), content-digest library names (so the old `lib_name` `alt/` prefix hunk is not needed),
`prog_get` is a macro over `prog_get_ref`/`prog_get_v` (fast path re-applies `prog_alt`), and `fn_u/fn_m/fn_d`
no longer exist (entry-point equality compares `tf_fn geo_fn early_fn u_name discard_fn`). The twin copies
`sh`, `gs_miss`, `stages` only; geometry/tess/ray programs are not specially handled (untested).

**Verified:** `make -C dm/gfx/tests GAME=0400486024DEC000 check_t_shader_alt`: 11 checks, 0 failed (Air, M2).
**Not built/run:** the Mac host (`dm/host`) and iOS; other dm/gfx tests; no game run, so no in-game A/B yet.
**Docs not included:** the source branch's commits touched no docs; `docs/env_switches.tsv` / `shaders.md` /
`symptoms.md` / game README entries for this switch do not exist there, so they still need writing.
