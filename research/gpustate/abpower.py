#!/usr/bin/env python3
"""abpower.py <run dir> (2026-11-17, T-118: with every in-run A/B at cap 60, GPU busy x MHz and GPU watts per arm, since the clock moves).
Per DM_AB phase (without its first quarter, as abinrun.py): mean GPU MHz over active time and active share (gpustate.tsv), GPU watts, PWR_ZONE share and die
temperature (thermlog.tsv), GPU energy a frame (watts x the phase's mean frame time, mJ; the user's standard, 11-17), GPU busy per frame (the host's '[ab] phase ... GPU busy X ms' line) and busy x MHz in M cycles a frame. Then per side the mean over phases
past --from, and B - A as the in-run A/B report does it: d_k = B_k - (A_{k-1} + A_{k+1}) / 2, median with a bootstrap 95 % interval."""
import os, re, sys, random, statistics as st
RUNS = os.environ.get('RUNS_DIR', '')   # where a bare run name is looked up (<RUNS_DIR>/<name>); a path is used as is


def gpu_clock(rundir, n, phases):
    """GPU MHz (mean over active time) and active share per DM_AB phase, from the run's gpustate.tsv (IOReport sampler) joined by time: frames.tsv's @t_s
    (seconds from the host's start) plus run.env's host_start_epoch. Each phase without its first quarter, as the host's [ab] line. {} when the run has no gpustate.tsv
    (copied from the harness's abinrun.gpu_clock)"""
    try:
        t0 = float(next(l.split('\t')[1] for l in open(os.path.join(rundir, 'run.env')) if l.startswith('host_start_epoch\t')))
        gs = [tuple(map(float, l.split('\t')[:3])) for l in open(os.path.join(rundir, 'gpustate.tsv')).read().split('\n')[1:] if l.count('\t') >= 2]
        ts = {}
        for l in open(os.path.join(rundir, 'frames.tsv'), errors='replace'):
            a = l.split('\t')
            if len(a) >= 3 and a[1] == '@t_s' and a[0].isdigit(): ts[int(a[0])] = float(a[2])
    except (OSError, StopIteration, ValueError):
        return {}
    out = {}
    for k in phases:
        f0, f1 = k * n + n // 4, (k + 1) * n - 1
        if f0 not in ts or f1 not in ts: continue
        e0, e1 = t0 + ts[f0], t0 + ts[f1]
        w = [(m, act) for e, m, act in gs if e0 <= e - 0.5 <= e1]   # a sample covers the second before its stamp
        if not w: continue
        aw = sum(act for _, act in w)
        out[k] = (sum(m * act for m, act in w) / aw if aw else 0.0, sum(act for _, act in w) / len(w))
    return out

AB = re.compile(r'\[ab\] phase (\d+) (\S+): (\d+) frames')
FM = re.compile(r'\[ab\] phase (\d+) (\S+):.*?frame p50 [\d.]+ / p90 [\d.]+ / mean ([\d.]+) ms')
GB = re.compile(r'\[ab\] phase (\d+) (\S+):.*?GPU busy ([\d.]+) ms over (\d+) profiled frames')
LEN = re.compile(r'DM_AB: switches set to ab alternate every (\d+) frames')


def main():
    d = sys.argv[1]; d = d if os.path.isdir(d) or not RUNS else os.path.join(RUNS, d)
    frm = int(sys.argv[sys.argv.index('--from') + 1]) if '--from' in sys.argv else 2000
    L = open(os.path.join(d, 'game.log'), errors='replace').read()
    n = int(LEN.search(L).group(1)); lab = {int(m.group(1)): m.group(2) for m in AB.finditer(L)}
    fmean = {int(m.group(1)): float(m.group(3)) for m in FM.finditer(L)}
    busy = {int(m.group(1)): float(m.group(3)) for m in GB.finditer(L)}
    clk = gpu_clock(d, n, list(lab))
    t0 = float(next(l.split('\t')[1] for l in open(os.path.join(d, 'run.env')) if l.startswith('host_start_epoch\t')))
    ts = {}
    for l in open(os.path.join(d, 'frames.tsv'), errors='replace'):
        a = l.split('\t')
        if len(a) >= 3 and a[1] == '@t_s' and a[0].isdigit(): ts[int(a[0])] = float(a[2])
    th = []; hdr = None
    tp = os.path.join(d, 'thermlog.tsv')
    for l in (open(tp, errors='replace') if os.path.exists(tp) else []):
        a = l.rstrip('\n').split('\t')
        if hdr is None: hdr = {h: i for i, h in enumerate(a)}; continue
        try: th.append((float(a[0]), float(a[hdr['gpu_w']]), a[hdr['pwrctrl']] == 'PWR_ZONE', float(a[hdr['tdie_mean']])))
        except (ValueError, IndexError): pass
    row = {}
    for k in sorted(lab):
        f0, f1 = k * n + n // 4, (k + 1) * n - 1
        if f0 < frm or f0 not in ts or f1 not in ts or k not in clk: continue
        e0, e1 = t0 + ts[f0], t0 + ts[f1]
        w = [x for x in th if e0 <= x[0] - 0.5 <= e1]
        mhz, act = clk[k]
        row[k] = dict(mhz=mhz, act=act)
        if w: row[k].update(watts=st.mean(x[1] for x in w), zone=100 * sum(x[2] for x in w) / len(w), tdie=st.mean(x[3] for x in w))
        if w and k in fmean: row[k]['mj'] = row[k]['watts'] * fmean[k]   # GPU energy a frame: watts x mean frame time (ms) = mJ
        if k in fmean: row[k]['oncyc'] = mhz * act * fmean[k] / 1000   # GPU-on cycles a frame (no busy probe on the host: the clock runs whenever the GPU is not off)
        if k in busy: row[k]['busy'] = busy[k]; row[k]['mcyc'] = busy[k] * mhz / 1000
    keys = ['mhz', 'act', 'watts', 'mj', 'zone', 'tdie', 'oncyc', 'busy', 'mcyc']
    unit = dict(mhz='MHz', act='active share', watts='W', mj='mJ GPU/frame', zone='% PWR_ZONE', tdie='C die', oncyc='M GPU-on cyc/frame', busy='ms busy/frame', mcyc='M cycles/frame')
    base = [k for k in row if lab[k] == 'base']; B = [k for k in row if lab[k] != 'base']
    print(f'abpower {os.path.basename(d)}: DM_AB={n}, phases past f{frm}: {len(base)} A, {len(B)} B')
    for key in keys:
        a = [row[k][key] for k in base if key in row[k]]; b = [row[k][key] for k in B if key in row[k]]
        if not a or not b: print(f'  {unit[key]:>16}: no data'); continue
        dd = [row[k][key] - (row[k - 1][key] + row[k + 1][key]) / 2 for k in B if key in row[k] and k - 1 in row and k + 1 in row and key in row[k - 1] and key in row[k + 1]]
        ci = ''
        if len(dd) >= 4:
            random.seed(1); bs = sorted(st.median(random.choices(dd, k=len(dd))) for _ in range(2000)); lo, hi = bs[50], bs[1949]
            ci = f'B-A {st.median(dd):+.3f} [{lo:+.3f}, {hi:+.3f}] {"noise" if lo <= 0 <= hi else ("B higher" if lo > 0 else "B lower")} ({len(dd)} pairs)'
        print(f'  {unit[key]:>16}: A {st.mean(a):.3f}  B {st.mean(b):.3f}  {ci}')


main()
