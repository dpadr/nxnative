#!/bin/zsh
set -euo pipefail
[[ ${RQ_LOCKED:-0} == 1 && $1 == p4 ]]
D=${0:A:h}
W=/Users/d/Games/OOT/0400486024DEC000-work
cd "$W"
PYTHONPATH=t349/flat-main/dm/tools /Users/d/Games/macnative-venv/bin/python3 -B "$D/generate.py" --apply
cd t349/b2/p4
PYTHONPATH="$W/t349/flat-main/dm/gfx/tools" /Users/d/Games/macnative-venv/bin/python3 -B "$D/shaders.py" --build
shasum -a 256 A/*.metallib B/*.metallib > libs.sha
cd "$W/t349/flat-main"
[[ $(git rev-parse HEAD) == c0c465fae981cc9b35f61e4042525d8ab8767568 ]]
G=0400486024DEC000
python3 -B "${0:A:h}/host.py" --apply
make -C dm/host GAME=$G -j6 gen/$G/dmhost > "$W/t349/flat-build.log" 2>&1 || { tail -c 1200 "$W/t349/flat-build.log"; exit 1; }
host=$PWD/dm/host/gen/$G/dmhost
"$host" --check-tables
grep -aq 'T349 wrapped=' "$host"
app="$W/t349/OoT flat-$1.app"
[[ ! -e "$app" ]]
cp -cR "$W/../OoT main-c0c465fa.app" "$app"
cp "$host" "$app/Contents/MacOS/dmhost"
codesign -f -s - "$app/Contents/MacOS/dmhost"
codesign -f -s - "$app"
codesign -v "$app"
"$W/execwarm.sh" "$app"
shasum -a 256 "$app/Contents/MacOS/dmhost" > "$W/t349/flat-$1.sha"
