# sm86: Switch 2 (SM86 Ampere) and Switch 1 (SM53 Maxwell) SASS census

Offline tools for decoding NVIDIA guest shader binaries directly from `BTCDBTCD` packages (both Switch 2 NVN2 SM86 Ampere and Switch 1 NVN1 SM53 Maxwell), joining them against Apple AGX compiler stats, and summarizing cross-game opcode, register, and feature distributions. Nothing runs on the GPU and no game is launched; pure Python 3.9+ stdlib.

| Tool | What it does |
|---|---|
| `decode_sass.py` | Batch-decodes all (or a `--keys` subset of) shaders from `<shaders>/pkg/` + `shader_map.tsv` using Ryujinx's Ampere (`*Ampere*.cs`) and Maxwell (`InstTable.cs`) opcode tables; emits the 52-column SASS census TSV. Also wraps `dm/tools/nvdisasm_shader.py` via `--nvdisasm-key` for single-shader disassembly. |
| `join_agx.py` | Joins a per-game SASS decode TSV with a deduped AGX compiler stats TSV (`fsbench stats`), computing `r_instr`, `r_regs`, `r_br`, `r_tex`, `r_ld`, register-pressure-vs-spill buckets, Pearson correlations, and feature tags. |
| `summarize.py` | Aggregates per-game SM86/SM53 decode TSVs into compact `corpus/summary.md` and `corpus/summary.tsv`, including an explicit coverage table against `LIBRARY.md`. |

Committed cross-game results live in [corpus/summary.md](corpus/summary.md) and [corpus/summary.tsv](corpus/summary.tsv). Raw multi-MB per-shader decode TSVs stay in the external testpacks (`<testpacks>/<title_id>/sm86/`).

Tests: `python3 -B -m unittest discover -s research/sm86/tests` (synthetic inputs, no game files or GPU required).

## How it fits with other tools

- **[`dm/tools/nvdisasm_shader.py`](../../dm/tools/nvdisasm_shader.py)** disassembles one shader at a time with NVIDIA's `nvdisasm` (via Lima on macOS) for line-by-line inspection. `decode_sass.py` handles whole-corpus census across tens of thousands of shaders in seconds without `nvdisasm`, and can delegate individual keys to `nvdisasm_shader.py` with `--nvdisasm-key`.
- **[`research/shaderstats/`](../shaderstats/README.md)** compares guest SASS against translated MSL/AIR (`expansion.py`, `analyze_sass_msl.py`, `corpus_raw_lookup.py`).
- **[`research/hotset-5way/`](../hotset-5way/README.md)** consumes the same 52-column TSV schema (`decode_maxwell.py` / `compare_5way.py`) to compare guest SASS against 5 translation arms on hotsets.

## Usage

### 1. Decode a game's guest shaders

```bash
python3 research/sm86/decode_sass.py \
    --shaders <testpacks>/<title_id>/shaders \
    --ryujinx <nxnative>/dm/third_party/ryujinx \
    --out <testpacks>/<title_id>/sm86/<title_id>.tsv
```

- `--arch auto` (default) auto-detects NVN2 (SM86) vs NVN1 (SM53) per record; pass `--arch sm86` or `--arch sm53` to force one.
- Pass `--keys hotkeys.txt` to decode only a hotset, or `--limit 100` for a quick smoke check.
- `RYUJINX_DIR` stands in for `--ryujinx`.
- Single-shader `nvdisasm` wrapper:

```bash
python3 research/sm86/decode_sass.py --pkg-dir <build>/shader/pkg --nvdisasm-key 1e4d2630d24846d0 --lima nvtools
```

### 2. Join SASS census with AGX compiler stats

```bash
python3 research/sm86/join_agx.py \
    --sm86 <testpacks>/<title_id>/sm86/<title_id>.tsv \
    --agx <work>/stats-dedup.tsv \
    --out <work>/agx-sm86-join.tsv \
    --report <work>/agx-sm86-join.md \
    [--vs-ok]
```

### 3. Build cross-game corpus summary

```bash
python3 research/sm86/summarize.py \
    --testpacks-dir <2TB>/nxnative-external/testpacks \
    --library <2TB>/nxnative-external/LIBRARY.md \
    --out-md research/sm86/corpus/summary.md \
    --out-tsv research/sm86/corpus/summary.tsv
```

When a testpack's `sm86/` folder has both a full-corpus `<title_id>.tsv` and a partial `sm86_<game>.tsv`, `summarize.py` selects the full-corpus file automatically and records each game's scope (`full` vs `hotset`).

## Schema (52 columns)

`key`, `package`, `index`, `stage`, `source`, `status`, `error`, `file_bytes`, `inst_len`, `c1_bytes`, `sm86_regs`, `max_r`, `max_ur`, `tg`, `sph_type`, `sph_ver`, `shader_type`, `sph_lmem`, `crs_size`, `insts`, `predicated`, `pred_pct`, `cbuf_inline`, `ldl`, `stl`, `lmem_ops`, `ldg`, `stg`, `atomg`, `atoms`, `suatom`, `atom_total`, `lds`, `sts`, `smem_total`, `bra`, `bar`, `shfl`, `vote`, `warp`, `bar_warp`, `fp16_alu`, `fp16_cvt`, `fp16`, `fp16_pct`, `tex`, `ald`, `ast`, `ipa`, `unknown`, `cats`, `top_ops`.

For Switch 1 (SM53), `sm86_regs` holds the NVN1 control-section register count (falling back to `max_r + 1`), and `cats` is tagged `MAXWELL_SM53`. For Switch 2 (SM86), Ampere `HADD2.F32 Rd, -RZ, Rb.H0_H0/.H1_H1` (half→float unpack, T-322) is classified under `FP16_UNPACK` / `fp16_cvt` rather than packed FP16 ALU.
