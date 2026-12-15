#!/bin/zsh
set -euo pipefail
[[ ${RQ_LOCKED:-0} == 1 ]] || exit 2
W=/Users/d/Games/OOT/0400486024DEC000-work
cd "$W/t349/flat-main"
[[ $(git rev-parse HEAD) == c0c465fae981cc9b35f61e4042525d8ab8767568 ]]
G=0400486024DEC000
python3 -B "${0:A:h}/bounds.py"
python3 -B "${0:A:h}/direct.py"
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
