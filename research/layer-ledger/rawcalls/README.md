# rawcalls: raw-VA lookup sites per shader (T-348 / T-350)

Research-only dumps in the Ryujinx translator's GlobalToStorage, off unless enabled, that list each raw lookup with its base value and the control-flow graph, to count searches vs coalesced members (`LoadRawOff`), distinct bases, dominance and loop invariance.

- `../ryujinx/RawSiteDump.cs.txt`, `../ryujinx/RawCallDump.cs.txt`: the dump sources; `apply_rawsites.py`, `apply_rawcalls.py`, `apply_rawcalls2.py` patch them into a copy of main's translator source (built on the iMac like the IR ledger dump; SPIR-V stays byte-identical).
- `run_rawsites.py`: re-translates listed keys with the dump build, writes `*.calls.jsonl`.
- `rawsites_report.py`, `rawcalls_report.py`: per-shader tables (searches, members, groups, distinct bases, sites per base, dominated, loop-invariant).

First result (12-13, main c0c465fae): 313 real searches vs 1,617 coalesced members in PRAGMATA's hot shaders; 0 searches dominated by a same-base lookup. See the OoT work folder notes/T-348-measurement-analyzer-20261213.md.
