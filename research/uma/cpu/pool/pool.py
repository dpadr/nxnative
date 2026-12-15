"""Offline T-298 pool sample attribution and T-301 interval counters."""
from collections import Counter
from pathlib import Path
import random
import re
import sys

UUID = "DDF446C8-F750-3876-8C75-C223654F24D1"
SITES = {6088: 'trans_filter', 6156: 'trans_add', 6404: 'patch_entry',
         3092: 'whole_entry', 6536: 'patch_take'}


def profile(folder):
    path = folder / (folder.name + '-sample.txt')
    with path.open() as f:
        if not any('+dmhost (' in line and '<' + UUID + '>' in line for line in f):
            raise ValueError('host mismatch, offsets unsafe')
        f.seek(0)
        total = int(next(line for line in f if 'NVN queue replay' in line).split()[0])
        stack, leaves = [], Counter()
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
                leaves[parent] -= n
            key = parent + ((m[3], int(m[4] or 0)),)
            leaves[key] += n
            stack.append((level, key))
    if min(leaves.values()) < 0 or sum(leaves.values()) != total:
        raise ValueError('unbalanced tree')
    sites, adds = Counter(), Counter()
    for trace, n in (+leaves).items():
        off = next((o for name, o in trace if name == 'pool_gpu'), None)
        if off is not None:
            sites[SITES.get(off, 'other')] += n
            if off == 6156:
                adds[trace[-1][0]] += n
    print(folder.name, 'replay', total, 'pool_gpu', sum(sites.values()))
    print(' ', ' '.join(f'{k}={sites[k]}' for k in [*SITES.values(), 'other']))
    print('  trans_add leaves', dict(sorted(adds.items())))


def intervals(folder):
    pattern = re.compile(r'pool tables up to frame (\d+), per frame: ([\d.]+) built whole .*? ([\d.]+) patched, ([\d.]+) kept; .*? ([\d.]+) over memory pool changes, ([\d.]+) over a new submission; .*?\), ([\d.]+) ms; buffers')
    with (folder / 'game.log').open(errors='replace') as f:
        rows = {int(m[1]): tuple(map(float, m.groups()[1:])) for line in f if (m := pattern.search(line))}
    if not {1800, 2100, 2400} <= rows.keys():
        raise ValueError('missing late interval')
    for frame in (2100, 2400):
        built, patch, kept, pool, sub, take = rows[frame]
        print(f'{folder.name} end={frame} whole={built:.2f} patched={patch:.2f} kept={kept:.2f}'
              f' attempts={patch+kept:.2f} pool={pool:.2f} stale={sub:.2f} take_ms={take:.3f}')


def append_unique(dst, seen, items, cap):
    for i in items:
        if i < 0 or i in seen:
            continue
        if len(dst) == cap:
            return None
        seen.add(i)
        dst.append(i)
    return dst


def patch(old, known_unique, live, stale, additions, failed, cap, lazy):
    # None represents overflow. Treat liveness as fixed before pool_entry.
    if not lazy:
        if failed or (old is None and not stale):
            return old
        carried = [] if stale else [x for x in old if x in live]
        merged = list(dict.fromkeys(carried + additions))
        return merged if len(merged) <= cap else None
    if stale:
        old_live = []
    elif old is None:
        return old
    elif lazy and known_unique and all(i in live for i in old):
        # Original list can remain immutable through the whole patch.
        if not additions or failed:
            return old
        old_live = old
    else:
        old_live = [i for i in old if i in live]
    seen = set()
    next_list = append_unique([], seen, old_live, cap)
    if next_list is not None:
        next_list = append_unique(next_list, seen, additions, cap)
    return old if failed else next_list


def check():
    rng = random.Random(353)
    for i in range(20000):
        cap = rng.randrange(1, 33)
        known = rng.choice([True, False])
        old = rng.choices(range(40), k=rng.randrange(cap + 1))
        if known:
            old = list(dict.fromkeys(old))
        if rng.random() < 0.05:
            old = None
        live = {j for j in range(40) if rng.random() < .92}
        adds = [] if rng.random() < .5 else rng.choices(range(40), k=rng.randrange(40))
        args = old, known, live, rng.random() < .1, adds, rng.random() < .1, cap
        if patch(*args, True) != patch(*args, False):
            raise ValueError(args)
    old = list(range(8192))
    for extra in ([], [8189], [8192]):
        args = old, True, set(old), False, extra, False, 8192
        if patch(*args, True) != patch(*args, False):
            raise ValueError('boundary')
    if patch(old, True, set(old), False, [], False, 8192, True) is not old:
        raise ValueError('list was copied')
    print('List model passed 20000 seeded cases and 8192-ID boundary checks')


if __name__ == '__main__':
    runs = Path(sys.argv[1]) / 'runs'
    for loc in ('kk', 'ct'):
        profile(runs / ('t298prof-' + loc))
    for prefix in ('t298prof-', 't301-43-'):
        for loc in ('kk', 'ct'):
            intervals(runs / (prefix + loc))
    check()
