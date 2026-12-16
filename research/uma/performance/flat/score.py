from pathlib import Path
import sys,re,statistics
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'b1'))
from audit import readback
from check import validate,row,distance
keys={'5ad65c0eefd09c7f','b1f06157308e3b22'}
def folder(a): return Path('runs/t349flat-p7-'+a)
def check(a):
    p=folder(a)
    assert not any((p/f).exists() for f in ('HANG','abort.txt'))
    log=(p/'game.log').read_text(errors='replace')
    validate(log,'B1')
    assert 'has no stamp' not in log
    libs=set(re.findall(r'T349 p4 library .*/p7/'+a[0]+r'/([0-9a-f]{16})_b.metallib',log))
    binds={k:int(n) for k,n in re.findall(r'T349 p4 bound ([0-9a-f]{16})(?:_b)? bytes=(\d+)',log)}
    used=libs&binds.keys()
    print(a,'loaded',len(libs),'bound at frame 1850',len(used),sorted(k[:8] for k in used),flush=True)
    assert libs==keys and used==keys and all((binds[k]>262208 if a[0]=='V' else binds[k]==(262208 if a[0]=='B' else 262144)) for k in used)
    assert ('T349 p4 directory ' in log)==(a[0]=='V')
    if a=='Vw': readback(log)
    r=row(p)
    diff=distance(row(folder('Aw')),r)
    print(a,'p50 p95 GPU main render MHz power die cycles energy new',*r[2:13],'picture vs Aw',diff,flush=True)
    if a!='Aw':
        baseline=distance(row(Path('runs/t349flat-p2-A')),row(Path('runs/t349flat-p2-A2')))
        if diff[0]>baseline[0]+3 or diff[1]>baseline[1]+2: raise ValueError('review pictures before continuing')
    if not a.endswith('w') and int(r[12]): raise ValueError('new pipelines during measured run')
    if not a.endswith('w'):
        from collections import defaultdict
        enc=defaultdict(list)
        for f,t,pid,draws in re.findall(r'\[gpuprof\] F(\d+)\s+\d+\s+([\d.]+) us render pass (\d+) .*? draws (\d+) ',log):
            if 2100<=int(f)<2340: enc[pid].append((float(t),int(draws)))
        for k in sorted(keys):
            ids=set(re.findall('T349 p6 pass=(\\d+) key='+k+'_b',log))
            joined=[enc[i] for i in ids if i in enc]
            if joined:
                print(a,k[:8],'matched passes',len(joined),'median pass us',statistics.median(sum(t for t,n in x) for x in joined),'median draws',statistics.median(sum(n for t,n in x) for x in joined))
            else: print(a,k[:8],'no matched passes')
    if not a.endswith('w'):
        draws=[float(t[2]) for l in (p/'frames.tsv').open() if len(t:=l.split())==3 and t[1]=='@draws' and 1800<=int(t[0])<2100]
        print(a,'draws median',statistics.median(draws),'estimated active ms/frame',round(1000*float(r[10])/float(r[7]),4))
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
