# pacelog: per-frame CPU/GPU pacing capture

Host patch `0001-gfx-nvn-DM_NVN_PACELOG.patch` (base nxnative 4558d6a95) adds `DM_NVN_PACELOG`: a binary event log (32 B rows: t_ns, kind, thread, a, b; mach ns) of command-buffer commits and GPU start/end, NVN submits, replay-worker translate spans and parks, SyncWaits and presents. Measured cost +0.014 ms/frame of submit wall time.

- `pace_join.py <run>` (env `AB`, `PHASES=odd|even|all`, `SKIP`, `FROM`: which DM_AB phases and frames are read; an in-run A/B reads each arm with PHASES=even and odd): joins `pace.bin` with the run's Metal System Trace (MST) exports and the host frame accounting. It runs a 4-check validation gate first (present-to-present vs frame time; SyncWait vs sync time; game-thread copy + replay worker vs submit wall; MST execution inside command-buffer spans; idle causes summing to idle; host vs MST clock offset). Then it reports per frame the critical path, GPU idle by cause and a pass's share after the last CPU-late commit.
- `mst_cb.py`: command-buffer spans from the MST export.

First used on OoT Castle Town (T-326 (vertex-stage-stall), 2026-12-13): gate passed; GPU idle 8.5 ms/frame = 3.9 inside command buffers + 3.1 at the frame start (replay translating the first node after the queue park) + 1.5 launch gaps.
- `arm_stats.py <run>`: per-arm figures of an in-run DM_AB A/B (frame p50/p95, GPU MHz and active share, PWR_ZONE %, die temp, GPU W and mJ a frame), each odd phase differenced against its two even neighbours.
- `pic_diff.py <dir> <even frames> <odd frames>`: compares DM_NVN_SHOT pictures (dHash, mean |RGB|, % of pixels > 8) within each arm (the null) and across arms; sips only, no PIL.
