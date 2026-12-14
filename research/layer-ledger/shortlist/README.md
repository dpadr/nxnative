# shortlist: hot shaders from a pass capture (T-348)

- `apportion.py`: splits each pass's exact GPU time (passes.tsv gpu_b/gpu_e) across its programs by draw count (exact for single-program passes).
- `shortlist.py`: ranks programs into a hot-shader TSV joined with AGX stats (stats.jsonl) when present.
- `rank.py`: ranks ledger shaders by the layer that adds the most instructions.
