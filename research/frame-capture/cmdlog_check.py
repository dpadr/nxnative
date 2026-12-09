#!/usr/bin/env python3
"""cmdlog_check.py <run dir> <start frame> <frames> (T-292, author 12-04): window frame times from frames.tsv, GPU clock / power zone / die temp
of the run, and when cmdlog.tsv exists: rows per op, commit->done join, SyncWait total vs frames.tsv @sync_ms. Prints one 'ROW' line for A/B tables."""
import sys, os, collections, statistics
d, f0, nf = sys.argv[1], int(sys.argv[2]), int(sys.argv[3]); f1 = f0 + nf
ft, sync = [], {}
with open(os.path.join(d, 'frames.tsv')) as fh:
    for ln in fh:
        p = ln.rstrip('\n').split('\t')
        if len(p) < 3 or not p[0].isdigit(): continue
        fr = int(p[0])
        if f0 <= fr < f1:
            if p[1] == '@frame_ms': ft.append(float(p[2]))
            elif p[1] == '@sync_ms': sync[fr] = float(p[2])
def pct(a, q): a = sorted(a); return a[min(len(a) - 1, int(q * len(a)))] if a else float('nan')
p50, p95 = pct(ft, .5), pct(ft, .95)
def tsv(name):
    try:
        with open(os.path.join(d, name)) as fh: h = fh.readline().rstrip('\n').split('\t'); return [dict(zip(h, l.rstrip('\n').split('\t'))) for l in fh]
    except OSError: return []
g = [r for r in tsv('gpustate.tsv') if float(r.get('active') or 0) > 0.2]
mhz = statistics.mean(float(r['mhz']) for r in g) if g else float('nan')
th = tsv('thermlog.tsv'); hot = [r for r in th if r.get('pwrctrl') != 'IDLE_OFF'] or th
pz = 100 * sum(r.get('pwrctrl') == 'PWR_ZONE' for r in hot) / len(hot) if hot else float('nan')
tdie = statistics.mean(float(r['tdie_max']) for r in hot) if hot else float('nan')
print(f"window f{f0}-{f1-1}: {len(ft)} frames, frame p50 {p50:.2f} ms p95 {p95:.2f} ms, @sync_ms total {sum(sync.values()):.1f} ms; GPU {mhz:.0f} MHz (active>0.2), PWR_ZONE {pz:.0f} %, die {tdie:.1f} C")
cl = os.path.join(d, 'cmdlog.tsv'); rows = 0
if os.path.exists(cl):
    ops = collections.Counter(); commits = {}; done = {}; sb = {}; sw = 0; sw_n = 0; fr_seen = set(); threads = set(); hdr = []
    with open(cl) as fh:
        for ln in fh:
            if ln.startswith('#'): hdr.append(ln.strip()); continue
            p = ln.rstrip('\n').split('\t')
            if p[0] == 't_ns': continue
            rows += 1; t, tid, thn, fr, op, q, cb, enc, fence, arg = p; ops[op] += 1; fr_seen.add(int(fr)); threads.add(thn)
            if op == 'commit': commits[cb] = int(t)
            elif op == 'done' and cb != '0': done[cb] = (int(arg), int(fence))
            elif op == 'syncwait_b' and arg != '0': sb[tid] = (int(t), int(fr))
            elif op == 'syncwait_e' and tid in sb:
                t0, fb = sb.pop(tid)
                if f0 <= fb < f1: sw += int(t) - t0; sw_n += 1
    j = [c for c in commits if c in done]; lat = sorted((done[c][0] - commits[c]) / 1e6 for c in j)
    print('\n'.join(hdr[:2]))
    print(f"cmdlog: {rows} rows, frames {min(fr_seen) if fr_seen else '-'}-{max(fr_seen) if fr_seen else '-'}, threads: {', '.join(sorted(threads))}")
    print('ops: ' + ', '.join(f'{k} {v}' for k, v in sorted(ops.items())))
    print(f"commit->done join: {len(j)}/{len(commits)} commits have a done row; commit->GPU start p50 {pct(lat,.5):.2f} ms p90 {pct(lat,.9):.2f} ms")
    st = sum(sync.values()); print(f"SyncWait: cmdlog {sw/1e6:.1f} ms in {sw_n} waits vs frames.tsv @sync_ms {st:.1f} ms ({100*(sw/1e6-st)/st if st else float('nan'):+.1f} %)")
else: print('cmdlog: none')
print(f"ROW\t{os.path.basename(d)}\t{len(ft)}\t{p50:.3f}\t{p95:.3f}\t{mhz:.0f}\t{pz:.0f}\t{tdie:.1f}\t{rows}")
