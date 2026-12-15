#!/bin/zsh
# census_game.sh: census of one game's built shader library (census_lib.py --patterns patterns.tsv) and its F1 reach (f1reach.py).
#   census_game.sh <name> <library .img or dir> <shader_map.tsv> <out dir>
# Writes <out dir>/<name>.tsv and <name>.f1.tsv. Runs here, or on another Mac when CENSUS_REMOTE=<ssh host> is set:
# the library and map are copied to <host>:$CENSUS_REMOTE_DIR/<name> (default census-<name>), the census runs there
# with CENSUS_REMOTE_PY (default python3) and CENSUS_REMOTE_TOOLS (an nxnative checkout's dm/tools; required), the tables
# come back and the copy is deleted. CENSUS_MINFREE (GB, default 12) is kept free on the remote beyond the library.
# Locally, CENSUS_TOOLS picks the dm/tools that read the library (default: this repo's dm/tools).
set -u
[ $# = 4 ] || { sed -n '2,8p' $0 | sed 's/^# *//'; exit 2; }
G=$1; LIB=$2; MAP=$3; O=$4; D=${0:A:h}
[ -e "$LIB" ] && [ -f "$MAP" ] || { echo "missing library or map: $LIB / $MAP"; exit 1; }
mkdir -p $O
if [ -z "${CENSUS_REMOTE:-}" ]; then
  nice -n 5 python3 $D/census_lib.py "$LIB" "$MAP" $O/$G.tsv.tmp --patterns $D/patterns.tsv || exit 1
  nice -n 5 python3 $D/f1reach.py --lib "$LIB" ${CENSUS_TOOLS:+$CENSUS_TOOLS} > $O/$G.f1.tsv.tmp || exit 1
  mv $O/$G.tsv.tmp $O/$G.tsv && mv $O/$G.f1.tsv.tmp $O/$G.f1.tsv && wc -l $O/$G.tsv $O/$G.f1.tsv
  [[ ${LIB:t} == b-*.img ]] && echo "${${LIB:t:r}#b-}  $LIB" > $O/$G.chain
  exit 0
fi
H=$CENSUS_REMOTE; X=${CENSUS_REMOTE_DIR:-census-$G}; PY=${CENSUS_REMOTE_PY:-python3}; TL=${CENSUS_REMOTE_TOOLS:?set CENSUS_REMOTE_TOOLS to an nxnative checkout\'s dm/tools on $H}
R() { caffeinate -is ssh -o ServerAliveInterval=60 $H "$@"; }
sz=$(( $(du -sk "$LIB" | cut -f1) / 1000000 + 1 ))
free=$(R 'df -g $HOME | awk "NR==2{print \$4}"') || exit 1
[ $free -ge $(( sz + ${CENSUS_MINFREE:-12} )) ] || { echo "$H has $free GB free; the library needs $sz GB + ${CENSUS_MINFREE:-12} GB"; exit 1; }
echo "copy $sz GB to $H:$X ($free GB free)"
R "mkdir -p $X" && caffeinate -is rsync -a "$LIB" "$MAP" $D/census_lib.py $D/f1reach.py $D/patterns.tsv $H:$X/ || exit 1
L=${LIB:t}; M=${MAP:t}
R "cd $X && CENSUS_TOOLS=$TL nice -n 5 $PY census_lib.py $L $M census.tsv --patterns patterns.tsv > census.log 2>&1 || { tail -12 census.log; exit 1; }
   nice -n 5 $PY f1reach.py --lib $L $TL > census.f1.tsv 2> f1.err || { tail -5 f1.err; exit 1; }" || exit 1
R "cat $X/census.tsv" > $O/$G.tsv.tmp && R "cat $X/census.f1.tsv" > $O/$G.f1.tsv.tmp || exit 1
mv $O/$G.tsv.tmp $O/$G.tsv && mv $O/$G.f1.tsv.tmp $O/$G.f1.tsv && wc -l $O/$G.tsv $O/$G.f1.tsv
[[ ${LIB:t} == b-*.img ]] && echo "${${LIB:t:r}#b-}  $LIB" > $O/$G.chain
R "rm -rf $X"
