#!/usr/bin/env python3
"""cutdiag.py <run dir> [--from F] [--ab N --phases even|odd|all]  (T-326 start hole, author 2026-12-13)
Reads <run dir>/pace.bin (DM_NVN_PACELOG records '<QIIQQ' t_ns kind thread a b) with the T-326 diagnostics of author/t326-cutidle:
  X  DM_NVN_CUTDIAG: a = reason | inflight<<8 | seg<<16 | passes_in_cb<<32 | force<<48, b = draws_in_cb | draws_since_cut_point<<32
     reasons 0 commit(draw count) 1 encoder open 2 no cb 3 merged targets 4 below draw count 5 busy hold 6 copy commit 7 forced 8 idle commit (DM_NVN_CUT_IDLE)
  U  DM_NVN_B0: a = ranges | changed<<32, b = bytes | hash_ns<<40 (just before the node's R)
  V  DM_NVN_B0: a = registrations | mapping_changes<<32 since the node's last submit, b = queue serial
Parks as pace_join.py: replay worker r -> next R gap > 2 ms; u = that R. Reports, for the first node after each park: the cut points before its first g_q4 commit
(reasons, in-flight, draws/passes), u -> first commit, u -> the first idle cut point an idle rule would have taken; and B0's read-set changes per node."""
import struct, sys, collections as C, statistics as S

a = sys.argv[1:]; D = a[0]
def opt(n, d):
    return type(d)(a[a.index(n) + 1]) if n in a else d
FROM = opt('--from', 1800); AB = opt('--ab', 0); PH = opt('--phases', 'all')
RSN = {0: 'commit:draws', 1: 'enc_open', 2: 'no_cb', 3: 'merged', 4: 'below_draws', 5: 'busy_hold', 6: 'commit:copy', 7: 'forced', 8: 'commit:idle'}
COMMITS = (0, 6, 7, 8)
ev = []
with open(D + '/pace.bin', 'rb') as f:
    b = f.read()
for i in range(0, len(b) - 31, 32):
    t, k, th, x, y = struct.unpack_from('<QIIQQ', b, i)
    ev.append((t, chr(k) if k < 128 else '?', th, x, y))
ev.sort(key=lambda e: e[0])
def ms(x): return x / 1e6
def pct(v, q): v = sorted(v); return v[min(len(v) - 1, int(q * len(v)))] if v else float('nan')
def fmt(v): return 'med %7.3f p10 %7.3f p90 %7.3f mean %7.3f n %d' % (S.median(v), pct(v, .1), pct(v, .9), S.mean(v), len(v)) if v else 'n 0'
def phase_ok(fr): return fr >= FROM and (not AB or PH == 'all' or (fr // AB) % 2 == (1 if PH == 'odd' else 0))
# replay worker = the thread of R events
rth = C.Counter(e[2] for e in ev if e[1] == 'R').most_common(1)
if not rth: sys.exit('cutdiag: no R events')
W = rth[0][0]
wev = [e for e in ev if e[2] == W]
nodes = []   # (R t, r t, frame, kind)
cur = None
for e in wev:
    if e[1] == 'R': cur = [e[0], None, e[4], e[3]]
    elif e[1] == 'r' and cur: cur[1] = e[0]; nodes.append(tuple(cur)); cur = None
commits = [e for e in ev if e[1] == 'C' and e[4] == 0]
ci = [c[0] for c in commits]
import bisect
xs = [e for e in wev if e[1] == 'X']; xt = [e[0] for e in xs]
us = [e for e in wev if e[1] in 'UV']
first = []
for i in range(1, len(nodes)):
    e0 = nodes[i - 1][1]; s1, r1, fr, kind = nodes[i]
    if s1 - e0 > 2e6 and phase_ok(fr): first.append((e0, s1, r1, fr, i))
print('cutdiag %s: %d events, worker %#x, %d nodes, %d parks from frame %d (phases %s/%d)' % (D, len(ev), W, len(nodes), len(first), FROM, PH, AB))
if not xs: print('  no X records (DM_NVN_CUTDIAG off?)')
tl = C.defaultdict(list); rs_before = C.Counter(); first_reason = C.Counter(); idle_ops = []
for e0, s1, r1, fr, i in first:
    k = bisect.bisect_left(ci, s1); c1 = ci[k] if k < len(ci) else None
    if c1 is None: continue
    tl['u -> first g_q4 commit'].append(ms(c1 - s1))
    tl['first node translation (R..r)'].append(ms(r1 - s1))
    pts = xs[bisect.bisect_left(xt, s1):bisect.bisect_right(xt, min(c1 + 50000, r1))]
    before = [p for p in pts if p[0] <= c1 + 50000]
    for p in before: rs_before[RSN.get(p[3] & 0xff, '?')] += 1
    com = [p for p in before if (p[3] & 0xff) in COMMITS]
    if com:
        p = com[0]; first_reason[RSN.get(p[3] & 0xff, '?')] += 1
        tl['first commit: draws in cb'].append(p[4] & 0xffffffff); tl['first commit: passes in cb'].append((p[3] >> 32) & 0xffff)
    else: first_reason['(no X at the commit)'] += 1
    tl['cut points before first commit'].append(len([p for p in before if (p[3] & 0xff) not in COMMITS]))
    idle = [p for p in before if (p[3] & 0xff) == 4 and ((p[3] >> 8) & 0xff) == 0 and (p[4] & 0xffffffff) > 0]
    if idle: idle_ops.append(ms(idle[0][0] - s1)); tl['saving if cut at first idle point (first commit - point)'].append(ms(c1 - idle[0][0]))
    else: tl['saving if cut at first idle point (first commit - point)'].append(0.0)
    blk = [p for p in before if (p[3] & 0xff) in (1, 3) and ((p[3] >> 8) & 0xff) == 0]
    tl['idle points blocked (enc open / merged)'].append(len(blk))
print('== first node after a park')
for k, v in tl.items(): print('  %-58s %s' % (k, fmt(v)))
print('  u -> first idle cut point (below draws, nothing in flight, >= 1 draw): %s' % fmt(idle_ops))
print('  cut-point reasons before the first commit: %s' % dict(rs_before.most_common()))
print('  first commit made by: %s' % dict(first_reason.most_common()))
# whole run: cut points per frame and idle opportunities
fx = C.Counter(); fi = C.Counter(); fc = C.Counter(); fr_of = {}
for s, r, fr, kind in nodes:
    for p in xs[bisect.bisect_left(xt, s):bisect.bisect_right(xt, r)]:
        fr_of[p[0]] = fr
nf = len({fr for fr in fr_of.values() if phase_ok(fr)}) or 1
for p in xs:
    fr = fr_of.get(p[0])
    if fr is None or not phase_ok(fr): continue
    rr = p[3] & 0xff; fx[RSN.get(rr, '?')] += 1
    if rr == 4 and ((p[3] >> 8) & 0xff) == 0 and (p[4] & 0xffffffff) > 0: fi['idle below-draws points'] += 1
print('== all nodes, per frame (%d frames)' % nf)
print('  cut points: ' + ', '.join('%s %.1f' % (k, v / nf) for k, v in fx.most_common()))
print('  idle below-draws points %.1f /f' % (fi['idle below-draws points'] / nf))
# B0
U = [e for e in us if e[1] == 'U']; V = [e for e in us if e[1] == 'V']
if U:
    rt = [n[0] for n in nodes]
    def node_after(t):
        j = bisect.bisect_left(rt, t); return j if j < len(nodes) else None
    parkset = {i for *_, i in first}
    agg = C.defaultdict(list)
    for e in U:
        j = node_after(e[0]);
        if j is None or not phase_ok(nodes[j][2]): continue
        tag = 'after park' if j in parkset else 'other'
        n_r = e[3] & 0xffffffff; ch = e[3] >> 32
        agg[tag + ': ranges'].append(n_r); agg[tag + ': changed'].append(ch); agg[tag + ': hash ms'].append(ms(e[4] >> 40))
        agg[tag + ': nodes with a change'].append(1 if ch else 0)
    for e in V:
        j = node_after(e[0])
        if j is None or not phase_ok(nodes[j][2]): continue
        tag = 'after park' if j in parkset else 'other'
        agg[tag + ': registrations'].append(e[3] & 0xffffffff); agg[tag + ': mapping changes'].append(e[3] >> 32)
        agg[tag + ': queue serial'].append(e[4])
    print('== B0 shadow (nodes submitted behind a wait)')
    for k in sorted(agg):
        v = agg[k]
        if k.endswith('queue serial'): print('  %-40s %s' % (k, dict(C.Counter(v).most_common(5)))); continue
        if k.endswith('nodes with a change'): print('  %-40s %d of %d' % (k, sum(v), len(v))); continue
        print('  %-40s %s' % (k, fmt(v)))
    # another queue's node between park start and the first node's end
    other = 0
    for e0, s1, r1, fr, i in first:
        sers = [e[4] for e in V if e0 <= e[0] <= r1]
        if len(set(sers)) > 1: other += 1
    print('  parks with nodes of two queues between park start and first node end: %d of %d' % (other, len(first)))
else:
    print('  no U/V records (DM_NVN_B0 off?)')
