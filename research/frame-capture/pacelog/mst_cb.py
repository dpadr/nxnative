#!/usr/bin/env python3
"""mst_cb.py <run>: per-CB match pacelog G (GPUStartTime/EndTime) vs MST dmhost rows grouped by cmdbuffer-id; offset fit; where unattributed GE rows lie."""
import struct,sys,os,csv,bisect,statistics as S,collections as C
R=sys.argv[1]
b=open(os.path.join(R,'pace.bin'),'rb').read()
G={};Cm={}
for t,k,th,a,bb in struct.iter_unpack('<QIIQQ',b[:len(b)//32*32]):
    if k==71: G[a]=(t,bb)
    elif k==67: Cm[a]=(t,bb)
pcb=sorted((s,e,i) for i,(s,e) in G.items() if s>0 and e>s)
rows=list(csv.DictReader(open(os.path.join(R,'mst','metal-gpu-intervals.tsv'),errors='replace'),delimiter='\t'))
mcb=C.defaultdict(lambda:[1<<62,0,0,C.Counter()])
for r in rows:
    if not r['process'].startswith('dmhost') or r['event-label']=='GPU Execution': continue
    s=int(r['start']);e=s+int(r['duration']);m=mcb[r['cmdbuffer-id']]
    m[0]=min(m[0],s);m[1]=max(m[1],e);m[2]+=1;m[3][r['event-label'][15:30]]+=1
mc=sorted((v[0],v[1],k) for k,v in mcb.items())
lo,hi=mc[0][0],mc[-1][1]
# offset: try candidates from pairing each of first 50 MST CB starts with pacelog starts near a coarse offset
ps=[x[0] for x in pcb]
best=None
cands=C.Counter()
for ms_,_,_ in mc[:300:3]:
    for p in ps[::5]:
        cands[(ms_-p)//50000]+=1
for k,_ in cands.most_common(30):
    o=k*50000
    res=[]
    for s,e,_ in mc:
        x=s-o; j=bisect.bisect_left(ps,x-500000)
        nb=[ps[q]-x for q in range(j,min(j+20,len(ps))) if abs(ps[q]-x)<=500000]
        if nb: res.append(min(nb,key=abs))
    n=sum(abs(r)<=50000 for r in res)
    if best is None or n>best[0]: best=(n,o,res)
n,o,res=best
o=o-int(S.median([r for r in res if abs(r)<=50000]))
# rematch with refined offset: per MST CB nearest pacelog start, compare start and end
ds=[];de=[];pair=[]
for s,e,cid in mc:
    x=s-o;j=bisect.bisect_left(ps,x-200000)
    cand=[q for q in range(j,min(j+20,len(ps))) if abs(ps[q]-x)<=200000]
    if not cand: continue
    q=min(cand,key=lambda q:abs(ps[q]-x)); ds.append(ps[q]-x); de.append(pcb[q][1]-(e-o)); pair.append((q,cid))
inwin=[p for p in pcb if lo<=p[0]+o<=hi]
a=[abs(x) for x in ds]; b2=[abs(x) for x in de]
print('offset %.6f s; MST CBs %d, pacelog CBs in window %d, matched %d'%(o/1e9,len(mc),len(inwin),len(ds)))
print('start |res| us: med %.1f p90 %.1f; within 50us %.1f%%'%(S.median(a)/1e3,sorted(a)[int(.9*len(a))]/1e3,100*sum(x<=50000 for x in a)/len(inwin)))
print('end (pacelog GPUEnd - last MST encoder end) us: med %.1f p10 %.1f p90 %.1f'%(S.median(de)/1e3,sorted(de)[len(de)//10]/1e3,sorted(de)[int(.9*len(de))]/1e3))
# unattributed GE inside pacelog CB spans?
U=[];
for s,e,_ in pcb:
    s+=o;e+=o
    if U and s<=U[-1][1]: U[-1][1]=max(U[-1][1],e)
    else: U.append([s,e])
us=[u[0] for u in U]
def inside(s,e):
    k=bisect.bisect_right(us,s)-1; tot=0
    for u in U[max(0,k):]:
        if u[0]>=e: break
        tot+=max(0,min(e,u[1])-max(s,u[0]))
    return tot
for name,f in [('noproc GE',lambda r:r['process']=='' and r['event-label']=='GPU Execution'),('dm GE',lambda r:r['process'].startswith('dmhost') and r['event-label']=='GPU Execution'),('dm enc',lambda r:r['process'].startswith('dmhost') and r['event-label']!='GPU Execution'),('other proc',lambda r:r['process'] not in ('',) and not r['process'].startswith('dmhost'))]:
    tt=ii=0
    for r in rows:
        if f(r): s=int(r['start']);e=s+int(r['duration']);tt+=e-s;ii+=inside(s,e)
    print('%-10s total %.1f ms, inside pacelog CB spans %.1f%%'%(name,tt/1e6,100*ii/max(tt,1)))
