"""T-301 (frame-capture) 4.3 item 3: what sits between a render pass's prior stamped end and its gpu_pre.

usage: python3 item3.py <run>   (reads <run>/cmdlog.tsv; prints <= ~60 lines)
Per main-CB encoder (enc_begin rows, record order): kind, eid, commit serial (via cb_done g<gen>), stamp state
(ok / missing: no gpu_enc or t==1 / fence==0 / stale: e < b), host flag (rkey ';host'), records (rkey n<N>).
For each render pass with a gpu_pre: class ok (pre <= b) / gt_b (b < pre <= e) / bad (pre > e) as split.py,
then counts the encoders before it in its CB that have no valid stamp (all prior, and after the last stamped one),
and the nearest valid GPU end on ANY serial at or before pre (other CBs, other queues).
"""
import sys, bisect, collections

run = sys.argv[1]
gen2ser = {}; enc = {}; order = []          # eid -> dict; order = [(gen, eid)] in record order
for ln in open(run + '/cmdlog.tsv'):
    if ln[0] == '#' or ln.startswith('t_ns'): continue
    p = ln.rstrip('\n').split('\t'); op = p[4]
    if op == 'enc_begin':
        a = int(p[9]); eid = a >> 8
        if eid == 0:
            order.append((int(p[6]), ('M', len(order)))); continue
        enc.setdefault(eid, {}).update(kind=chr(a & 255), gen=int(p[6]))
        order.append((int(p[6]), eid))
    elif op == 'cb_done':
        gen2ser[int(p[7][1:])] = int(p[6])
    elif op in ('gpu_enc', 'gpu_pre', 'gpu_mid', 'rkey'):
        a = int(p[9]) if p[9] not in ('', '-') else 0
        d = enc.setdefault(a >> 8, {}); t = int(p[0]); f = int(p[8])
        if op == 'gpu_enc': d.update(b=t, e=f, ser=int(p[6]))
        elif op == 'gpu_pre': d['pre'] = t if f and t > 1 else 0
        elif op == 'rkey':
            d['host'] = ';host' in p[7]
            try: d['nrec'] = int(p[7].split(';')[0][1:])
            except ValueError: d['nrec'] = -1

def state(d):
    if 'b' not in d: return 'norow'
    if d['b'] <= 1 or d['e'] == 0: return 'nostamp'
    if d['e'] < d['b']: return 'stale'
    return 'ok'

# group by commit serial in record order (gen -> serial); M (eid 0) encoders keep their gen
byser = collections.defaultdict(list); unmapped = 0
for gen, eid in order:
    s = gen2ser.get(gen)
    if s is None: unmapped += 1; continue
    byser[s].append(eid)
ends = sorted((d['e'], eid) for eid, d in enc.items() if state(d) == 'ok')
endt = [x[0] for x in ends]

C = collections.Counter(); D = collections.defaultdict(list); X = collections.Counter()
for s, l in byser.items():
    runmax = 0; last_ok = -1
    for i, eid in enumerate(l):
        d = enc.get(eid, {'kind': 'M'}) if not isinstance(eid, tuple) else {'kind': 'M'}
        st = state(d) if not isinstance(eid, tuple) else 'mfx'
        if d.get('kind') == 'R' and st in ('ok', 'stale') and d.get('pre'):
            pre, b, e = d['pre'], d['b'], d['e']
            cls = 'stale' if st == 'stale' else 'bad' if pre > e else 'gt_b' if pre > b else 'ok'
            if i == 0: cls += '_first'
            C[cls] += 1
            prior = l[:i]
            un = [x for x in prior if isinstance(x, tuple) or state(enc.get(x, {})) != 'ok']
            gap = [x for x in l[last_ok + 1:i]]
            C[(cls, 'any_unstamped_prior', bool(un))] += 1
            C[(cls, 'unstamped_since_last_ok', len(gap))] += 1 if len(gap) < 3 else 0
            if len(gap) >= 3: C[(cls, 'unstamped_since_last_ok', '3+')] += 1
            for x in gap:
                k = 'mfx' if isinstance(x, tuple) else '%s:%s%s' % (state(enc.get(x, {})), enc.get(x, {}).get('kind', '?'),
                                                                     ':host' if enc.get(x, {}).get('host') else '')
                X[(cls, k)] += 1
            if i and runmax: D[cls + ' pre-prior_e(CB)'].append((pre - runmax) / 1e3)
            j = bisect.bisect_right(endt, pre) - 1           # nearest valid end on any serial, at or before pre
            while j >= 0 and ends[j][1] == eid: j -= 1
            if j >= 0:
                o = enc[ends[j][1]]
                D[cls + ' pre-nearest_e(any)'].append((pre - ends[j][0]) / 1e3)
                C[(cls, 'nearest_end_is', 'same_ser' if o['ser'] == s else 'other_ser')] += 1
            # time from the last stamped end in this CB to pre: how much of it is covered by other serials' busy spans
            if i and runmax and cls.startswith('bad'):
                lo, hi = runmax, pre; cov = []
                k = bisect.bisect_right(endt, lo)
                for t_e, oe in ends[k:]:
                    o = enc[oe]
                    if o['b'] >= hi: continue
                    if o['ser'] != s: cov.append((max(lo, o['b']), min(hi, t_e)))
                    if t_e > hi + 5_000_000: break
                cov.sort(); tot = 0; cur = lo
                for a, z in cov:
                    if z > cur: tot += z - max(a, cur); cur = max(cur, z)
                D['bad gap covered by other serials (frac)'].append(tot / (hi - lo) if hi > lo else 0)
        if st == 'ok':
            last_ok = i
            if d['e'] > runmax: runmax = d['e']

print('run', run, 'encoders', len(enc), 'unmapped gens', unmapped, 'serials', len(byser))
print('stamp states (all eids):', collections.Counter(state(d) for d in enc.values() if 'kind' in d))
for k in sorted(C, key=str): print(k, C[k], sep='\t')
print('-- unstamped encoders between the last stamped encoder and the pass (class, state:kind) --')
for k, v in sorted(X.items(), key=str): print(k, v, sep='\t')
for k, v in sorted(D.items()):
    v.sort(); q = lambda f: v[int(f * (len(v) - 1))]
    print(k, len(v), 'p10 %.2f p50 %.2f p90 %.2f' % (q(.1), q(.5), q(.9)))

# part 2: for bad passes (with a prior), what the late pre lines up with inside its own CB
P = collections.defaultdict(list); Q = collections.Counter()
for s, l in byser.items():
    E2 = [(i, x, enc[x]) for i, x in enumerate(l) if not isinstance(x, tuple) and state(enc.get(x, {})) == 'ok']
    for k, (i, x, d) in enumerate(E2):
        if d['kind'] != 'R' or not d.get('pre') or i == 0: continue
        pre = d['pre']
        if pre <= d['e']: continue
        later = [o for (j, y, o) in E2 if j > i]
        nb = sum(1 for o in later if o['e'] <= pre)
        Q[('bad: later encoders in CB ended before pre', min(nb, 5))] += 1
        ce = max([o['e'] for (j, y, o) in E2 if o['e'] <= pre] or [0])
        P['bad pre - max end<=pre in CB (us)'].append((pre - ce) / 1e3)
        lp = [o['pre'] for o in later if o.get('pre')]
        if lp: P['bad next later pre - pre (us)'].append((lp[0] - pre) / 1e3)
        lb = [o['b'] for o in later if o['b'] >= pre]
        if lb: P['bad next later b after pre - pre (us)'].append((min(lb) - pre) / 1e3)
        Q[('bad: pass kind of next encoder', later[0]['kind'] if later else '$')] += 1
print('== part 2 ==')
for k in sorted(Q, key=str): print(k, Q[k], sep='\t')
for k, v in sorted(P.items()):
    v.sort(); q = lambda f: v[int(f * (len(v) - 1))]
    print(k, len(v), 'p10 %.2f p50 %.2f p90 %.2f' % (q(.1), q(.5), q(.9)))
