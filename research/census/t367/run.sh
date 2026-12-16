#!/bin/zsh
# T-367 census: run.sh check (read-only) | run.sh stats (queued run lane only)
set -euo pipefail
D=${0:A:h}
cd /Users/d/Games/OOT/0400486024DEC000-work
[[ $1 == check || ${RQ_LOCKED:-0} == 1 ]]
source harness/fsbench_fc.sh
export FSBENCH_FC=$IN_GAME_FC
py=/Users/d/Games/macnative-venv/bin/python3
if [[ $1 == check ]]; then "$py" -B "$D/measure.py" check; exit 0; fi
"$py" -B "$D/measure.py"
"$py" -B "$D/report.py" || echo "report failed (stats kept)"
