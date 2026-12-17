# hotset-5way: 5-way hotset compiler-stat comparison (T-369)

Offline tools to generate MSL transform arms (`ustack` = P9 + U1–U6, `ab9` = +bit-exact unhoistable discard) for a game's shader hotset, decode Switch 1 Maxwell SM53 guest shaders into the SM86 reference schema, and join all 5 columns (**Guest SASS [SM86/SM53]** vs **Base** vs **Phi [T-335]** vs **U-stack [T-349]** vs **+AB-9 [T-367]**) with paired VS/PS `vpair_stats.tsv` support.

Nothing runs on the GPU here; AGX compiler stats (`stats_ps_cs.tsv`, `vpair_stats.tsv`) are produced separately on an Apple GPU with `fsbench` using the game's `FSBENCH_FC`.

## Files

| Tool | What it does |
|---|---|
| `gen_ustack_ab9.py` | Rewrites `<dir>/arms/base/src/<key>_b.metal` into `arms/ustack/src/` (U1–U6) and `arms/ab9/src/` (+AB-9 for PS with `discard_fragment()`), writes `ustack_keys.txt`, `ab9_keys.txt`, and `manifest.json`. |
| `compare_5way.py` | Joins guest SASS TSV + AGX arm stats (`stats_ps_cs.tsv`, `vpair_stats.tsv`) + `manifest.json` into `compare_summary.md`, `compare_all.tsv`, and `pairs_compare.tsv`. |
| `decode_maxwell.py` | Offline Switch 1 NVN1 (Maxwell SM53) shader decoder from guest `pkg/` files using Ryujinx's `InstTable.cs`; outputs the same TSV schema as the SM86 decoder for `compare_5way.py`. |

## Usage

```sh
# 1. Generate ustack and ab9 MSL arms (dry-run first to verify invariants)
python3 research/hotset-5way/gen_ustack_ab9.py --dir <hotset_dir> --title "<Game>" --dry-run
python3 research/hotset-5way/gen_ustack_ab9.py --dir <hotset_dir> --title "<Game>"

# 2. (Switch 1 games only) Decode Maxwell SM53 guest shaders
python3 research/hotset-5way/decode_maxwell.py \
    --keys <hotset_dir>/keys.txt \
    --shader-map <tables>/shader_map.tsv \
    --pkg-dir <shaders>/pkg \
    --inst-table <nxnative>/dm/third_party/ryujinx/src/Ryujinx.Graphics.Shader/Decoders/InstTable.cs \
    --out <hotset_dir>/sm53.tsv

# 3. After running fsbench stats on each arm (arms/<arm>/{stats_ps_cs.tsv,vpair_stats.tsv}), compare all 5 ways
python3 research/hotset-5way/compare_5way.py \
    --dir <hotset_dir> \
    --sm86 <hotset_dir>/sm86.tsv \
    --title "<Game> (<title_id>)" \
    --guest-label SM86
```

## Expected hotset layout

- `<dir>/keys_by_stage.tsv`: columns `key`, `stage` (`PS`/`VS`/`CS`), `ms_f_sum`, `count_f_sum`
- `<dir>/pairs.tsv`: columns `vs_key`, `ps_key`, `ms_f`, `count_f` (optional `passes`)
- `<dir>/arms/base/src/<key>_b.metal` and `<dir>/arms/base/lib/<key>_b.json`
- `<dir>/arms/<arm>/{stats_ps_cs.tsv,vpair_stats.tsv}` for each arm in `--arms` (default `base,phi,ustack,ab9`)

## Tests

```sh
python3 -m unittest discover -s research/hotset-5way/tests
```
