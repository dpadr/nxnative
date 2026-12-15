"""T-349 CPU baseline. Run from OoT work root, or pass its path as argv[1]."""
import collections
import csv
import math
from pathlib import Path
import re
import statistics
import sys

RUNS = (Path(sys.argv[1]) if len(sys.argv)>1 else Path.cwd()) / 'runs'
SETS = ['t301-pragmata-live','t301-cp2077-live','t301-43-kk','t301-43-ct']
PROBES = ('frame_ms sub_cpu_ms sub_wall_ms args_enc args_reuse args_patch '
          'wait_ms pq_wait_ms sync_ms draws upload_ms pso_new lib_new').split()
GAPS = 'window_ms g_idle_ms g_cpu_encode_ms g_commit_ms'.split()


def records(root, name):
    with (root/(name+'.tsv')).open() as f:
        yield from csv.DictReader((s for s in f if not s.startswith('#')), delimiter='\t')


def merged_ms(spans):
    # Concurrent or nested spans contribute once. This remains elapsed time.
    end = total = 0
    for lo, hi in sorted(spans):
        total += max(0,hi-max(lo,end))
        end = max(end,hi)
    return total/1e6


def capture(name):
    root = RUNS/name
    data = {}
    for r in records(root,'frames_attr'):
        f = int(r['frame'])
        if f in data:
            raise ValueError(f'duplicate frame {name} {f}')
        data[f] = {k:float(r[k]) for k in GAPS}
        data[f].update(encoders=0, dispatch_rows=0, spans=[], incomplete=0)
    for r in records(root,'frames'):
        f = int(r['frame'])
        if f not in data or not r['name'].startswith('@'):
            continue
        k = r['name'][1:]
        if k in PROBES:
            if k in data[f]:
                raise ValueError(f'duplicate probe {name} {f} {k}')
            data[f][k] = float(r['value'])
    for r in records(root,'passes'):
        frame = data[int(r['frame'])]
        frame['encoders'] += 1
        lo,hi = r['cpu_enc_b'],r['cpu_enc_e']
        if lo.isdigit() and hi.isdigit() and 0<int(lo)<=int(hi):
            frame['spans'].append((int(lo),int(hi)))
        else:
            frame['incomplete'] += 1
    for r in records(root,'dispatches'):
        data[int(r['frame'])]['dispatch_rows'] += 1
    for f,frame in data.items():
        if set(PROBES)-frame.keys():
            raise ValueError(f'probe gap {name} {f} {set(PROBES)-frame.keys()}')
        spans=frame.pop('spans')
        if spans and not frame['incomplete']:
            frame['encoder_union_ms'] = merged_ms(spans)
        frame['gap_seen_pct'] = 100 * (frame['g_cpu_encode_ms']>0)
    print(f'\n{name}  frames {min(data)}..{max(data)}  n={len(data)}')
    print('metric\tn\tmean\tmedian\tp95')
    for k in PROBES+['encoders','dispatch_rows','incomplete','encoder_union_ms']+GAPS+['gap_seen_pct']:
        v=sorted(row[k] for row in data.values() if k in row)
        if not v:
            continue
        print(f'{k}\t{len(v)}\t{statistics.mean(v):.4f}\t{statistics.median(v):.4f}\t{v[math.ceil(.95*len(v))-1]:.4f}')


def sample(name):
    # macOS sample call tree. Sum disjoint outermost matching subtrees.
    rows = []
    with (RUNS/name/(name+'-sample.txt')).open() as f:
        for line in f:
            if 'NVN queue replay' in line:
                total=int(line.split()[0])
                break
        else:
            raise ValueError('no replay thread')
        for line in f:
            if not line.startswith('    +'):
                break
            m = re.match(r'^([+!|:\s]*)(\d+) (.*?)  \(in',line)
            if not m:
                raise ValueError('unknown sample format')
            rows.append((len(m[1]),int(m[2]),m[3]))
    stack=[]
    counts=collections.Counter()
    for level,num,symbol in rows:
        while stack and level<=stack[-1][0]:
            stack.pop()
        parent=stack[-1][1] if stack else set()
        zones=set(parent)
        if symbol.startswith('encode_args'):
            zones.add('argument subtree')
        if symbol=='pool_gpu':
            zones.add('pool_gpu')
            if 'argument subtree' in parent:
                zones.add('pool_gpu under arguments')
        if symbol in ('mtl_exec','mtl_sub_commit','_pthread_cond_wait'):
            zones.add(symbol)
        for k in zones-parent:
            counts[k]+=num
        stack.append((level,zones))
    if rows[0][1]!=total or max(counts.values())>total:
        raise ValueError('bad sample tree')
    print(f'\n{name} replay samples n={total} (inclusive, nested)')
    for k,n in sorted(counts.items()):
        print(f'{k}\t{n}\t{100*n/total:.2f}%')


if __name__=='__main__':
    for name in SETS:
        capture(name)
    for loc in ('kk','ct'):
        sample('t298prof-'+loc)
