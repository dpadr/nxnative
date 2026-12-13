#!/usr/bin/env python3
"""incb_gaps.py <run dir> <pace_join.py> (T-326 analyzer 12-13): runs the joiner (env PHASES/SKIP/FROM/AB) in-process, then classifies every
inside-CB GPU idle hole of the trace windows by the MST rows on each side (encoder label, channel). Sum per class == joiner inside_cb."""
import sys, os, io, runpy, re, bisect, collections as C, contextlib, statistics as S
R, J = sys.argv[1], sys.argv[2]
sys.argv = [J, R]
with contextlib.redirect_stdout(io.StringIO()): g = runpy.run_path(J, run_name='pj')
H, mrows, TR, cb_at, MU, clip = g['H'], g['mrows'], g['TR'], g['cb_at'], g['MU'], g['clip']
rows = sorted((H(s), H(e), ch, lab, eid) for s, e, ch, lab, pr, cid, eid in mrows)
ends = sorted((r[1], i) for i, r in enumerate(rows)); starts = [r[0] for r in rows]
lab_of = {}
for s, e, ch, lab, eid in rows:
    if lab != 'GPU Execution' and eid != '0': lab_of.setdefault(eid, lab)
def kind(r):
    s, e, ch, lab, eid = r
    L = re.sub(r'^(?:Command Buffer \d+:)+', '', lab_of.get(eid, '').split(' & ')[0])
    m = re.match(r'p(\d+) (\d+x\d+) (\w+) d(\d+)', L)
    if m: return ('R', m.group(2), int(m.group(4)), 'p%s %s %s d%s' % m.groups())
    if 'Metal4FX' in L or L.startswith('Render Command'): return ('FX', '', 0, L)
    if ch == 'Compute': return ('C', '', 0, L or 'compute(unlabeled)')
    return ('U', '', 0, L or 'unlabeled(%s)' % ch)
def side(t, prev):
    if prev:
        k = bisect.bisect_right(ends, (t + 1500, 1 << 30)) - 1
        c = [rows[ends[j][1]] for j in range(max(0, k - 8), k + 1) if abs(ends[j][0] - t) <= 1500]
        return max(c, key=lambda r: r[1]) if c else None
    k = bisect.bisect_left(starts, t - 1500)
    c = [rows[j] for j in range(k, min(len(rows), k + 8)) if abs(rows[j][0] - t) <= 1500]
    return min(c, key=lambda r: r[0]) if c else None
A = {'R': 'render', 'C': 'compute/blit', 'FX': 'metalfx', 'U': 'other'}
def cls(p, n):
    if p is None or n is None: return 'unmatched', '?'
    kp, kn = kind(p), kind(n)
    if p[4] == n[4] and p[4] != '0': return 'within one encoder (%s->%s)' % (p[2], n[2]), kp[3] + ' (inside)'
    c = '%s->%s' % (A[kp[0]], A[kn[0]])
    if kp[0] == 'R' and kn[0] == 'R': c += ' same size' if kp[1] == kn[1] else ' size change'
    if kn[0] == 'R': c += ', next tiny' if kn[2] <= 4 else ', next big'
    return c + ' | next ' + n[2], '%s -> %s' % (kp[3], kn[3])
tot = C.Counter(); cnt = C.Counter(); bnd = C.Counter(); bcnt = C.Counter(); glen = []; nf = len(TR); jt = 0
for w in TR:
    jt += w.get('i:inside_cb', 0)
    gl = clip(MU, w['t0'], w['t1']); hs = []; cur = w['t0']
    for s, e in gl:
        if s > cur: hs.append((cur, s))
        cur = max(cur, e)
    if cur < w['t1']: hs.append((cur, w['t1']))
    for a, b in hs:
        c = cb_at(b)
        if not (c and c['gs'] < a - 20000 and c['ge'] > b): continue
        k, bl = cls(side(a, True), side(b, False))
        tot[k] += b - a; cnt[k] += 1; bnd[bl] += b - a; bcnt[bl] += 1; glen.append(b - a)
ms = lambda v: v / 1e6 / nf
print('trace frames %d; joiner inside_cb %.3f ms/f; classified %.3f ms/f; holes/f %.1f; hole us med %.1f p90 %.1f' % (nf, jt / nf, ms(sum(tot.values())),
      len(glen) / nf, S.median(glen) / 1e3, sorted(glen)[int(.9 * len(glen))] / 1e3))
print('\n== classes (ms/f, holes/f, us/hole)')
for k, v in tot.most_common(): print('%7.3f %6.1f %7.1f  %s' % (ms(v), cnt[k] / nf, v / cnt[k] / 1e3, k))
print('\n== top boundaries (ms/f, holes/f, us/hole)')
for k, v in bnd.most_common(int(os.environ.get('TOP', '30'))): print('%7.3f %5.2f %7.1f  %s' % (ms(v), bcnt[k] / nf, v / bcnt[k] / 1e3, k))
