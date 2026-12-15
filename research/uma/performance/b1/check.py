"""Fail closed on invalid pilot captures. Run from the OoT work root."""
import re,sys,math
from pathlib import Path

def row(path):
    t=next(s for s in (path/'flat-row.tsv').read_text().splitlines() if s.startswith('ROW\t')).split('\t')
    if len(t)!=15 or int(t[1])!=300 or any(not math.isfinite(float(x)) for x in t[2:5]) or len(t[13])!=16 or len(t[14])!=1536:
        raise ValueError('incomplete timings or picture')
    return t

def distance(a,b):
    return (bin(int(a[13],16)^int(b[13],16)).count("1"),
            sum(abs(x-y) for x,y in zip(bytes.fromhex(a[14]),bytes.fromhex(b[14])))/768)

def validate(log,arm):
    # Only classify stalls proven to precede the timing window separately.
    early,_,_=log.partition('system memory at frame 1200:')
    if early!=log:
        stalls=re.findall(r'^\[dm\] \[nvn-mtl\] \[RED\] slow residency commit: ([0-9.]+) ms .*$',early,re.M)
        if stalls: print('load stalls ms',stalls)
        log=re.sub(r'^\[dm\] \[nvn-mtl\] \[RED\] slow residency commit: [0-9.]+ ms .*$', '',early,flags=re.M)+log[len(early):]
    if re.findall(r'T349 arm=(\w+)',log)!=[arm] or '[RED]' in log or 'MTL4CommandQueueErrorDomain' in log:
        raise ValueError('wrong arm, RED or GPU error')
    wraps=re.findall(r'T349 wrapped=(\d+) limit=(\d+)',log)
    if len(wraps)!=int(arm!='A') or any(not 0<int(n)<=int(m) for n,m in wraps):
        raise ValueError('unexpected wrap')
    maps=[tuple(map(int,m)) for m in re.findall(r'T349 rebuild=(\d+) entries=(\d+) eligible=(\d+) flat=(\d+) total=(\d+) overflow=(\d+)',log)]
    if not maps or any(o or f>t for _,_,_,f,t,o in maps) or (max(m[3] for m in maps)>0)!=(arm in ('B0','B1')):
        raise ValueError('missing coverage or table overflow')
    return max(maps,key=lambda m:m[4])

if __name__=='__main__':
    v,a=sys.argv[1:]
    folder=lambda x:Path('runs')/f't349flat-{v}-{x}'
    d=folder(a)
    if any((d/f).exists() for f in ('HANG','abort.txt')): raise ValueError('guard failure')
    r=row(d)
    log=(d/'game.log').read_text(errors='replace')
    m=validate(log,'A' if a=='A2' else a)
    delta=distance(row(folder('A')),r)
    print(a,'frames p50 p95 GPU span main_us render_ms',*r[1:7],'new pipelines',r[12],'peak sampled map',m,'image vs A',delta)
    if re.search(r'memory pressure events warn [1-9]|crit(?:ical)? [1-9]',log): raise ValueError('memory pressure')
    if a in ('R','B0','B1'):
        noise=distance(row(folder('A')),row(folder('A2')))
        if delta[0]>noise[0]+3 or delta[1]>noise[1]+2: raise ValueError('picture outside pilot tolerance')
    if a=='B1':
        hits=[tuple(map(int,m)) for m in re.findall(r'T349 direct frame=(\d+) vertex=(\d+)/(\d+) index=(\d+)/(\d+) constant=(\d+)/(\d+) pointer=(\d+)/(\d+)',log)]
        if not hits or any(any(x>y for x,y in zip(r[1::2],r[2::2])) for r in hits):
            raise ValueError('missing or invalid direct counters')
        print('last direct counters',hits[-1])
        active=[v for v in hits if 1500<=v[0]<=2399]
        if len(active)<2 or not any(active[-1][i]>active[0][i] for i in (1,3,5)):
            raise ValueError('no confirmed direct binding hits during gameplay')
