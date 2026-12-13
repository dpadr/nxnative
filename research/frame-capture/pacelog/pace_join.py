#!/usr/bin/env python3
"""pace_join.py v2 <run dir> (T-326 / T-301, author 2026-12-13): joins DM_NVN_PACELOG (pace.bin), frames.tsv and the MST metal-gpu-intervals export of one
pacing capture (notes/.specs/T-326-pacing-capture.md); validation gate, then the answers. v1 (pace_join_v1.py) assumed one game thread and MST 'GPU Execution'
rows only; both wrong on OoT (SyncWait on the render thread, submits on two threads, dmhost encoder rows carry most GPU time). Clock check credit: mst_cb.py (011408).

Records '<QIIQQ' t_ns kind thread a b (mach ns): C commit (a cb id, b queue), G GPU (t start, a id, b end), F fence (a fence, b frame), S/s/E submit (any game thread),
R/r replay worker node (R: a kind, b frame; r: a fence), W/e/w SyncWait (W: b kind<<56|newest; e: a fence, b newest; w), P present (a frame).
Windows: present to present on the presenting thread, pacelog-on DM_AB phases, EDGE frames off each phase end.
GPU idle: (1) all on-phase windows outside the trace from CB spans (between-CB holes only); (2) trace windows from MST (dmhost rows + process-less GPU Execution,
mapped to the host clock): between-CB and inside-CB holes. Each hole piece gets one cause:
  inside_cb                    the next work's command buffer was already running (a gap between encoders: barrier / dependency / encoder start)
  launch                       next CB committed, not started yet
  late:translate_after_park    next CB not committed; the replay worker translating its first node after a park (worker idle > 2 ms before it)
  late:translate               ... translating any other node
  late:worker_parked           worker idle while submitted work waits in the NVN queue (a queue wait not released yet)
  late:no_work_submitted       worker idle, nothing submitted after its last node
Gate: 1 P-P vs @frame_ms, sum W..w (all threads) vs @sync_ms, sum S..E (all threads) + R..r vs @sub_wall_ms: |diff| median and p90 <= 0.5 ms;
      2 trace windows: MST busy outside every pacelog CB span <= 0.1 ms/f; 3 causes sum to idle within 0.1 ms, 'unmatched' <= 0.1 ms;
      4 MST command buffers' first starts vs pacelog CB GPU starts: >= 80 % within 50 us, median |residual| <= 50 us.
"""
import struct, sys, os, csv, re, bisect, statistics as S, collections as C
R = sys.argv[1]; AB = int(os.environ.get('AB', '900')); EDGE = 10; PREKEY = '00ce4088'
# Window selection (T-326 barrier A/B, 12-13): PHASES=odd (default: the pacelog-on phases of DM_NVN_PACELOG_AB=ab) | even | all; SKIP=<frames> dropped at each phase
# start (default EDGE; an in-run A/B uses its settle quarter); FROM=<frame>: no window before it. Pacelog must be on in the phases read.
PHASES = os.environ.get('PHASES', 'odd'); SKIP = int(os.environ.get('SKIP', str(EDGE))); FROM = int(os.environ.get('FROM', '0'))
def phase_ok(f): return f >= FROM and (PHASES == 'all' or (f // AB) % 2 == (1 if PHASES == 'odd' else 0)) and SKIP <= f % AB <= AB - EDGE
def pct(v, q):
    v = sorted(v); return v[min(len(v) - 1, max(0, int(round(q * (len(v) - 1)))))] if v else float('nan')
def ms(x): return x / 1e6
def fmt(v): return 'med %7.3f p10 %7.3f p90 %7.3f mean %7.3f n %d' % (S.median(v), pct(v, .1), pct(v, .9), S.mean(v), len(v)) if v else 'n 0'
def union(iv):
    U = []
    for s, e in sorted(iv):
        if U and s <= U[-1][1]: U[-1][1] = max(U[-1][1], e)
        else: U.append([s, e])
    return [tuple(u) for u in U]
def overlap(U, a, b):
    k = max(0, bisect.bisect_left(U, (a,)) - 1); s = 0
    for x in U[k:]:
        if x[0] >= b: break
        s += max(0, min(b, x[1]) - max(a, x[0]))
    return s
def clip(U, a, b):
    k = max(0, bisect.bisect_left(U, (a,)) - 1); out = []
    for x in U[k:]:
        if x[0] >= b: break
        if x[1] > a: out.append((max(a, x[0]), min(b, x[1])))
    return out
def inside(iv, t):
    k = bisect.bisect_right(iv, (t, float('inf'))) - 1
    return k >= 0 and iv[k][0] <= t < iv[k][1]
def edges_in(iv, a, b):
    out = []; k = max(0, bisect.bisect_left(iv, (a,)) - 1)
    for x in iv[k:]:
        if x[0] >= b: break
        out += [y for y in x[:2] if a < y < b]
    return out

# ---------------- load
b = open(os.path.join(R, 'pace.bin'), 'rb').read()
ev = sorted(e for e in struct.iter_unpack('<QIIQQ', b[:len(b) // 32 * 32]) if e[1])
K = lambda e: chr(e[1])
byk = C.defaultdict(list)
for e in ev: byk[K(e)].append(e)
pth = C.Counter(e[2] for e in byk['P']).most_common(1)[0][0]
rth = C.Counter(e[2] for e in byk['W']).most_common(1)[0][0] if byk['W'] else None
wth = C.Counter(e[2] for e in byk['R']).most_common(1)[0][0]
P = [(e[0], e[3]) for e in byk['P'] if e[2] == pth]
print('events %d; threads: present %#x, SyncWait %s, replay worker %#x; submits per thread %s' % (len(ev), pth, hex(rth) if rth else '-', wth,
      {hex(k): v for k, v in C.Counter(e[2] for e in byk['S']).items()}))
fr = C.defaultdict(dict)
for l in open(os.path.join(R, 'frames.tsv')):
    p = l.rstrip('\n').split('\t')
    if len(p) == 3 and p[1].startswith('@'):
        try: fr[int(p[0])][p[1]] = float(p[2])
        except ValueError: pass
def spans_of(ths, a, b_):
    out = []; op = {}
    for e in ev:
        k = K(e)
        if k == a and (ths is None or e[2] in ths): op[e[2]] = e
        elif k == b_ and e[2] in op: o = op.pop(e[2]); out.append((o[0], e[0], o))
    return sorted(out)
subs = spans_of(None, 'S', 'E'); subs_s = spans_of(None, 's', 'E'); syncs = spans_of(None, 'W', 'w'); rep = spans_of({wth}, 'R', 'r')
rep_iv = [(s, e) for s, e, _ in rep]
sub_end = sorted(e for _, e, _ in subs); rep_end = sorted(e for _, e, _ in rep)
park_R = set(); parks = []
for (s0, e0, _), (s1, e1, _) in zip(rep, rep[1:]):
    if s1 - e0 > 2e6: park_R.add(s1); parks.append((e0, s1))
cb = {}; pend = C.defaultdict(list); fpend = {}
for e in ev:
    k = K(e)
    if k == 'C':
        cb[e[3]] = {'tc': e[0], 'th': e[2], 'q': e[4], 'fence': None, 'last': 0}
        if e[4] == 0:
            pend[e[2]].append(e[3])
            if e[2] in fpend:
                fe, frm = fpend.pop(e[2])
                for i in pend[e[2]]: cb[i]['fence'] = fe; cb[i]['frame'] = frm
                cb[e[3]]['last'] = 1; pend[e[2]] = []
    elif k == 'F': fpend[e[2]] = (e[3], e[4])
    elif k == 'G' and e[3] in cb: cb[e[3]]['gs'] = e[0]; cb[e[3]]['ge'] = e[4]
cbs = sorted([dict(c, id=i) for i, c in cb.items() if c.get('gs', 0) > 0 and c['ge'] > c['gs']], key=lambda c: c['gs'])
cb_gs = [c['gs'] for c in cbs]
CBU = union([(c['gs'], c['ge']) for c in cbs])
fence_cb = {c['fence']: c for c in cbs if c['last']}
def cb_at(t, tol=20000):
    k = bisect.bisect_right(cb_gs, t + tol) - 1
    for j in range(k, max(-1, k - 12), -1):
        c = cbs[j]
        if c['gs'] - tol <= t <= c['ge'] + tol: return c
    return None
def next_cb_from(t):
    k = bisect.bisect_left(cb_gs, t); return cbs[k] if k < len(cbs) else None

# ---------------- MST
mrows = []
for r in csv.DictReader(open(os.path.join(R, 'mst', 'metal-gpu-intervals.tsv'), errors='replace'), delimiter='\t'):
    try: s = int(float(r['start'])); d = int(float(r['duration']))
    except (ValueError, KeyError): continue
    pr = r.get('process', '')
    if pr and not pr.startswith('dmhost'): continue
    mrows.append((s, s + d, r['channel-name'], r['event-label'], pr, r.get('cmdbuffer-id', '0') or '0', r.get('encoder-id', '0') or '0'))
mcb = C.defaultdict(lambda: 1 << 62)
for s, e, ch, lab, pr, cid, eid in mrows:
    if pr and cid != '0' and lab != 'GPU Execution': mcb[cid] = min(mcb[cid], s)   # labeled encoder rows define a command buffer (mst_cb.py)
mcb_starts = sorted(mcb.values())
cand = C.Counter()
NOMST = not mrows   # no MST rows (trace missing or killed): CB-span windows only; gates 2 and 4 are skipped, not failed
if NOMST: print('NOTE no MST rows in mst/metal-gpu-intervals.tsv: CB-span (between-CB idle) answers only')
lo_m, hi_m = (min(r[0] for r in mrows), max(r[1] for r in mrows)) if mrows else (-(1 << 62), -(1 << 62))
for m in mcb_starts[len(mcb_starts) // 2:len(mcb_starts) // 2 + 40]:   # each MST CB matches its own pacelog CB exactly: the true offset bin collects ~40, aliases fewer
    for g in cb_gs: cand[(m - g) // 10000] += 1
def resid(o):
    res = []
    for m in mcb_starts:
        x = m - o; k = bisect.bisect_left(cb_gs, x - 200000)
        near = [g - x for g in cb_gs[k:k + 30] if abs(g - x) <= 200000]
        res.append(min(near, key=abs) if near else None)
    return res
best = None
for kk, _ in [x for k0, _ in cand.most_common(20) for x in ((k0 - 1, 0), (k0, 0), (k0 + 1, 0))]:
    o = kk * 10000; rr = [x for x in resid(o) if x is not None and abs(x) <= 50000]
    if best is None or len(rr) > best[0]: best = (len(rr), o, rr)
off = best[1] - int(S.median(best[2])) if best and best[2] else 0
m50 = [abs(x) for x in resid(off) if x is not None and abs(x) <= 50000]
H = lambda t: t - off
MU = union([(H(s), H(e)) for s, e, *_ in mrows])
tr_lo, tr_hi = H(lo_m), H(hi_m)
key = lambda lab: re.sub(r'^(?:Command Buffer \d+:|f\d+\.c\d+:)+', '', lab.split(' & ')[0])
enc = {}; hw = []
for s, e, ch, lab, pr, cid, eid in mrows:
    if lab == 'GPU Execution' and not (pr and eid != '0'): hw.append((H(s), H(e))); continue
    k = key(lab); m = re.match(r'(?:B:)?p\d+[ :](.*)$', k)
    x = enc.setdefault(eid, {'lab': m.group(1) if m else ('unlabeled' if lab == 'GPU Execution' else k), 'sp': [], 'first': H(s), 'draws': 0})
    x['first'] = min(x['first'], H(s)); x['sp'].append((H(s), H(e)))
    dm = re.search(r' d(\d+)$', x['lab']); x['draws'] = int(dm.group(1)) if dm else 0
efirst = sorted((x['first'], eid) for eid, x in enc.items() if x['lab'] != 'unlabeled')
for s, e in hw:
    k = bisect.bisect_right(efirst, (s, '~')) - 1
    if k >= 0: enc[efirst[k][1]]['sp'].append((s, e))
pre = [x for x in enc.values() if PREKEY in x['lab']]
size = max(pre, key=lambda x: x['draws'])['lab'].split()[0] if pre else None
dr = C.Counter()
for x in enc.values():
    f_ = x['lab'].split()
    if PREKEY not in x['lab'] and len(f_) >= 2 and f_[0] == size: dr[f_[1]] += x['draws']
mk = dr.most_common(1)[0][0] if dr else None
MAIN = union([sp for x in enc.values() if x['lab'].split()[1:2] == [mk] for sp in x['sp']])

# ---------------- windows
def cause_pieces(a, b_, tc, running):
    out = C.Counter()
    if running: out['inside_cb'] += b_ - a; return out
    if tc is None: out['unmatched'] += b_ - a; return out
    x1 = min(max(tc, a), b_)
    if x1 > a:
        cuts = sorted({a, x1} | set(edges_in(rep_iv, a, x1)))
        for x, y in zip(cuts, cuts[1:]):
            m = (x + y) / 2
            if inside(rep_iv, m):
                k = bisect.bisect_right(rep_iv, (m, float('inf'))) - 1
                out['late:translate_after_park' if rep_iv[k][0] in park_R else 'late:translate'] += y - x
            else:
                kr = bisect.bisect_right(rep_end, m) - 1; last_r = rep_end[kr] if kr >= 0 else 0
                ks = bisect.bisect_right(sub_end, m) - 1; last_e = sub_end[ks] if ks >= 0 else 0
                out['late:worker_parked' if last_e > last_r else 'late:no_work_submitted'] += y - x
    if b_ > x1: out['launch'] += b_ - x1
    return out
rows = []
for (t0, f0), (t1, f1) in zip(P, P[1:]):
    if f1 != f0 + 1 or not phase_ok(f1): continue
    w = {'f': f1, 't0': t0, 't1': t1, 'frame': ms(t1 - t0)}
    w['sub'] = ms(sum(min(t1, e) - max(t0, s) for s, e, _ in subs if e > t0 and s < t1))
    w['sync'] = ms(sum(min(t1, e) - max(t0, s) for s, e, _ in syncs if e > t0 and s < t1))
    w['rep'] = ms(overlap(rep_iv, t0, t1))
    # host accounting (gate 1): each span's whole time goes to the window it ends in; the game side of @sub_wall is s..E (after the submit lock and mtl_prepare)
    end_in = lambda iv: ms(sum(e - s for s, e, _ in iv if t0 < e <= t1))
    w['h_sub'] = end_in(subs_s) + end_in(rep); w['h_sync'] = end_in(syncs)
    w['cb_busy'] = ms(overlap(CBU, t0, t1)); w['cb_idle'] = w['frame'] - w['cb_busy']
    intr = tr_lo + 2e6 <= t0 and t1 <= tr_hi - 2e6
    w['trace'] = intr
    G = MU if intr else CBU
    gl = clip(G, t0, t1)
    w['busy'] = ms(sum(e - s for s, e in gl)); w['idle'] = w['frame'] - w['busy']
    hs = []; cur = t0
    for s, e in gl:
        if s > cur: hs.append((cur, s))
        cur = max(cur, e)
    if cur < t1: hs.append((cur, t1))
    cz = C.Counter()
    for a, b_ in hs:
        running = False; tc = None
        c_at = cb_at(b_)
        if intr and c_at and c_at['gs'] < a - 20000 and c_at['ge'] > b_: running = True
        else:
            nc = c_at if (c_at and c_at['gs'] >= a - 20000) else next_cb_from(b_ - 20000)
            tc = nc['tc'] if nc else None
        for kk, v in cause_pieces(a, b_, tc, running).items(): cz[kk] += v
    for kk, v in cz.items(): w['i:' + kk] = ms(v)
    w['i_sum'] = sum(ms(v) for v in cz.values())
    if intr:
        w['main'] = ms(overlap(MAIN, t0, t1)) if MAIN else None
        w['mst_out_cb'] = ms(sum((e - s) - overlap(CBU, s, e) for s, e in gl))
    h = fr.get(f1, {})
    for kk in ('@frame_ms', '@sync_ms', '@sub_wall_ms', '@sub_cpu_ms'): w[kk] = h.get(kk)
    rows.append(w)
TR = [w for w in rows if w['trace']]
print('windows: PHASES=%s SKIP=%d FROM=%d AB=%d' % (PHASES, SKIP, FROM, AB)); print('frames: %d on-phase windows, %d inside the MST trace (%.2f s); main key %s (render size %s)' % (len(rows), len(TR), (tr_hi - tr_lo) / 1e9, mk, size))

# ---------------- gate
ok = True
def gate(name, v, lim):
    global ok
    v = [abs(x) for x in v if x is not None]; g = bool(v) and S.median(v) <= lim and pct(v, .9) <= lim
    ok &= g; print('%s %-46s |x| %s (limit %.2f)' % ('PASS' if g else 'FAIL', name, fmt(v), lim))
print('\n== VALIDATION GATE')
gate('1a P-to-P - @frame_ms', [w['frame'] - w['@frame_ms'] for w in rows if w['@frame_ms'] is not None], .5)
gate('1b W..w ending in window - @sync_ms', [w['h_sync'] - w['@sync_ms'] for w in rows if w['@sync_ms'] is not None], .5)
gate('1c s..E + R..r ending in window - @sub_wall', [w['h_sub'] - w['@sub_wall_ms'] for w in rows if w['@sub_wall_ms'] is not None], .5)
if NOMST: print('SKIP 2 MST busy outside pacelog CB spans (no MST)')
else: gate('2 MST busy outside pacelog CB spans (trace)', [w['mst_out_cb'] for w in TR], .1)
gate('3a causes - idle (all windows)', [w['i_sum'] - w['idle'] for w in rows], .1)
gate('3b unmatched idle (all windows)', [w.get('i:unmatched', 0) for w in rows], .1)
frac = len(m50) / max(1, len(mcb_starts)); g4 = NOMST or (bool(m50) and S.median(m50) <= 50000 and frac >= .8); ok &= g4
print('%s 4 MST clock: offset %.3f ms; MST command buffers matched within 50 us %d/%d (%.1f %%), median |res| %.2f us' % ('PASS' if g4 else 'FAIL', off / 1e6, len(m50), len(mcb_starts), 100 * frac, S.median(m50) / 1e3 if m50 else -1))
if len(TR) < 300: print('NOTE trace windows %d < 300: MST-only answers (inside-CB idle, main) come from those frames' % len(TR))
print('GATE: %s' % ('PASS' if ok else 'FAIL: no conclusions from this run'))
tag = '' if ok else '[GATE FAILED: diagnostic only] '

# ---------------- answers
def block(title, ws):
    print('\n== %s%s (%d frames)' % (tag, title, len(ws)))
    for kk in ('frame', 'sub', 'rep', 'sync', 'busy', 'idle', 'cb_idle', 'main', '@sub_wall_ms', '@sync_ms'):
        v = [w[kk] for w in ws if w.get(kk) is not None]
        if v: print('  %-26s %s' % (kk, fmt(v)))
    print('  idle by cause:')
    for kk in sorted({kk for w in ws for kk in w if kk.startswith('i:')}): print('    %-30s %s' % (kk[2:], fmt([w.get(kk, 0) for w in ws])))
block('ON-PHASE WINDOWS OUTSIDE THE TRACE: GPU from CB spans (between-CB idle only)', [w for w in rows if not w['trace']])
block('TRACE WINDOWS: GPU from MST (all idle)', TR)

print('\n== %sSyncWait (render thread %s)' % (tag, hex(rth) if rth else '-'))
es = [e for e in byk['e'] if e[2] == rth]; et = [e[0] for e in es]
wt0 = [w['t0'] for w in rows]
def in_rows(t):
    k = bisect.bisect_right(wt0, t) - 1; return k >= 0 and rows[k]['t0'] <= t < rows[k]['t1']
wt = []
for s0, s1, o in syncs:
    if o[2] != rth or not in_rows(s0): continue
    k = bisect.bisect_left(et, s0); e = es[k] if k < len(es) and es[k][0] <= s1 else None
    fence = o[3] or (e[3] if e else None); newest = e[4] if e else (o[4] & ((1 << 56) - 1))
    c = fence_cb.get(fence)
    wt.append({'kind': o[4] >> 56, 'age': newest - fence if fence else None, 'wait': ms(s1 - s0), 'replay_wait': ms(e[0] - s0) if e else None,
               'gpu_wait': ms(s1 - e[0]) if e else None, 'wake': ms(s1 - c['ge']) if c else None,
               'fence_cb_gpu_ms': ms(c['ge'] - c['gs']) if c else None, 'fence_cb_commit_to_gpu_end': ms(c['ge'] - c['tc']) if c else None,
               'gpu_work_after_fence_before_wake': ms(overlap(CBU, c['ge'], s1)) if c else None})
print('  kind counts %s; age (newest committed - waited, submissions) %s' % (dict(C.Counter(x['kind'] for x in wt)), dict(C.Counter(x['age'] for x in wt).most_common(6))))
for kk in ('wait', 'replay_wait', 'gpu_wait', 'wake', 'fence_cb_gpu_ms', 'fence_cb_commit_to_gpu_end', 'gpu_work_after_fence_before_wake'):
    print('  %-34s %s' % (kk, fmt([x[kk] for x in wt if x[kk] is not None])))
ws_end = sorted(s1 for s0, s1, o in syncs if o[2] == rth)
rel = []
for e0, s1 in parks:
    k = bisect.bisect_right(ws_end, s1) - 1
    if k >= 0 and s1 - ws_end[k] < 5e6: rel.append(ms(s1 - ws_end[k]))
print('  worker parks %d (%.2f per frame); park ms %s' % (len(parks), len(parks) / max(1, len(P)), fmt([ms(s1 - e0) for e0, s1 in parks])))
print('  park released after a SyncWait return: %s (%d of %d parks within 5 ms of one)' % (fmt(rel), len(rel), len(parks)))

print('\n== %sCRITICAL PATH (median ms after the previous present)' % tag)
tl = C.defaultdict(list)
for w in rows:
    t0, t1 = w['t0'], w['t1']
    for nm, iv in (('render thread submit', [x for x in subs if x[2][2] == rth]), ('present thread submit', [x for x in subs if x[2][2] == pth]), ('render SyncWait', [x for x in syncs if x[2][2] == rth])):
        z = [x for x in iv if t0 <= x[0] < t1]
        if z: tl[nm + ' first start'].append(ms(z[0][0] - t0)); tl[nm + ' last end'].append(ms(z[-1][1] - t0))
    z = [x for x in parks if t0 <= x[1] < t1]
    if z: tl['worker park start'].append(ms(z[-1][0] - t0)); tl['worker park end'].append(ms(z[-1][1] - t0))
    z = [x for x in rep if t0 <= x[0] < t1 and x[0] in park_R]
    if z: tl['first node after park: dur'].append(ms(z[0][1] - z[0][0]))
    z = [c for c in cbs if t0 <= c['tc'] < t1 and c['q'] == 0]
    if z: tl['first g_q4 commit'].append(ms(min(c['tc'] for c in z) - t0)); tl['last g_q4 commit'].append(ms(max(c['tc'] for c in z) - t0))
    gl = clip(MU if w['trace'] else CBU, t0, t1)
    if gl: tl['GPU first busy'].append(ms(gl[0][0] - t0)); tl['GPU last busy end'].append(ms(gl[-1][1] - t0))
for kk, v in sorted(tl.items(), key=lambda kv: S.median(kv[1])):
    print('  %-34s %8.3f  (p10 %7.3f p90 %7.3f)' % (kk, S.median(v), pct(v, .1), pct(v, .9)))

print('\n== %sMAIN PASS (%s) vs the window\'s last CPU-late commit (trace windows)' % (tag, mk))
sh = []; ma = []; mt = []; lcs = []
for w in TR:
    t0, t1 = w['t0'], w['t1']
    mm = clip(MAIN, t0, t1)
    if not mm: continue
    tot = sum(e - s for s, e in mm)
    lc = t0
    for c in cbs[bisect.bisect_left(cb_gs, t0 - 50e6):]:
        if c['gs'] >= t1: break
        if c['q'] != 0 or c['tc'] < t0: continue
        busy_before = clip(MU, c['gs'] - 5e6, c['gs'] - 20000)
        pe = busy_before[-1][1] if busy_before else c['gs'] - 5e6
        if c['tc'] > pe: lc = max(lc, c['tc'])
    aft = sum(max(0, e - max(s, lc)) for s, e in mm)
    mt.append(ms(tot)); ma.append(ms(aft)); sh.append(aft / tot); lcs.append(ms(lc - t0))
print('  last CPU-late commit (ms after present) %s' % fmt(lcs))
print('  main GPU ms/f          %s' % fmt(mt))
print('  main ms after it       %s' % fmt(ma))
print('  share after            %s' % fmt(sh))
with open(os.path.join(R, 'pace_frames.tsv'), 'w') as f:
    cols = ['f', 'trace', 'frame', 'sub', 'rep', 'sync', 'busy', 'idle', 'cb_idle', 'i_sum', 'main'] + sorted({kk for w in rows for kk in w if kk.startswith('i:')}) + ['@frame_ms', '@sync_ms', '@sub_wall_ms']
    f.write('\t'.join(cols) + '\n')
    for w in rows: f.write('\t'.join(('%.4f' % w[c]) if isinstance(w.get(c), float) else str(w.get(c, '')) for c in cols) + '\n')
on = [fr[f]['@sub_wall_ms'] for f in fr if '@sub_wall_ms' in fr[f] and f >= AB and (f // AB) % 2 == 1 and EDGE < f % AB < AB - EDGE]
offp = [fr[f]['@sub_wall_ms'] for f in fr if '@sub_wall_ms' in fr[f] and f >= 2 * AB and (f // AB) % 2 == 0 and EDGE < f % AB < AB - EDGE]
if on and offp: print('\npacelog cost (in-run, off phases from f%d): @sub_wall on %.3f off %.3f (diff %.3f; limit 0.1)' % (2 * AB, S.median(on), S.median(offp), S.median(on) - S.median(offp)))
