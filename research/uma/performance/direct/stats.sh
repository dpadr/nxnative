#!/bin/zsh
set -euo pipefail
D=${0:A:h}
W=/Users/d/Games/OOT/0400486024DEC000-work
cd "$W"
py=/Users/d/Games/macnative-venv/bin/python3
export PYTHONPATH=$W/t349/flat-main/dm/tools:$W/t349/flat-main/dm/gfx/tools
if [[ $1 != check ]]; then [[ ${RQ_LOCKED:-0} == 1 && $1 == stats ]]; fi
"$py" -B "$D/model.py"
source harness/fsbench_fc.sh
export FSBENCH_FC="$IN_GAME_FC"
cd t349/b3/compiler
"$py" -B "$D/compile.py" "$1"
if [[ $1 == check ]]; then exit 0; fi
{
for stage in cs ps vs; do
  for a in stock pages range direct; do
    tag=${stage}_$a
    if [[ $stage == cs ]]; then
      echo "$tag"
      "$W/toolkit-bin/fsbench-e6f38d2b9" cstats "$PWD/$tag.metallib" main0 --msl "$PWD/$tag.metal"
    else
      "$W/t350/v2_proto/pair_stats" "$stage" "$tag" "$PWD/$tag.metallib"
    fi
  done
done
} | tee stats.txt
[[ $(grep -c 'regs=[0-9]' stats.txt) -eq 12 ]]
