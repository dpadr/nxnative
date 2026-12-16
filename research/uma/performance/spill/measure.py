"""Collect stock and one-change-at-a-time compiler statistics. No dispatches."""
import json,os,sys,subprocess,re,collections
from pathlib import Path
import stats_chain_vs as vs
sc=vs.sc
root=Path('t349/b3/p10').resolve()
fc=os.environ['FSBENCH_FC']
v=sc.shader_lib.view('/Volumes/2TB/nxnative-external/OoT/libs/802d58183c87/b-802d58183c87.img')
tg=sc.local_sizes(sc.FACTS)
if 'check' in sys.argv:
    assert all(Path(x).is_file() for x in [sc.FSBENCH_BATCH,sc.FSBENCH_TG,'scratch/t326/vpair_stats'])
    print('tools ready',len(tg));sys.exit()
info=json.loads((root/'index.json').read_text())
pairs=json.loads((root/'pairs.json').read_text())
mp=sc.mesh_pairs(v,sc.FACTS)
tags=['stock','direct','dense']
def path(tag,k):return root/tag/(k+'_b.metallib')
class Overlay:
    def __init__(self,tag,k):self.tag=tag;self.k=k
    def __truediv__(self,x):
        if x==self.k+'_b.metallib':return root/self.tag/x
        return v/x
def reflect(k,tag):
    st=info[k]['stage']
    if st in ['ms','ts']:
        return sc.one_mesh(Overlay(tag,k),k,st,mp[k],sc.FSBENCH_TG,fc,root,240,True)
    return vs.one(root/tag,k,st,sc.FSBENCH_BATCH,fc,root,240,tg.get(k,0) if st=='cs' else 0)
def paired(a,b,tag,stage):
    x=path(tag if stage=='vs' else 'stock',a)
    y=path(tag if stage=='ps' else 'stock',b)
    proc=subprocess.run(['scratch/t326/vpair_stats',x,y,'rg11b10','d32f','p10'],capture_output=True,text=True,timeout=240)
    out={}
    for st,name in [('vs','Vertex Shader'),('ps','Fragment Shader')]:
        line=next((l for l in proc.stdout.splitlines() if name in l),'')
        out[st]=dict(re.findall(r'(\w+)=(\d+)',line))
    return dict(ok=proc.returncode==0 and all('spill' in x for x in out.values()),stages=out,err=proc.stderr[:180])
def collect(filename,events):
    f=root/filename
    done={tuple(json.loads(l)['id']) for l in f.open()} if f.exists() else set()
    with f.open('a') as out:
        for key,fn in events:
            if key in done:continue
            try:r=fn()
            except subprocess.TimeoutExpired:r={'ok':False,'timeout':True}
            print(json.dumps(dict(id=key,**r)),file=out,flush=True)
            done.add(key)
            if len(done)%50==0:print(filename,len(done),flush=True)
def pair_events():
    used=set()
    for a,b,n in pairs:
        if a in used:continue
        used.add(a)
        yield (a,b,'stock','both',n),lambda:paired(a,b,'stock','both')
        for tag in tags[1:]:
            for st,k in [('vs',a),('ps',b)]:
                if path(tag,k).exists():yield (a,b,tag,st,n),lambda:paired(a,b,tag,st)
collect('stats.jsonl',(((k,t),lambda:reflect(k,t)) for k in sorted(info,key=lambda k:(not info[k]['p9'],k)) for t in tags if path(t,k).exists()))
collect('pairs.jsonl',pair_events())
