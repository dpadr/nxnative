#!/usr/bin/env python3
"""T-348: top-N pipelines from all_progs.tsv, joined to AGX stats.jsonl (8-hex capture key vs 16-hex stats key: prefix or suffix)."""
import csv, json, sys
allp, stats, out, n = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
S = {}
for L in open(stats):
    try:
        j = json.loads(L)
    except ValueError:
        continue
    if j.get('ok'):
        S.setdefault(j['key'], []).append(j)
def look(h, stage):
    hits = [j for k, js in S.items() if (k.startswith(h) or k.endswith(h)) for j in js if j['stage'] == stage]
    if not hits:
        return '-', '-', '-', '-'
    kv = hits[0]['kv']
    return hits[0]['key'], kv.get('instr', '-'), kv.get('regs', '-'), kv.get('spill', '-')
rows = list(csv.DictReader(open(allp), delimiter='\t'))[:n]
with open(out, 'w') as f:
    f.write('rank\tprogram\tstage\tshader_key8\tstats_key16\tms_f\tshare_pct\tcount_f\tpasses\tsolo_frac\tinstr\tregs\tspill\n')
    for i, r in enumerate(rows, 1):
        p = r['program']
        parts = [('cs', p[1:])] if p.startswith('c') else [('ps', x[1:]) if x[0] == 'f' else ('vs', x[1:]) for x in p.split('/')]
        for st, h in parts:
            k16, ins, rg, sp = look(h, st) if st != 'vs' else ('-', '-', '-', '-')
            f.write('\t'.join(map(str, [i, p, st, h, k16, r['ms_f'], r['share_pct'], r['count_f'], r['passes'], r['solo_frac'], ins, rg, sp])) + '\n')
print(open(out).read())
