#!/usr/bin/env python3
"""mc_sum.py <run>...: frame times, GPU span and per-pass GPU time (gpuprof, gameplay frames) of route runs, and the passes whose median moved between the first run group and the second.
Groups: runs whose name has 'D' after 'mc' vs the rest (mcD1 mcD2 | mcC1 mcC2). Passes are keyed by their order in the frame and their size, attachments and draw count."""
import re, sys, statistics as st, collections, os
W = os.environ.get('AB_RUNS') or os.path.join(os.environ.get('AB_WORK', os.getcwd()), 'runs')   # runs folder (README)
TIMING = re.compile(r'timing up to frame (\d+): frame time p50 ([0-9.]+) / p95 ([0-9.]+).*?GPU p50 ([0-9.]+)')
FRAME = re.compile(r'\[gpuprof\] frame (\d+): render ([0-9.]+) ms, compute / copy ([0-9.]+) ms over (\d+) encoders \((\d+) render passes.*first start to last end ([0-9.]+) ms')
PASS = re.compile(r'\[gpuprof\] F(\d+)\s+(\d+)\s+([0-9.]+) us (render pass \d+ (\d+x\d+) colors (\d+) depth (\d+) loads \d+ draws (\d+)|compute / copy after pass \d+ .*dispatches (\d+))')
FIRST_GAME = 1300


def run(name):
    f = open(os.path.join(W, name, 'game.log'), errors='replace').read()
    t = [(int(m[1]), float(m[2]), float(m[3]), float(m[4])) for m in TIMING.finditer(f) if int(m[1]) >= FIRST_GAME]
    fr = [(int(m[1]), float(m[2]) + float(m[3]), float(m[6]), int(m[5])) for m in FRAME.finditer(f) if int(m[1]) >= FIRST_GAME and int(m[5]) > 20]
    good = {x[0] for x in fr}
    passes = collections.defaultdict(list)
    order = collections.Counter()
    for m in PASS.finditer(f):
        fno = int(m[1])
        if fno not in good: continue
        if m[5]: key = f'{m[5]} c{m[6]} d{m[7]} draws{m[8]}'
        else: key = f'compute dispatches{m[9]}'
        order[(fno, key)] += 1
        passes[(key, order[(fno, key)])].append(float(m[3]) / 1000)
    return {'timing': t, 'frames': fr, 'passes': passes, 'hangs': f.count('ErrorHang'), 'faults': f.count('ErrorPageFault'), 'red': f.count('[RED]'),
            'device': len(re.findall(r'task / mesh pipeline:.*from the device', f))}


def med(x): return st.median(x) if x else float('nan')


def main():
    names = sys.argv[1:]
    R = {n: run(n) for n in names}
    for n, r in R.items():
        t = r['timing']
        print(f"{n}: frame p50 {med([x[1] for x in t]):.1f} ms, p95 {med([x[2] for x in t]):.1f} (median over {len(t)} windows), log GPU p50 {med([x[3] for x in t]):.1f}; "
              f"gpuprof {len(r['frames'])} frames: busy {med([x[1] for x in r['frames']]):.1f} ms, span {med([x[2] for x in r['frames']]):.1f} ms; "
              f"hangs {r['hangs']} faults {r['faults']} red {r['red']} mesh pipelines from the device {r['device']}")
    a = [n for n in names if re.match(r'mcD', n)]; b = [n for n in names if n not in a and n != 'mcW']
    if not (a and b): return
    keys = set()
    for n in a + b: keys |= set(R[n]['passes'])
    rows = []
    for k in keys:
        da = [x for n in a for x in R[n]['passes'].get(k, [])]; db = [x for n in b for x in R[n]['passes'].get(k, [])]
        if len(da) < 4 or len(db) < 4: continue
        rows.append((med(db) - med(da), k, med(da), med(db), len(da), len(db)))
    rows.sort()
    print(f'\npasses whose median moved most ({"+".join(a)} -> {"+".join(b)}), ms:')
    for r in rows[:12]: print(f'  {r[1][0]} #{r[1][1]}: {r[2]:.2f} -> {r[3]:.2f} ({r[0]:+.2f}; n {r[4]}/{r[5]})')
    print('  ...')
    for r in rows[-6:]: print(f'  {r[1][0]} #{r[1][1]}: {r[2]:.2f} -> {r[3]:.2f} ({r[0]:+.2f}; n {r[4]}/{r[5]})')
    tot_a = sum(r[2] for r in rows); tot_b = sum(r[3] for r in rows)
    print(f'  sum of matched pass medians: {tot_a:.2f} -> {tot_b:.2f} ms')


if __name__ == '__main__': main()
