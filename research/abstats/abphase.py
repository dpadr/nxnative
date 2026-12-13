#!/usr/bin/env python3
"""abphase.py (T-294 step 4, 2026-12-07): split one in-run A/B (DM_AB=<frames>, a switch on in the phases whose number modulo n is in a mask)
into its two arms. Standard library only.
Per arm, from --from, each phase without its first --settle frames:
  frames, frame ms (@frame_ms), GPU span ms (@gpu_ms: span, not busy), colour+depth load / store MB a frame (@rt_load_mb / @rt_store_mb),
  GPU busy ms a frame, mean GPU MHz (active-weighted), M cycles a frame (gpustate.tsv: 1 s samples, MHz x active),
  GPU mJ a frame (thermlog gpu_w x seconds), % PWR_ZONE (thermlog zone_share), die temperature (tdie_max mean).
A 1 s sample counts for a phase only when every frame that ended in its second belongs to that phase (outside its settle frames).
Also each phase's GPU busy and frame ms, and the arm difference with its spread (the per-phase values' standard error).
usage: abphase.py <run dir> --ab 600 --n 12 --mask 0,3,5,... [--from 1800] [--settle 60]"""
import sys, statistics as st, collections as C

def arg(k, d=None):
    return sys.argv[sys.argv.index(k) + 1] if k in sys.argv else d

R = sys.argv[1].rstrip('/')
AB = int(arg('--ab', 600)); N = int(arg('--n', 12)); MASK = {int(x) for x in arg('--mask', '').split(',') if x != ''}
FROM = int(arg('--from', 1800)); SETTLE = int(arg('--settle', 60))
on = lambda ph: (ph % N) in MASK

t0 = float(next(l.split('\t')[1] for l in open(R + '/run.env') if l.startswith('host_start_epoch\t')))
fr = C.defaultdict(dict)
for l in open(R + '/frames.tsv', errors='replace'):
    p = l.rstrip('\n').split('\t')
    if len(p) < 3 or not p[0].isdigit() or p[1] not in ('@t_s', '@frame_ms', '@gpu_ms', '@rt_load_mb', '@rt_store_mb'): continue
    try: fr[int(p[0])][p[1]] = float(p[2])
    except ValueError: pass
frames = sorted(f for f in fr if f >= FROM and '@t_s' in fr[f])
ok = lambda f: f % AB >= SETTLE
ph_of = lambda f: f // AB
# epoch at which each frame ended
ends = [(t0 + fr[f]['@t_s'], f) for f in frames]

def tsv(name):
    try: L = open(R + '/' + name).read().split('\n')
    except OSError: return []
    h = L[0].split('\t'); return [dict(zip(h, l.split('\t'))) for l in L[1:] if l.count('\t') >= 2]

def bucket(rows):   # sample -> phase (all frames in (e-1, e] in one phase, outside the settle frames), with its frame count
    out = []; j = 0
    for r in rows:
        try: e = float(r['epoch_s'])
        except (KeyError, ValueError): continue
        fs = [f for (t, f) in ends if e - 1.0 < t <= e]
        if not fs: continue
        phs = {ph_of(f) for f in fs}
        if len(phs) != 1 or not all(ok(f) for f in fs): continue
        out.append((phs.pop(), len(fs), r))
    return out

gs = bucket(tsv('gpustate.tsv')); th = bucket(tsv('thermlog.tsv'))
arms = {'on': C.defaultdict(list), 'off': C.defaultdict(list)}
per_ph = C.defaultdict(lambda: C.defaultdict(float))
for f in frames:
    if not ok(f): continue
    a = arms['on' if on(ph_of(f)) else 'off']; d = fr[f]
    for k in ('@frame_ms', '@gpu_ms', '@rt_load_mb', '@rt_store_mb'):
        if k in d: a[k].append(d[k])
    P = per_ph[ph_of(f)]; P['n'] += 1; P['frame'] += d.get('@frame_ms', 0)
for ph, n, r in gs:
    a = arms['on' if on(ph) else 'off']; act = float(r['active']); mhz = float(r['mhz'])
    a['g_n'].append(n); a['g_act'].append(act); a['g_mc'].append(mhz * act)
    P = per_ph[ph]; P['g_n'] += n; P['g_busy'] += act * 1000
for ph, n, r in th:
    a = arms['on' if on(ph) else 'off']
    try: a['t_n'].append(n); a['t_w'].append(float(r['gpu_w'])); a['t_zone'].append(float(r['zone_share'])); a['t_die'].append(float(r['tdie_max']))
    except (KeyError, ValueError): a['t_n'].pop()

def m(x): return st.mean(x) if x else float('nan')
def arm_line(k):
    a = arms[k]; gn = sum(a['g_n']); tn = sum(a['t_n'])
    busy = sum(a['g_act']) * 1000 / gn if gn else float('nan')
    mhz = sum(a['g_mc']) / sum(a['g_act']) if a['g_act'] and sum(a['g_act']) else float('nan')
    mcyc = sum(a['g_mc']) / gn if gn else float('nan')
    mj = sum(a['t_w']) * 1000 / tn if tn else float('nan')
    return dict(frames=len(a['@frame_ms']), frame=m(a['@frame_ms']), span=m(a['@gpu_ms']), load=m(a['@rt_load_mb']), store=m(a['@rt_store_mb']),
                busy=busy, mhz=mhz, mcyc=mcyc, mj=mj, zone=100 * m(a['t_zone']), die=m(a['t_die']), gsec=len(a['g_n']), tsec=len(a['t_n']))

print(f'abphase {R.split("/")[-1]}: DM_AB={AB}, on in phases mod {N} in {sorted(MASK)}, from frame {FROM}, settle {SETTLE} frames a phase; last frame {frames[-1] if frames else "-"}')
L = {k: arm_line(k) for k in ('off', 'on')}
print('  arm   frames  frame_ms  span_ms  busy_ms  MHz   Mcyc/f  GPU_mJ/f  PWR_ZONE%  die_C  load_MB/f  store_MB/f  (gpustate s, thermlog s)')
for k, v in L.items():
    print(f'  {k:4} {v["frames"]:7d}  {v["frame"]:8.3f}  {v["span"]:7.3f}  {v["busy"]:7.3f}  {v["mhz"]:4.0f}  {v["mcyc"]:7.2f}  {v["mj"]:8.2f}  {v["zone"]:9.1f}  {v["die"]:5.1f}  {v["load"]:9.1f}  {v["store"]:10.1f}  ({v["gsec"]}, {v["tsec"]})')
# per phase, and the difference with its spread
rows = []
for ph in sorted(per_ph):
    P = per_ph[ph]
    if not P['n']: continue
    b = P['g_busy'] / P['g_n'] if P['g_n'] else float('nan')
    rows.append((ph, on(ph), P['frame'] / P['n'], b))
print('  phases (phase arm frame_ms busy_ms): ' + '  '.join(f'{ph}{"+" if o else "-"} {fm:.2f} {b:.2f}' for ph, o, fm, b in rows))
for name, i in (('frame ms', 2), ('GPU busy ms', 3)):
    A = [r[i] for r in rows if r[1] and r[i] == r[i]]; B = [r[i] for r in rows if not r[1] and r[i] == r[i]]
    if len(A) >= 2 and len(B) >= 2:
        d = st.mean(A) - st.mean(B); se = (st.variance(A) / len(A) + st.variance(B) / len(B)) ** 0.5
        print(f'  {name}: on - off = {d:+.3f} ({100 * d / st.mean(B):+.2f} %), phase standard error {se:.3f}, phases {len(A)} on / {len(B)} off')
