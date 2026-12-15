"""Run from the OoT work root. Outputs aggregate statistics only."""
import csv
import hashlib
import re
import sys
from collections import Counter
from pathlib import Path

pins = {
    '510c344f': ('b830c049246e29e806f1594bf301e0706eac6cb78a5c55b2f20111c802e9e507',
                 'bcc74f394378d155ea050a9a3d34e31d2563e448f33103aeae837172353bb6d7'),
    '5ad65c0e': ('72b74a08ba00e22f5809f3992e828f119bcbb615a4ffcedc5362f8c132d3f1fb',
                 '95cd25d78abefac53b17b97a03fe2091b29a02e7e3bc966b218859b80139fb15'),
}


def sites(key, arm, digest):
    data = (Path('t350/fsb/lib') / key / (arm + '.metal')).read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        raise ValueError('unexpected shader source')
    loops = 0
    calls = []
    for i, line in enumerate(data.decode().splitlines(), 1):
        if line.strip() == 'do':
            loops += 1
        if line.strip().startswith('} while'):
            loops -= 1
        if re.search(r'spvDescriptorSet0\.(cp_s3|fp_s2)\)', line):
            if loops:
                raise ValueError('lookup inside loop')
            calls.append((i, line.split()[3].split('(')[0]))
    print(key, arm, len(calls), 'outside loops', dict(Counter(x for _, x in calls)))
    if key == '5ad65c0e' and arm == 'main':
        for lo, hi in [(1505, 3065), (3066, 4291)]:
            group = Counter(x for i, x in calls if lo < i < hi)
            assert group == Counter(_130=32, _131=19, dmsh_raw_base=2)
            print(' branch', lo, hi, dict(group))


def misses(addrs, size):
    cache = []
    count = 0
    for addr in addrs:
        row = addr // size
        if row not in cache:
            count += 1
            cache = [row] + cache[:1]
    return count


def sweep():
    # Enumerate all 16-byte aligned record starts modulo a row.
    # The dependent word can be any offset 32 + 4*(value & 65535).
    # Partition the 65536 possibilities by row, with exact multiplicity.
    for size in [4096, 16384, 65536, 524288]:
        hist = Counter()
        for start in range(0, size, 16):
            base = start - 2080
            end = base + 32 + 4 * 65536
            addr = base + 32
            while addr < end:
                stop = min(end, (addr // size + 1) * size)
                n = misses([start+48, addr, start+32, start+16, start], size)
                hist[n] += (stop-addr)//4
                addr = stop
        total = sum(hist.values())
        assert total == size//16 * 65536
        print('row KiB', size//1024, 'miss %', {k: round(100*v/total, 4)
                                                 for k,v in sorted(hist.items())},
              'mean hits/5', round(5-sum(k*v for k,v in hist.items())/total, 4))


def timing(folder):
    frames = set()
    times = {}
    with (folder/'counters_pass.tsv').open() as f:
        for r in csv.DictReader(f, delimiter='\t'):
            frames.add(r['frame'])
            if r['prog'] not in ('c510c344f', 'v-/f5ad65c0e'):
                continue
            stage = r['stage']
            a = times.setdefault(stage, [0, 0., 0., 0.])
            ms = float(r['ms'])
            a[0] += 1
            a[1] += ms
            for i, col in enumerate(['1_alu_limiter', '11_buffer_read_limiter'], 2):
                a[i] += ms * float(r[col])
    print(folder.name, len(frames), 'frames')
    for stage, (n, ms, alu, buf) in sorted(times.items()):
        print(stage, n, 'rows, ms/frame %.4f ALU %.2f buffer read %.2f' %
              (ms/len(frames), alu/ms, buf/ms))


if __name__ == '__main__':
    for key, hashes in pins.items():
        for arm, digest in zip(('main', 'b3'), hashes):
            sites(key, arm, digest)
    sweep()
    for name in sys.argv[1:] or ['runs/t301-42-kk', 'runs/t301e-cnt-kk-a', 'runs/t301e-cnt-kk-b']:
        timing(Path(name))
