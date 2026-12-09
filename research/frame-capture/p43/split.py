import sys, collections
run = sys.argv[1]; E = collections.defaultdict(dict)
for ln in open(run + '/cmdlog.tsv'):
    if ln[0] == '#' or ln.startswith('t_ns'): continue
    p = ln.rstrip('\n').split('\t'); op = p[4]
    if op not in ('gpu_enc', 'gpu_pre', 'gpu_mid'): continue
    t = int(p[0]); cb = int(p[6]); fence = int(p[8]); arg = int(p[9]) if p[9] not in ('', '-') else 0
    d = E[arg >> 8]
    if op == 'gpu_enc': d.update(kind=chr(arg & 255), b=t, e=fence, ser=cb)
    elif op == 'gpu_pre': d['pre'] = t if fence and t > 1 else 0
    else: d['mid'] = t if fence and t > 1 else 0
byser = collections.defaultdict(list)
for e in sorted(x for x in E if 'b' in E[x]): byser[E[e]['ser']].append(e)
C = collections.Counter(); D = collections.defaultdict(list)
for s, l in byser.items():
    runmax = 0
    for i, e in enumerate(l):
        d = E[e]
        if d['kind'] == 'R' and d.get('pre'):
            p, b, en = d['pre'], d['b'], d['e']
            cls = 'bad' if p > en else 'gt_b' if p > b else 'ok'
            pk = E[l[i-1]]['kind'] if i else '^'
            pos = 'first' if i == 0 else 'last' if i == len(l)-1 else 'mid'
            C[(cls, 'prev', pk)] += 1; C[(cls, 'pos', pos)] += 1
            if i and runmax:
                D[cls + '_pre-maxprior_e'].append((p - runmax)/1e3)
                C[(cls, 'b<maxprior_e', b < runmax)] += 1
            D[cls + '_pre-b'].append((p - b)/1e3)
            D[cls + '_dur'].append((en - b)/1e3)
        if d.get('e', 0) > runmax: runmax = d['e']
for k in sorted(C): print(*k, C[k], sep='\t')
for k, v in sorted(D.items()):
    v.sort(); q = lambda f: v[int(f*(len(v)-1))]
    print(k, len(v), 'p10 %.1f p50 %.1f p90 %.1f us' % (q(.1), q(.5), q(.9)))
