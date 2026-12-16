from pathlib import Path
import re,sys,csv,statistics as st,collections
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'b1'))
sys.path.insert(0,'/Users/d/GitHub/nxnative/scripts')
from check import validate,distance
from regress import shot_hashes
import json,hashlib,shutil
from gate import select
scene,a=sys.argv[1:]
root=Path('t349/b3/p9')/scene
p=Path('runs/t349p9-'+scene+'-'+a)
assert not any((p/f).exists() for f in ('HANG','abort.txt'))
log=(p/'game.log').read_text(errors='replace')
checklog=log
if a in ('audit','warm'):
    early,marker,late=log.partition('system memory at frame 1200:')
    assert marker and 'T349 p9 bind ' in late
    # Classify recovered loading watchdog reports only in untimed launches.
    pattern=r'^\[dm\] \[RED\] (?:freeze: no frame presented for [\d.]+ s while focused \(frames \d+\); dumping state|queue \d+: an event wait has held it [\d.]+ s: word 0x[0-9a-f]+ is 0x[0-9a-f]+, waiting for equal to 0x[0-9a-f]+; a GPU write of it is not queued)$'
    early,count=re.subn(pattern,'',early,flags=re.M)
    print('untimed startup watchdog reports',count)
    checklog=early+marker+late
validate(checklog,'B1')
assert 'has no stamp' not in log and 'DM_NVN_SHADER_ALT:' in log
keys=['5ad65c0eefd09c7f','b1f06157308e3b22']
last=20 if a=='warm' else 32
def arm(h):return int((h%4 in [1,2]) != (a=='baab'))
if a!='audit':
    selected=set((root/'selected.txt').read_text().split())
    seen=collections.defaultdict(set)
    for f,k,b in re.findall(r'T349 p9 bind (\d+) (\w{16})_b alt=(\d+)',log):
        h=int(f)//120
        if 16<=h<last:
            assert int(b)==(arm(h) if k in selected else 0),(h,k,b)
            if k in selected:seen[h].add(k)
    for h in range(16,last):
        print('phase',h,'arm',arm(h),'observed',len(seen[h]),'of',len(selected))
        assert seen[h]
    for b in (0,1):
        missing=selected-set.union(*(seen[h] for h in range(16,last) if arm(h)==b))
        assert not missing,('unconfirmed bindings',missing)
passes={}
for f,i,k,b in re.findall(r'T349 p8 frame=(\d+) pass=(\d+) key=(\w{16})_b alt=(\d+)',log):
    f=int(f)
    if not 1920<=f<last*120 or f%120<30:continue
    h=f//120
    passes[i]=(h,k)
shots=[]
for f in (2000,2120,2240,2360):
    d=shot_hashes(p/f'f{f}.png')
    shots.append([None]*13+[d['dhash'],d['rgb16']])
for j in (1,2,3):
    dh,rgb=distance(shots[0],shots[j])
    print('image vs first',j,dh,rgb)
    assert dh<=12 and rgb<8.5,'review image differences'
new=log.count('new pipeline bases')
print('pipeline archive writes',new)
if a=='warm':sys.exit()
if a=='audit':
    keep=select(log,json.loads((root/'manifest.json').read_text())['ok'])
    out=root/'direct'
    out.mkdir()
    for k in keep:
        for f in (root/'B').glob(k+'*.metallib'): shutil.copyfile(f,out/f.name)
        assert (out/(k+'_b.metallib')).stat().st_size
    (root/'selected.txt').write_text('\n'.join(keep)+'\n')
    with (root/'time.sha').open('w') as o:
        for f in [root/'selected.txt',*out.glob('*.metallib')]:
            print(hashlib.sha256(f.read_bytes()).hexdigest(),f.relative_to(root),sep='  ',file=o)
    print('admitted',len(keep))
    sys.exit()
small=collections.defaultdict(list)
enc=collections.defaultdict(list)
for f,t,i,n in re.findall(r'\[gpuprof\] F(\d+)\s+\d+\s+([\d.]+) us render pass (\d+) .*? draws (\d+) ',log):
    if int(f)%120==60 and 1<=int(n)<=4:small[int(f)//120].append(float(t))
    if i in passes:enc[passes[i]].append((float(t),int(n)))
frames=collections.defaultdict(dict)
for line in open(p/'frames.tsv'):
    t=line.split()
    if len(t)==3 and t[0].isdigit() and t[1] in ['@frame_ms','@gpu_ms','@draws','@t_s','@pso_new']:
        frames[int(t[0])][t[1]]=float(t[2])
start=float(next(l.split()[1] for l in open(p/'run.env') if l.startswith('host_start_epoch')))
def read(file):return list(csv.DictReader(open(p/file),delimiter='\t'))
gpu=read('gpustate.tsv'); therm=read('thermlog.tsv')
rows=[]
for h in range(16,last):
    fr=[frames[i] for i in range(h*120+30,h*120+120)]
    lo,hi=[start+r['@t_s'] for r in (fr[0],fr[-1])]
    subset=lambda l:[r for r in l if lo<=float(r['epoch_s'])<=hi]
    g=subset(gpu); t=subset(therm)
    assert g and t
    mhz=st.mean(float(r['mhz']) for r in g)
    cyc=st.mean(float(r['active'])*float(r['mhz']) for r in g)*(hi-lo)/89
    zone=max(float(r['zone_share']) for r in t)
    newp=sum(r.get('@pso_new',0) for r in fr)
    row=[h,arm(h),mhz,zone,newp,cyc]+[st.median(r[k] for r in fr) for k in ('@frame_ms','@gpu_ms','@draws')]
    for k in keys:
        xs=enc[h,k]
        row.extend([sum(x[i] for x in xs) if xs else float('nan') for i in (0,1)])
    row.extend([sum(small[h]),len(small[h]),st.mean(float(x["active"]) for x in g)])
    rows.append(row)
cols='phase alt MHz power new Mcycles frame gpu draws frag_us frag_draws vertex_pass_us vertex_pass_draws small_us small_count active'.split()
with open(p/'t349phases.tsv','w') as o:
    w=csv.writer(o,delimiter='\t')
    w.writerow(cols);w.writerows(rows)
for i in range(0,len(rows),4):
    block=rows[i:i+4]
    comparable=all(r[3]==0 and r[4]==0 for r in block) and max(r[2] for r in block)<1.03*min(r[2] for r in block)
    delta=lambda j:sum((1 if r[1] else -1)*r[j] for r in block)/2
    print('block',i//4,'clock/pipeline checks',comparable,'B-A',[(cols[j],round(delta(j),4)) for j in range(5,len(cols))])
