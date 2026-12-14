#!/bin/zsh
# T-350 (raw-lookup-cost) Air quick job, author 12-14: AGX stats main vs B3 (IN_GAME_FC) on the 5 games' raw keys (OoT: scene keys, #3524 mesh keys
# + 150 seeded random diff keys), mstats for the mesh keys, fsbench run bit-exact (B3 vs main, A/A copy) on OoT's scene pixel keys. No dmhost.
# t350/job.sh [extra t350_air.py args]; out t350/out (smoke: t350/job.sh --only-keys <file> with OUT=t350/smoke)
W=/Users/d/Games/OOT/0400486024DEC000-work; cd $W || exit 97
OUT=${OUT:-$W/t350/out}
exec /Users/d/Games/macnative-venv/bin/python -B $W/toolkit/research/t350/t350_air.py $W/t350/lib $OUT "$@"
