#!/usr/bin/env python3
"""hotbands.py <run dir>... [--from 1500] [--tsv out.tsv]   (2026-11-10)
The hot-state table: every 300-frame window of the runs, binned by the submit thread's CPU clock (~1.7 / 2.0 / 2.3 / >= 2.5 GHz), with frame time, GPU span, the
submit thread's CPU time, cycles and instructions a frame, and paging (swap-ins and swap-outs a second from the run's vmstat.tsv, sampled every second) in the window,
so low-clock windows can be told apart from paging windows. Fits frame, span and submit CPU against 1 / clock.
A window's wall-clock span comes from frames.tsv (@t_s, exact) when the run has one, else from the cumulative frame time p50 x 300 from the run's first vmstat sample
(about the host's start)."""
import argparse, collections as C, datetime as D, math, os, re, statistics as st

TM = re.compile(r'timing up to frame (\d+): frame time p50 ([\d.]+) .*?NVN submit\+present p50 ([\d.]+) .*?GPU p50 ([\d.]+)')
TD = re.compile(r'translation detail up to frame (\d+): submit per frame ([\d.]+) M cycles \(([\d.]+) cycles per instruction\), CPU ([\d.]+) ms of which kernel ([\d.]+) ms, wall clock ([\d.]+) ms; mean clock ([\d.]+) GHz')

def vm(run):
    p = os.path.join(run, 'vmstat.tsv'); rows = []
    if not os.path.exists(p): return rows
    for l in open(p).read().split('\n')[1:]:
        q = l.split('\t')
        if len(q) >= 5 and q[1].isdigit():
            t = D.datetime.strptime(q[0], '%H:%M:%S'); rows.append((t.hour * 3600 + t.minute * 60 + t.second, int(q[3]), int(q[4])))
    for i in range(1, len(rows)):   # across midnight
        if rows[i][0] < rows[i - 1][0]: rows[i:] = [(t + 86400, a, b) for t, a, b in rows[i:]]
    return rows

def tsv_times(run):
    p = os.path.join(run, 'frames.tsv'); t = {}
    if os.path.exists(p):
        for l in open(p):
            q = l.rstrip('\n').split('\t')
            if len(q) == 3 and q[1] == '@t_s':
                try: t[int(q[0])] = float(q[2])
                except ValueError: pass
    return t

def windows(run, frm):
    L = open(os.path.join(run, 'game.log'), errors='replace').read()
    tm = {int(m[1]): [float(x) for x in m.groups()[1:]] for m in TM.finditer(L)}
    td = {int(m[1]): [float(x) for x in m.groups()[1:]] for m in TD.finditer(L)}
    v = vm(run); ft = tsv_times(run); out = []
    t0 = v[0][0] if v else None; cum = 0.0
    for f in sorted(tm):
        fr, sp, gpu = tm[f]; a = cum; cum += fr * 300 / 1000   # seconds, approximate
        if ft and f in ft and (f - 300) in ft: a, b = ft[f - 300], ft[f]; base = (v[0][0] if v else 0) - min(ft.values())
        else: b = cum; base = t0 or 0
        if f < frm or f not in td: continue
        cyc, cpi, cpu, kern, wall, clk = td[f]
        si = so = float('nan')
        if v:
            ws, we = base + a, base + b
            inw = [r for r in v if ws <= r[0] <= we]
            if len(inw) >= 2: dt = inw[-1][0] - inw[0][0] or 1; si = (inw[-1][1] - inw[0][1]) / dt; so = (inw[-1][2] - inw[0][2]) / dt
        out.append(dict(run=os.path.basename(run.rstrip('/')), f=f, clk=clk, frame=fr, subpres=sp, span=gpu, cpu=cpu, wall=wall, mcyc=cyc, minst=cyc / cpi if cpi else float('nan'), swapin=si, swapout=so))
    return out

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('runs', nargs='+'); ap.add_argument('--from', dest='frm', type=int, default=1500); ap.add_argument('--tsv')
    a = ap.parse_args(); rows = [w for r in a.runs for w in windows(r, a.frm)]
    if not rows: raise SystemExit('no windows')
    print(f'{len(rows)} windows from {len(a.runs)} runs, frame >= {a.frm}; submit clock {min(r["clk"] for r in rows):.2f}-{max(r["clk"] for r in rows):.2f} GHz')
    print('| clock band | windows | frame p50 | GPU span | frame - span | submit CPU | submit Mcycles | submit Minstr | swap-ins /s | swap-outs /s | windows paging |')
    print('|---|---|---|---|---|---|---|---|---|---|---|')
    def md(b, k):
        v = [r[k] for r in b if r[k] == r[k]]; return st.median(v) if v else float('nan')
    for lo, hi, lab in [(0, 1.85, '~1.7'), (1.85, 2.15, '~2.0'), (2.15, 2.5, '~2.3'), (2.5, 9, '>= 2.5')]:
        b = [r for r in rows if lo <= r['clk'] < hi]
        if not b: continue
        pg = sum(1 for r in b if r['swapin'] == r['swapin'] and r['swapin'] > 50)
        print(f"| {lab} GHz ({md(b, 'clk'):.2f}) | {len(b)} | {md(b, 'frame'):.1f} | {md(b, 'span'):.1f} | {st.median(r['frame'] - r['span'] for r in b):.1f} | {md(b, 'cpu'):.1f} | {md(b, 'mcyc'):.1f} | {md(b, 'minst'):.1f} | {md(b, 'swapin'):.0f} | {md(b, 'swapout'):.0f} | {pg} of {len(b)} |")
    xs = [1 / r['clk'] for r in rows]
    for k in ('frame', 'span', 'cpu'):
        ys = [r[k] for r in rows]; mx, my = st.mean(xs), st.mean(ys); sxx = sum((x - mx) ** 2 for x in xs); syy = sum((y - my) ** 2 for y in ys)
        if sxx and syy:
            sxy = sum((x - mx) * (y - my) for x, y in zip(xs, ys)); bb = sxy / sxx; aa = my - bb * mx
            print(f'{k} = {aa:.1f} + {bb:.1f} / clk  (r {sxy / math.sqrt(sxx * syy):.2f}): {aa + bb / 3:.1f} ms at 3.0 GHz, {aa + bb / 2:.1f} at 2.0, {aa + bb / 1.7:.1f} at 1.7')
    sw = [r for r in rows if r['swapin'] == r['swapin']]
    if len(sw) > 5:
        lowc = [r['swapin'] for r in sw if r['clk'] < 2.15]; hic = [r['swapin'] for r in sw if r['clk'] >= 2.5]
        if lowc and hic: print(f'swap-ins a second: median {st.median(lowc):.0f} in windows below 2.15 GHz, {st.median(hic):.0f} at >= 2.5 GHz ("windows paging": > 50 swap-ins a second)')
    if a.tsv:
        with open(a.tsv, 'w') as f:
            ks = list(rows[0]); f.write('\t'.join(ks) + '\n'); [f.write('\t'.join(str(r[k]) for k in ks) + '\n') for r in rows]

if __name__ == '__main__': main()
