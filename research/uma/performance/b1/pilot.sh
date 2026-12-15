#!/bin/zsh
set -euo pipefail
setopt no_bg_nice
D=${0:A:h}
W=/Users/d/Games/OOT/0400486024DEC000-work
cd "$W"
H=${HARNESS:-$W}
py=/Users/d/Games/macnative-venv/bin/python3
v=${1:?version}
arms=(A A2 B0 B1)
if [[ ${2:-} == resume ]]; then
    for prev in A A2 B0; do "$py" "$D/check.py" "$v" "$prev"; done
    arms=(B1)
fi
app="$W/t349/OoT flat-$v.app"
P=/Volumes/2TB/nxnative-external/OoT/pso
save="$W/test_saves/route3-start/save"
for file in "$W/place_still.keys" "$save" "$P/t347-A" "$H/route4.sh" "$W/t347/ab/abrun.py" "$py" "$W/../OoT main-c0c465fa.app/Contents/Resources/msl/b-802d58183c87.img"; do
    [[ -e "$file" ]] || { echo "missing $file"; exit 2; }
done
for a in "${arms[@]}"; do [[ ! -e runs/t349flat-$v-$a ]] || exit 2; done
if [[ ${DRY:-0} == 1 ]]; then echo "inputs ready $v"; exit 0; fi
[[ ${RQ_LOCKED:-0} == 1 ]]
shasum -a 256 -c "$W/t349/flat-$v.sha"
[[ -f "$app/Contents/Resources/msl/b-802d58183c87.img" ]]
scratch=$(mktemp -d "$P/scratch/t349flat.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
for a in "${arms[@]}"; do
    arm=$a
    if [[ $a == A2 ]]; then arm=A; fi
    tag=t349flat-$v-$a
    root=$W/runs/$tag
    [[ $(sysctl -n kern.memorystatus_vm_pressure_level) == 1 ]] || { echo "memory pressure before $a"; exit 3; }
    cp -cR "$P/t347-A" "$scratch/$a"
    env MAXGB=12 SWAPGB=8 TMO=900 KEYS="$W/place_still.keys" SAVE="$save" END=2400 SHOTS=2380 \
        zsh "$H/route4.sh" "$app" "$tag" DM_OPMODE=0 DM_DYNAMIC_RESOLUTION=0 DM_UPSCALER=metalfx \
        DM_FPS_HOLD=off DM_FPS_TARGET=60 DM_FRAMEGEN=0 DM_PSO_PREPARE=1 DM_GUEST_FILE=1 DM_PRESENT_LINK=0 \
        DM_PSO_ARCHIVE="$scratch/$a" DM_NVN_GPUPROF=every:60 DM_T349_FLAT=$arm
    "$py" "$W/t347/ab/abrun.py" row "$root" --f0 1800 --nf 300 --gp0 2100 --gpn 240 --shot 2380 --res 1440x810 > "$root/flat-row.tsv"
    "$py" "$D/check.py" "$v" "$a"
done
