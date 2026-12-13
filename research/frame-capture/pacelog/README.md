# pacelog: per-frame CPU/GPU pacing capture

Host patch `0001-gfx-nvn-DM_NVN_PACELOG.patch` (base nxnative 4558d6a95) adds `DM_NVN_PACELOG`: a binary event log (32 B rows: t_ns, kind, thread, a, b; mach ns) of command-buffer commits and GPU start/end, NVN submits, replay-worker translate spans and parks, SyncWaits and presents. Measured cost +0.014 ms/frame of submit wall time.

- `pace_join.py <run>` (env `AB`, `PHASES=odd|even|all`, `SKIP`, `FROM`: which DM_AB phases and frames are read; an in-run A/B reads each arm with PHASES=even and odd): joins `pace.bin` with the run's Metal System Trace (MST) exports and the host frame accounting. It runs a 4-check validation gate first (present-to-present vs frame time; SyncWait vs sync time; game-thread copy + replay worker vs submit wall; MST execution inside command-buffer spans; idle causes summing to idle; host vs MST clock offset). Then it reports per frame the critical path, GPU idle by cause and a pass's share after the last CPU-late commit.
  With no MST rows (trace missing or xctrace killed), it prints a NOTE, skips gates 2 and 4 and answers from command-buffer spans only (between-CB idle; no inside-CB idle, no MST busy).
- `mst_cb.py`: command-buffer spans from the MST export.

First used on OoT Castle Town (T-326 (vertex-stage-stall), 2026-12-13): gate passed; GPU idle 8.5 ms/frame = 3.9 inside command buffers + 3.1 at the frame start (replay translating the first node after the queue park) + 1.5 launch gaps.
- `arm_stats.py <run>`: per-arm figures of an in-run DM_AB A/B (frame p50/p95, GPU MHz and active share, PWR_ZONE %, die temp, GPU W and mJ a frame), each odd phase differenced against its two even neighbours.
- `pic_diff.py <dir> <even frames> <odd frames>`: compares DM_NVN_SHOT pictures (dHash, mean |RGB|, % of pixels > 8) within each arm (the null) and across arms; sips only, no PIL.

## T-326 start hole (author 2026-12-13)
- `0002-gfx-nvn-DM_NVN_CUT_IDLE-CUTDIAG-B0.patch` (base 338388515, the 0001 pacelog commit; host branch author/t326-cutidle 0a3573ecf): diagnostics
  `DM_NVN_CUTDIAG=1` (pace record X at every segment cut point: commit or why not) and `DM_NVN_B0=1` (records U/V: a waited node's uniform ranges and
  registration/mapping changes between submit and translation), plus option A `DM_NVN_CUT_IDLE` (a general host change, default off; its PR comes from the host branch).
- `cutdiag.py <run> [--from F] [--ab N --phases even|odd|all]`: the first node after each park (cut points before its first commit, reasons, u -> first idle point),
  cut points per frame, and the B0 shadow summary.
- `incb_gaps.py <run> <pace_join.py>` (env as pace_join: `PHASES`, `SKIP`, `FROM`, `AB`; `TOP` boundaries, default 30): runs the joiner in-process, then
  classifies every inside-command-buffer GPU idle hole of the trace windows by the MST rows on each side (render/compute/blit/MetalFX, size change,
  next pass tiny or big, channel) and lists the top encoder boundaries by ms a frame. Its class sum equals the joiner's inside_cb (first used T-326, 12-13:
  1.3 ms/f closable at host compute/blit encoders, 3.5 ms/f inherent per pass).
