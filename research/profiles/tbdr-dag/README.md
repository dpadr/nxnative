# tbdr-dag: whole-frame TBDR opportunity simulator (T-476)

How much render-target traffic could a whole-frame pass compiler remove beyond a local A-B-A hoist?
Offline, stdlib Python 3.9+, CPU only. Parsing, byte sizes and load/store actions come from
`../../passdump-census/passdump_census.py`; baseline passes and MB/frame match it on all five dumps.

```bash
python3 tbdr_dag.py <game.log | passdump dir>... [--format md|tsv|json] [--hoist-window 2]
python3 tests/test_tbdr_dag.py
```

About 45 s for the five dumps below on an M2 at background priority (`taskpolicy -b`).

## Results (one logged frame per game)

`strict / upper` where they differ. MB = 10^6 bytes of **uncompressed attachment load + store per frame**.
It is not measured DRAM traffic and not milliseconds.

| | OoT town | Splatoon Raiders | MK World | DK Bananza | Orbitals |
|---|---|---|---|---|---|
| Passes, baseline | 136 | 101 | 114 | 99 | 113 |
| Passes, L1 / L4 | 122 / 118, 116 | 101 / 96 | 114 / 111 | 99 / 97, 96 | 113 / 112 |
| Baseline load + store MB/f | 733 | 898 | 1752 | 438 | 1622 |
| L1: 2-pass hoist | 196.0 | 0 | 0 | 0 | 0 |
| (sensitivity: 16-pass hoist) | 196.0 | 66.4 | 1.0 | 0 | 0 |
| L2: whole-frame scheduler | 60.7 / 77.2 | 82.9 | 40.5 | 17.8 / 34.4 | 16.6 |
| of which re-joining adjacent passes | 18.7 | 0 | **37.3** (cause unlogged) | 0 | 0 |
| of which needs compute hoist | 42.0 / 58.6 | 16.6 | 2.1 | 0 / 16.6 | 0 |
| L3: DontCare | 0.3 / 0.7 | 0 / 2.1 | 10.4 | 0 / 4.3 | 0 |
| L3: Memoryless | 0 / 2.0 | 0 | 0 | 0 / **43.2** | 0 |
| `0x12` barriers in an open pass (between draws) | 81 (0) | 80 (0) | 39 (1) | 54 (0) | 1 (1) |
| L4: barrier elision | 0 / 0.1 | 0 | 0 | 0 | 0 |
| **Extra beyond L1 (L2+L3+L4)** | **60.9 / 80.0** | **82.9 / 85.0** | **50.8** | **17.8 / 81.8** | **16.6** |
| Extra beyond a 16-pass hoist | 60.9 / 80.0 | 16.6 / 18.7 | 49.8 | 17.8 / 81.8 | 16.6 |
| Not counted: host `DM_NVN_PASS_SPLIT` / commit splits | 42.3 | 6.2 | unknown | 52.5 | 110.9 |

## Reading it

- **Compare against the 16-pass row, not only L1.** The real `rp-hoist-v3` accepts up to 16
  intervening passes, not 2 (`notes/T-294-handoff.md`). It also refuses queries, events, bindless and
  image bindings, which the sensitivity row does not model, so real v3 sits at or below that row.
- **Scale check.** The T-294 live A/B of `rp-hoist` v4 on OoT (parked scene, not this town frame, spliced
  binaries) removed 11.95 passes and 108 load + 54 store MB/f, and GPU time moved -0.20 ms against an
  A/A of 0.56 ms. The extra found here (61-85 MB/f) is smaller than what that run could not resolve.
- **MK World** is mostly one adjacent 37 MB pair in a dump with no pass-end reasons. It may be a
  deliberate host split. Without it the extra is about 13 MB/f. Recapture before relying on it.
- **DK Bananza's 43 MB** is two 2880x1620 targets (colour and depth) cleared in a pass with no draws
  and never used. Dropping that clear needs no compiler. Strict mode keeps it: the colour target may be
  history, and one dispatch with unlogged output blocks Memoryless for the whole frame.
- **Host splits** are deliberate (the GPU is idle and starts on the first 256 draws). They are a switch,
  not a compiler task, and a logged run probably has more of them than live play.
- **Barrier elision finds nothing:** nearly every open-pass `0x12` barrier follows the pass's last draw.

## Layers

Cumulative on one dependency DAG of passes, dispatches, copies and fences.

1. **L1:** A-B-A only (pass distance 2, B hoisted or sunk, nothing but passes between).
2. **L2:** joins same-target passes at any distance when no dependency path of length 2 or more links
   them; dispatches move too. Never joins a pass that begins with a clear, or a host, kernel or feedback split.
3. **L3:** on the L2 schedule, each stored attachment's next touch, wrapping into the next frame.
   Overwritten unread means DontCare; never loaded or read anywhere means Memoryless.
4. **L4:** re-joins passes the host split at a game barrier.

**Edges:** RAW, WAR and WAW on texture serials and on buffer address ranges (constant, storage, vertex,
index, indirect, occlusion result and render condition). Signal events and timestamps are one-way
fences: earlier work may not move below them, later work may move above.

**strict** also treats bindless pools and unresolved handle arrays as reading any texture, unsized
buffers, global memory and copies with unlogged targets as touching anything, and textures sharing a
Metal heap as aliased. **upper** assumes none of that reaches a transient target and gives an unsized
storage buffer 64 KiB.

## Limits

- One frame, one scene per game, from captures of different ages. The cyclic wrap assumes the next
  frame repeats this one; a colour target nothing reads, with a same-shaped input nothing writes, is
  treated as ping-pong history.
- `upper` is not a proof of safety. `strict` is only as complete as the log.
- Constant updates (`update_ub`) are assumed renamable. Dynamic depth slices come from the `Z` lines,
  because `P d` lines do not carry them.
- MK World's dump has no `g` lines: dispatches are rebuilt from their bindings, 6 of 113 have none, and
  indirect dispatch arguments are unknown.
- L2 reorders compute; it does not model a second queue, overlap, encoder cost, tile memory limits or
  the CPU cost of lookahead. Only identical target sets merge (no depth attach or detach).
