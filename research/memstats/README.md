# memstats: memory and residency readers for a host run

Three offline readers for a run folder (the host's `game.log`, plus `frames.tsv`, `memstat.tsv`, `vmstat.tsv` and footprint snapshots when present). They print text and write nothing to the run folder.

| Tool | Question |
|---|---|
| `pagercensus.py` | Does the guest pager have enough cold, never-addressed memory to be worth it (go line 1 GB at steady play)? |
| `mem9read.py` | Where is the process's memory, and what can a 16 GB Mac take back under pressure (DROP, WRITE+DROP, COMPRESS/SWAP, PINNED, PURGE)? |
| `reschurn.py` | Does residency-set churn (commits, adds, removes) rise in the windows with SYNC-STALL frames, and which host sites add the most? |

Tests: `python3 -m unittest discover -s research/memstats/tests` (synthetic run folders).

All three print a `conditions:` line first when `runcond.py` (the run-conditions helper) is found in `RUNCOND_DIR` or beside the script; without it they say `conditions: not read` and go on (`reschurn.py` prints none).

## pagercensus.py

```bash
python3 research/memstats/pagercensus.py <run folder>
```

- Reads `<run>/game.log`: the `[mem] guest pager census at N s: ...` lines (host run with `DM_GUEST_PAGER_CENSUS=1` or `2`) and the first `[longframe]` of 250 ms or more past frame 300 (the load).
- Prints every third census line as a table (MB), medians for 30-60 s after the load and for steady play (from 120 s after the load, or from 180 s with no load), the never-addressed rule's share, the go / no-go for mode 1 (protected and unwritten: an upper bound) and mode 2 (probes: reads counted), and the census cost. Exit 1 with `no census lines` when there are none.

## mem9read.py

```bash
python3 research/memstats/mem9read.py <run folder> [census run]
```

- Reads from `<run>`: `fp-<label>.txt` (`footprint <pid>` snapshots), `memstat.tsv` (`DM_MEMSTAT`), `vmstat.tsv` (the Mac's counters each second: columns time, pageins, pageouts, swapins, swapouts, -, compressor pages, swap used, wired pages; 16 KB pages), and `game.log`'s `[mem] guest file:`, `[nvn-mtl] memory up to frame`, `[nvn] residency set up to frame`, upload staging, released render targets and `[nvn] pool census` lines. Each part is optional.
- `[census run]`: another run of the same game whose `game.log` has the pool census, used when `<run>` has none.
- Prints per snapshot the twelve largest categories and their reclaim class totals; memstat columns at 0/25/50/75/100 % of the run and the peak; wired / compressor / swap movement; the host's memory lines, each with its reclaim marks.

## reschurn.py

```bash
NXNATIVE_REPO=<nxnative clone> RESCHURN_MANIFESTS=<folder of app manifests> python3 research/memstats/reschurn.py <run folder> [--brief]
```

- Reads `<run>/game.log`'s `[nvn] residency set up to frame N: commits c / t ms, added a, M MB (line L: n, M MB, ...), removed r, S allocations in the set (MB)` lines (one per 300 frames) and `<run>/frames.tsv`'s `@frame_ms` / `@sync_ms` rows (a SYNC-STALL frame: `STALL_MS` ms or more, `STALL_SHARE` % or more in sync).
- Prints one row per window (tag `stall`, `pre` = the window before a stall, or `other`; commits, ms, ms per commit, adds+removes per frame, MB added, set MB, top sites), medians per tag, and the six top sites over the run. `--brief` prints only the one-line median summary.
- Site names: each `line L` is resolved to its enclosing function in `dm/gfx/nvn/nvn_mtl.m` at the run's host commit (`git -C $NXNATIVE_REPO show <commit>:...`). The commit comes from `<run>/run.env`'s `app<TAB><path>` row → `$RESCHURN_MANIFESTS/<app name>.md`'s `meta<TAB>commit<TAB><sha>` row. Without these the sites print as `line L`.
- Env: `NXNATIVE_REPO`, `RESCHURN_MANIFESTS`; `RESCHURN_APP_PREFIX` (a prefix the app names carry that the manifest names do not, e.g. `OoT ` for apps named `OoT <build>.app`); `RESCHURN_CACHE` (resolved sites, default `~/.cache/reschurn_sites.json`); `RUNCOND_DIR` (runcond's `STALL_MS` / `STALL_SHARE`), else `RESCHURN_STALL_MS` / `RESCHURN_STALL_SHARE` (default 300 / 70).
