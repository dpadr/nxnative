# shaderstats: static shader size and shape, guest against translation

Three offline tools that compare a game's guest shaders (Ampere SASS) with the MSL the chain translated them to. Nothing runs on the GPU and no game is started; only `expansion.py` compiles MSL (to LLVM IR, with `xcrun metal`).

| Tool | Question |
|---|---|
| `expansion.py` | How many AIR instructions does each translated shader cost per guest instruction? How many raw pool lookups does it carry? |
| `analyze_sass_msl.py` | Across several games' hot shaders, what is the SASS instruction mix (FP16, uniform datapath, warp ops, modifiers) against the MSL idioms it became? |
| `corpus_raw_lookup.py` | Which shaders of a translated library do raw global lookups (`dmsh_raw_find` / `dmsh_raw_base`), and how many sites? Tags a per-game corpus TSV with the answer. |

Tests: `python3 -m unittest discover -s research/shaderstats/tests` (synthetic inputs, no compiles).

## expansion.py

```bash
python3 research/shaderstats/expansion.py keys.txt --game <nxnative>/dm/games/<title ID> \
    --pkg <build>/shader/pkg --cas <build>/shader/cache/cas.db [--jobs 8] > expansion.tsv
```

- Reads: the keys file (one 16-hex dm_ctl key per line, optionally `<key>\t<weight>`; `-` = stdin); the profile's `shader_map.tsv` (key → package, record, stage); the guest packages in `--pkg` (records split on `BTCDBTCD`); the translated `<key>_b.metal` from `--cas` (the build's shader cache, read-only).
- Prints a TSV on stdout: `key, stage, guest_insts, msl_lines, air_insts, ratio_air_per_guest, raw_helpers, raw_helper_calls`. Guest instructions leave out NOPs and the trailing self-branch; AIR counts main0 and non-inlined helpers, not the entry variants (`main0_u`, `main0_z`, ...). A key with no MSL in the cache prints `None` columns.
- Env: `EXPANSION_GAME`, `EXPANSION_PKG`, `EXPANSION_CAS` stand in for the three flags. Example values for a game: `--game dm/games/0400486024DEC000 --pkg <game build>/shader/pkg --cas <game build>/shader/cache/cas.db`.
- Needs Xcode's `metal` (the compile uses dmsh_build's Mac flags `-O1 -fpreserve-invariance -fwrapv`).

## analyze_sass_msl.py

```bash
python3 research/shaderstats/analyze_sass_msl.py --root <work>/sassmsl \
    --img gameA=<build A>/shader/cache/b-<chain>.img --msl-dir gameB=<folder of *_b.metal>
```

- Reads `<root>/disasm_manifest.tsv` (columns `game, rank, key, stage, status, inst_bytes`), `<root>/<game>/sass/<key>.sass` (nvdisasm listings) and `<root>/<game>/msl/<key>_b.metal`. MSL missing there is copied in first from each `--img GAME=IMG` (translated library images; needs `romfs` from an nxnative checkout: `NXNATIVE_TOOLS=<nxnative>/dm/tools`), then from each `--msl-dir GAME=DIR` (`<key>_b.metal` or `<key>.metal`). Both flags repeat.
- Writes `<root>/summary.tsv` (one row per shader: SASS counters, MSL counters, MSL-statements-per-SASS-instruction ratio) and `<root>/<game>/msl/`.
- Prints per game (in manifest order): SASS and MSL size percentiles, modifier / FP16 / FP32 / integer / uniform / warp / memory totals, MSL idiom counts, the five largest ratios, the three most FP16-heavy shaders and the twelve commonest opcodes.
- Env: `SASS_MSL_ROOT` stands in for `--root`.

## corpus_raw_lookup.py

```bash
NXNATIVE_TOOLS=<nxnative>/dm/tools python3 research/shaderstats/corpus_raw_lookup.py scan <lib> scan.tsv
python3 research/shaderstats/corpus_raw_lookup.py merge scan.tsv <corpus>/<game>.tsv
```

- `scan <lib> <out.tsv>`: reads a translated library (`b-<chain>.img` or its folder, through `shader_lib.view`; `NXNATIVE_TOOLS` points at a `dm/tools` that has `shader_lib.py`) and writes `key, stage, p_raw_lookup, p_raw_base, p_raw_find_fn` with `# lib`, `# chain`, `# stamp` header lines. `p_raw_lookup` = raw lookup sites in the busiest entry point (calls of `dmsh_raw_find` / `dmsh_raw_base` or any helper reaching them), `p_raw_base` = direct `dmsh_raw_base` calls, `p_raw_find_fn` = 1 when the shader defines `dmsh_raw_find`. Prints the shader and hit counts; a library with no raw lowering anywhere gets a `[RED]` stale line.
- `merge <scan.tsv> <corpus.tsv>`: adds or replaces those three columns in a corpus TSV (keys the scan lacks stay blank), backs the corpus up once as `<corpus>.bak-t326`, writes `<corpus base>.raw_lookup.src` (which library and chain), and prints `<n>/<m> rows tagged`. It refuses a scan with no raw lookups at all.
