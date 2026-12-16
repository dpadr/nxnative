#!/bin/zsh
set -euo pipefail
D=${0:A:h}
cd /Users/d/Games/OOT/0400486024DEC000-work
[[ $1 == kk || $1 == ct ]]
[[ $2 == check || $RQ_LOCKED == 1 ]]
export PYTHONPATH=$PWD/t349/flat-main/dm/tools:$PWD/t349/flat-main/dm/gfx/tools
/Users/d/Games/macnative-venv/bin/python3 -B "$D/generate.py" "$@"
