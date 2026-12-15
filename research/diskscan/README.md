# diskscan

Finds what can be freed on APFS volumes and says what deleting it would really free. `du` overcounts on APFS: clones share blocks, so deleting one of twenty cloned app bundles frees almost nothing. diskscan sizes every item net of clones, groups items that share blocks into families, and checks what still needs an item. It never deletes anything.

```
python3 diskscan.py scan --config CFG [--machine NAME] [--out DIR] [--root PATH ...] [--throttle]
python3 diskscan.py combine --out DIR A.json B.json ...
python3 tests/test_diskscan.py
```

Python 3.9+, standard library only, macOS (`getattrlist`, `diskutil`, `df`).

## What it reports

`scan` writes `<date>-<machine>.md`, `.tsv` and `.json` to the output folder:

- **Volumes**: size, in use, free (APFS container), what the scan covered, and the remainder not scanned (other folders, snapshots, metadata). A root at a volume's top should come within a few GB of "in use".
- **By root and kind**: real size per root, split by kind.
- **Candidates**: replaceable items with no hold, ranked by what deleting each one alone frees.
- **Clone families**: items that share blocks, with what deleting the whole family frees next to what any one member frees.
- **Held**: replaceable items that something still needs, with the reasons.
- **Kept kinds and unclassified**: traces, captures, protected data, report-only caches, and big folders no rule matched.

Sizes per item:

| column | meaning |
|---|---|
| alloc | what du says (`st_blocks` × 512, hard links once) |
| private | blocks only this item holds (`ATTR_CMNEXT_PRIVATESIZE`) |
| real | private + an equal share (by file count) of each clone group the item is in |
| frees | private + every clone group wholly inside the item: what deleting it alone frees |

A clone group is the files with one `ATTR_CMNEXT_CLONEID`; its shared size is the largest `alloc − private` among them. A group with a `CLONE_REFCNT` higher than the files the scan saw also has members outside the roots, so deleting the scanned side frees none of it; the report says how much that is. Modified clones get a new clone ID while still sharing most blocks with the original, so the family figures are upper bounds.

`combine` merges reports from several machines. A drive that moves between machines is recognised by its volume UUID and counts once, from its latest scan.

## Kinds

| kind | built-in recognition | replaceable |
|---|---|---|
| trace | `*.trace`, `*.gputrace` | no |
| capture | a folder with `frames.tsv` or `CMDLOG*` | no |
| route | config rules only | no |
| library | a folder with two or more `.metallib` files; loose `.metallib` files grouped by folder | yes |
| archive | `pso_archive*`, `*.mtl4archive`, `*.binarchive` | yes |
| app | `*.app`, `*.xcarchive`, `*.ipa` | yes |
| tree | a git worktree (its `.git` is a file) | yes |
| build | `DerivedData`, `build`, `builds`, `.build`, `cas` (not a repository) | yes |
| run | a folder with `log.txt` and a `.tsv` | yes |
| snap | config rules only | yes |
| protected | `.git`, bare repositories, venvs (`pyvenv.cfg`), `romfs`, `exefs`, `toolchain`, `.nsp` `.xci` `.nca` `.nsz` `.keys` files | never |
| cache | everything under a `report_only` root | never |
| other | big folders nothing matched, grouped `other_depth` levels under the root | decide |

The first matching kind wins and the walk does not reclassify inside it.

## Config

JSON; `~` is expanded. See [config.example.json](config.example.json).

| key | meaning |
|---|---|
| `machine` | name in the report (default: host name) |
| `out_dir` | output folder |
| `roots` | paths, or objects with `path`, `label`, `report_only`, `volume_uuid` (the root is skipped when the volume mounted there has another UUID; absent roots are skipped) |
| `rules` | `{"kind", "glob"}`, checked before the built-in recognition. A glob without `/` matches the name; with `/`, the path relative to the root; starting with `/` or `~`, the absolute path. Kind `skip` leaves the path out |
| `skip` | absolute paths not to enter |
| `pause_while` | files: the walk pauses while any exists (checked per top folder and every 20,000 files) |
| `holds.recent_hours` | items modified more recently are held (default 24) |
| `holds.keep`, `holds.keep_file` | paths or globs (a file: one per line, `#` comments); items at or under one are held |
| `holds.mention_dirs` | folders of job files; an item whose path, or a name of 8+ characters, appears in one is held |
| `min_item_gb` | smallest item listed in the report (default 0.5; the TSV lists all) |
| `other_depth` | folder depth that groups unclassified files (default 2) |
| `dir_timeout_s` | a folder whose listing takes longer is skipped and listed as blocked (default 30) |
| `clone_min_bytes` | files at least this big get the APFS clone lookup (one `getattrlist` each); smaller ones count at their allocated size, which saves most of the calls on trees of small files (default 16 MiB; 0 = every file). What is cloned here is big: an app bundle's shader image and pipeline archive (GBs), its dmhost binary (tens of MB), libraries and archives; everything under 16 MiB together is a small share of such a family |

## Notes

- The scan runs at normal disk I/O priority: it is meant to run when it has the machine (queued as a build job, which holds the run lock). `--throttle` puts it on the throttled tier (`setiopolicy_np`) for a scan that shares the disk with other work (slower).
- It does not cross into another volume below a root, and does not follow links.
- There is no incremental cache: a file's private size changes when one of its clones is deleted, without any change to the file itself, so a cache keyed by inode and mtime would report stale sizes.
