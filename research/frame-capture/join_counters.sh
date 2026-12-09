#!/bin/zsh
# join_counters.sh <run A> <run B> [run ...] (T-301 step 3A readout): counters_join.py join on every counter run (capture_e.sh output),
# then the A/A spread of the first two runs (same scene, same host) into <run A>/aa-<run B name>.md.
# Exit 3 when a run could not be joined (its trace has no labeled encoder inside the CMDLOG window: xctrace started recording after
# the window closed; the others are still joined); exit 4 from aa below MATCHED_BUSY_MS 95 %, or when a run fails the overlap gate:
# >= MIN_OVERLAP (40) labeled frames in the CMDLOG window (capture_e.sh's cnt.txt) and >= MIN_COVER (90) % busy-ns coverage (cnt_summary.txt).
set -u
D=${0:A:h}; MIN_OVERLAP=${MIN_OVERLAP:-40}; MIN_COVER=${MIN_COVER:-90}
[ $# -ge 2 ] || { echo "usage: join_counters.sh <run A> <run B> [run ...]"; exit 2; }
nojoin=(); gate=()
for r in "$@"; do
  rc=0; python3 $D/counters_join.py join $r || rc=$?
  [ $rc = 3 ] && { nojoin+=($r); continue; }; [ $rc = 0 ] || exit $rc
  cv=$(sed -n 's/^COVERAGE busy ns in span with counter time: \([0-9.]*\) %.*/\1/p' $r/cnt_summary.txt 2>/dev/null)
  ov=$(sed -n 's/^OVERLAP labeled frames in the CMDLOG window: \([0-9]*\).*/\1/p' $r/cnt.txt 2>/dev/null | tail -1)
  echo "GATE $r: overlap ${ov:-?} frames (>= $MIN_OVERLAP), coverage ${cv:-?} % (>= $MIN_COVER)"
  python3 -c "import sys; sys.exit(0 if float('${cv:-0}' or 0) >= $MIN_COVER and int('${ov:-0}' or 0) >= $MIN_OVERLAP else 1)" || gate+=($r)
done
python3 $D/counters_join.py aa $1 $2 $1/aa-${2:t}.md; arc=$?
[ ${#nojoin} -gt 0 ] && { echo "[RED] join_counters: not joined (trace outside the CMDLOG window): ${nojoin[*]}"; exit 3; }
[ ${#gate} -gt 0 ] && { echo "[RED] join_counters: overlap / coverage gate not met: ${gate[*]}"; exit 4; }
exit $arc
