"""Analyze complete order-balanced runs only."""
import math
import sys
from pathlib import Path
from statistics import median

def read(path):
    rows = {}
    for line in Path(path).read_text().splitlines():
        if line.startswith('#'):
            continue
        s, r, a, u = line.split()
        key = int(s), int(r), int(a)
        if key in rows or not math.isfinite(float(u)) or float(u) <= 0:
            raise ValueError(line)
        rows[key] = float(u)
    if set(rows) != {(s,r,a) for s in range(3) for r in range(18) for a in range(3)}:
        raise ValueError('incomplete run')
    return rows

def report(rows):
    for s, name in enumerate(('local','striped','random')):
        a, b, c = [[rows[s,r,j] for r in range(18)] for j in range(3)]
        ratios = [100*(2*y/(x+z)-1) for x,y,z in zip(a,b,c)]
        noise = [200*abs(x-z)/(x+z) for x,z in zip(a,c)]
        print(f'{name} medians us whole={median(a):.3f} segments={median(b):.3f} '
              f'repeat={median(c):.3f} paired={median(ratios):+.2f}% '
              f'absolute A/A={median(noise):.2f}% faster than both={sum(y<min(x,z) for x,y,z in zip(a,b,c))}/18')

if __name__ == '__main__':
    for path in sys.argv[1:]:
        report(read(path))
