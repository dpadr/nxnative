#!/bin/zsh
set -euo pipefail
setopt no_bg_nice
[[ ${RQ_LOCKED:-0} == 1 ]] || exit 2
D=${0:A:h}
W=/Users/d/Games/OOT/0400486024DEC000-work
src=/Volumes/2TB/nxnative-external/OoT/0400486024DEC000-work/t349-origin
host=$src/dm/host/gen/0400486024DEC000/dmhost
test -x "$host"
grep -aq 'T349 pair' "$host"
"$host" --check-tables
app="$W/t349/OoT t349-origin.app"
if [[ ! -e "$app" ]]; then
    cp -cR "$W/../OoT main-c0c465fa.app" "$app"
    cp "$host" "$app/Contents/MacOS/dmhost"
    codesign -f -s - "$app/Contents/MacOS/dmhost"
    codesign -f -s - "$app"
    codesign -v "$app"
    shasum -a 256 "$host" > "$W/t349/origin.host.sha"
    "$W/execwarm.sh" "$app"
fi
shasum -a 256 -c "$W/t349/origin.host.sha"
grep -aq 'T349 pair' "$app/Contents/MacOS/dmhost"
CENSUS_APP="$app" zsh "$D/capture.sh" "$1" "${2:-origin}"
grep -ac 'T349 origin' "$W/runs/t349census-$1-${2:-origin}/game.log" | grep -E "^[1-9][0-9]*$"
