#!/bin/zsh
set -euo pipefail
[[ ${RQ_LOCKED:-0} == 1 ]]
D=${0:A:h}
cd /Users/d/Games/OOT/0400486024DEC000-work
src=test
if [[ $1 != test ]]; then
    python3 -B "$D/verify.py" "$1" B1
    src=runs/t349flat-$1-B1/trace.bin
fi
/Users/d/Games/macnative-venv/bin/python3 -B "$D/prepare.py" "$src" "$1"
cd t349/b2/$1
xcrun clang -fobjc-arc -O2 -framework Foundation -framework Metal "$D/probe.m" -o probe
./probe | tee results.txt
python3 -c 'import statistics as s
x=[(int(a),float(t)) for a,t in (l.split() for l in open("results.txt") if l[0].isdigit())]
assert len(x)==40 and min(t for a,t in x)>0
print("median GPU ns per lookup including dispatch, stock / B2",*[s.median(t for a,t in x if a==i) for i in (0,1)])'
