"""Summarize historical guest-file scans without reading guest data."""
from pathlib import Path
import re
import sys
from statistics import median

snapshot = re.compile(r'memory up to frame (\d+): resident (\d+) MB, GPU allocated (\d+) MB')
scan = re.compile(r'(heap|alias|stack|other) (\d+) \((\d+)\)')

def rows(path):
    last = None
    with Path(path).open(errors='replace') as f:
        for line in f:
            event = snapshot.search(line)
            if event:
                last = tuple(map(int,event.groups()))
            if 'guest file scan: dirty MB' not in line:
                continue
            parts = {name:(int(d),int(z)) for name,d,z in scan.findall(line)}
            if len(parts)!=4 or not last or any(z>d for d,z in parts.values()):
                raise ValueError('incomplete scan or missing preceding GPU snapshot')
            dirty = sum(d for d,z in parts.values())
            zero = sum(z for d,z in parts.values())
            yield (*last,*parts['heap'],dirty,zero,dirty-zero,round(100*zero/dirty,2))

if __name__=='__main__':
    data = list(rows(sys.argv[1]))
    if len(data)!=12:
        raise ValueError('expected the 12 T-163 scans')
    print('previous_frame reported_resident metal_alloc heap_dirty heap_zero dirty zero remainder zero_pct')
    for row in data:
        print(*row)
    print('median_scans_2_to_11',*(median(col) for col in zip(*data[1:-1])))
