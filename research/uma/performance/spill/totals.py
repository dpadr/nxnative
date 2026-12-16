"""Rebuild the P10 table from report.py's parsed standalone and paired rows."""
from collections import Counter
from report import info, load, stats

# Pair each vertex with its most frequent recorded fragment partner.
partners = {}
for row in load('pairs'):
    a, b, tag, stage, draws = row['id']
    if tag == 'stock':
        assert a not in partners
        partners[a] = (b, draws)
    if stage in ('both', 'vs'):
        stats[a, tag] = int(row['stages']['vs']['spill'])

totals = Counter()
for stage in ('vs', 'ps', 'cs'):
    keys = [k for k, item in info.items() if item['stage'] == stage]
    sums = Counter()
    for k in keys:
        if stage == 'vs':
            assert k in partners
        stock = stats[k, 'stock']
        direct = stats[k, 'direct'] if info[k]['p9'] else stock
        dense = stats[k, 'dense'] if info[k].get('dense') else stock
        sums.update(keys=1, stock=stock, selected=direct if info[k]['selected'] else stock,
                    all_direct=direct, dense=dense, spilling=int(stock > 0),
                    remaining=int(direct > 0))
        if stage == 'vs' and stock:
            b, draws = partners[k]
            print('vertex', k[:8], b[:8], draws, stock, direct, 'tested' if info[k]['p9'] else 'stock only')
            sums['spilling_pair_draws'] += draws
            if not direct:
                sums['cleared_pair_draws'] += draws
    totals.update(sums)
    print(stage, dict(sums))
print('total', dict(totals))
