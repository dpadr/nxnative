# Research Corpus (`research/corpus/`)

Unified SQLite index (`corpus.db`, gitignored and auto-rebuilt on demand) joining all committed cross-game research snapshots in `nxnative-toolkit`.

## Sources ingested

| Table | Source |
|---|---|
| `shader_msl` | [`research/census/corpus/summary.tsv`](../census/corpus/summary.tsv) |
| `shader_sm86` | [`research/sm86/corpus/summary.tsv`](../sm86/corpus/summary.tsv) |
| `passdumps` | [`research/passdump-census/corpus/summary.tsv`](../passdump-census/corpus/summary.tsv) |
| `memory` | [`research/mem-census/reports/memory_census_pass1.json`](../mem-census/reports/memory_census_pass1.json) (or `memory_census_pass2.json` when present) |
| `cpu` | [`research/corpus/reports/cpu_census.json`](reports/cpu_census.json) ([`cpu_census.md`](reports/cpu_census.md)) |
| `frame_eff` | [`research/frame-eff/reports/phase0_census.md`](../frame-eff/reports/phase0_census.md) |
| `routes` | `dm/games/<title_id>/smoke.tsv` (+ local testpack routes when `--library` is passed) |
| `games` | Unified title ID index (enriched when `--library <LIBRARY.md>` is passed) |

## Usage

```bash
python3 -B research/corpus/corpus.py build [--library /path/to/LIBRARY.md]
python3 -B research/corpus/corpus.py game OoT [--library /path/to/LIBRARY.md]
python3 -B research/corpus/corpus.py corpus [--domain all|gpu|sm86|frame|cpu|mem|routes] [--device SUBSTR]
python3 -B research/corpus/corpus.py gaps [--library /path/to/LIBRARY.md]
python3 -B research/corpus/corpus.py sql "SELECT title_id, name FROM games" [--catalog /path/to/catalog.db]
python3 -B research/corpus/corpus.py render [--library /path/to/LIBRARY.md]
```

## Games × Census Coverage Matrix

Tracked games: **27** — MSL `24/27`, SM86/53 `18/27`, Passdump `20/27`, Frame-Eff `4/27`, CPU `14/27`, Memory `21/27`, Routes `19/27`.

| Game | Title ID | Sw | Device | MSL | SM86/53 | Passdump | Frame-Eff | CPU | Mem | Routes |
|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|
| Cyberpunk 2077 | `0400DDB020648000` | 2 | Apple M2 | 6,878 | 6,878 (SM86) | 1 (291 MB/f) | — | 35.3 ms | 8543 MB [H] | 2 |
| Donkey Kong Bananza | `040074A01BF12000` | 2 | Apple M2 | 22,850 | 22,850 (SM86) | 1 (438 MB/f) [H] | 1 (97 RP/f) | 16.7 ms | 1894 MB [H] | 1 |
| Fast Fusion | `040041E0212AE000` | 2 | Apple M2 | 2,976 | 2,976 (SM86) | 1 (411 MB/f) [H] | — | — | 5625 MB [H] | 2 |
| Fire Emblem Fortune's Weave | `04007EF01F8AE000` | 2 | Apple M2 | 16,888 | 16,888 (SM86) | 1 (515 MB/f) [H] | — | — | 6240 MB [H] | — |
| Kirby Air Riders | `040077201BE50000` | 2 | Apple M2 | 27,568 | 27,568 (SM86) | 1 (202 MB/f) | — | — | 2600 MB [H] | 2 |
| Mario Kart World | `0400C3F00006E000` | 2 | Apple M2 | — | 11,604 (SM86) | 1 (1752 MB/f) [H] | — | 21.8 ms | 7617 MB | 1 |
| OoT | `0400486024DEC000` | 2 | Apple M2 | 42,848 | 42,847 (SM86) | 5 (733 MB/f) | 2 (128 RP/f) | 46.0 ms | 4412 MB [H] | 3 |
| Orbitals | `040032B023CA4000` | 2 | Apple M2 | 23,431 | 23,432 (SM86) | 1 (1622 MB/f) [H] | 1 (52 RP/f) | — | 1361 MB [H] | 2 |
| PRAGMATA | `0400C76024710000` | 2 | Apple M2 | 36,649 | 36,649 (SM86) | 1 (319 MB/f) | 1 (107 RP/f) | 46.6 ms | 2667 MB [H] | 1 |
| Red Dead Redemption | `040000B0196AA000` | 2 | Apple M2 | 4,062 | 4,062 (SM86) | 1 (482 MB/f) [H] | — | — | 3087 MB [H] | — |
| Splatoon Raiders | `0400380020056000` | 2 | Apple M2 | 27,192 | 27,190 (SM86) | 1 (898 MB/f) [H] | — | 21.3 ms [H] | 4092 MB [H] | 2 |
| Star Fox | `0400E88025B1A000` | 2 | Apple M2 | 2,856 | 2,856 (SM86) | 1 (346 MB/f) [H] | — | 16.7 ms [H] | 8418 MB [H] | 1 |
| XCDE S2 | `0400FF500E34A001` | 2 | Apple M2 | 16,977 | 16,977 (SM86) | 1 (1012 MB/f) [H] | — | 18.2 ms | 3111 MB [H] | 2 |
| ANIMAL WELL | `010020D01AD24000` | 1 | — | 46 | — | — | — | — | — | 1 |
| Bayonetta 3 | `01004A4010FEA000` | 1 | Apple M2 | 6,424 | — | 1 (109 MB/f) [H] | — | 16.7 ms [H] | 2177 MB [H] | 1 |
| DARK SOULS: REMASTERED | `01004AB00A260000` | 1 | — | 3,099 | — | — | — | — | — | — |
| DOOM: Eternal | `0100B1A00D8CE000` | 1 | Apple M2 | 3,758 | 3,758 (SM53) | 2 (342 MB/f) [D/H] | — | 27.9 ms [H] | 5907 MB [H] | 1 |
| Luigi's Mansion 3 | `0100DCA0064A6000` | 1 | Apple M2 | 5,317 | 5,317 (SM53) | 1 (249 MB/f) [H] | — | 16.7 ms [H] | 2985 MB | 1 |
| Metroid Prime 4 | `010019A01E2F2000` | 1 | Apple M2 | 259,989 | 380 (SM53) | 1 (505 MB/f) [D] | — | 16.7 ms [D] | 3617 MB [D] | 1 |
| Mina the Hollower | `0100DCD01F306000` | 1 | — | — | — | — | — | — | — | — |
| Monster Hunter Rise | `0100B04011742000` | 1 | Apple M2 | 63,111 | — | 1 (155 MB/f) [H] | — | 16.7 ms [H] | 3363 MB [H] | 1 |
| NieR:Automata The End of YoRHa Ed… | `0100B8E016F76000` | 1 | Apple M2 | 1,225 | — | — | — | — | 2011 MB [H] | — |
| Pikmin 4 | `0100B7C00933A000` | 1 | Apple M2 | 15,726 | 15,727 (SM53) | 1 (456 MB/f) | — | 33.4 ms | 3195 MB | 2 |
| Subnautica | `0100429011144000` | 1 | — | 17,956 | — | — | — | — | — | — |
| The Legend of Zelda: Tears of the… | `0100F2C0115B6000` | 1 | Apple M2 | 28,669 | 28,669 (SM53) | 1 (356 MB/f) [H] | — | — | 2674 MB [H] | 1 |
| Thief: The Dark Project Remastered | `010011B029276000` | 1 | — | 73 | — | — | — | — | — | — |
| UFO 50 | `01004F90239BA000` | 1 | — | — | — | — | — | — | — | — |

## Tests

```bash
python3 -B -m unittest discover -s research/corpus/tests
```
