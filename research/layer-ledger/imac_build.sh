#!/bin/zsh
# T-348 layer ledger, the build half (runs on the iMac): translate the listed keys with the chain's own tools (dmsh_build.py
# unchanged, its tool-lock check on) under capture_run.py, which tees each translator call into <out>/cap. Mac libraries only.
#   imac_build.sh <game id> <keys file> <out dir> [pkg dir]
# Env: NX = nxnative tree (git archive of the commit + the game's profile + the lock's spirv-cross; default ~/kit/t348/nx2),
#      IRX = research translator dll (default ~/kit/t348/xlate_ir2/dmsh_xlate.dll), J (default 8).
set -eu
G=$1; KEYS=$2; OUT=$3; PKG=${4:-$HOME/kit/oot/pkg}; T=$HOME/kit/t348; NX=${NX:-$T/nx2}; IRX=${IRX:-$T/xlate_ir2/dmsh_xlate.dll}
mkdir -p $OUT
export PATH=$HOME/kit/bin:$PATH DOTNET_ROOT=$HOME/kit/dotnet10
cd $NX
export DM_GAME=$G DMSH_TARGETS=mac DMSH_CAS=$OUT/cas.db DMSH_PROCS=0 LEDGER_DIR=$OUT LEDGER_IRXLATE=$IRX LEDGER_KEYS=$KEYS LEDGER_DOTNET=$HOME/kit/dotnet10/dotnet J=${J:-8}
caffeinate -is ~/kit/venv/bin/python $T/tk/layer-ledger/capture_run.py dm/gfx/tools/dmsh_build.py $PKG $OUT/lib $(grep -oE '^[0-9a-f]{16}' $KEYS) > $OUT/build.log 2>&1 \
  || { echo "dmsh_build failed, see $OUT/build.log"; tail -5 $OUT/build.log; exit 1; }
grep -E '^shaders [0-9]+:' $OUT/build.log | tail -1
cat $OUT/cap/*.spvmatch | grep -E '^(same|differs|missing)$' | sort | uniq -c
