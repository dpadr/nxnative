#!/bin/zsh
set -euo pipefail
[[ ${RQ_LOCKED:-0} == 1 ]]
cd /Users/d/Games/OOT/0400486024DEC000-work
W=$PWD
source harness/fsbench_fc.sh
export FSBENCH_FC="$IN_GAME_FC"
mkdir -p t349/b2/full
PYTHONPATH=t349/flat-main/dm/tools /Users/d/Games/macnative-venv/bin/python3 -B - <<'PY'
from pathlib import Path
import shader_lib
v=shader_lib.view('/Volumes/2TB/nxnative-external/OoT/libs/802d58183c87/b-802d58183c87.img')
s=(v/'5ad65c0eefd09c7f_b.metal').read_bytes().decode()
out=Path('t349/b2/full')
(out/'stock.metal').write_text(s)
i=s.index('{',s.index('int dmsh_raw_find('))+1
assert '_18532' in s[i-100:i] and '_18533' in s[i-100:i]
# Compile only. Layout after the existing map is base low, base high, page count, packed pairs.
extra="""
    ulong guest=(ulong(uint(_18533))<<32)|uint(_18532);
    ulong base=(ulong(fp_s2._m0[65537])<<32)|fp_s2._m0[65536];
    ulong page=(guest-base)>>14;
    if (page<fp_s2._m0[65538]) {
        uint pairBits=fp_s2._m0[65539+(uint(page)>>1)];
        uint entry=(pairBits>>((uint(page)&1)*16))&65535;
        if (entry) return int(entry);
    }
"""
(out/'pages.metal').write_text(s[:i]+extra+s[i:])
print('lookup call sites',s.count('dmsh_raw_find(')-1)
PY
cd t349/b2/full
for a in stock pages; do
    xcrun -sdk macosx metal -std=metal3.1 -c "$a.metal" -o "$a.air"
    xcrun -sdk macosx metallib "$a.air" -o "$a.metallib"
    "$W/t350/v2_proto/pair_stats" ps "5ad65c0e_$a" "$PWD/$a.metallib"
done
