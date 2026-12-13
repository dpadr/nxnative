#!/usr/bin/env python3
"""abinrun.py <run dir or game.log> [--from 1800] [--boot 4000]   (2026-11-09; also abstat.py --inrun <run>)
In-run A/B: one long run with DM_AB=<frames> and the switch under test set to `ab`, so A (phase label "base") and B (the switches on) alternate every <frames>
frames and see the same heat, CPU clock and GPU clock. The host logs one `[ab] phase N <label>` line per phase (GPU and frame p50 / mean over the phase without its
first quarter, attachment traffic and passes per frame).
Estimate: for each B phase k whose neighbours k-1 and k+1 are A phases past --from, d_k = B_k - (A_{k-1} + A_{k+1}) / 2 (the mean of the two neighbours cancels a
linear drift in heat, clock and scene); the median of d over all B phases, with a bootstrap 95% interval over phases. With DM_NVN_GPUPROF frames in the log, the
frame's encoder sum and the largest pass shapes are differenced the same way (per-phase medians of the profiled frames).
The CPU clock per phase (the host's 'translation detail ... mean clock' lines, every 300 frames) is reported per side: the sides should match by construction."""
import argparse, collections as C, os, random, re, statistics as st, sys
# runcond.py (LOADED / OCCLUDED windows, SYNC-STALL rule, GUEST_FILE): RUNCOND_DIR, default ../gpustate in this repo
RUNCOND_DIR = os.environ.get('RUNCOND_DIR') or os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'gpustate')

AB = re.compile(r'\[ab\] phase (\d+) (\S+): (\d+) frames, GPU p50 ([\d.]+) / p90 ([\d.]+) / mean ([\d.]+) ms, frame p50 ([\d.]+) / p90 ([\d.]+) / mean ([\d.]+) ms; per frame: attachments load (\d+) MB store (\d+) MB, passes ([\d.]+)')
LEN = re.compile(r'DM_AB: switches set to ab alternate every (\d+) frames')
CLK = re.compile(r'translation detail up to frame (\d+):.*?mean clock ([\d.]+) GHz')
PCYC = re.compile(r'\[ab\] phase (\d+) (\S+):.*?submit ([\d.]+) M cycles ([\d.]+) M instructions')   # hosts with the per-phase submit counters
CYC = re.compile(r'translation detail up to frame (\d+): submit per frame ([\d.]+) M cycles')
GB = re.compile(r'\[ab\] phase (\d+) (\S+):.*?GPU busy ([\d.]+) ms over (\d+) profiled frames')   # hosts with the [ab] GPU busy probe: mean union busy of the phase's profiled frames
GF = re.compile(r'\[gpuprof\] frame (\d+): .*?first start to last end ([\d.]+) ms; busy ([\d.]+) ms \(union\), idle ([\d.]+) ms(?:; ticks [^,\n]*(?:, gpu burn ([\d.]+) ms)?)?')   # gpu burn: DM_GPUBURN's encoder, from its own stamps
GP = re.compile(r'\[gpuprof\] F(\d+) +(\d+) +([0-9.]+) us (?:render pass (\d+) (\d+x\d+) colors (\d+) depth (\d+)|compute / copy)')
FIELDS = ['GPU p50', 'GPU p90', 'GPU mean', 'frame p50', 'frame p90', 'frame mean', 'load MB', 'store MB', 'passes']

def gpu_clock(rundir, n, phases):
    """GPU MHz (mean over active time) and active share per DM_AB phase, from the run's gpustate.tsv (route4's IOReport sampler, 11-13) joined by time: frames.tsv's @t_s
    (seconds from the host's start) plus run.env's host_start_epoch. Each phase without its first quarter, as the host's [ab] line. {} when the run has no gpustate.tsv"""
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


def stall_phases(rundir, n, phases):
    """The DM_AB phases holding a SYNC-STALL frame (11-13; runcond.STALL_MS / STALL_SHARE): a frame of 300 ms or more that spent
    70 % or more of it in nvnSyncWait (@sync_ms of @frame_ms). A kernel-submit stall: a pair with one says nothing about the switch. {k: 'n frames'}"""
    sys.path.insert(0, RUNCOND_DIR)
    import runcond
    v = C.defaultdict(dict)
    try:
        for l in open(os.path.join(rundir, 'frames.tsv'), errors='replace'):
            a = l.rstrip('\n').split('\t')
            if len(a) == 3 and a[1] in ('@frame_ms', '@sync_ms') and a[0].isdigit():
                try: v[int(a[0])][a[1]] = float(a[2])
                except ValueError: pass
    except OSError:
        return {}
    out = C.Counter()
    for f, x in v.items():
        fm = x.get('@frame_ms', 0)
        if fm >= runcond.STALL_MS and 100 * x.get('@sync_ms', 0) / fm >= runcond.STALL_SHARE and f // n in phases: out[f // n] += 1
    return {k: f'{c} frames' for k, c in out.items()}


def loaded_phases(rundir, n, phases):
    """The DM_AB phases that overlap a LOADED window (runcond.loaded_windows: other processes at >= 100 % CPU for >= 30 s): {k: what}. A phase is placed by frames.tsv's
    @t_s on run.env's host_start_epoch (route4 from 11-13), else its 'started' second (older runs: the host starts a few seconds later, small against 30 s windows)"""
    sys.path.insert(0, RUNCOND_DIR)
    import runcond, datetime as dt
    w = runcond.spoiled_windows(rundir)   # LOADED and OCCLUDED windows (11-13)
    if not w: return {}
    env = {}
    try:
        for l in open(os.path.join(rundir, 'run.env')):
            k, _, v = l.rstrip('\n').partition('\t'); env[k] = v
        base = float(env['host_start_epoch']) if 'host_start_epoch' in env else dt.datetime.strptime(env['started'][:19], '%Y-%m-%d %H:%M:%S').timestamp()
        ts = {}
        for l in open(os.path.join(rundir, 'frames.tsv'), errors='replace'):
            a = l.split('\t')
            if len(a) >= 3 and a[1] == '@t_s' and a[0].isdigit(): ts[int(a[0])] = float(a[2])
    except (OSError, KeyError, ValueError):
        return {}
    out = {}
    for k in phases:
        f0, f1 = k * n, (k + 1) * n - 1
        if f0 not in ts or f1 not in ts: continue
        e0, e1 = base + ts[f0], base + ts[f1]
        hit = [x for x in w if x[0] < e1 and x[1] > e0]
        if hit: out[k] = hit[0][2]
    return out


POW = re.compile(r'power up to frame (\d+): CPU energy ([\d.]+) W, ([\d.]+) mJ per frame .*?CPU (\d+)% .*?, (\d+)% of it on performance cores; wakeups (\d+)/s')   # the host's 300-frame power line (C4)


def power_by_phase(L, n, phases, win=300):
    """CPU energy per DM_AB phase (C4, 11-13): each 300-frame power window is given to the phase that covers most of it, when that phase covers at least
    half of it; values per phase are the median of its windows: mJ a frame, W, CPU % of a core, P-core share %, wakeups/s"""
    by = C.defaultdict(list)
    for m in POW.finditer(L):
        e = int(m[1]); s0 = e - win
        best = max(phases, key=lambda k: max(0, min(e, (k + 1) * n) - max(s0, k * n)), default=None)
        if best is None or max(0, min(e, (best + 1) * n) - max(s0, best * n)) < win // 2: continue
        by[best].append((float(m[3]), float(m[2]), float(m[4]), float(m[5]), float(m[6])))
    return {k: tuple(st.median(v[i] for v in vs) for i in range(5)) for k, vs in by.items()}


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('run'); ap.add_argument('--from', dest='frm', type=int, default=1800); ap.add_argument('--boot', type=int, default=4000)
    ap.add_argument('--aa', action='store_true', help='A/A noise floor (11-15, T-030 rev 2): a DM_AB run with no ab switch; odd phases are read as B, so every difference is noise')
    # clock gates (folded in from abinrun_clk.py, 2026-11-11): both off by default, and then the report is unchanged. --minclk: an absolute floor (GHz), 'auto' (the run's
    # median phase clock - 0.3 GHz) or 0 (off); --clkmatch: keep a B phase only when its CPU clock is within this % of its two A neighbours' mean. Every gate is a selection
    # over phases and can move a verdict, so no gate is the default (the neighbours already share the clock by construction). A gate that drops every B phase exits 4.
    ap.add_argument('--clkmatch', type=float, default=0.0, help='keep a B phase only when its median CPU clock is within this %% of its two A neighbours\' mean (0, the default: off). Phases without clock readings are kept')
    ap.add_argument('--minclk', default='0', help='keep only B phases whose B and both A neighbours have a median submit clock >= this (GHz), or auto (median phase clock - 0.3); 0 (default): off')
    a = ap.parse_args()
    log = a.run if os.path.isfile(a.run) else os.path.join(a.run, 'game.log')
    L = open(log, errors='replace').read()
    m = LEN.search(L)
    if not m: sys.exit(f'{log}: no DM_AB line (run with DM_AB=<frames> and the switch set to ab)')
    n = int(m[1]); ph = {}
    for x in AB.finditer(L):
        k = int(x[1]); ph[k] = (('aa-odd' if k % 2 else 'base') if a.aa else x[2], [float(v) for v in x.groups()[3:]])
    clk = C.defaultdict(list)
    for x in CLK.finditer(L): clk[(int(x[1]) - 1) // n].append(float(x[2]))
    pc = {k: st.median(v) for k, v in clk.items() if v}
    if str(a.minclk).lower() == 'auto': a.minclk = round(st.median(pc.values()) - 0.3, 2) if pc else 0.0
    else: a.minclk = float(a.minclk)
    gate = C.Counter()   # why B phases were left out, for the loud summary
    def gated(k):
        if a.minclk and any(pc.get(j) is not None and pc[j] < a.minclk for j in (k - 1, k, k + 1)): gate['under --minclk'] += 1; return True   # a phase without a clock reading is not dropped
        if a.clkmatch and all(pc.get(j) is not None for j in (k - 1, k, k + 1)):
            m_ = (pc[k - 1] + pc[k + 1]) / 2
            if abs(pc[k] - m_) > a.clkmatch / 100 * m_: gate['clock unlike its A neighbours'] += 1; return True
        return False
    gp = C.defaultdict(lambda: C.Counter())
    for x in GP.finditer(L):
        f = int(x[1]); us = float(x[3]); shape = f'{x[5]} c{x[6]} d{x[7]}' if x[4] else 'compute / copy'
        gp[f]['encoder sum'] += us; gp[f][shape] += us
    gf = {}   # profiled frame -> busy, idle, span (ms); a frame reported in two parts (the periodic profile follows the game thread's frame number) adds them up
    for x in GF.finditer(L):
        f = int(x[1]); o = gf.get(f, (0.0, 0.0, 0.0, 0.0)); gf[f] = (o[0] + float(x[3]), o[1] + float(x[4]), o[2] + float(x[2]), o[3] + float(x[5] or 0))
    labels = C.Counter(lab for lab, _ in ph.values())
    if 'base' not in labels or len(labels) < 2: sys.exit(f'{log}: phases {dict(labels)}: need "base" (A) and another label (B)')
    blab = [l for l in labels if l != 'base'][0]
    first = (a.frm + n - 1) // n
    keep = {k: v for k, v in ph.items() if k >= first}
    rnd = random.Random(1)
    lp = loaded_phases(os.path.dirname(log), n, keep)   # phases another process loaded (rule 2, 11-13): a pair with any of its three phases there is dropped
    sp = stall_phases(os.path.dirname(log), n, keep)    # phases with a SYNC-STALL frame (11-13): dropped the same way
    dset = set(lp) | set(sp)
    cand = [k for k, (lab, _) in sorted(keep.items()) if lab != 'base' and keep.get(k - 1, ('',))[0] == 'base' and keep.get(k + 1, ('',))[0] == 'base']
    gated_set = {k for k in cand if gated(k)} if (a.minclk or a.clkmatch) else set()
    pairs_with = lambda s_: sum(1 for k, (lab, _) in keep.items() if lab != 'base' and keep.get(k - 1, ('',))[0] == 'base' and keep.get(k + 1, ('',))[0] == 'base' and ({k - 1, k, k + 1} & s_))
    nb_all = sum(1 for k, (lab, _) in keep.items() if lab != 'base' and keep.get(k - 1, ('',))[0] == 'base' and keep.get(k + 1, ('',))[0] == 'base')
    nb_drop = sum(1 for k, (lab, _) in keep.items() if lab != 'base' and keep.get(k - 1, ('',))[0] == 'base' and keep.get(k + 1, ('',))[0] == 'base' and ({k - 1, k, k + 1} & dset))
    def diffs(val, drop=True):   # val(k) -> number or None; drop=False: a deterministic count, which load does not move, keeps the loaded pairs
        out = []
        for k, (lab, _) in sorted(keep.items()):
            if lab == 'base': continue
            if keep.get(k - 1, ('',))[0] != 'base' or keep.get(k + 1, ('',))[0] != 'base': continue
            if drop and {k - 1, k, k + 1} & dset: continue
            if k in gated_set: continue   # clock gates (--minclk / --clkmatch) drop the phase from every row, as abinrun_clk.py did
            b, a0, a1 = val(k), val(k - 1), val(k + 1)
            if None in (b, a0, a1): continue
            out.append(b - (a0 + a1) / 2)
        return out
    def report(name, d, unit='ms'):
        if len(d) < 3: print(f'  {name:34} too few B phases with A on both sides ({len(d)})'); return
        md = st.median(d); bs = sorted(st.median(rnd.choices(d, k=len(d))) for _ in range(a.boot)); lo, hi = bs[int(.025 * a.boot)], bs[int(.975 * a.boot) - 1]
        print(f'  {name:34} {md:+8.3f} {unit}  [{lo:+.3f}, {hi:+.3f}]  {"noise" if lo <= 0 <= hi else ("B higher" if lo > 0 else "B lower")}  ({len(d)} pairs)')
    nA = sum(1 for v in keep.values() if v[0] == 'base'); nB = len(keep) - nA
    pt = os.path.join(os.path.dirname(log), 'power.tsv')
    if os.path.exists(pt) and '\tbattery\t' in open(pt).read(): print('<< ON BATTERY: this run ran (partly) on battery; thermal and power behaviour differ from AC')
    print(f'in-run A/B {log}: phases of {n} frames, from frame {a.frm} (phase {first}); A = base ({nA} phases), B = {blab} ({nB} phases)')
    cA = [c for k, v in keep.items() if v[0] == 'base' for c in clk.get(k, [])]; cB = [c for k, v in keep.items() if v[0] != 'base' for c in clk.get(k, [])]
    if cA and cB: print(f'  CPU clock: A median {st.median(cA):.2f} GHz ({len(cA)} readings), B {st.median(cB):.2f} GHz ({len(cB)}); all phases {min(cA + cB):.2f}-{max(cA + cB):.2f}')
    if a.minclk or a.clkmatch:
        print(f'  clock gate: {len(cand) - len(gated_set)} of {len(cand)} B phases kept' + (f' (floor {a.minclk} GHz on B and both A neighbours)' if a.minclk else '') + (f' (B within {a.clkmatch:g} % of its A neighbours\' clock)' if a.clkmatch else '') + (': left out ' + ', '.join(f'{v} {k}' for k, v in gate.items()) if gate else ''))
        if cand and len(gated_set) == len(cand):
            cs = [pc[k] for k in keep if k in pc]; lo, hi = (min(cs), max(cs)) if cs else (float('nan'), float('nan'))
            print(f'<< CLOCK GATE LEFT OUT EVERY B PHASE ({len(cand)}): phase clocks {lo:.2f}-{hi:.2f} GHz. Use --minclk auto or 0 (the neighbour match still applies) or a looser --clkmatch', file=sys.stderr)
            print(f'<< CLOCK GATE LEFT OUT EVERY B PHASE: no result (phase clocks {lo:.2f}-{hi:.2f} GHz)'); sys.exit(4)
        if cand and len(gated_set) > len(cand) / 2: print(f'<< CLOCK GATE LEFT OUT MOST B PHASES ({len(gated_set)} of {len(cand)}): the intervals below are wide; see the clock line above', file=sys.stderr); print(f'<< CLOCK GATE LEFT OUT MOST B PHASES ({len(gated_set)} of {len(cand)})')
    if lp: print(f'  LOADED: {pairs_with(set(lp))} of {nb_all} pairs dropped from the timing and clock rows (a phase of the pair overlaps a spoiled window: other processes at >= 100 % CPU for >= 30 s, or another app window over a fullscreen run; {sorted(set(lp.values()))[0][:80]}); the deterministic counts keep all {nb_all}')
    else: print(f'  load: no LOADED window in the kept phases ({nb_all} pairs)')
    try:   # GUEST_FILE OFF (11-14): both arms ran on anonymous guest memory, so the pairs still compare with each other, but this run's numbers do not compare with GUEST_FILE runs
        import runcond; _gf = runcond.guest_off(os.path.dirname(log))
        if _gf: print(f'  << GUEST_FILE OFF: {_gf} (anonymous guest memory): the pairs compare within this run only; its absolute numbers are not comparable with GUEST_FILE runs')
    except Exception: pass
    if sp: print(f'  SYNC-STALL: {pairs_with(set(sp))} of {nb_all} pairs dropped from the timing and clock rows (a phase of the pair holds a frame of {300} ms or more spent 70 % or more in nvnSyncWait: {sum(int(x.split()[0]) for x in sp.values())} such frames in {len(sp)} phases)')
    else: print(f'  sync stall: no SYNC-STALL frame in the kept phases')
    if lp and sp: print(f'  dropped in all: {nb_drop} of {nb_all} pairs')
    print('B - A per B phase against the mean of its two A neighbours (median, bootstrap 95% over phases):')
    pcy = {int(x[1]): (float(x[3]), float(x[4])) for x in PCYC.finditer(L)}
    print(f' deterministic (the work a frame does: clock- and heat-independent; in-run, the neighbours share the scene; all {nb_all} pairs, load does not move these):')
    # (passes and attachment traffic follow below, then the clock-dependent GPU group)
    if pcy:
        report('submit M instructions a frame', diffs(lambda k: pcy[k][1] if k in pcy else None, False), 'M')
        report('submit M cycles a frame', diffs(lambda k: pcy[k][0] if k in pcy else None, False), 'M')
    for i, fld in enumerate(FIELDS):
        if fld in ('passes', 'load MB', 'store MB'): report(fld, diffs(lambda k, i=i: keep[k][1][i], False), 'MB' if 'MB' in fld else '')
    # GPU busy is encoder occupancy: it scales with the GPU clock, so it is not in the deterministic group (11-13). The clock per phase is beside it
    # (gpustate.tsv, IOReport), so a busy difference can be read against a clock difference
    gc = gpu_clock(os.path.dirname(log), n, keep)
    print(' GPU (clock-dependent: encoder occupancy scales with the GPU clock; heat and the governor move it):')
    if gc:
        mA = [gc[k][0] for k in gc if keep[k][0] == 'base']; mB = [gc[k][0] for k in gc if keep[k][0] != 'base']
        if mA and mB: print(f'  GPU clock: A median {st.median(mA):.0f} MHz, B {st.median(mB):.0f} MHz (active {st.median(gc[k][1] for k in gc if keep[k][0] == "base"):.2f} / {st.median(gc[k][1] for k in gc if keep[k][0] != "base"):.2f}); all phases {min(mA + mB):.0f}-{max(mA + mB):.0f} MHz')
        report('GPU clock (mean over active time)', diffs(lambda k: gc[k][0] if k in gc else None), 'MHz')
        report('GPU active share (not OFF)', diffs(lambda k: gc[k][1] if k in gc else None), '')
    else: print('  GPU clock: no gpustate.tsv in the run (route4 from 11-13 writes it)')
    if gf:   # GPU busy (DM_NVN_GPUPROF frame lines: the union of the frame's encoder intervals): the GPU's work a frame at the clock the GPU ran at
        gph = C.defaultdict(list)
        for f, v in gf.items():
            k = f // n
            if k in keep and f % n >= n // 4: gph[k].append(v)
        nfp = sum(len(v) for v in gph.values())
        for j, nm in enumerate(('GPU busy (union, per profiled frame)', 'GPU idle in span (per profiled frame)', 'GPU span first-last (profiled)')):
            report(f'{nm}', diffs(lambda k, j=j: st.median(v[j] for v in gph[k]) if gph.get(k) else None), 'ms')
        if any(v[3] for vs in gph.values() for v in vs):   # DM_GPUBURN: the burn as its own encoder stamps saw it, and the busy it did not explain (the positive control: busy should rise by the burn)
            db = diffs(lambda k: st.median(v[3] for v in gph[k]) if gph.get(k) else None); dr = diffs(lambda k: st.median(v[0] - v[3] for v in gph[k]) if gph.get(k) else None)
            report('GPU burn (its own stamps)', db, 'ms'); report('GPU busy other than the burn', dr, 'ms')
            bb = [st.median(v[3] for v in gph[k]) for k in gph if keep.get(k, ('base',))[0] != 'base' and any(v[3] for v in gph[k])]
            if bb: print(f'    burn per B phase: median {st.median(bb):.3f} ms, range {min(bb):.3f}-{max(bb):.3f} ms')
        print(f'    ({nfp} profiled frames in kept phases, {nfp / max(1, len(gph)):.1f} a phase; per-phase medians)')
    else:
        gbl = {int(x[1]): float(x[3]) for x in GB.finditer(L)}
        if gbl: report('GPU busy (host [ab] mean)', diffs(lambda k: gbl.get(k)), 'ms')
    pw = power_by_phase(L, n, keep)
    if pw:   # energy: heat- and clock-dependent like timing, so the loaded pairs drop; a phase has a value only when one 300-frame window falls mostly inside it
        print(' CPU energy (C4; the host 300-frame power lines, each given to the phase that covers most of it; heat-dependent; the loaded and stalled pairs dropped):')
        for i, (nm, u) in enumerate((('CPU mJ per frame', 'mJ'), ('CPU W', 'W'), ('CPU % of a core', '%'), ('P-core share of the CPU', '%'), ('wakeups a second', '/s'))):
            report(nm, diffs(lambda k, i=i: pw[k][i] if k in pw else None), u)
    print(f' timing ({nb_all - nb_drop} pairs: the loaded and stalled ones dropped):')
    for i, fld in enumerate(FIELDS):
        if fld not in ('passes', 'load MB', 'store MB'): report(fld, diffs(lambda k, i=i: keep[k][1][i]), 'ms')
    if gp:
        byph = C.defaultdict(list)
        for f, c in gp.items():
            k = f // n
            if k in keep and f % n >= n // 4: byph[k].append(c)   # the phase without its first quarter, as the host's [ab] line
        tot = C.Counter(); [tot.update(c) for cs in byph.values() for c in cs]
        groups = ['encoder sum'] + [g for g, _ in tot.most_common() if g != 'encoder sum'][:6]
        print(f'GPU per profiled frame (DM_NVN_GPUPROF; {sum(len(v) for v in byph.values())} frames in kept phases), per-phase medians differenced the same way:')
        for g in groups: report(g, diffs(lambda k, g=g: st.median(c.get(g, 0.0) for c in byph[k]) / 1000 if byph.get(k) else None))
    else: print('(no DM_NVN_GPUPROF frames in the log: per-pass GPU not compared)')
    # else: submit-thread Mcycles a frame: logged per 300-frame window, which straddles phases; regress each window's value on its share of B frames (slope = B - A)
    cyw = [(int(x[1]), float(x[2])) for x in CYC.finditer(L) if int(x[1]) - 300 >= a.frm]
    pts = []
    for f, v in cyw:
        fr = range(f - 300, f); nb = sum(1 for g in fr if ph.get(g // n, ('base',))[0] != 'base'); pts.append((nb / 300, v))
    def slope(p):
        mx = st.mean(x for x, _ in p); my = st.mean(y for _, y in p); sxx = sum((x - mx) ** 2 for x, _ in p)
        return None if sxx < 1e-9 else sum((x - mx) * (y - my) for x, y in p) / sxx
    if pcy: pass
    elif len(pts) >= 6 and slope(pts) is not None:
        b = slope(pts); bs = sorted(x for x in (slope(rnd.choices(pts, k=len(pts))) for _ in range(a.boot)) if x is not None); lo, hi = bs[int(.025 * len(bs))], bs[int(.975 * len(bs)) - 1]
        print(f'submit thread Mcycles a frame (clock-independent; {len(pts)} windows, regression on each window\'s B share): A {st.mean(y for _, y in pts) - b * st.mean(x for x, _ in pts):.1f}, B - A {b:+.2f} M  [{lo:+.2f}, {hi:+.2f}]  {"noise" if lo <= 0 <= hi else ("B higher" if lo > 0 else "B lower")}')
    else: print('(submit Mcycles: too few translation-detail windows to separate the sides)')
    # the presenting game thread's CPU per frame (frames.tsv, DM_NVN_TSV): exact per frame, so per phase like the [ab] lines
    tsv = os.path.join(os.path.dirname(log), 'frames.tsv')
    if os.path.exists(tsv):
        cpu = C.defaultdict(list)
        for l in open(tsv):
            q = l.rstrip('\n').split('\t')
            if len(q) == 3 and q[1] == '@cpu_ms':
                f = int(q[0]); v = float(q[2]); k = f // n
                if v >= 0 and k in keep and f % n >= n // 4: cpu[k].append(v)
        report('game thread CPU (NVN calls incl.)', diffs(lambda k: st.median(cpu[k]) if cpu.get(k) else None))
    else: print('(no frames.tsv: the game thread\'s CPU per frame needs DM_NVN_TSV=<run>/frames.tsv DM_NVN_TSV_CALLS=0; route4 sets it)')

if __name__ == '__main__': main()
