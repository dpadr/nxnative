from check import *
v,arm,enc=sys.argv[1:]
d=Path(f'runs/t349enc-{v}-{arm}{enc}')
if any((d/f).exists() for f in ('HANG','abort.txt')): raise ValueError('guard')
log=(d/'game.log').read_text(errors='replace')
if ('Metal encoding runs on its own thread' in log)!=(enc=='1') or f'DM_NVN_ENC_THREAD\t{enc}' not in (d/'run.env').read_text().splitlines():
    raise ValueError('thread configuration')
validate(log,arm)
if re.search(r'memory pressure events warn [1-9]|critical [1-9]',log): raise ValueError('pressure')
t=row(d)
base=row(Path(f'runs/t349enc-{v}-A0'))
noise=distance(row(Path(f'runs/t349flat-{v}-A')),row(Path(f'runs/t349flat-{v}-A2')))
delta=distance(base,t)
print(arm,enc,'frame p50 p95 GPU span',*t[2:5],'new pipelines',t[12],'picture',delta)
if int(t[12]) or delta[0]>noise[0]+3 or delta[1]>noise[1]+2: raise ValueError('warmup or picture')
if arm=='B1' and 'T349 direct frame=' not in log: raise ValueError('no B1 counters')
if arm=='B1':
    hits=[tuple(map(int,m)) for m in re.findall(r'T349 direct frame=(\d+) vertex=(\d+)/(\d+) index=(\d+)/(\d+) constant=(\d+)/(\d+) pointer=(\d+)/(\d+)',log) if 1500<=int(m[0])<2400]
    if len(hits)<2 or not any(hits[-1][i]>hits[0][i] for i in (1,3,5)): raise ValueError('inactive B1')
