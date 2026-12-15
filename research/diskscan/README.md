# diskscan

Finds the largest individual files under the folders you name and shows them within a few seconds. It ranks by allocated size and shows the logical size and the full path beside each, so you can see at once what is taking the space and copy the path.

```
python3 diskscan.py top ~/Games/OOT/0400486024DEC000-work
python3 diskscan.py top ~/Games/*/*-work ~/Games/*/*_build --limit 20 --seconds 10
python3 diskscan.py top --config CFG --root ~/Games/OOT --min-mib 100
python3 tests/test_diskscan.py
```

Python 3.9+, standard library only, macOS or any POSIX system (`df` and `diskutil` only for a configured volume UUID check).

## What you see

In a terminal, the first match appears as soon as it is found and the table refreshes in place, at most four times a second, until the deadline:

```text
 Allocated     Logical   Path
   390 MiB     390 MiB   /…/0400486024DEC000-work/benchroot/pso_main/00000-2000.mtl4a
   368 MiB     368 MiB   /…/0400486024DEC000-work/runs/t301h-ct/cmdlog.tsv

Partial · 3.0 s · 64,698 files · 1/1 roots started
Largest seen so far · allocation can include shared blocks
  /…/0400486024DEC000-work: 64,698 files · not finished (deadline)
```

- **Partial** means the deadline came first: the table ranks only the files seen so far. A folder with millions of small files can still hide a big one; rerun on a narrower path or give more `--seconds`.
- **Allocated** is `st_blocks × 512`. On APFS a clone shares blocks with its source, so two clones can both appear at full size: never add rows up as space a delete would free.
- Piped, it writes one sorted TSV (`allocated`, `logical`, `path`, in bytes) to stdout and its progress to stderr.
- With no match it says how many files it checked and suggests a lower `--min-mib`.
- Ctrl-C prints the ranking so far and exits 130.

| Option | Default | |
|---|---|---|
| `--limit` | 30 | rows |
| `--seconds` | 5 | deadline, counted from launch; the command returns within it plus 0.2 s |
| `--min-mib` | 256 | smallest allocated size listed; 0 lists everything |
| `--config` | | use a config's roots, exclusions and pause lock instead of directories |
| `--root` | | with `--config`: only this descendant of a configured root (repeatable) |

Exit status: 0 complete, 1 partial (deadline, unreadable folders, a root left out, a pause lock), 2 bad input or no usable root, 130 interrupted.

## Where it looks

Only where you say: directories on the command line, or a config's roots. It never searches the whole machine.

- It skips symlinks, other mounts below a root, the volume metadata folders (`.Trashes`, `.Spotlight-V100`, `.fseventsd`, …) and the config's `skip` paths and `skip` rules. Files inside app bundles count.
- Overlapping roots are walked once: a root inside another is searched first, as a priority starting point.
- Within a root it goes breadth first, and among sibling folders it visits `*-work`, `*_build`, `runs`, `captures`, `archives`, `build` and `DerivedData` first.
- If a `pause_while` file exists it returns at once with what it has (nothing), and it checks again while it runs. It never waits for the lock.

## Config

```json
{
 "roots": [
  {"path": "~/games", "label": "games"},
  {"path": "/Volumes/External", "volume_uuid": "…"}
 ],
 "skip": ["~/games/do-not-scan"],
 "pause_while": ["~/work/run.lock"],
 "rules": [{"kind": "skip", "glob": "node_modules"}]
}
```

`volume_uuid` checks that the drive mounted at that path is the expected one (a removable drive moves between machines). A `skip` rule's glob matches the folder name, a path under the root when it contains `/`, or an absolute path when it starts with `/` or `~`. `config.example.json` is a starting point.

## How it stays fast

- One `stat` per entry, no file contents, no APFS clone queries, no report files, no cache.
- Each root is walked by its own worker subprocess, at most four at once. The parent only merges their rankings and draws the table, so a root that hangs (a sleeping drive, a blocked network mount) cannot hold the command past its deadline: at the deadline the workers are stopped and the last results printed.
- A hard link takes one row; the top N are kept in a bounded heap.

The design and its acceptance checks are in [TOP.md](TOP.md). The tests run against small fixtures: the ranking against an exhaustive walk (bundles, sparse files, hard links, clones, symlinks, exclusions, overlapping roots), a hung root, more roots than workers, empty matches, unreadable folders, the pause lock, `--root` narrowing, bad input and Ctrl-C.
