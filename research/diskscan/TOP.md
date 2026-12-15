# Proposal for diskscan top

Show the largest individual files found so far. Return the terminal in five seconds by default. Keep the existing scan and combine commands for APFS accounting and cleanup review.

```sh
python3 diskscan.py top ~/Games/oot/0400486024DEC000-work
python3 diskscan.py top ~/Games/*/*-work ~/Games/*/*_build --limit 20 --seconds 10
python3 diskscan.py top --config CFG --root ~/Games/oot --min-mib 100
```

## What the user sees

Print the first match immediately. Refresh a ranked table in place at most four times per second while it changes. Keep the last table on screen. Show allocated size, logical size, and the full absolute path, with control characters escaped. Give sizes in MiB or GiB. Each path should be easy to copy. Show progress even when there are no hits.

```text
Allocated   Logical   Path
  2.4 GiB   2.4 GiB   /example/game/build/output.ipa
  910 MiB   1.2 GiB   /example/game/runs/trace.bin

Partial · 5.0 s · 38,201 files · 3/4 roots started · 2 unreadable
Largest seen so far · allocation can include shared blocks
```

Default to 30 files at or above 256 MiB allocated. Allow --min-mib 0. With no hits say how many files were checked and suggest a lower threshold. For pipes, write one final sorted TSV to stdout and progress to stderr. Ctrl-C prints the current ranking and exits 130. Exit 0 on completion, 1 for partial coverage including timeout or errors, 2 for invalid input or no usable roots. Include per-root counts and reasons for omissions in the final status.

## Scope and order

- Require explicit directories or a config. Never expand the search to the whole machine implicitly. With CFG alone use configured roots. Allow --root to narrow to any descendant, inheriting its containing root's UUID check, exclusions and report-only status. Reject outside paths. Positional directories are the standalone form.
- Honor configured skip paths, skip globs and SYSTEM_DIRS before descent. If pause_while is active, report the lock and return partial immediately. Check again between batches. Never wait for it. Skip symlinks and nested mounts. Deduplicate overlapping roots on the same device while retaining explicitly requested descendants as priority starting points.
- Start with the selected directories themselves. Rotate among roots after 256 entries or 20 ms of work, whichever comes first. Within each root use breadth-first traversal, visiting *-work, *_build, runs, captures, archives, build and DerivedData first among peers. Keep ordinary folders eligible. Include files inside bundles, protected trees and report-only roots unless excluded. No deletion advice.
- A partial result only ranks observed files. A directory containing millions of small files can still hide a large file. Rerun on a narrower path or raise --seconds for more coverage.

## Implementation

Dispatch top before Scanner construction. Existing scan_root drains a depth-first stack, listdir materializes each directory, add_file synchronously requests APFS attributes above clone_min_bytes, and main writes reports after all roots finish. Changing min_item_gb only filters the report. The directory timeout cannot interrupt a slow file lookup.

Use os.scandir iterators and one non-following stat per entry. Rank regular files by st_blocks × 512, with st_size for context and path for deterministic ties. Maintain a bounded min-heap and an index by device and inode for retained rows so hard links occupy one slot. Distinct clones may both appear. Never sum rows as reclaimable space. Skip content reads, clone queries, hold searches, folder aggregation and report generation. Only query volume UUID when configured.

Start a monotonic deadline at command entry. Keep filesystem work including root validation in disposable subprocesses, with a separate worker for each active root and at most four running. Queue excess roots and report any that never start. Workers stream the first hit then bounded ranking updates and counters every 100 ms. The parent merges worker rankings, owns terminal output and enforces the deadline independently of filesystem calls. Do not wait indefinitely for blocked workers or pipe EOF. On expiry or interrupt stop workers, allow at most 200 ms total for cleanup, then kill remaining workers and return the last received results. Close iterators on normal exit. No background indexing or persistent cache.

## Acceptance checks

- On a local SSD with a qualifying file among the first ten entries, target visible output within 500 ms from launch. With a hung root and a healthy second root, still show the healthy result and return within 5.5 seconds at default settings. Test a blocked stat and UUID lookup as well as directory enumeration.
- Put a large file in the second root and 100,000 small files in the first. Verify the second root gets a turn before the first finishes. Check interruption, empty matches, locked config, unreadable folders and piped output.
- Compare a completed run against an independent exhaustive stat ranking on a fixture with nested bundles, sparse files, hard links, clones, overlapping roots, exclusions and symlinks. Assert zero APFS private-size calls. Run existing scan and combine tests unchanged.

A two-second exploratory breadth-first walk of the local OoT work directory checked 34,855 regular files and found two allocated at least 256 MiB. The first appeared after 23 ms of walking. This single sample excludes interpreter startup, worker overhead and rendering. Measure end-to-end latency separately.
