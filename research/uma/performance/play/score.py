from pathlib import Path
import sys,re,statistics
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'b1'))
from check import validate,row,distance
keys=set(Path('t350/abk/keys-hot.txt').read_text().split())
def folder(a): return Path('runs/t349flat-p4-'+a)
def check(a):
    p=folder(a)
    assert not any((p/f).exists() for f in ('HANG','abort.txt'))
    log=(p/'game.log').read_text(errors='replace')
    validate(log,'B1')
    assert 'has no stamp' not in log
    libs=set(re.findall(r'T349 p4 library .*/p4/'+a[0]+r'/([0-9a-f]{16})_b.metallib',log))
    binds={k:int(n) for k,n in re.findall(r'T349 p4 bound ([0-9a-f]{16})(?:_b)? bytes=(\d+)',log)}
    used=libs&binds.keys()
    print(a,'loaded',len(libs),'bound at frame 1850',len(used),sorted(k[:8] for k in used),flush=True)
    assert libs<=keys and used and all((binds[k]>262144)==(a[0]=='B') for k in used)
    assert ('T349 p4 directory ' in log)==(a[0]=='B')
    r=row(p)
    diff=distance(row(folder('Aw')),r)
    print(a,'p50 p95 GPU main render MHz power die cycles energy new',*r[2:13],'picture vs Aw',diff,flush=True)
    if a!='Aw':
        baseline=distance(row(Path('runs/t349flat-p2-A')),row(Path('runs/t349flat-p2-A2')))
        if diff[0]>baseline[0]+3 or diff[1]>baseline[1]+2: raise ValueError('review pictures before continuing')
    if not a.endswith('w') and int(r[12]): raise ValueError('new pipelines during measured run')
    return r,used
if sys.argv[1]=='report':
    rows,used=zip(*(check(a) for a in ['A1','B1','B2','A2']))
    print('common bound shaders',len(set.intersection(*used)))
    for i,label in [(2,'p50'),(4,'GPU span'),(7,'MHz'),(10,'Mcycles')]:
        a,b,c,d=[float(r[i]) for r in rows]
        print(label,'B1 avg',(a+d)/2,'B2 avg',(b+c)/2,'B2 minus B1 pairs',b-a,c-d,'A repeat',d-a)
    if any(float(r[8])>0 for r in rows) or max(float(r[7]) for r in rows)>1.03*min(float(r[7]) for r in rows):
        print('Clock or power mismatch. Do not attribute wall time changes to B2.')
else: check(sys.argv[1])
