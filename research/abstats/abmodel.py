#!/usr/bin/env python3
"""abmodel.py (T-209, 2026-11-25): the window model behind abstat.py's "window model" section. Standard library only.
One row per run x 300-frame window from --from: frame_ms (mean @frame_ms), gpu_mcyc (gpustate MHz x active over the window / frames; residency, not busy:
on a GPU-bound route it tracks work, on a frame-capped one it is clock x time), GPU MHz, PWR_ZONE share (thermlog), swap-ins / page-outs a second (vmstat).
Estimate: log(y) = arm + route-window fixed effects (+ swap-ins, page-outs in the full-clock model); arm effect 100 (e^b - 1) %.
Interval: randomization null. The runs' arm labels are reshuffled (same numbers of A and B) K times, the model is refitted each time, and the interval is the
estimate +- 1.96 sd of those refits; p = share of refits at least as far from 0. (A bootstrap over 3-5 runs a side is far too narrow: one A/A split of the N3
runs gave +11.8 % [+8.6, +14.7] that way; T-209.) Full clock: only windows at >= --fullmhz GPU MHz and no PWR_ZONE second, so clock and heat drop out.
Also the arm's own effect on GPU MHz and on PWR_ZONE share: when the arm moves the clock, that is a result to report, not noise.
usage: abmodel.py <tag> [--from 1800] [--K 400] [--runs A:run,B:run,...]   |   abmodel.py --selftest"""
import sys, os, math, random, datetime as dt, statistics as st, collections as C
# AB_RUNS = the runs folder (default $AB_WORK/runs, AB_WORK default the current folder); ABMODEL_FULLMHZ = the full-clock floor (default 1390: an M2's top GPU state)
R = os.path.join(os.environ.get('AB_RUNS') or os.path.join(os.environ.get('AB_WORK', os.getcwd()), 'runs'), '')
FULLMHZ = float(os.environ.get('ABMODEL_FULLMHZ', '1390'))

def _tsv(p):
    if not os.path.exists(p): return []
    L = [l.rstrip('\n').split('\t') for l in open(p, errors='replace') if l.strip() and not l.startswith('#')]
    return [dict(zip(L[0], r)) for r in L[1:]] if L else []
def _hms(rows, anchor):
    d0 = dt.datetime.fromtimestamp(anchor); out = []
    for r in rows:
        try: h, m, s = map(int, r['time'].split(':'))
        except Exception: continue
        t = d0.replace(hour=h, minute=m, second=s).timestamp()
        if t - anchor > 43200: t -= 86400
        if anchor - t > 43200: t += 86400
        out.append((t, r))
    return out
def run_windows(run, arm, frm=1800, step=300, rdir=R):
    """Windows of one run. Clock anchor: the last gpustate second with active > 0.3 is the run's last frame."""
    d = rdir + run; fr = {}
    if not os.path.exists(d + '/frames.tsv'): return []
    for l in open(d + '/frames.tsv'):
        p = l.split('\t')
        if len(p) == 3 and p[0].isdigit() and p[2].strip(): fr.setdefault(int(p[0]), {})[p[1]] = float(p[2])
    ts = [f for f in fr if '@t_s' in fr[f]]
    if not ts: return []
    last = max(ts); gs = _tsv(d + '/gpustate.tsv'); th = _tsv(d + '/thermlog.tsv')
    busy = [float(r['epoch_s']) for r in gs if float(r['active']) > 0.3]
    if not busy: return []
    e0 = busy[-1] - fr[last]['@t_s']; vm = _hms(_tsv(d + '/vmstat.tsv'), e0); out = []
    for w, a in enumerate(range(frm, last - step + 2, step)):
        fs = [f for f in range(a, a + step) if f in fr and '@frame_ms' in fr[f] and '@t_s' in fr[f]]
        if len(fs) < step * 0.9: continue
        t0, t1 = e0 + fr[fs[0]]['@t_s'], e0 + fr[fs[-1]]['@t_s']
        g = [r for r in gs if t0 <= float(r['epoch_s']) < t1]; t = [r for r in th if t0 <= float(r['epoch_s']) < t1]
        if not g: continue
        def dlt(k):
            x = [(e, float(r[k])) for e, r in vm if t0 - 1 <= e <= t1 + 1 and r.get(k, '').isdigit()]
            return (x[-1][1] - x[0][1]) / max(1e-9, x[-1][0] - x[0][0]) if len(x) >= 2 else 0.0
        out.append(dict(run=run, arm=arm, win=w, frame_ms=st.mean(fr[f]['@frame_ms'] for f in fs),
                        gpu_mcyc=sum(float(r['mhz']) * float(r['active']) for r in g) * (t1 - t0) / len(g) / len(fs),
                        mhz=st.mean(float(r['mhz']) for r in g), zone=(sum(1 for r in t if r.get('zone', 'NO_ZONE') != 'NO_ZONE') / len(t)) if t else 0.0,
                        swapin_s=dlt('swapins'), pageout_s=dlt('pageouts')))
    return out

def _solve(X, y):
    n = len(X[0]); A = [[0.0] * (n + 1) for _ in range(n)]
    for r, v in zip(X, y):
        for i in range(n):
            if r[i]:
                for j in range(n): A[i][j] += r[i] * r[j]
                A[i][n] += r[i] * v
    for i in range(n): A[i][i] += 1e-9
    for c in range(n):
        p = max(range(c, n), key=lambda k: abs(A[k][c])); A[c], A[p] = A[p], A[c]
        if abs(A[c][c]) < 1e-12: continue
        for k in range(n):
            if k != c and A[k][c]:
                f = A[k][c] / A[c][c]
                for j in range(c, n + 1): A[k][j] -= f * A[c][j]
    return [A[i][n] / A[i][i] if abs(A[i][i]) > 1e-12 else 0.0 for i in range(n)]
def arm_effect(rows, y, covs=(), lab=None):
    """B - A in % from log(y) on arm + window fixed effects + standardized covs; lab: run -> arm override."""
    wins = sorted({r['win'] for r in rows}); mu = {c: st.mean(r[c] for r in rows) for c in covs}; sd = {c: st.pstdev([r[c] for r in rows]) or 1 for c in covs}
    X, Y = [], []
    for r in rows:
        arm = lab[r['run']] if lab else r['arm']
        X.append([1.0, 1.0 if arm == 'B' else 0.0] + [1.0 if r['win'] == w else 0.0 for w in wins[1:]] + [(r[c] - mu[c]) / sd[c] for c in covs])
        Y.append(math.log(max(r[y], 1e-9)))
    return 100 * (math.exp(_solve(X, Y)[1]) - 1)
def randtest(rows, y, covs=(), K=400, seed=7):
    runs = {r['run']: r['arm'] for r in rows}; names = sorted(runs); nb = sum(1 for v in runs.values() if v == 'B')
    if nb == 0 or nb == len(names): return None
    b = arm_effect(rows, y, covs); rnd = random.Random(seed); null = []
    for _ in range(K):
        S = set(rnd.sample(names, nb)); null.append(arm_effect(rows, y, covs, {n: 'B' if n in S else 'A' for n in names}))
    mu = st.mean(null); sd = (sum((x - mu) ** 2 for x in null) / K) ** 0.5
    p = (1 + sum(1 for x in null if abs(x) >= abs(b))) / (K + 1)
    return b, sd, p
def report(runs, frm=1800, K=400, rdir=R, fullmhz=FULLMHZ, out=print):
    """runs: list of (run, arm). Prints the section; returns the dict of results (for the selftest)."""
    rows = [w for run, arm in runs for w in run_windows(run, arm, frm, rdir=rdir)]
    res = {}
    na = len({r['run'] for r in rows if r['arm'] == 'A'}); nb = len({r['run'] for r in rows if r['arm'] == 'B'})
    out(f'\nwindow model (T-209; abmodel.py): log(metric) on arm + route-window effects; interval = estimate +- 1.96 x the sd of {K} refits with the runs\' '
        f'labels reshuffled (randomization null); runs A {na} / B {nb}, {len(rows)} windows')
    if na < 2 or nb < 2: out('  fewer than 2 runs a side: no model'); return res
    full = [r for r in rows if r['mhz'] >= fullmhz and r['zone'] == 0]
    fa = len({r['run'] for r in full if r['arm'] == 'A'}); fb = len({r['run'] for r in full if r['arm'] == 'B'})
    out(f'{"metric":28} {"B - A %":>8}   95% interval       p      verdict')
    for lab, rr, y, covs in (('frame time, all windows', rows, 'frame_ms', ()), ('GPU M cycles, all windows', rows, 'gpu_mcyc', ()),
                             (f'frame time, full clock', full, 'frame_ms', ('swapin_s', 'pageout_s')), (f'GPU M cycles, full clock', full, 'gpu_mcyc', ('swapin_s', 'pageout_s')),
                             ('arm on GPU MHz', rows, 'mhz', ()), ('arm on PWR_ZONE share', [dict(r, zone=r['zone'] + 0.01) for r in rows], 'zone', ())):
        if rr is full and (fa < 2 or fb < 2): out(f'{lab:28} (only A {fa} / B {fb} runs with full-clock windows: no estimate)'); continue
        t = randtest(rr, y, covs, K)
        if not t: continue
        b, sd, p = t; lo, hi = b - 1.96 * sd, b + 1.96 * sd; res[lab] = (b, lo, hi, p)
        v = 'noise' if lo <= 0 <= hi else ('B higher' if lo > 0 else 'B lower')
        if lab.startswith('arm on'): v = 'clock / heat moved with the arm' if v != 'noise' else 'same clock / heat'
        out(f'{lab:28} {b:+8.2f}   [{lo:+6.2f}, {hi:+6.2f}]   {p:.3f}   {v}')
    out(f'  full clock = windows at >= {fullmhz} MHz with no PWR_ZONE second (A {fa} / B {fb} runs, {len(full)} windows), with swap-ins and page-outs a second as covariates.'
        ' If "arm on GPU MHz / PWR_ZONE" is not noise, the all-windows rows mix the rule with the clock it caused: read the full-clock rows.')
    return res

def selftest():
    """Synthetic runs under a temp dir: 6 A / 6 B, 14 windows, clock drawn per run (some throttled); B's work 3 % lower. Checks: the arm effect is recovered
    (frame and cycles within 1.5 points of -3 % on full clock); an A/A of the same data (A runs only, split) has |effect| < 2 and its interval covers 0; and
    a B block slowed only by clock is reported as clock moved with the arm."""
    import tempfile, time
    rnd = random.Random(3); root = tempfile.mkdtemp(prefix='abmodel-') + '/'
    def mk(name, work, mhz):   # one run: 14 windows x 300 frames from 1800; frame time = work / clock + noise; gpustate at that clock, fully active
        d = root + name; os.makedirs(d); t = 0.0; e_end = 1.8e9
        with open(d + '/frames.tsv', 'w') as f:
            f.write('# kind\nframe\tname\tvalue\n')
            for fr in range(1, 6001):
                wf = work * (1 + 0.15 * math.sin(fr / 300)) * (1 + rnd.gauss(0, 0.01)); ms = wf / mhz * 1000; t += ms / 1000
                f.write(f'{fr}\t@frame_ms\t{ms:.4f}\n{fr}\t@t_s\t{t:.4f}\n')
        e0 = e_end - t
        with open(d + '/gpustate.tsv', 'w') as f:
            f.write('epoch_s\tmhz\tactive\n')
            for s in range(int(t) + 2): f.write(f'{e0 + s:.3f}\t{mhz}\t{1.0 if s <= t else 0.0}\n')
        with open(d + '/thermlog.tsv', 'w') as f:
            f.write('epoch_s\ttdie_max\tzone\n')
            for s in range(int(t) + 2): f.write(f'{e0 + s:.3f}\t70\t{"NO_ZONE" if mhz >= 1390 else "PWR_ZONE"}\n')
    runs = []
    for i in range(6):
        for arm, w in (('A', 34.0), ('B', 34.0 * 0.97)):
            mhz = 1398 if rnd.random() < 0.7 else rnd.choice((1110, 1236)); n = f'{arm}{i}'; mk(n, w, mhz); runs.append((n, arm))
    sink = []; res = report(runs, rdir=root, K=200, out=sink.append)
    ok = True
    for k in ('frame time, full clock', 'GPU M cycles, full clock'):
        if k not in res or abs(res[k][0] + 3) > 1.5: ok = False; print(f'selftest FAIL: {k} = {res.get(k)} (expected about -3 %)')
    aa = [(n, 'B' if int(n[1:]) % 2 else 'A') for n, arm in runs if arm == 'A']
    ra = report(aa, rdir=root, K=200, out=sink.append)
    for k, (b, lo, hi, p) in ra.items():
        if k.startswith('arm on'): continue
        if abs(b) > 2 or not lo <= 0 <= hi: ok = False; print(f'selftest FAIL: A/A {k} = {b:+.2f} [{lo:+.2f}, {hi:+.2f}]')
    cl = []   # same work, B always throttled: all-windows frame time up, and "arm on GPU MHz" must flag it
    for i in range(4):
        for arm, mhz in (('A', 1398), ('B', 1110)): n = f'C{arm}{i}'; mk(n, 34.0, mhz); cl.append((n, arm))
    rc = report(cl, rdir=root, K=200, out=sink.append)
    if 'arm on GPU MHz' not in rc or rc['arm on GPU MHz'][2] >= 0: ok = False; print(f'selftest FAIL: clock-only block, arm on GPU MHz = {rc.get("arm on GPU MHz")}')
    import shutil; shutil.rmtree(root, ignore_errors=True)
    print('abmodel selftest', 'PASS' if ok else 'FAIL'); return ok

if __name__ == '__main__':
    a = sys.argv[1:]
    if '--selftest' in a: sys.exit(0 if selftest() else 1)
    if not a: print(__doc__); sys.exit(2)
    frm = int(a[a.index('--from') + 1]) if '--from' in a else 1800; K = int(a[a.index('--K') + 1]) if '--K' in a else 400
    if '--runs' in a: runs = [tuple(x.split(':')[::-1]) for x in a[a.index('--runs') + 1].split(',')]
    else:
        runs = [(p[1], p[0]) for p in (l.rstrip('\n').split('\t') for l in open(R + a[0] + '.ab')) if p and p[0] in ('A', 'B')]
    report(runs, frm, K)
