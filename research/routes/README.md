# Input Routes (`research/routes/`)

Sanitary, text-only controller input scripts (`*.keys`) and route notes (`README.md`) organized by 16-hex game title ID (`research/routes/<title_id>/`).

## What is here (and what is not)

- **Included:** Plain UTF-8 `*.keys` frame-indexed input scripts and per-game `README.md` notes describing the scene, frame window, and launch flags.
- **Excluded:** Save-data directories (`save_*`), binary files, ROM assets, and shader packages. Those remain strictly in local external storage (e.g. `/Volumes/2TB/nxnative-external/testpacks/<title_id>/routes/save_*/`).

## Pairing with local saves

Each route in `research/routes/<title_id>/<route>.keys` pairs with its corresponding local save directory on external storage:

```text
<testpacks>/<title_id>/routes/
  save_<scene>/          # local save state (never committed)
  <route>.keys           # mirrored here in research/routes/<title_id>/
  README.md              # mirrored here in research/routes/<title_id>/
```

Pass the `.keys` file via `DM_KEYS=<path>` alongside the matching save folder when driving `dmhost` for deterministic captures, passdumps, or A/B runs.
