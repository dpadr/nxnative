"""Replay thread sample tree, T-298. Each leaf observation is counted once."""
from pathlib import Path
from collections import Counter
import re
import sys


def samples(path):
    with path.open() as f:
        for line in f:
            if 'NVN queue replay' in line:
                total = int(line.split()[0])
                break
        else:
            raise ValueError('missing NVN queue replay')
        stack = []
        out = Counter()
        for line in f:
            if not line.startswith('    +'):
                break
            m = re.match(r'^([+!|:\s]*)(\d+) (.*?)  \(in .*?\)(?: \+ (\d+))?', line)
            if not m:
                raise ValueError(line)
            level, n = len(m[1]), int(m[2])
            while stack and level <= stack[-1][0]:
                stack.pop()
            parent = stack[-1][1] if stack else ()
            if parent:
                out[parent] -= n
            key = parent + ((m[3], int(m[4] or 0)),)
            out[key] += n
            stack.append((level, key))
    if min(out.values()) < 0 or sum(out.values()) != total:
        raise ValueError('sample imbalance')
    return +out


def category(path):
    symbols = [sym for sym, _ in path]
    arg = next((i for i, s in enumerate(symbols) if s.startswith('encode_args')), None)
    if arg is None:
        if 'enc_r_args' in symbols:
            return 'outside / enc_r_args'
        if any(s in symbols for s in ('mtl_addr', 'mtl_gpu_addr', 'mtl_gpu_addr_len', 'ib_gpu_addr_miss')):
            return 'outside / named address path'
        return 'outside / remainder'
    inside = symbols[arg:]
    if 'pool_gpu' in inside:
        return 'args / texture or sampler pool'
    if 'ub_snap' in inside:
        if any(s in inside for s in ('gw_live', 'gw_set_live', 'hw_live', 'sbw_hits', 'pend_last')):
            return 'args / snapshot hazards'
        if inside[-1] in ('_platform_memmove', 'DYLD-STUB$$memcpy'):
            return 'args / snapshot copy helper'
        return 'args / snapshot remainder'
    if 'cb_gpu_addr_miss' in inside:
        return 'args / constant address miss'
    if 'mtl_gpu_addr_len' in inside:
        return 'args / address with length'
    if 'enc_r_args' in inside:
        return 'args / enc_r_args'
    if inside[-1].startswith('encode_args'):
        return 'args / self including inline'
    return 'args / other callees'


def analyze(root, loc):
    name = 't298prof-' + loc
    path = root / 'runs' / name / (name + '-sample.txt')
    with path.open() as f:
        if not any('+dmhost (' in line and '<DDF446C8-F750-3876-8C75-C223654F24D1>' in line for line in f):
            raise ValueError('unexpected host image')
    d = samples(path)
    counts = Counter()
    for stack, n in d.items():
        counts[category(stack)] += n
    total = sum(d.values())
    print(name, 'replay thread including waits', total)
    for k, n in sorted(counts.items()):
        print(f'{k:36} {n:4} {n/total:7.2%}')
    print('argument subtotal', sum(v for k,v in counts.items() if k.startswith('args /')))
    print()


if __name__ == '__main__':
    for loc in ('kk', 'ct'):
        analyze(Path(sys.argv[1]), loc)
