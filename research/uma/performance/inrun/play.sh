#!/bin/zsh
set -euo pipefail
setopt no_bg_nice
W=/Users/d/Games/OOT/0400486024DEC000-work
cd "$W"
H=${HARNESS:-$W}
D=${0:A:h}
P=/Volumes/2TB/nxnative-external/OoT/pso
app="$W/t349/OoT flat-p8.app"
v="$W/t349/b3/p8/variants"
py=/Users/d/Games/macnative-venv/bin/python3
save="$W/test_saves/route3-start/save"
for f in "$W/place_still.keys" "$save" "$H/route4.sh" "$py" "$P/t347-A"; do [[ -e "$f" ]]; done
for a in warm abba baab; do [[ ! -e runs/t349p8-$a ]]; done
if [[ ${DRY:-0} == 1 ]]; then echo "route inputs ready"; exit 0; fi
[[ ${RQ_LOCKED:-0} == 1 && -z ${DM_T349_LIB:-} ]]
shasum -a 256 -c t349/flat-p8.sha
(cd t349/b3/p8 && shasum -a 256 -c libs.sha && [[ $(wc -l < libs.sha) -eq 5 ]])
scratch=$(mktemp -d "$P/scratch/t349p8.XXXXXX")
trap 'rm -rf "$scratch"' EXIT
for a in warm abba baab; do
    [[ $(sysctl -n kern.memorystatus_vm_pressure_level) == 1 ]]
    src="$scratch/warm"
    phase=ab:1,2/4
    end=3900
    if [[ $a == warm ]]; then src="$P/t347-A"; end=2400; fi
    if [[ $a == baab ]]; then phase=ab:0,3/4; fi
    cp -cR "$src" "$scratch/$a"
    env MAXGB=12 SWAPGB=8 TMO=900 KEYS="$W/place_still.keys" SAVE="$save" END=$end SHOTS=2000,2120,2240,2360 \
      zsh "$H/route4.sh" "$app" t349p8-$a DM_OPMODE=0 DM_DYNAMIC_RESOLUTION=0 DM_UPSCALER=metalfx \
      DM_FPS_HOLD=off DM_FPS_TARGET=60 DM_FRAMEGEN=0 DM_PSO_PREPARE=1 DM_GUEST_FILE=1 DM_PRESENT_LINK=0 \
      DM_PSO_ARCHIVE="$scratch/$a" DM_NVN_GPUPROF=every:60 DM_T349_FLAT=B1 DM_T349_PAIR=1 \
      DM_AB=120 DM_AB_ORDER=abba DM_NVN_SHADER_ALT="$v" DM_NVN_SHADER_ALT_AB="$phase"
    "$py" -B "$D/score.py" "$a"
done
