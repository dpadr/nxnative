#!/bin/zsh
set -euo pipefail
[[ ${RQ_LOCKED:-0} == 1 ]] || exit 2
D=${0:A:h}
src=/Volumes/2TB/nxnative-external/OoT/0400486024DEC000-work/t349-mincore
[[ -d ${src:h} ]] || exit 1
if [[ ! -e $src ]]; then
    mkdir "$src"
    git -C /Users/d/GitHub/nxnative archive c0c465fae dm | tar -xf - -C "$src"
    python3 "$D/instrument.py" "$src"
fi
grep -q 't349_pages("physical"' "$src/dm/gfx/nvn/nvn_mtl.m"
make -C "$src/dm/host" -j6 GAME=0400486024DEC000 gen/0400486024DEC000/dmhost > "$src/build.log" 2>&1 || { tail -18 "$src/build.log"; exit 1; }
"$src/dm/host/gen/0400486024DEC000/dmhost" --check-tables
