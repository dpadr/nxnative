#!/bin/zsh
set -euo pipefail
D=${0:A:h}
cd /Users/d/Games/OOT/0400486024DEC000-work
[[ $1 == check || $RQ_LOCKED == 1 ]]
export PYTHONPATH=$PWD/t349/flat-main/dm/tools:$PWD/t349/flat-main/dm/gfx/tools:$PWD/t323/vsfix
source harness/fsbench_fc.sh
export FSBENCH_FC=$IN_GAME_FC
py=/Users/d/Games/macnative-venv/bin/python3
"$py" -B "$D/batch.py" "$1"
if [[ $1 == check ]]; then "$py" -B "$D/measure.py" check; exit 0; fi
"$py" -B "$D/measure.py"
