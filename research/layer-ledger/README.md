# layer-ledger: where a shader grows, layer by layer (T-348)

For each shader: counts at every layer of the translation chain, one TSV row per (shader, layer):
SASS (guest SM86 record) → Ryujinx IR after SSA / Optimizer / TransformPasses / all passes → SPIR-V → MSL (main0 + helpers)
→ AIR (`metal -O1 -emit-llvm`) → AGX (fsbench stats, from a file: needs an Apple GPU). Columns: `instr regs live branches loads
cbuf tex addr64 notes`; the layer definitions are in `ledger.py`'s docstring.

The chain has no IR dump. The ledger gets one without touching the chain: `ryujinx/0001-ir-ledger-dump-<base>.patch`
(IrLedger.cs + 5 hook lines in TranslatorContext.cs; off unless `DMSH_IRDUMP=<file>`) is applied to a **research copy** of the
translator source, built as a plain dll. `capture_run.py` runs the commit's own `dmsh_build.py` unchanged (its tool-lock check
on, the committed translator doing the real work) and tees each translator call: per job it saves the job, guest code and stock
SPIR-V, re-translates the job with the research dll for the IR dump, and records whether the research SPIR-V is byte-identical
(`<key>.spvmatch`; it must say `same`, which shows the dump only observes).

## Run (iMac, `~/kit/t348`)
```
# once per commit: nx2/ = git archive <commit> dm scripts, + the game's shader tables matching its package, + the lock's spirv-cross
# research translator: copy ryujinx + dmsh_xlate source, git apply the patch (re-anchor the hooks if TranslatorContext moved), then
DOTNET_ROOT=~/kit/dotnet10 ~/kit/dotnet10/dotnet build -c Release -o ~/kit/t348/xlate_ir2   # in dm/gfx/tools/dmsh_xlate
imac_build.sh  <game id> <keys file> <out dir> [pkg dir]      # translate the keys (+ their pair dependencies), capture
imac_report.sh <game id> <keys file> <out dir> [pkg dir] [LABEL=stats.jsonl|tsv ...]   # → <out dir>/ledger.tsv + chain lines
```
AGX rows come from `t323/stats_chain.py` stats.jsonl (ps/cs) and `t323/pragmata/stats_vs.py` (vs), run on the Air over the
ledger's own library, or from a T-323 stats / join TSV (label says which chain).

## Pitfalls (found 12-13)
- **Tables must match the package.** A shader_map from another package split shifts record indices (OoT: nxC's map on the
  Dec 1 package put b1f06157 one record off). `ledger.py` checks the SASS record against the code the translator got: `rec=ok`.
- **Use the commit you mean.** A stale local main gave a 3-month-old chain (PRAGMATA: 26 of 33 hot shaders failed there).
- Main packs the library into `b-<chain>.img`: pass `--tools <nxnative>/dm/tools` (imac_report.sh does).
- MSL counts stop at the first entry variant (`main0_u`, `main0_z`, `main0_gs`): one runs per pipeline; the file holds 1-3.
- MSL `live` is agx_check.py's crude SSA proxy (vector components weighted), not comparable 1:1 with IR `live` (scalar SSA).

Tests: `python3 -m unittest discover -s research/layer-ledger/tests` (synthetic; no translator or compiler).
