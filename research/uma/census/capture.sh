#!/bin/zsh
setopt no_bg_nice
set -eu
W=/Users/d/Games/OOT/0400486024DEC000-work
cd "$W"
H=${HARNESS:-$W}
APP=${CENSUS_APP:-"$W/../OoT main-c0c465fa.app"}
ROOT=/Volumes/2TB/nxnative-external/OoT/pso
case "$1" in
ct) SAVE=$W/ext/d1789/amost-saves/ocarina-test-saves-v131072/castle-town/save ;;
kk) SAVE=$W/test_saves/route3-start/save ;;
*) exit 2 ;;
esac
tag=t349census-$1-${2:-1}
R=$W/runs/$tag
for file in "$APP/Contents/MacOS/dmhost" "$SAVE" "$ROOT/t347-A" "$W/place_still.keys" "$H/route4.sh"; do
    [[ -e "$file" ]] || { echo "Missing $file"; exit 1; }
done
[[ ! -e "$R" ]] || exit 2
[[ ${DRY:-0} != 1 ]] || { echo "Ready $tag"; exit 0; }
[[ ${RQ_LOCKED:-0} = 1 ]] || exit 2
scratch=$(mktemp -d "$ROOT/scratch/t349.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
cp -c -R "$ROOT/t347-A" "$scratch/archive"
env MAXGB=12 SWAPGB=8 TMO=900 END=4800 KEYS="$W/place_still.keys" SAVE="$SAVE" \
 zsh "$H/route4.sh" "$APP" "$tag" DM_OPMODE=0 DM_DYNAMIC_RESOLUTION=0 DM_UPSCALER=metalfx \
 DM_FPS_HOLD=off DM_FPS_TARGET=60 DM_FRAMEGEN=0 DM_PSO_PREPARE=1 DM_PRESENT_LINK=0 \
 DM_GUEST_FILE=1 DM_GUEST_FILE_SCAN=1 DM_MEMSTAT_DUMP=90 DM_PSO_ARCHIVE="$scratch/archive" &
job=$!
for target in 1500 2850 4350; do
    while kill -0 $job 2>/dev/null; do
        if [[ -s "$R/frames.tsv" ]]; then
            info=$(tail -n 2000 "$R/frames.tsv" | awk '$2=="@t_s" && NF==3{f=$1;t=$3} END{print f+0,t+0}')
            if [[ ${info%% *} -ge $target ]]; then
                echo "$target $info" | tee -a "$R/census-frames.txt"
                { echo restop; for i in {0..10}; do echo "texlist $i"; done; } >> "$R/ctl.txt"
                break
            fi
        fi
        sleep 0.5
    done
done
wait $job
grep -ac 'DM_CTL restop census: double-held textures' "$R/game.log" | grep -x 3
grep -ac 'guest file scan: dirty MB' "$R/game.log"
