# T-301 (frame-capture) 4.3 item 3 (worker c9): per render pass with gpu_pre, unstamped encoders before it in its CB,
# and where pre lands among stamped encoders (any CB). Usage: item3_where.py <run>   (prints ~40 lines)
import sys, collections, bisect
run = sys.argv[1]; E = collections.defaultdict(dict)
for ln in open(run + '/cmdlog.tsv'):
    if ln[0] == '#' or ln.startswith('t_ns'): continue
    p = ln.rstrip('\n').split('\t'); op = p[4]
    if op not in ('gpu_enc', 'gpu_pre'): continue
    t = int(p[0]); cb = int(p[6]); fence = int(p[8]); arg = int(p[9]) if p[9] not in ('', '-') else 0
    d = E[arg >> 8]
    if op == 'gpu_enc': d.update(kind=chr(arg & 255), b=t, e=fence, ser=cb, lab=p[7])
    else: d['pre'] = t if fence and t > 1 else 0
def stamped(d): return d['b'] > 1 and d['e'] > d['b']
def nowork_or_host(d): l = d['lab']; return l.endswith(' d0') or ':c0d0' in l or 'd0u0c0' in l or l.startswith('H:')
byser = collections.defaultdict(list)
for e in sorted(x for x in E if 'b' in E[x]): byser[E[e]['ser']].append(e)
ends = sorted((E[x]['e'], x) for x in E if 'b' in E[x] and stamped(E[x])); ev = [x[0] for x in ends]
begs = sorted((E[x]['b'], x) for x in E if 'b' in E[x] and stamped(E[x])); bv = [x[0] for x in begs]
C = collections.Counter(); D = collections.defaultdict(list); N = collections.Counter()
for s, l in byser.items():
    runmax = 0; ri = -1
    for i, e in enumerate(l):
        d = E[e]
        if d['kind'] == 'R' and d.get('pre') and stamped(d) and i and runmax:
            p = d['pre']; cls = 'bad' if p > d['e'] else 'good'; N[cls] += 1
            C[(cls, 'any_unstamped_prior_in_cb', any(not stamped(E[x]) for x in l[:i]))] += 1
            C[(cls, 'unstamped_after_maxend_holder', any(not stamped(E[x]) for x in l[ri + 1:i]))] += 1
            C[(cls, 'eid_gap_in_prior', any(l[j + 1] - l[j] != 1 for j in range(i)))] += 1
            C[(cls, 'prev_nowork_or_host', nowork_or_host(E[l[i - 1]]))] += 1
            k = bisect.bisect_left(ev, p) - 1
            if k >= 0:
                ne, nx = ends[k]; o = E[nx]
                C[(cls, 'nearest_end_below_pre', 'self' if nx == e else 'same_cb_prior' if o['ser'] == s and nx < e
                   else 'same_cb_later' if o['ser'] == s else 'other_cb')] += 1
                D[cls + '_pre-nearest_any_end_us'].append((p - ne) / 1e3)
            D[cls + '_pre-maxprior_e_us'].append((p - runmax) / 1e3)
            lo = bisect.bisect_left(bv, p)
            D[cls + '_running_at_pre'].append(sum(1 for _, x in begs[max(0, lo - 400):lo] if E[x]['e'] > p))
            D[cls + '_later_same_cb_begun_before_pre'].append(sum(1 for x in l[i + 1:] if stamped(E[x]) and E[x]['b'] < p))
            if lo < len(begs): D[cls + '_nextbeg-pre_us'].append((begs[lo][0] - p) / 1e3)
            D[cls + '_cb_pos'].append(i)
        if stamped(d) and d['e'] > runmax: runmax = d['e']; ri = i
print('N', dict(N))
for k in sorted(C): print(*k, C[k], '%.1f %%' % (100 * C[k] / N[k[0]]), sep='\t')
for k, v in sorted(D.items()):
    v.sort(); q = lambda f: v[int(f * (len(v) - 1))]
    print(k, len(v), 'p10 %.1f p50 %.1f p90 %.1f' % (q(.1), q(.5), q(.9)))
