"""Offline T-323 matched statistics for the 52 Pragmata keys used in T-349."""
from pathlib import Path
import csv
import json
import sys

root=Path(sys.argv[1]).resolve()
sys.dont_write_bytecode=True
sys.path.insert(0,str(root/'harness'))
from fsbench_fc import IN_GAME_FC

def load(arm):
    folder=Path('/Volumes/2TB/nxnative-external/t323-pragmata')/arm
    with (folder/'stats-fcA-pscs/stats.jsonl').open() as f:
        return {r['key']: tuple(int(r['kv'][k]) for k in ('regs','spill','instr','ld','br'))
                for r in map(json.loads,f) if r['stage']=='ps' and r['ok'] and r['fc']==IN_GAME_FC}

with (root/'t349/hot.tsv').open() as f:
    keys=[r['key'] for r in csv.DictReader(f,delimiter='\t') if r['game']=='pragmata']
assert len(set(keys))==len(keys)==52
base=load('base')
print('FSBENCH_FC', IN_GAME_FC)
print('arm matched changed sum_deltas(regs,spill,instr,ld,br) spill_down spill_up')
for arm in ['t319','t321','t326','t317','stack']:
    data=load(arm)
    diff={k:tuple(y-x for x,y in zip(base[k],data[k])) for k in keys}
    print(arm,len(diff),sum(any(d) for d in diff.values()),list(map(sum,zip(*diff.values()))),
          sum(d[1]<0 for d in diff.values()),sum(d[1]>0 for d in diff.values()))
    if arm=='t326':
        for k,d in diff.items():
            if any(d):
                print(k,base[k],data[k])
