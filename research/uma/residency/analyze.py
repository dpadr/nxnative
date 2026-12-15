"""Validate every stage and compare mapping residency to system-wide wired deltas."""
from collections import defaultdict
from pathlib import Path
from statistics import median
import sys

M = 1 << 20

def check(path):
    passes = []
    print(path, 'MiB. Wired deltas relative to wrapped, timings in ms.')
    print('mode first_res last_res final_set first_submit new_commit new_submit wire_first wire_last wire_removed')
    rows = {}
    wires = defaultdict(list)
    lines = Path(path).read_text().splitlines()
    samples = sum(line.startswith('# wired') for line in lines)
    assert samples in (0,120,200,360)
    current = None
    for line in lines:
        if line.startswith('# wired'):
            _, _, mode, step, n, compressed = line.split()
            assert mode == current
            wires[int(step)].append(int(n)*page/M)
        elif line.startswith('# pass'):
            mode = line.split()[-1]
            assert current == mode
            current = None
            passes.append(mode)
            assert len(rows)==23
            for phase in ['initial','wrapped']:
                assert rows[-1,phase][:2]==(64*page/M,0)
            assert rows[10,'removed'][1]==0
            for i in range(10):
                count = 8 if mode in ('whole','all') else min(8,max(1,i)) if mode=='grow' else 1
                for phase in ['commit','done']:
                    assert rows[i,phase][1]==64*count
            def ms(phase):
                return median(rows[i,phase][2] for i in range(2,9))
            vals = [rows[0,'done'][0], rows[8,'done'][0], rows[8,'done'][1],
                    rows[0,'done'][2], ms('commit'), ms('done')]
            if samples:
                assert set(wires)=={-1,0,8,10} and all(len(v)==samples//40 for v in wires.values())
                vals += [median(wires[i][-3:])-median(wires[-1][-3:]) for i in (0,8,10)]
            print(mode, *('%.4f'%v for v in vals))
            rows.clear()
            wires.clear()
        elif line.startswith('#'):
            assert current is None
            current = line.split()[-2]
            page = int(line.split('page=')[1])
        else:
            mode, step, phase, resident, footprint, allocated, ns, pressure = line.split()
            assert mode == current
            key = int(step),phase
            assert key not in rows and pressure=='1'
            rows[key] = int(resident)/M, int(allocated)/M, int(ns)/1e6
    expected = ['whole','all','grow','rotate']
    if 'release' in passes:
        expected.append('release')
    assert passes==expected+expected[::-1] and not rows and not wires and current is None

if __name__=='__main__':
    for path in sys.argv[1:]:
        check(path)
