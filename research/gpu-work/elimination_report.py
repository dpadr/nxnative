"""Report matched blocks from a stationary depth elimination experiment."""
from collections import defaultdict
import math
from pathlib import Path
import re
from statistics import median
import sys

from visibility_warnings import warnings

ARMS = '01100110'
METRICS = ('@gpu_ms', '@frame_ms', '@sub_cpu_ms')


def summarize(log, timings, shots):
    hits, values = {}, defaultdict(dict)
    for line in log:
        m = re.search(r'\[depth-ab\] (\d+) ([01]) (\d+) (\d+)', line)
        if m:
            f, arm, n, refs = map(int, m.groups())
            if f in hits or not 1680 <= f < 2640 or arm != int(ARMS[(f-1680)//120]):
                raise ValueError(f'invalid arm or duplicate frame {f}')
            hits[f] = (n, refs)
    for line in timings:
        fields = line.split()
        if len(fields) == 3 and fields[0].isdigit() and fields[1] in METRICS:
            values[int(fields[0])][fields[1]] = float(fields[2])
    blocks = []
    for i, arm in enumerate(ARMS):
        start = 1680 + 120*i
        frames = [f for f in range(start+10, start+115) if f in hits
                  and all(abs(f-s) > 5 for s in shots)
                  and all(math.isfinite(values[f].get(k, math.nan)) and values[f][k] > 0 for k in METRICS)]
        if len(frames) < 80 or median(hits[f][0] for f in frames) == 0:
            raise ValueError(f'insufficient measurements or matches in block {start}')
        blocks.append(dict(start=start, arm='skip' if arm == '1' else 'control',
                           frames=len(frames), matches=median(hits[f][0] for f in frames),
                           refs=median(hits[f][1] for f in frames),
                           **{k: median(values[f][k] for f in frames) for k in METRICS}))
    return blocks


if __name__ == '__main__':
    run = Path(sys.argv[1])
    with (run/'game.log').open(errors='replace') as log, (run/'frames.tsv').open() as timings:
        shots = [int(p.stem[1:]) for p in run.glob('f*.png') if p.stem[1:].isdigit()]
        blocks = summarize(log, timings, shots)
        log.seek(0)
        counts, issues = warnings(log, 1680)
    for b in blocks:
        print(b)
    for k in METRICS:
        deltas = [(blocks[i][k]-blocks[i+1][k]) * (1 if ARMS[i] == '0' else -1)
                  for i in range(0, 8, 2)]
        print(k, 'control minus skip ms', [round(x, 3) for x in deltas], 'median', round(median(deltas), 3))
    print('warnings', dict(counts))
    if issues:
        raise SystemExit(f'review warnings: {issues[:5]}')
