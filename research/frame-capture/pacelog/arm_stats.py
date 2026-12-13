#!/usr/bin/env python3
"""arm_stats.py <run dir> [--from F] [--skip S] [--exclude f,f,...]  (T-326 vertex-stage-stall, author 2026-12-13)
Per-arm figures of an in-run DM_AB run with one switch at `ab` (even phases = off = arm A, odd = on = arm B; an A/A run reads the same way).
Per phase (frames from --from, without the first --skip frames of each phase): frame p50 / p95 (@frame_ms), GPU MHz (active-weighted, gpustate.tsv),
GPU active share, % of thermlog samples in a power zone (zone != NO_ZONE), die temp (tdie_max), GPU W (thermlog gpu_w) and GPU mJ a frame
(gpu_w x mean frame ms). Joined by time: run.env host_start_epoch + frames.tsv @t_s; a 1 s sample counts in the second before its stamp.
Arm values: median over the arm's phases. Paired estimate: for each B phase with A neighbours, d = B - mean(A_k-1, A_k+1); median d and its range.
--exclude: frames (e.g. screenshot frames) dropped with +-2 neighbours."""
import argparse, os, statistics as S, collections as C

ap = argparse.ArgumentParser(); ap.add_argument('run'); ap.add_argument('--from', dest='frm', type=int, default=1800)
ap.add_argument('--skip', type=int, default=-1); ap.add_argument('--exclude', default='')
a = ap.parse_args(); R = a.run
env = {}
for l in open(os.path.join(R, 'run.env'), errors='replace'):
    p = l.rstrip('\n').split('\t', 1)
    if len(p) == 2: env[p[0]] = p[1]
t0 = float(env['host_start_epoch'])
n = next(int(x.split('=')[1]) for x in env.get('extra', '').split() if x.startswith('DM_AB='))
skip = a.skip if a.skip >= 0 else n // 4
ex = set()
for x in filter(None, a.exclude.split(',')):
    for d in range(-2, 3): ex.add(int(x) + d)
fr, ts = {}, {}
for l in open(os.path.join(R, 'frames.tsv'), errors='replace'):
    p = l.rstrip('\n').split('\t')
    if len(p) < 3 or not p[0].isdigit(): continue
    if p[1] == '@frame_ms': fr[int(p[0])] = float(p[2])
    elif p[1] == '@t_s': ts[int(p[0])] = float(p[2])
def rows(fn):
    L = open(os.path.join(R, fn)).read().split('\n'); h = L[0].split('\t')
    return [dict(zip(h, l.split('\t'))) for l in L[1:] if l.count('\t') >= 2]
gs = rows('gpustate.tsv'); th = rows('thermlog.tsv')
def pct(v, q): v = sorted(v); return v[min(len(v) - 1, int(q * len(v)))]
ph = {}
last = max(fr) // n
for k in range(a.frm // n, last):
    f0, f1 = k * n + skip, (k + 1) * n - 1
    if f0 < a.frm or f0 not in ts or f1 not in ts: continue
    ft = [fr[f] for f in range(f0, f1 + 1) if f in fr and f not in ex]
    if len(ft) < n // 3: continue
    e0, e1 = t0 + ts[f0], t0 + ts[f1]
    g = [r for r in gs if e0 <= float(r['epoch_s']) - 1 and float(r['epoch_s']) <= e1]
    t = [r for r in th if e0 <= float(r['epoch_s']) - 1 and float(r['epoch_s']) <= e1]
    act = sum(float(r['active']) for r in g)
    d = {'frame p50': S.median(ft), 'frame p95': pct(ft, .95), 'frame mean': S.mean(ft),
         'GPU MHz': sum(float(r['mhz']) * float(r['active']) for r in g) / act if act else float('nan'),
         'GPU active': S.mean(float(r['active']) for r in g) if g else float('nan'),
         'PWR_ZONE %': 100 * S.mean(r['zone'] != 'NO_ZONE' for r in t) if t else float('nan'),
         'die C': S.mean(float(r['tdie_max']) for r in t) if t else float('nan'),
         'GPU W': S.mean(float(r['gpu_w']) for r in t) if t else float('nan')}
    d['GPU mJ/f'] = d['GPU W'] * d['frame mean']
    d['samples'] = len(t)
    ph[k] = d
keys = ['frame p50', 'frame p95', 'frame mean', 'GPU MHz', 'GPU active', 'PWR_ZONE %', 'die C', 'GPU W', 'GPU mJ/f']
print('run %s: DM_AB=%d, phases %d (from f%d, skip %d, %d frames excluded)' % (os.path.basename(R.rstrip('/')), n, len(ph), a.frm, skip, len(ex)))
print('%-11s %10s %10s %10s %24s' % ('', 'A (even)', 'B (odd)', 'B-A paired', 'd range / pairs'))
for kk in keys:
    A = [v[kk] for k, v in ph.items() if k % 2 == 0]; B = [v[kk] for k, v in ph.items() if k % 2 == 1]
    dd = [ph[k][kk] - (ph[k - 1][kk] + ph[k + 1][kk]) / 2 for k in ph if k % 2 == 1 and k - 1 in ph and k + 1 in ph]
    med = lambda v: S.median(v) if v else float('nan')
    print('%-11s %10.3f %10.3f %+10.3f %11.3f..%-7.3f n=%d' % (kk, med(A), med(B), med(dd), min(dd) if dd else 0, max(dd) if dd else 0, len(dd)))
with open(os.path.join(R, 'arm_phases.tsv'), 'w') as f:
    f.write('phase\tarm\t' + '\t'.join(keys) + '\tsamples\n')
    for k, v in sorted(ph.items()): f.write('%d\t%s\t' % (k, 'B' if k % 2 else 'A') + '\t'.join('%.4f' % v[kk] for kk in keys) + '\t%d\n' % v['samples'])
