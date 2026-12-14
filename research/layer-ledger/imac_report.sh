#!/bin/zsh
# T-348 layer ledger, the report half (runs on the iMac, after imac_build.sh):
#   imac_report.sh <game id> <keys file> <out dir> [pkg dir] [LABEL=agx stats file ...]
# Writes <out dir>/ledger.tsv and prints the per-shader layer chain. Env: NX (default ~/kit/t348/nx2), SM86 (sm86_audit.py,
# default ~/kit/t348/ref/sm86_audit.py), AGXCHECK (agx_check.py, default ~/kit/agx/agx_check.py).
set -eu
G=$1; KEYS=$2; OUT=$3; PKG=${4:-$HOME/kit/oot/pkg}; shift $(( $# < 4 ? $# : 4 )); T=$HOME/kit/t348; NX=${NX:-$T/nx2}
export PATH=$HOME/kit/bin:$PATH
setopt null_glob; LIB=(${OUT}/lib/b-*.img(N) ${OUT}/lib/b-*(N/)); LIB=${LIB[1]}
AG=(); for s in "$@"; do AG+=(--agx $s); done
~/kit/venv/bin/python $T/tk/layer-ledger/ledger.py --tools $NX/dm/tools --cap $OUT/cap --lib $LIB --pkg $PKG --game $NX/dm/games/$G \
  --keys $KEYS --out $OUT/ledger.tsv --sm86 ${SM86:-$T/ref/sm86_audit.py} --ryu-inst $NX/dm/third_party/ryujinx/src/Ryujinx.Graphics.Shader/Instructions \
  --agx-check ${AGXCHECK:-$HOME/kit/agx/agx_check.py} $AG
