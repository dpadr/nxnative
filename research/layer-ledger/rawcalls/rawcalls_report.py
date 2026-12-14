#!/usr/bin/env python3
# T-348: distinct raw-VA bases per shader from DumpRawCalls lines ("rawcalls" phase). rawcalls_report.py <game:dir>...
# Sites: raw searches (Raw / Vec / Mixed helper calls: each a cache compare + noinline dmsh_raw_find on a miss) and coalesce groups
# (one inline dmsh_raw_base each; members are LoadRawOff calls). "calls" = searches + LoadRawOff members (the ledger's Call count).
# Distinct bases: exact = same SSA base (+dyn) and same k; mod = same SSA base (+dyn), any constant k.
# Covered = searches with a same-base search/group that dominates them (what rule (b) would turn into a bounds check).
# ESTIMATE of (b)'s saving: covered x (S - CHECK), S = per-search cost; regs: +3 words per concurrently live reused base,
# -11 (cache) only if every search is covered.
import json, os, sys, glob
S = {'AGX': 57, 'AIR': 91}  # per-search instr: AGX = 8e182922 share/294 (low bound: mixes cheap LoadRawOff), AIR = b1f06157 6.7k/74
CHECK = 3

def dom_fn(idom):
    def dom(a, b):
        seen = 0
        while b >= 0 and seen < len(idom) + 1:
            if a == b: return True
            if idom[b] == b: return False
            b = idom[b]; seen += 1
        return False
    return dom

def analyse(r):
    idom, preds, sites = r['idom'], r['preds'], r['sites']
    dom = dom_fn(idom)
    loops = []
    for h in range(len(idom)):
        for p in preds[h]:
            if dom(h, p):
                body, st = {h, p}, [p]
                while st:
                    x = st.pop()
                    if x == h: continue
                    for q in preds[x]:
                        if q not in body: body.add(q); st.append(q)
                loops.append(body)
    srch = [s for s in sites if not s['i'].startswith('Group')]
    grps = [s for s in sites if s['i'].startswith('Group')]
    members = sum(int(s['i'].split('#')[1]) for s in grps)
    look = srch + grps
    by, byx = {}, {}
    for s in look: by.setdefault(s['mod'], []).append(s); byx.setdefault((s['mod'], s['k']), []).append(s)
    sby = {}
    for s in srch: sby.setdefault(s['mod'], []).append(s)
    cov = 0
    for s in srch:
        if any(t is not s and ((t['b'] == s['b'] and t['o'] < s['o'] and t['o'] >= 0) or (t['b'] != s['b'] and t['b'] >= 0 and dom(t['b'], s['b'])))
               for t in by[s['mod']]): cov += 1
    entry = inv = 0
    for g in sby.values():
        defs = {d for s in g for d in s['def'] if d >= 0}
        if all(d == 0 for d in defs): entry += 1
        if all(not any(s['b'] in L and d in L for L in loops) for s in g for d in defs): inv += 1
    ev = []
    for g in by.values():
        if len(g) < 2: continue
        bs = [s['b'] for s in g if s['b'] >= 0] or [0]; ev += [(min(bs), 1), (max(bs) + .5, -1)]
    cur = mx = 0
    for _, d in sorted(ev): cur += d; mx = max(mx, cur)
    return dict(srch=len(srch), grp=len(grps), mem=members, calls=len(srch) + members, look=len(look),
                dx=len(byx), dm=len(by), sdm=len(sby), cov=cov, maxper=max((len(g) for g in by.values()), default=0),
                entry=entry, inv=inv, live=mx, loops=len(loops), mixed=sum(s['i'] == 'Mixed' for s in srch))

rows = []
for arg in sys.argv[1:]:
    game, d = arg.split(':', 1)
    for f in sorted(glob.glob(os.path.join(d, '*.calls.jsonl'))):
        recs = [json.loads(l) for l in open(f) if '"rawcalls"' in l]
        recs = [r for r in recs if r['sites']]
        if not recs: continue
        r = max(recs, key=lambda r: len(r['sites']))  # variants repeat the main function: take the largest
        a = analyse(r); key = os.path.basename(f)[:8]
        unit = 'AIR' if key in ('b1f06157', 'ecf0b0a9', 'e82d42d4', 'f3196ea3') else 'AGX'
        a.update(game=game, key=key, unit=unit, est=a['cov'] * (S[unit] - CHECK),
                 reg=(3 * a['live'] - (11 if a['cov'] == a['srch'] else 0)))
        rows.append(a)
hdr = 'game key calls(srch+LoadRawOff) searches groups(members) distinctBases(exact/mod, srch+grp) ratio_mod/calls ratio_mod/lookups searchBases covered maxSitesPerBase entryDef loopInv est_instr est_regs'
print(hdr)
T = dict(calls=0, look=0, dm=0, dx=0, cov=0, srch=0, est=0, sdm=0)
for a in sorted(rows, key=lambda r: -r['calls']):
    for k in T: T[k] += a[k]
    print(f"{a['game']} {a['key']} {a['calls']} {a['srch']}({a['mixed']}mixed) {a['grp']}({a['mem']}) {a['dx']}/{a['dm']} {a['dm']/a['calls']:.0%} {a['dm']/a['look']:.0%} "
          f"{a['sdm']} {a['cov']} {a['maxper']} {a['entry']}/{a['sdm']} {a['inv']}/{a['sdm']} ~{a['est']}{a['unit']} ~{a['reg']:+d}")
print(f"TOTAL calls {T['calls']} lookups {T['look']} searches {T['srch']} distinct exact {T['dx']} mod {T['dm']} "
      f"(mod/calls {T['dm']/T['calls']:.0%}, mod/lookups {T['dm']/T['look']:.0%}); search bases {T['sdm']}; covered searches {T['cov']}; est ~{T['est']} instr")
