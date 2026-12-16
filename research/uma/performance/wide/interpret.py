import sys
assert sys.argv[1] in ('kk','ct')
import csv,statistics as st,math
from pathlib import Path
blocks=[]
for a in ('abba','baab'):
 p=Path('runs/t349p9-'+sys.argv[1]+'-'+a+'/t349phases.tsv')
 assert p.exists(),p
 rows=[{k:float(v) for k,v in r.items()} for r in csv.DictReader(p.open(),delimiter='\t')]
 assert len(rows)==16
 for i in range(0,16,4):
    r=rows[i:i+4]
    valid=all(x['power']==0 and x['new']==0 for x in r) and max(x['MHz'] for x in r)<1.03*min(x['MHz'] for x in r)
    print(a,i//4,'valid',valid,'MHz',round(min(x['MHz'] for x in r)),round(max(x['MHz'] for x in r)),'zone',max(x['power'] for x in r),'new',sum(x['new'] for x in r))
    if valid:blocks.append(r)
if blocks:
 for k in blocks[0][0]:
    if k in ('phase','alt','new','power'):continue
    pairs=[[st.mean(x[k] for x in r if x['alt']==arm) for arm in (0,1)] for r in blocks]
    diffs=[b-a for a,b in pairs]
    a,b=map(st.mean,zip(*pairs))
    print(k,round(a,4),round(b,4),round(b-a,4),round(100*(b/a-1),3) if a else None,'deltas',*[round(v,3) for v in diffs])
