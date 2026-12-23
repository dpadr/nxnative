"""Run from OoT work root. Per-frame Metal handles are not unique allocations."""
import csv,collections,statistics
from pathlib import Path
def records(path):
    with path.open() as f:
        yield from csv.DictReader((l for l in f if not l.startswith('#')),delimiter='\t')
for name in ['t301e-kk','t301e-ct','t301-pragmata-live','t301-cp2077-live']:
    frames=collections.defaultdict(set)
    for r in records(Path('runs')/name/'loadstore.tsv'):
        if r['tex'] in ('','-','0'):continue
        frames[r['frame']].add((r['tex'],r['fmt'],r['size']))
    sizes=collections.Counter(key[1:] for group in frames.values() for key in group)
    print(name,len(frames),'frames, median handle/format/size tuples',statistics.median(map(len,frames.values())))
    print('most frequent shapes',sizes.most_common(5))
for name in ['t350abk-kk-s3501-1-A','t301-43-ct','t349-prag-f4200']:
    rows=list(records(Path('runs')/name/'memstat.tsv'))
    warm=rows[-min(20,len(rows)):]
    print(name,len(warm),'final samples; median MiB', {k:statistics.median(float(r[k].split('/')[1] if k in ('guest','gpu') else r[k]) for r in warm) for k in ('phys_footprint','metal_alloc','guest','gpu')})
