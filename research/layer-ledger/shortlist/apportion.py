#!/usr/bin/env python3
"""T-348: per-program GPU ms/frame from a T-301 live capture (passes.tsv gpu_b/gpu_e + progs.tsv).
A pass's GPU span is split across its programs by draw/dispatch count (exact for single-program passes)."""
import csv, collections, sys
run, out = sys.argv[1], sys.argv[2]
P = list(csv.DictReader(open(run + '/passes.tsv'), delimiter='\t'))
dur = {}
for r in P:
    try:
        dur[(r['frame'], r['eid'])] = (int(r['gpu_e']) - int(r['gpu_b'])) / 1e6
    except ValueError:
        pass
nf = len({k[0] for k in dur})
progs = collections.defaultdict(list)
for r in csv.DictReader(open(run + '/progs.tsv'), delimiter='\t'):
    progs[(r['frame'], r['eid'])].append((r['program'], int(r['count']), r['label'], r['kind']))
agg = collections.defaultdict(lambda: {'ms': 0.0, 'n': 0, 'pass': collections.Counter(), 'kind': set(), 'solo': 0, 'npass': 0})
for k, d in dur.items():
    pl = progs.get(k, [])
    tot = sum(c for _, c, _, _ in pl)
    for p, c, l, kd in pl:
        a = agg[p]
        a['ms'] += d * c / tot if tot else 0
        a['n'] += c
        a['pass'][l.split(':')[1] if ':' in l else l] += 1
        a['kind'].add(kd)
        a['npass'] += 1
        a['solo'] += len(pl) == 1
busy = sum(dur.values()) / nf
rows = sorted(agg.items(), key=lambda x: -x[1]['ms'])
with open(out, 'w') as f:
    f.write('program\tms_f\tshare_pct\tcount_f\tkind\tpasses\tsolo_frac\n')
    for p, a in rows:
        f.write('%s\t%.4f\t%.2f\t%.1f\t%s\t%s\t%.2f\n' % (p, a['ms'] / nf, 100 * a['ms'] / nf / busy, a['n'] / nf,
                ','.join(sorted(a['kind'])), ','.join(x for x, _ in a['pass'].most_common(4)), a['solo'] / a['npass']))
print('frames', nf, 'pass-span ms/f %.2f' % busy, 'programs', len(agg))
for p, a in rows[:22]:
    print(p, '%.3f' % (a['ms'] / nf), '%.1f' % (a['n'] / nf), sorted(a['kind']), [x for x, _ in a['pass'].most_common(3)], '%.2f' % (a['solo'] / a['npass']))
