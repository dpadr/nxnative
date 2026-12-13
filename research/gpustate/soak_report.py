#!/usr/bin/env python3
"""soak_report.py <soak run folder>: the hot steady state, minute by minute.
Per minute of the run (from @t_s in frames.tsv): frames, frame p50 / p95 / p99 / max, frames over 33.3 ms and over 16.7 ms, GPU (@gpu_ms) p50, CPU of the process a
frame (@proc_cpu_ms, the heat the CPU makes), the submit thread's clock (game.log 'mean clock'), the thermal level (therm.tsv); then the traces' GPU busy and perf state."""
import sys, os, re, glob, subprocess, collections as C, statistics as st
d = sys.argv[1]; here = os.path.dirname(os.path.abspath(__file__))
def pct(v, p):
    v = sorted(v); return v[min(len(v) - 1, int(p / 100 * len(v)))] if v else float('nan')
fr = C.defaultdict(dict)
with open(os.path.join(d, 'frames.tsv')) as f:
    for l in f:
        p = l.rstrip('\n').split('\t')
        if len(p) == 3 and p[1].startswith('@'):
            try: fr[int(p[0])][p[1]] = float(p[2])
            except ValueError: pass
t0 = min((r['@t_s'] for r in fr.values() if '@t_s' in r), default=0)
bym = C.defaultdict(list)
for n, r in sorted(fr.items()):
    if '@t_s' in r and '@frame_ms' in r: r['n'] = n; bym[int((r['@t_s'] - t0) // 60)].append(r)
clk = {}; cyc = {}
L = open(os.path.join(d, 'game.log'), errors='replace').read()
for m in re.finditer(r'translation detail up to frame (\d+):.*?mean clock ([\d.]+) GHz', L): clk[int(m[1])] = float(m[2])
for m in re.finditer(r'translation detail up to frame (\d+): submit per frame ([\d.]+) M cycles', L): cyc[int(m[1])] = float(m[2])
vm = []   # (seconds of day, swapins) from vmstat.tsv
try:
    for l in open(os.path.join(d, 'vmstat.tsv')).read().split('\n')[1:]:
        q = l.split('\t')
        if len(q) >= 5 and q[3].isdigit(): h, mi, se = map(int, q[0].split(':')); vm.append((h * 3600 + mi * 60 + se, int(q[3])))
except Exception: pass
th = []
if os.path.exists(os.path.join(d, 'therm.tsv')):
    for l in open(os.path.join(d, 'therm.tsv')).read().split('\n')[1:]:
        p = l.split('\t')
        if len(p) == 2 and p[1]: th.append((int(p[0]), int(p[1])))
tmax = th[-1][0] if th else 0; tlen = max(bym) + 1 if bym else 0
_pt = os.path.join(d, 'power.tsv')
if os.path.exists(_pt) and '\tbattery\t' in open(_pt).read(): print('<< ON BATTERY: this soak ran (partly) on battery; thermal and power behaviour differ from AC')
print(f'soak {os.path.basename(d.rstrip("/"))}: {len(fr)} frames over {tlen} min (frame times: wall clock, presented)')
print('min\tframes\tp50\tp95\tp99\tmax\t>33.3\t>16.7\tgpu_p50\tcpu_ms\tclock_GHz\tsubmit_Mcyc\tswapin_per_s\ttherm')
for m in range(tlen):
    rs = bym.get(m, [])
    if not rs: continue
    ft = [r['@frame_ms'] for r in rs]; g = [r['@gpu_ms'] for r in rs if '@gpu_ms' in r]; c = [r['@proc_cpu_ms'] for r in rs if r.get('@proc_cpu_ms', -1) >= 0]
    fs = [r['n'] for r in rs]
    ck = [v for k, v in clk.items() if min(fs) <= k <= max(fs)]
    cyk = [v for k, v in cyc.items() if min(fs) <= k <= max(fs)]
    sw = float('nan')
    if vm:   # minute m of the run: the vmstat samples m*60 .. (m+1)*60 s after the first one (the sampler starts with the game, about at the first frame)
        v0 = vm[0][0]; inm = [x for x in vm if m * 60 <= x[0] - v0 < (m + 1) * 60]
        if len(inm) >= 2: sw = (inm[-1][1] - inm[0][1]) / max(1, inm[-1][0] - inm[0][0])
    tl = [lv for t, lv in th if m * 60 <= t - th[0][0] < (m + 1) * 60]
    print(f'{m}\t{len(rs)}\t{pct(ft,50):.2f}\t{pct(ft,95):.2f}\t{pct(ft,99):.2f}\t{max(ft):.1f}\t{sum(x > 33.4 for x in ft)}\t{sum(x > 16.8 for x in ft)}\t'
          f'{pct(g,50) if g else float("nan"):.2f}\t{st.median(c) if c else float("nan"):.2f}\t{st.median(ck) if ck else float("nan"):.2f}\t{st.median(cyk) if cyk else float("nan"):.1f}\t{sw:.0f}\t{max(tl) if tl else "?"}')
for tr in sorted(glob.glob(os.path.join(d, 'trace_*.trace'))):
    b = subprocess.run([sys.executable, os.path.join(here, 'gpubusy.py'), tr], capture_output=True, text=True).stdout.strip()
    print(f'{os.path.basename(tr)}: {b}')
