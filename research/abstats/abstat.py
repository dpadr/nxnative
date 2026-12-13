#!/usr/bin/env python3
"""Report an abpair.sh block: abstat.py <tag> [--from 1800] [--mainpass 1440x810] [--boot 4000]
Per run: manifest_check.sh gate (exit 0), the main 3D pass (most draws in gpuprof lines from frame 1500), [RED] lines other than the known
texture-type mismatch, and per-window values from frame --from on (300-frame timing windows): frame p50 / p95, GPU span p50, submit+present p50,
submit-thread clock; footprint peak (memstat). A side with any failing run is not reported. B - A: difference of medians over all windows, with a
two-level bootstrap (runs resampled with replacement within each side, then windows within each run) 95% interval; 'noise' when it crosses 0.
Clock starvation (2026-11-09): a run with too few windows at --minclk is not a failed run; it only leaves the frame-time metrics (the M2 Air throttles: 25 % of runs
on 2026-11-09). With DM_NVN_GPUPROF=every:<n> in the runs (abpair.sh sets every:30 by default), the GPU metrics compare per profiled frame the encoder sum and the
largest pass-shape groups (gpuprof.py shapes), for every gated run that is not clock-starved: a starved CPU leaves the GPU idle and its governor then drops the GPU
perf state (cutAB-AT: Minimum 38 %, Medium 29 % at 33 % busy, against 98-99 % Maximum in fed runs; 2026-11-09), so encoder times inflate.
Window model (T-209, abmodel.py, its own section after the verdicts; --model-k 0 leaves it out): per-window log frame time and GPU M cycles on arm + route-window effects, interval from label reshuffles, all windows and full-clock windows only, and the arm's own effect on GPU MHz and PWR_ZONE. abmodel.py --selftest checks it.
Thermal pressure per run (runs/<name>/therm.tsv, abpair.sh): the highest level seen (0 nominal, 1 moderate, 2 heavy, 3 trapping)."""
import sys, os, re, random, statistics as st, subprocess, argparse, collections
if '--inrun' in sys.argv:   # in-run A/B (DM_AB phases in one run): abinrun.py <run> [--from F]
    i = sys.argv.index('--inrun'); os.execv(sys.executable, [sys.executable, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'abinrun.py')] + sys.argv[i + 1:] + sys.argv[1:i])
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)   # abmodel.py beside this file
# paths (README "Environment"): AB_WORK = the work folder (runs/<tag>.ab blocks and runs/<run>/ folders under it); AB_RUNS overrides the runs folder;
# GPUPROF_DIR = a folder with nxnative's gpuprof.py (default $NXNATIVE/dm/tools: use the main checkout, a removed worktree breaks every report);
# RUNCOND_DIR = a folder with runcond.py (default ../gpustate in this repo); GPUBUSY = gpubusy.py (default $RUNCOND_DIR/gpubusy.py);
# MANIFEST_CHECK = the manifest gate script (default $AB_WORK/manifest_check.sh; it is called as <script> <manifest> <run dir>, exit 0 = pass)
W = os.environ.get('AB_WORK', os.getcwd()); R = os.path.join(os.environ.get('AB_RUNS', os.path.join(W, 'runs')), '')
sys.path.insert(0, os.environ.get('GPUPROF_DIR') or os.path.join(os.environ.get('NXNATIVE', ''), 'dm', 'tools')); import gpuprof
RUNCOND_DIR = os.environ.get('RUNCOND_DIR') or os.path.join(HERE, '..', 'gpustate')
GPUBUSY = os.environ.get('GPUBUSY') or os.path.join(RUNCOND_DIR, 'gpubusy.py')
MANIFEST_CHECK = os.environ.get('MANIFEST_CHECK') or os.path.join(W, 'manifest_check.sh')
ap = argparse.ArgumentParser(); ap.add_argument('tag'); ap.add_argument('--from', dest='frm', type=int, default=1800)
ap.add_argument('--mainpass', default=os.environ.get('MAINPASS', '1440x810')); ap.add_argument('--boot', type=int, default=4000); ap.add_argument('--drop-failed', action='store_true'); ap.add_argument('--matched', action='store_true', help='also compare clock-matched adjacent A/B pairs (use without --minclk)'); ap.add_argument('--clkmatch', type=float, default=0.15); ap.add_argument('--minclk', type=float, default=float(os.environ.get('MINCLK', '0')), help='drop windows whose submit clock is below this (GHz)'); ap.add_argument('--model-k', type=int, default=400, help='window model (abmodel.py, T-209): label reshuffles for its randomization interval; 0 leaves the section out'); a = ap.parse_args()
lines = open(R + a.tag + '.ab').read().split('\n'); block = [l.split('\t') for l in lines if l.strip() and not l.startswith('#')]
envtxt = next((l[2:] for l in lines if l.startswith('# env.txt')), 'env.txt: not recorded')
METRICS = [('frame p50', 0), ('frame p95', 1), ('GPU span p50', 3), ('submit+present p50', 2), ('submit clock GHz', 4), ('submit Mcycles/frame', 5)]   # Mcycles: the submit thread's work, clock-independent (2026-11-09: the hot frame scales with it)
def run_data(name):
    L = open(R + name + '/game.log', errors='replace').read()
    t, c = {}, {}
    for m in re.finditer(r'timing up to frame (\d+): frame time p50 ([\d.]+) / p95 ([\d.]+).*?submit\+present p50 ([\d.]+).*?GPU p50 ([\d.]+)', L): t[int(m[1])] = [float(x) for x in m.groups()[1:]]
    for m in re.finditer(r'translation detail up to frame (\d+):.*?mean clock ([\d.]+) GHz', L): c[int(m[1])] = float(m[2])
    cy = {int(m[1]): float(m[2]) for m in re.finditer(r'translation detail up to frame (\d+): submit per frame ([\d.]+) M cycles', L)}
    ins = {int(m[1]): float(m[2]) / float(m[3]) for m in re.finditer(r'translation detail up to frame (\d+): submit per frame ([\d.]+) M cycles \(([\d.]+) cycles per instruction\)', L) if float(m[3]) > 0}
    win = [v + [c.get(f, float('nan')), cy.get(f, float('nan')), ins.get(f, float('nan'))] for f, v in sorted(t.items()) if f >= a.frm]
    if a.minclk: win = [w for w in win if w[4] >= a.minclk]
    draws = {}
    for m in re.finditer(r'\[gpuprof\] F(\d+) +\d+ +[\d.]+ us render pass \d+ (\d+x\d+) .*?draws (\d+)', L):
        if int(m[1]) >= 1500: draws[m[2]] = draws.get(m[2], 0) + int(m[3])
    mp = max(draws, key=draws.get) if draws else '-'
    red = [l for l in L.split('\n') if '[RED]' in l and 'texture type mismatch' not in l]
    try: fp = max(int(l.split('\t')[1]) for l in open(R + name + '/memstat.tsv').read().split('\n')[2:] if l.count('\t') and l.split('\t')[1].isdigit()) / 1024
    except Exception: fp = float('nan')
    busy = None
    if os.path.isdir(R + name + '/trace.trace'):
        busy = subprocess.run([sys.executable, GPUBUSY, R + name + '/trace.trace'], capture_output=True, text=True).stdout.strip() or None
        mx = re.search(r'Maximum (\d+)%', busy or '')   # GPU perf-state residency (gpubusy.py): below ~90 % Maximum the run's GPU times are at a lower clock
        if busy and (not mx or int(mx[1]) < 90): busy += '   << GPU DOWN-CLOCKED: Maximum ' + (mx[1] + ' %' if mx else 'not seen') + '; a lower busy may have cost clock'
    gp = {}   # per profiled frame from --from: encoder sum and the sum per pass shape (us)
    frames, _ = gpuprof.parse(L.split('\n'))
    for f, es in frames.items():
        if f < a.frm or not es: continue
        d = collections.Counter(); [d.update({gpuprof.shape_key(e): e.us}) for e in es]; d['encoder sum'] = sum(e.us for e in es); d['span'] = gpuprof.frame_stats(es)['span_us']
        d['#encoders'] = len(es); d['#load MB'] = sum(e.load_kb for e in es) / 1024; d['#store MB'] = sum(e.store_kb for e in es) / 1024; d['#draws'] = sum(e.draws for e in es)
        gp[f] = d
    gcpu = float('nan')   # the presenting game thread's CPU per frame (@cpu_ms in frames.tsv, DM_NVN_TSV: route4 writes it), NVN calls included
    try:
        v = [float(l.split('\t')[2]) for l in open(R + name + '/frames.tsv') if '\t@cpu_ms\t' in l and int(l.split('\t')[0]) >= a.frm]
        v = [x for x in v if x >= 0]; gcpu = st.median(v) if v else gcpu
    except Exception: pass
    pg = float('nan')   # swap-ins a second over the run (vmstat.tsv, sampled every second by the route): paging, told apart from heat
    try:
        vv = [l.split('\t') for l in open(R + name + '/vmstat.tsv').read().split('\n')[1:] if l.count('\t') >= 4 and l.split('\t')[3].isdigit()]
        if len(vv) > 10: pg = (int(vv[-1][3]) - int(vv[0][3])) / len(vv)
    except Exception: pass
    pw = '-'   # power source and charge at the run's start and end (power.sh -> power.tsv); flagged on battery or below 20 %
    try:
        rows = [l.rstrip('\n').split('\t') for l in open(R + name + '/power.tsv') if l.count('\t') >= 4]
        if rows:
            src = sorted({r[2] for r in rows}); pcs = [int(r[3]) for r in rows if r[3].isdigit()]
            pw = '/'.join(src) + (f' {pcs[0]}%' + (f'->{pcs[-1]}%' if len(pcs) > 1 else '') if pcs else '')
            if 'battery' in src or (pcs and min(pcs) < 20): pw += ' <<' + (' ON BATTERY' if 'battery' in src else '') + (' LOW' if pcs and min(pcs) < 20 else '')
    except Exception: pass
    th = None
    if os.path.exists(R + name + '/therm.tsv'):
        lv = [int(l.split('\t')[1]) for l in open(R + name + '/therm.tsv') if l.count('\t') and l.split('\t')[1].strip().isdigit()]
        th = max(lv) if lv else None
    mhz = float('nan')   # the GPU clock over the run from --from (route4's gpustate.tsv, IOReport, 11-13): mean MHz over active time, so GPU times read against it
    try:
        t0 = float(next(l.split('\t')[1] for l in open(R + name + '/run.env') if l.startswith('host_start_epoch\t')))
        tf = next(float(l.split('\t')[2]) for l in open(R + name + '/frames.tsv', errors='replace') if l.startswith(f'{a.frm}\t@t_s\t'))
        gs = [tuple(map(float, l.split('\t')[:3])) for l in open(R + name + '/gpustate.tsv').read().split('\n')[1:] if l.count('\t') >= 2]
        w = [(m, act) for e, m, act in gs if e - 0.5 >= t0 + tf]; aw = sum(act for _, act in w)
        if aw: mhz = sum(m * act for m, act in w) / aw
    except (OSError, StopIteration, ValueError):
        pass
    GMHZ[name] = mhz
    # CPU energy (C4, 11-13): the host's 300-frame power lines from --from, medians: mJ a frame, W, CPU % of a core, P-core share, wakeups/s
    pv = [tuple(map(float, (m[3], m[2], m[4], m[5], m[6]))) for m in re.finditer(r'power up to frame (\d+): CPU energy ([\d.]+) W, ([\d.]+) mJ per frame .*?CPU (\d+)% .*?, (\d+)% of it on performance cores; wakeups (\d+)/s', L) if int(m[1]) > a.frm]
    CPUE[name] = tuple(st.median(v[i] for v in pv) for i in range(5)) if pv else None
    return win, mp, red, fp, busy, gp, th, gcpu, pw, pg
GMHZ = {}; CPUE = {}
sides = {'A': [], 'B': []}; info = {}; GCPU = {}; PAGE = {}
import glob as _g
_bat = [os.path.basename(os.path.dirname(p)) for p in sorted(_g.glob(R + a.tag + '-*/power.tsv')) if '\tbattery\t' in open(p).read()]
if _bat: print(f'<< ON BATTERY: {len(_bat)} runs ({" ".join(_bat)}): thermal and power behaviour differ from AC; compare with AC runs only with care')
print(f'abpair {a.tag}: windows from frame {a.frm}' + (f' at submit clock >= {a.minclk} GHz' if a.minclk else '') + f', main pass must be {a.mainpass}; {envtxt}')
try:   # per-run conditions (2026-11-12, the paging finding): the env.txt route4 applied (GUEST_FILE), power, thermal, swap-ins; the header's env.txt is grep's view
    sys.path.insert(0, RUNCOND_DIR); import runcond
    print('conditions per run (runcond.py):'); [print('  ' + runcond.line(R + b[1])) for b in block if os.path.isdir(R + b[1])]
except Exception as e: print(f'conditions per run: not read ({e})')
for side, name, app, man, sw, *_ in block:
    if side not in sides: print(f'  {name}: warm-up run (side {side}), not counted'); continue
    if not os.path.exists(R + name + '/game.log'): print(f'  {name}: no game.log (run did not finish)'); sides[side].append(None); continue
    chk = subprocess.run([MANIFEST_CHECK, man, R + name], capture_output=True, text=True)
    win, mp, red, fp, busy, gp, th, gcpu, pw, pg = run_data(name); GCPU[name] = gcpu; PAGE[name] = pg
    fails = []; starved = False
    if chk.returncode: fails.append('manifest: ' + '; '.join(re.sub(r'\x1b\[[0-9;]*m', '', l).split('—')[0].strip() for l in chk.stdout.split('\n') if 'FAIL ' in re.sub(r'\x1b\[[0-9;]*m', '', l)))
    if mp != a.mainpass: fails.append(f'main pass {mp}')
    if red: fails.append(f'{len(red)} [RED] lines: ' + red[0][:90])
    try:   # rule 2 (11-13): a run that other processes loaded (>= 100 % CPU for >= 30 s) is invalid whole in a run-vs-run block; an in-run A/B drops only the pairs it touched (abinrun)
        sys.path.insert(0, RUNCOND_DIR); import runcond as _rc
        _ld = _rc.loaded(R + name)
        if _ld: fails.append('LOADED: ' + _ld[:90])
        _oc = _rc.occluded(R + name)
        if _oc: fails.append('OCCLUDED: ' + _oc[:90])   # another app's window over the fullscreen run (11-13)
        _gf = _rc.guest_off(R + name)
        if _gf: fails.append('GUEST_FILE OFF: ' + _gf[:90])   # the host fell back to anonymous guest memory (11-14, low disk): not comparable with GUEST_FILE runs
    except Exception: pass
    if len(win) < (2 if a.minclk else 3) and not name.endswith('T'):
        if a.minclk: starved = True   # clock-starved: out of the frame metrics only
        else: fails.append(f'only {len(win)} windows from frame {a.frm}')
    info[name] = (win if not starved else [], fp, busy, gp, starved)
    md = lambda i: st.median([w[i] for w in win]) if win else float('nan')
    print(f'  {name:12} {side} {"FAIL " + " | ".join(fails) if fails else ("ok, clock-starved (frame metrics skipped)" if starved else "ok")}  therm {th if th is not None else "-"}  gpuprof frames {len(gp)}  windows {len(win)}  frame {md(0):.1f}/{md(1):.1f}  GPU {md(3):.1f}  sub+pres {md(2):.1f}  clk {md(4):.2f}  Mcyc {md(5):.1f}  Minstr {md(6):.1f}  swap-in/s {PAGE[name]:.0f}  GPU {GMHZ.get(name, float("nan")):.0f} MHz  CPU {(f"{CPUE[name][1]:.2f} W {CPUE[name][0]:.0f} mJ/f" if CPUE.get(name) else "-")}  game-thr CPU {GCPU[name]:.1f}  power {pw}  foot {fp:.2f} GiB  main {mp}' + (f'\n               GPU {busy}' if busy else ''))
    if name.endswith('T'): continue   # traced runs: GPU busy only
    sides[side].append(None if fails else name)
if a.drop_failed: sides = {k: [r for r in v if r] for k, v in sides.items()}; print('(--drop-failed: failing runs left out; a diagnosis, not a verdict)')
bad = [s for s in 'AB' if None in sides[s] or not sides[s]]
if bad: print(f'NOT REPORTED: side {" and ".join(bad)} has a failing or missing run (fix or rerun; the numbers above are for diagnosis only)'); sys.exit(1)
rnd = random.Random(1)
def med_side(runs, i, boot=False, src=0):
    if boot: runs = [rnd.choice(runs) for _ in runs]
    vals = []
    for r in runs:
        w = [x[i] for x in info[r][0] if x[i] == x[i]] if src == 0 else [d.get(i, 0.0) / 1000 for d in info[r][3].values()]
        vals += [rnd.choice(w) for _ in w] if boot else w
    return st.median(vals) if vals else float('nan')
def row(label, i, A, B, src=0):
    d = med_side(B, i, src=src) - med_side(A, i, src=src)
    bs = sorted(med_side(B, i, True, src) - med_side(A, i, True, src) for _ in range(a.boot))
    lo, hi = bs[int(0.025 * a.boot)], bs[int(0.975 * a.boot) - 1]
    verdict = 'noise' if lo <= 0 <= hi else ('B higher' if lo > 0 else 'B lower')
    print(f'{label[:34]:34} {med_side(A, i, src=src):9.3f} {med_side(B, i, src=src):9.3f} {d:+7.3f}   [{lo:+.3f}, {hi:+.3f}]   {verdict}')
# Deterministic metrics first (2026-11-10): the work a frame does, independent of the clock and the heat, for CPU and structure changes
def det_val(r, k):
    if k in ('kinstr/draw', 'kcyc/draw'):   # per draw: the scene changes the draw count from run to run on a wall-clock route, the work per draw much less
        dr = det_val(r, '#draws'); x = det_val(r, 'Minstr' if k == 'kinstr/draw' else 'Mcycles'); return x * 1000 / dr if dr and dr == dr else float('nan')
    if k == 'Minstr': v = [w[6] for w in info[r][0] if w[6] == w[6]]
    elif k == 'Mcycles': v = [w[5] for w in info[r][0] if w[5] == w[5]]
    else: v = [d.get(k, 0.0) for d in info[r][3].values()]
    return st.median(v) if v else float('nan')
DA = [r for r in sides['A'] if not r.endswith('T')]; DB = [r for r in sides['B'] if not r.endswith('T')]
print(f'\ndeterministic, per frame (median of each run, then of the side; bootstrap over runs; runs A {len(DA)} / B {len(DB)}):')
print(f'{"metric":34} {"A median":>9} {"B median":>9} {"B - A":>8}   95% interval   verdict')
for lab, k in (('submit k instructions per draw', 'kinstr/draw'), ('submit k cycles per draw', 'kcyc/draw'), ('submit M instructions', 'Minstr'), ('submit M cycles', 'Mcycles'), ('encoders', '#encoders'), ('draws', '#draws'), ('attachment load MB', '#load MB'), ('attachment store MB', '#store MB')):
    va = [det_val(r, k) for r in DA]; vb = [det_val(r, k) for r in DB]; va = [x for x in va if x == x]; vb = [x for x in vb if x == x]
    if len(va) < 2 or len(vb) < 2: continue
    d0 = st.median(vb) - st.median(va); bs = sorted(st.median(rnd.choices(vb, k=len(vb))) - st.median(rnd.choices(va, k=len(va))) for _ in range(a.boot)); lo, hi = bs[int(.025 * a.boot)], bs[int(.975 * a.boot) - 1]
    print(f'{lab:34} {st.median(va):9.2f} {st.median(vb):9.2f} {d0:+8.2f}   [{lo:+.2f}, {hi:+.2f}]   {"noise" if lo <= 0 <= hi else ("B higher" if lo > 0 else "B lower")}')
GA = [r for r in sides['A'] if info[r][3] and not r.endswith('T') and not info[r][4]]; GB = [r for r in sides['B'] if info[r][3] and not r.endswith('T') and not info[r][4]]   # starved runs: lower GPU perf state   # traced runs: xctrace attached
if GA and GB:
    tot = collections.Counter(); [tot.update(d) for r in GA for d in info[r][3].values()]
    groups = ['encoder sum', 'span'] + [k for k, _ in tot.most_common() if k not in ('encoder sum', 'span') and not k.startswith('#')][:8]
    print(f'\nGPU per profiled frame (ms; DM_NVN_GPUPROF frames from {a.frm}; runs A {len(GA)} / B {len(GB)}, frames A {sum(len(info[r][3]) for r in GA)} / B {sum(len(info[r][3]) for r in GB)}; gated runs that are not clock-starved)')
    _ma = [GMHZ[r] for r in GA if GMHZ.get(r) == GMHZ.get(r)]; _mb = [GMHZ[r] for r in GB if GMHZ.get(r) == GMHZ.get(r)]
    print(f'  GPU clock over the runs (gpustate.tsv, mean MHz over active time): A {st.median(_ma):.0f}, B {st.median(_mb):.0f} MHz (these times scale with it: GPU busy is encoder occupancy, not clock-independent work)' if _ma and _mb else '  GPU clock: no gpustate.tsv in these runs (route4 from 11-13 writes it); these times scale with the GPU clock')
    print(f'{"metric":34} {"A median":>9} {"B median":>9} {"B - A":>7}   95% interval   verdict')
    for g in groups: row(g, g, GA, GB, src=1)
    # paired by frame number: the route is the same in every run, so frame f shows about the same scene on both sides; the per-frame difference of the side
    # medians removes the scene variation. The GPU's own clock varies from run to run (perf state Maximum / Medium, heat), so the interval resamples runs within each
    # side as well as frames: an A/A block (aaH) gave 'B higher' +2.4 ms with frames alone
    common = sorted(set.intersection(*(set(info[r][3]) for r in GA + GB)))
    if len(common) >= 5:
        print(f'paired by frame ({len(common)} frames profiled in every run; B - A per frame of the side medians; bootstrap over runs and frames):')
        def pdiff(g, ra, rb, fr): return st.median(st.median(info[r][3][f].get(g, 0.0) for r in rb) / 1000 - st.median(info[r][3][f].get(g, 0.0) for r in ra) / 1000 for f in fr)
        for g in groups[:6]:
            d0 = pdiff(g, GA, GB, common)
            bs = sorted(pdiff(g, rnd.choices(GA, k=len(GA)), rnd.choices(GB, k=len(GB)), rnd.choices(common, k=len(common))) for _ in range(min(a.boot, 1500)))
            n = len(bs); lo, hi = bs[int(0.025 * n)], bs[int(0.975 * n) - 1]
            print(f'  {g[:32]:32} {d0:+7.3f}   [{lo:+.3f}, {hi:+.3f}]   {"noise" if lo <= 0 <= hi else ("B higher" if lo > 0 else "B lower")}')
        if min(len(GA), len(GB)) < 4: print(f'  (only {len(GA)} / {len(GB)} runs: a run-level bootstrap this small understates the spread; an A/A block is the check)')
else: print('\nGPU per profiled frame: no [gpuprof] lines (run with DM_NVN_GPUPROF=every:30; abpair.sh sets it by default)')
FA = [r for r in sides['A'] if not info[r][4]]; FB = [r for r in sides['B'] if not info[r][4]]
if len(FA) < 2 or len(FB) < 2:
    print(f'\nframe metrics: NOT REPORTED, too few runs at the CPU clock (A {len(FA)}, B {len(FB)} of {len(sides["A"])} / {len(sides["B"])} at >= {a.minclk} GHz)'); sys.exit(0)
print(f'\n{"metric":20} {"A median":>9} {"B median":>9} {"B - A":>7}   95% interval   verdict   (runs A {len(FA)} / B {len(FB)} at the CPU clock)')
for label, i in METRICS:
    A, B = FA, FB
    d = med_side(B, i) - med_side(A, i)
    bs = sorted(med_side(B, i, True) - med_side(A, i, True) for _ in range(a.boot))
    lo, hi = bs[int(0.025 * a.boot)], bs[int(0.975 * a.boot) - 1]
    verdict = 'noise' if lo <= 0 <= hi else ('B higher' if lo > 0 else 'B lower')
    print(f'{label:20} {med_side(A, i):9.2f} {med_side(B, i):9.2f} {d:+7.2f}   [{lo:+.2f}, {hi:+.2f}]   {verdict}')
A, B = sides['A'], sides['B']
fa = [info[r][1] for r in sides['A']]; fb = [info[r][1] for r in sides['B']]
print(f'{"footprint peak GiB":20} {st.median(fa):9.2f} {st.median(fb):9.2f} {st.median(fb) - st.median(fa):+7.2f}   (per run: A {" ".join(f"{x:.2f}" for x in fa)}; B {" ".join(f"{x:.2f}" for x in fb)})')
for _i, (_nm, _u) in enumerate((('CPU mJ per frame', 'mJ'), ('CPU W', 'W'), ('CPU % of a core', '%'), ('P-core share', '%'), ('wakeups/s', ''))):   # C4: energy per run (heat-dependent)
    _ea = [CPUE[r][_i] for r in sides['A'] if CPUE.get(r)]; _eb = [CPUE[r][_i] for r in sides['B'] if CPUE.get(r)]
    if _ea and _eb: print(f'{_nm:20} {st.median(_ea):9.2f} {st.median(_eb):9.2f} {st.median(_eb) - st.median(_ea):+7.2f}   (per run: A {" ".join(f"{x:.1f}" for x in _ea)}; B {" ".join(f"{x:.1f}" for x in _eb)}){" " + _u if _u else ""}')
print(f'runs: A {len(sides["A"])} ({sum(len(info[r][0]) for r in sides["A"])} windows), B {len(sides["B"])} ({sum(len(info[r][0]) for r in sides["B"])} windows). Lower is better for times; compare at matching clock.')
if a.matched:   # clock-matched adjacent pairs (2026-11-09, the hot steady state): consecutive A / B runs of the block whose median submit clocks differ by <= --clkmatch GHz
    seq = [r for r in block if r[0] in ('A', 'B')]; prs = []
    for x, y in zip(seq[0::2], seq[1::2]):
        ra, rb = (x[1], y[1]) if x[0] == 'A' else (y[1], x[1])
        if x[0] == y[0] or ra not in sides['A'] or rb not in sides['B'] or not info[ra][0] or not info[rb][0]: continue   # passing runs only
        ca, cb = (st.median(w[4] for w in info[r][0]) for r in (ra, rb))
        if abs(ca - cb) <= a.clkmatch: prs.append((ra, rb, (ca + cb) / 2))
    print(f'\nclock-matched pairs (adjacent A / B runs within {a.clkmatch} GHz; {len(prs)} of {len(seq) // 2}): ' + ', '.join(f'{p[0]}/{p[1]} {p[2]:.2f}' for p in prs))
    if len(prs) >= 4:
        def pm(r, i): return st.median(w[i] for w in info[r][0])
        def ge(r): return st.median(d.get('encoder sum', 0.0) for d in info[r][3].values()) / 1000 if info[r][3] else float('nan')
        rows = [('submit k instr / draw', lambda r: det_val(r, 'kinstr/draw')), ('submit M instructions', lambda r: pm(r, 6)), ('encoders', lambda r: det_val(r, '#encoders')), ('attachment load MB', lambda r: det_val(r, '#load MB'))] + [(lab, (lambda r, i=i: pm(r, i))) for lab, i in METRICS[:4] + METRICS[5:]] + [('GPU encoder sum', ge), ('game thread CPU ms', lambda r: GCPU.get(r, float('nan')))]
        print(f'{"metric":20} {"B - A":>7}   95% interval   verdict   (median of pair differences, bootstrap over pairs; at {min(p[2] for p in prs):.2f}-{max(p[2] for p in prs):.2f} GHz)')
        for lab, fn in rows:
            d = [fn(rb) - fn(ra) for ra, rb, _ in prs]; d = [x for x in d if x == x]
            if len(d) < 3: continue
            bs = sorted(st.median(rnd.choices(d, k=len(d))) for _ in range(a.boot)); lo, hi = bs[int(0.025 * a.boot)], bs[int(0.975 * a.boot) - 1]
            print(f'{lab:20} {st.median(d):+7.2f}   [{lo:+.2f}, {hi:+.2f}]   {"noise" if lo <= 0 <= hi else ("B higher" if lo > 0 else "B lower")}')
        if len(prs) < 6: print(f'  (only {len(prs)} pairs: a bootstrap this small understates the spread; read as a hint)')
    else: print('  fewer than 4 matched pairs: no verdict')
# T-209 (2026-11-25): the window model, same passing runs. Its own section after the verdicts above; any error in it leaves the report as it was
if a.model_k > 0:
    try:
        import abmodel
        abmodel.report([(r, s_) for s_ in 'AB' for r in sides[s_] if r], a.frm, a.model_k)
    except Exception as _e: print(f'\nwindow model (T-209): skipped ({type(_e).__name__}: {_e})')
