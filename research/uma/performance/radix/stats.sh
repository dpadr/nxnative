#!/bin/zsh
set -euo pipefail
D=${0:A:h}
W=/Users/d/Games/OOT/0400486024DEC000-work
cd "$W"
py=/Users/d/Games/macnative-venv/bin/python3
export PYTHONPATH=$W/t349/flat-main/dm/tools:$W/t349/flat-main/dm/gfx/tools
if [[ $1 != check ]]; then [[ ${RQ_LOCKED:-0} == 1 && $1 == stats ]]; fi
"$py" -B "$D/generate.py"
source harness/fsbench_fc.sh
export FSBENCH_FC="$IN_GAME_FC"
cd t349/b3/radix
"$py" -B "$D/compile.py" "$1"
if [[ $1 == check ]]; then exit 0; fi
for vertex in *.metallib; do
    "$W/scratch/t326/vpair_stats" "$PWD/$vertex" "$W/t349/b3/paired/rawFS_stock.metallib" rg11b10 d32f "${vertex:r}"
done | tee stats.txt
[[ $(grep -c 'Vertex Shader.*regs=[0-9]' stats.txt) -eq 8 ]]
