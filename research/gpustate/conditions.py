#!/usr/bin/env python3
# conditions.py <run dir>: route4's "clock and heat" line (run.env clock_heat), printed before runcond.py's conditions line (2026-11-17, T-120: log the clock speed and the power state of every run)
# from thermlog.tsv (thermlog.py, 1 Hz, beside gpustate) and gpustate.tsv; busy seconds = PWRCTRL PERF or PWR_ZONE
import os, sys
R = sys.argv[1]
def tsv(p):
    if not os.path.exists(p): return []
    L = [l.rstrip('\n').split('\t') for l in open(p)]
    return [dict(zip(L[0], x)) for x in L[1:] if len(x) >= len(L[0]) - 1] if L else []
def fl(x):
    try: return float(x)
    except Exception: return float('nan')
th = tsv(f'{R}/thermlog.tsv'); gs = tsv(f'{R}/gpustate.tsv')
out = []
if th:
    a = th[0]; mx = max((fl(r['tdie_max']) for r in th), default=float('nan'))
    out.append(f'die start {fl(a["tdie_max"]):.0f} °C (PMU2 {fl(a["tdie2_max"]):.0f}, battery {fl(a["batt_max"]):.0f}), max {mx:.0f}')
busy = [r for r in gs if r.get('pwrctrl') in ('PERF', 'PWR_ZONE')]
if busy:
    z = [r for r in busy if r['pwrctrl'] == 'PWR_ZONE']; mhz = [fl(r['mhz']) for r in busy]
    s = f'GPU mean {sum(mhz) / len(mhz):.0f} MHz over {len(busy)} busy s, PWR_ZONE {100 * len(z) / len(busy):.0f} %'
    if z:
        t0 = fl(busy[0]['epoch_s']); s += f' (from +{fl(z[0]["epoch_s"]) - t0:.0f} s, {sum(fl(r["mhz"]) for r in z) / len(z):.0f} MHz there)'
    out.append(s)
elif gs: out.append('GPU never busy (no PERF / PWR_ZONE seconds)')
if th:
    w = [fl(r['gpu_w']) for r in th if r.get('pwrctrl') in ('PERF', 'PWR_ZONE')]
    caps = [r['cltm_mhz'] for r in th if r.get('cltm') not in ('NO_CLTM', '?', '-', None) and r.get('cltm_mhz')]
    if w: out.append(f'GPU {sum(w) / len(w):.2f} W busy')
    out.append(f'CLTM cap {max(set(caps), key=caps.count)} MHz for {len(caps)} s' if caps else 'no CLTM cap')
    out.append('pressure ' + '/'.join(sorted({r['therm'] for r in th})))
    if gs and fl(gs[-1]['epoch_s']) - fl(th[-1]['epoch_s']) > 30:   # thermlog ended early (t120a 11-17: crashed at +885 s of 1369, the line read as a whole run)
        out.append(f'THERMLOG STOPPED {fl(gs[-1]["epoch_s"]) - fl(th[-1]["epoch_s"]):.0f} s before the end: die and W cover the first {fl(th[-1]["epoch_s"]) - fl(th[0]["epoch_s"]):.0f} s only')
print('; '.join(out) if out else 'no thermlog.tsv or gpustate.tsv')
