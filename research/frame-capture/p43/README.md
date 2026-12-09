# T-301 (frame-capture) 4.3 item 3 — late-stamped tiny passes: unstamped encoders refuted (2026-12-09, worker c9)

Offline, no run. Captures runs/t301-43-kk (KK) and runs/t301-43-ct (CT), Air M2, host t301 app (same as the 4.3 notes), 12-08.
Script `t301/p43/item3_where.py <run>` (cmdlog gpu_enc/gpu_pre by eid, CB = commit serial); outputs `t301/p43/item3_where-{kk,ct}.txt`.
Population: render passes with a valid pre, valid b<e stamps and a stamped prior encoder in their CB.
bad = pre > own end (KK 5566, CT 5635); good = the rest (KK 25228, CT 29970). Note: a twin worker from the same brief
wrote `t301/p43/item3.py` / `notes/T-301-43-item3.md` in parallel; this note is kept separate so neither overwrites the other.

## Verdict: hypothesis refuted
Unstamped encoders do not explain the bad share. Bad passes have no more unstamped prior encoders than good ones:

| (bad / good, %) | KK | CT |
|---|---|---|
| any unstamped (lost / e=0 / stale) prior encoder in the CB | **0.0** / 5.1 | 13.9 / 11.2 |
| unstamped between the max-end encoder and the pass | **0.0** / 3.6 | 2.9 / 2.4 |
| eid gap among prior encoders (encoder with no gpu_enc row) | 0 / 0 | 0 / 0 |
| previous encoder no-work (d0) or host-inserted (H:) | 3.1 / 16.8 | 5.7 / 10.9 |

On KK every bad pass has a fully stamped prefix, and the stamp still lands 367 us (p50) after the last prior end.

## Where bad pre actually lands (p10 / p50 / p90)
- Stamped encoders still running at pre (any CB): bad **0 / 0 / 0**; good 0 / 1 / 1 (the pass itself). The GPU, as stamped, is idle when a bad pre fires.
- Nearest stamped end below pre: bad = the pass itself (KK 25 % / CT 36 %) or a **later encoder of the same CB** (75 % / 64 %), never a prior one and never another CB; good = a prior encoder of the same CB 100 %.
- pre − that nearest end: bad 27 / 131 / 429 us KK, 27 / 73 / 330 CT; good 14 / 20 / 57 (the known ~20 us lag).
- Later encoders of the same CB that already began before pre: bad 0 / 3 / 12 KK, 0 / 1 / 8 CT; good 0 / 0 / 0.
- Next stamped begin after pre: bad p50 68 us KK / 59 us CT, same as good (68): the stamp fires inside an idle gap, before the next encoder starts.
- CB position: bad deeper (p50 16 / 13) than good (6 / 6).

Reading: for bad passes the CB-level `writeTimestampIntoHeap` (nvn_mtl.m ce_pre) is not ordered before the pass at all.
The pass and up to ~12 later encoders of the same CB run and finish first, and the stamp is written in the next GPU idle gap
(~20 us+ after the last stamped end, before the next encoder starts). So it is deferred to an idle point, not waiting on
unstamped work. Remaining possibility not visible in gpu_enc: work on another queue (dedicated MetalFX queue, present) — but
nothing stamped is running and the gap is in-CB, so it would not change the attribution.

## Consequence for the joiner (no change needed)
v7 already drops pre when pre > e and keeps that gap by hazard; that is correct. Bad pre carries no information about its own
pass; at most it is an upper bound on the CB's progress. Close 4.3 item 3: bad share is a stamp-deferral property of the API,
not missing encoders. No capture run needed (step 2 skipped).
