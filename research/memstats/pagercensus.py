#!/usr/bin/env python3
# pagercensus.py <run>   (2026-11-15; T-056 step 0, the guest pager's go / no-go): reads the host's "[mem] guest pager census" lines (DM_GUEST_PAGER_CENSUS=1 or 2).
# Go / no-go: at least 1 GB eligible, cold 30 s and in memory at steady play. Mode 1 (protected and unwritten 30 s) is an upper bound (the game's reads unseen); mode 2 (probes untouched
# 30 s) counts reads too. Also: the share of the non-resident pool bytes that the never-addressed rule keeps (eligible vs addressed, and what is cold in each), and the cold bytes
# 30-60 s after the load against mid-scene (from 120 s after the load).
# Reads <run>/game.log; prints a table and the verdict lines. Optional: runcond.py (RUNCOND_DIR) for a "conditions:" line.
import os, re, sys, statistics as st
def _runcond():   # optional: the run-conditions helper (runcond.py) from RUNCOND_DIR or beside this script
    for d in (os.environ.get('RUNCOND_DIR'), os.path.dirname(os.path.abspath(__file__))):
        if d and d not in sys.path: sys.path.insert(0, d)
    import runcond
    return runcond
if len(sys.argv) < 2: sys.exit('usage: pagercensus.py <run folder>')
r = sys.argv[1].rstrip('/')
try:
    print('conditions:', _runcond().line(r))
except Exception as e: print('conditions: not read', e)
L = open(os.path.join(r, 'game.log'), errors='replace').read().split('\n')
num = lambda pat, l, d=float('nan'): (lambda m: float(m.group(1)) if m else d)(re.search(pat, l))
rows = []
for l in L:
    if 'guest pager census at' not in l: continue
    rows.append(dict(t=num(r'census at (\d+) s', l), rest=num(r'the rest (\d+) MB', l), res=num(r'in the residency set (\d+)', l), adr=num(r'addressed (\d+)', l), adr_cold=num(r'addressed \d+ \(cold 30 s (\d+)\)', l),
                     elig=num(r'eligible (\d+);', l), cold=num(r'cold 30 s \(protected, unwritten\) (\d+) MB', l), cold_in=num(r'unwritten\) \d+ MB, of it in memory (\d+) MB', l), cold_out=num(r'unwritten\) \d+ MB, of it in memory \d+ MB, paged out (\d+) MB', l),
                     e_in=num(r'eligible in memory (\d+) MB', l), e_out=num(r'eligible in memory \d+ MB, paged out (\d+) MB', l), warm_out=num(r'of it not cold (\d+) MB', l),
                     unt=num(r'untracked (\d+) MB', l), probed=num(r'probed now (\d+) MB', l), p30=num(r'untouched 30 s (\d+) MB', l), p30_in=num(r'untouched 30 s \d+ MB, of it in memory (\d+) MB', l), p30_out=num(r'untouched 30 s \d+ MB, of it in memory \d+ MB, paged out (\d+) MB', l),
                     reads=num(r'(\d+) reopened by a read', l), ms=num(r'; ([0-9.]+) ms$', l)))
if not rows: print('no census lines'); sys.exit(1)
load = None
for l in L:
    m = re.search(r'\[longframe\] frame (\d+) \(([0-9.]+) s\) whole frame ([0-9.]+) ms', l)
    if m and int(m.group(1)) > 300 and float(m.group(3)) >= 250: load = float(m.group(2)); break
cols = ['t', 'rest', 'res', 'adr', 'elig', 'e_in', 'e_out', 'cold', 'cold_in', 'cold_out', 'warm_out', 'unt', 'p30', 'p30_in', 'p30_out', 'ms']
for x in rows:
    for k in ('cold_out', 'e_in', 'e_out', 'warm_out', 'p30_out'): x[k] = x[k] if x[k] == x[k] else 0.0
    x['held'] = x['cold_in'] + x['cold_out']; x['p30_held'] = x['p30_in'] + x['p30_out']
print('MB per census line (every 3rd):'); print('  '.join(f'{c:>8}' for c in cols))
for x in rows[::3]: print('  '.join(f'{x[c]:8.0f}' if c != 'ms' else f'{x[c]:8.1f}' for c in cols))
med = lambda rs, k: st.median(x[k] for x in rs) if rs else float('nan')
steady = [x for x in rows if x['t'] >= (load + 120 if load else 180)] or rows
after = [x for x in rows if load and load + 30 <= x['t'] < load + 60]
print(f'load: {"first frame >= 250 ms past f300 at %.0f s" % load if load else "none seen (steady = from 180 s)"}')
for nm, rs in (('30-60 s after the load', after), ('mid-scene (steady)', steady)):
    print(f'  {nm} ({len(rs)} lines), medians MB: eligible {med(rs, "elig"):.0f}, in memory {med(rs, "e_in"):.0f}, paged out {med(rs, "e_out"):.0f}; mode 1 cold {med(rs, "cold"):.0f} (in memory {med(rs, "cold_in"):.0f}, paged out {med(rs, "cold_out"):.0f}), not cold but paged out {med(rs, "warm_out"):.0f}; mode 2 untouched 30 s {med(rs, "p30"):.0f} (in memory {med(rs, "p30_in"):.0f}, paged out {med(rs, "p30_out"):.0f}); addressed {med(rs, "adr"):.0f} (cold {med(rs, "adr_cold"):.0f}); residency set {med(rs, "res"):.0f}')
e, a = med(steady, 'elig'), med(steady, 'adr')
print(f'never-addressed rule: eligible is {100 * e / (e + a) if e + a else 0:.0f} % of the non-resident pool bytes ({e:.0f} of {e + a:.0f} MB); it leaves out {med(steady, "adr_cold"):.0f} MB cold in addressed ranges')
m1, m2 = med(steady, 'held'), med(steady, 'p30_held')
print(f'step 0, mode 1 (upper bound): {"GO" if m1 >= 1024 else "NO-GO"} at {m1:.0f} MB cold and held (in memory + paged out); mode 2 (reads counted): ' + (f'{"GO" if m2 >= 1024 else "NO-GO"} at {m2:.0f} MB' if m2 == m2 else 'not run') + ' (go line 1024 MB at steady play)')
print(f'census cost: walk median {med(rows, "ms"):.1f} ms every 10 s; probe reads so far {rows[-1]["reads"]:.0f}')
