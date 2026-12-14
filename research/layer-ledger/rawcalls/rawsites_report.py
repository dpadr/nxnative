#!/usr/bin/env python3
# T-348: distinct raw-VA bases per shader from DumpRawSites lines. rawsites_report.py <game:dir>...
# Per shader: calls (raw lookup call sites after coalescing; a coalesce group = 1), distinct bases (exact = same SSA base and k;
# mod = same SSA base(+dyn) any k), sites covered by a dominating same-base site, bases entry-defined / loop-invariant, and an
# estimate of (b)'s savings from the spec's per-call cost (ESTIMATE: lookup share / calls; regs: 3 words per concurrently live base vs 11 cache words).
import json, os, sys, glob, statistics
COST = {'8e182922': (16700, 294, 'AGX'), '8a476608': (12800, 234, 'AGX'), '49360958': (11200, 210, 'AGX'),
        '4677fd9a': (5100, 126, 'AGX'), '75decfa3': (5100, 126, 'AGX'), 'ecf0b0a9': (5800, 643, 'AIR'),
        '77e64b1d': (11600, 74, 'AGX'), 'b1f06157': (6700, 74, 'AIR')}
DEF_PER_CALL = 45  # median of the AGX rows above (~40-57 instr a call); used where the spec has no lookup share
CHECK = 3          # instr a reused site still pays (k < r compare + select/branch), estimate

def analyse(rec):
    idom, preds, sites = rec['idom'], rec['preds'], rec['sites']
    n = len(idom)
    def dom(a, b):  # a dominates b
        while b != -1:
            if b == a: return True
            if idom[b] == b: break
            b = idom[b]
        return False
    loops = []  # natural loop bodies
    for h in range(n):
        for p in preds[h]:
            if dom(h, p):
                body, st = {h, p}, [p]
                while st:
                    x = st.pop()
                    if x == h: continue
                    for q in preds[x]:
                        if q not in body: body.add(q); st.append(q)
                loops.append(body)
    by = {}
    for s in sites: by.setdefault(s['mod'], []).append(s)
    covered = 0
    for g in by.values():
        for s in g:
            if any(t is not s and ((t['b'] == s['b'] and t['o'] < s['o']) or (t['b'] != s['b'] and dom(t['b'], s['b']))) for t in g):
                covered += 1
    entry = inv = 0
    for g in by.values():
        defs = {d for s in g for d in s['def'] if d >= 0}
        if all(d == 0 for d in defs): entry += 1
        if all(not any(s['b'] in L and d in L for L in loops) for s in g for d in defs): inv += 1
    # live-range overlap of multi-site bases in block-index order (rough)
    ev = []
    for g in by.values():
        if len(g) < 2: continue
        bs = [s['b'] for s in g]; ev.append((min(bs), 1)); ev.append((max(bs) + 0.5, -1))
    cur = mx = 0
    for _, d in sorted(ev): cur += d; mx = max(mx, cur)
    return dict(calls=len(sites), exact=len({(s['mod'], s['k']) for s in sites}), mod=len(by), covered=covered,
                maxper=max((len(g) for g in by.values()), default=0), entry=entry, inv=inv, live=mx, loops=len(loops),
                coal=sum(s['coal'] for s in sites), stores=sum(s['i'] != 'Load' and s['i'] != 'Group' for s in sites))

rows = []
for arg in sys.argv[1:]:
    game, d = arg.split(':', 1)
    for f in sorted(glob.glob(os.path.join(d, '*.raw.jsonl'))):
        key = os.path.basename(f)[:16]
        recs = [json.loads(l) for l in open(f) if l.strip()]
        recs = [r for r in recs if r.get('sites')]
        if not recs: continue
        a = None
        for r in recs:  # one line per function with sites; sum them
            b = analyse(r)
            a = b if a is None else {k: (max(a[k], b[k]) if k in ('maxper', 'live') else a[k] + b[k]) for k in a}
        share, scalls, unit = COST.get(key[:8], (None, None, 'AGX'))
        per = share / scalls if share else DEF_PER_CALL
        a.update(game=game, key=key[:8], per=per, unit=unit, est_instr=int(a['covered'] * (per - CHECK)),
                 est_regs=3 * a['live'] - 11)
        rows.append(a)
print('game key calls distinctExact distinctMod mod/calls covered maxPerBase entryBases invBases stores coalGroups perCall est_instr_saved est_reg_delta')
T = {k: 0 for k in ('calls', 'exact', 'mod', 'covered', 'est_instr')}
for a in sorted(rows, key=lambda r: -r['calls']):
    for k in T: T[k] += a[k]
    print(f"{a['game']} {a['key']} {a['calls']} {a['exact']} {a['mod']} {a['mod']/a['calls']:.0%} {a['covered']} {a['maxper']} {a['entry']}/{a['mod']} {a['inv']}/{a['mod']} {a['stores']} {a['coal']} {a['per']:.0f}{'*' if a['key'] not in COST else ''}{a['unit']} ~{a['est_instr']} ~{a['est_regs']:+d}")
print(f"TOTAL calls {T['calls']} distinctExact {T['exact']} distinctMod {T['mod']} ({T['mod']/max(1,T['calls']):.0%}) covered {T['covered']} est_instr ~{T['est_instr']}")
