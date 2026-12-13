#!/usr/bin/env python3
"""gpubusy_kat.py <run dir> [--trace <trace>] [--search 1.0] [--keep-active <tsv>]   (2026-11-10/11)
Known-answer test of the GPU busy probe (a host built with the DM_NVN_GPUPROF encoder probe): the same frames seen by the probe and by a Metal System Trace.
The run profiles frames with encoder lines (DM_NVN_GPUPROF=every:<n> without BRIEF, or a range <f1>-<f2>) while xctrace records the run's GPU state
(metal-gpu-state-intervals). Every profiled frame inside the trace is used, so the test does not depend on when xctrace's attach lands (it varied 0-8 s on 11-10/11).
- probe: each encoder's [start, end] from its [gpuprof] line (start relative to its report's base stamp, from the frame line's 'ticks ... base'), on the wall clock
  through the host's 'DM_NVN_GPUPROF clock' anchor (a heap tick and the Unix time at one instant; the first host logged sampleTimestamps' ns as 'GPU timestamp').
  A frame reported in two parts (a periodic report follows the game thread's frame number) has both parts' encoders.
- trace: Active intervals on the wall clock from the trace's start-date (ms precision) plus each row's offset.
- alignment: one shift (within --search, 20 ms: the anchor and the trace's start-date agree to about 1 ms, 11-11) maximising the overlap of all covered frames' probe
  busy with trace Active; every frame is scored at that one shift. Each frame's own best shift (+-3 ms) is printed only as a diagnostic: scoring at per-frame shifts
  moved Active into and out of each ~20 ms window (11-11: vom 1.064, vomP 1.143), and a +-1 s search locked onto a frame 0.52 s away (gbkatburn).
Reports, summed over the covered frames' windows [first start, last end]: probe busy, trace Active, their ratio (pass: within 3 %), the per-frame ratios, the share of
probe busy the trace calls Active, the Active time the probe misses by gap length, and the trace's Active interval / idle gap lengths in those windows (its resolution)."""
import argparse, bisect, collections as C, datetime as D, os, re, statistics as st, subprocess, sys, xml.etree.ElementTree as ET

CLK = re.compile(r'DM_NVN_GPUPROF clock: GPU (?:heap tick (\d+) \(sample \d+ ns\)|timestamp (\d+)) at unix ([\d.]+), (\d+) a second')
ENC = re.compile(r'\[gpuprof\] F(\d+)\s+(\d+)\s+([\d.]+) us (render pass|compute / copy|gpu burn).*? start ([+-][\d.]+)')
FRM = re.compile(r'\[gpuprof\] frame (\d+): .*?first start to last end ([\d.]+) ms; busy ([\d.]+) ms \(union\), idle ([\d.]+) ms; ticks (\d+)-(\d+) base (\d+)')
STG = re.compile(r'DM_NVN_GPUPROF: render pass start stamps before stages ([a-z ]+), granularity (\S+)')

def union(iv):
    out = []
    for a, b in sorted(iv):
        if out and a <= out[-1][1]: out[-1][1] = max(out[-1][1], b)
        else: out.append([a, b])
    return out

def overlap(P, A, d):   # total overlap of sorted disjoint P with sorted disjoint A shifted by d
    i = j = 0; s = 0.0
    while i < len(P) and j < len(A):
        a0, a1 = A[j][0] + d, A[j][1] + d; p0, p1 = P[i]
        lo, hi = max(p0, a0), min(p1, a1)
        if hi > lo: s += hi - lo
        if p1 < a1: i += 1
        else: j += 1
    return s

def clip(A, w0, w1): return [[max(a, w0), min(b, w1)] for a, b in A if b > w0 and a < w1]

def best_shift(P, A, lo, hi, step, fine=5e-6):
    best = (-1, 0.0); d = lo
    while d <= hi: best = max(best, (overlap(P, A, d), d)); d += step
    c = best[1]; d = c - 2 * step
    while d <= c + 2 * step: best = max(best, (overlap(P, A, d), d)); d += fine
    return best

def trace_active(tr):
    toc = subprocess.run(['xcrun', 'xctrace', 'export', '--input', tr, '--toc'], capture_output=True, text=True)
    m = re.search(r'<start-date>([^<]+)</start-date>', toc.stdout)
    if not m: sys.exit(f'{tr}: no start-date in the table of contents ({(toc.stdout + toc.stderr).strip()[:200]}; a trace killed while finalizing cannot be read)')
    t0 = D.datetime.fromisoformat(m[1]).timestamp(); du = re.search(r'<duration>([\d.]+)</duration>', toc.stdout)
    x = subprocess.run(['xcrun', 'xctrace', 'export', '--input', tr, '--xpath', '/trace-toc/run[@number="1"]/data/table[@schema="metal-gpu-state-intervals"]'], capture_output=True).stdout
    if not x.strip(): sys.exit(f'{tr}: no metal-gpu-state-intervals')
    root = ET.fromstring(x); ids = {}; out = []
    def val(e):
        if 'ref' in e.attrib: return ids[e.attrib['ref']]
        for c in e.iter():
            if 'id' in c.attrib: ids[c.attrib['id']] = c
        return e
    for row in root.iter('row'):
        c = [val(e) for e in row]
        s, d, state = int(c[0].text), int(c[1].text), c[2].get('fmt') or c[2].text
        if state == 'Active': out.append([t0 + s / 1e9, t0 + (s + d) / 1e9])
    A = union(out)
    return A, m[1], t0, t0 + float(du[1]) if du else (A[-1][1] if A else t0)

def pct(xs, q): xs = sorted(xs); return xs[min(len(xs) - 1, int(q * len(xs)))] if xs else float('nan')

def main():
    ap = argparse.ArgumentParser(); ap.add_argument('run'); ap.add_argument('--trace'); ap.add_argument('--search', type=float, default=0.02)
    ap.add_argument('--active', help='test: Active intervals as lines of unix start, end (instead of a trace)'); ap.add_argument('--frames', action='store_true', help='one line per frame'); ap.add_argument('--keep-active', help='write the Active intervals near the covered frames to this TSV (unix start, end)')
    a = ap.parse_args(); log = os.path.join(a.run, 'game.log'); tr = a.trace or os.path.join(a.run, 'trace.trace')
    L = open(log, errors='replace').read()
    c = CLK.search(L)
    if not c: sys.exit(f'{log}: no "DM_NVN_GPUPROF clock" line (a host with the DM_NVN_GPUPROF probe, run with DM_NVN_GPUPROF set)')
    u0, hz = float(c[3]), float(c[4]); g0 = int(c[1]) if c[1] else int(c[2]) * hz / 1e9; sg = STG.search(L)   # g0 in heap ticks, the report's unit
    enc = []; fr = C.defaultdict(list); host = C.Counter()
    for line in L.split('\n'):
        m = ENC.search(line)
        if m: enc.append((float(m[5]), float(m[3]))); continue
        m = FRM.search(line)
        if m:
            f, base = int(m[1]), int(m[7]); host[f] += float(m[3]); t = u0 + (base - g0) / hz
            fr[f] += [(t + s * 1e-6, t + (s + us) * 1e-6) for s, us in enc]; enc = []
    fr = {f: union(iv) for f, iv in fr.items() if iv}
    if not fr: sys.exit(f'{log}: no profiled frame with encoder lines (DM_NVN_GPUPROF=every:<n> or <f1>-<f2>, BRIEF off)')
    if a.active: A = union([[float(v) for v in l.split()] for l in open(a.active) if l.strip()]); sd = 'test'; t0, t1 = (A[0][0], A[-1][1]) if A else (0, 0)
    else: A, sd, t0, t1 = trace_active(tr)
    cov = {f: P for f, P in fr.items() if P[0][0] >= t0 - a.search and P[-1][1] <= t1 + a.search}
    if not cov or not A:
        w0 = min(P[0][0] for P in fr.values()); w1 = max(P[-1][1] for P in fr.values())
        sys.exit(f'{tr}: no profiled frame inside the trace: {len(fr)} frames at unix {w0:.3f}-{w1:.3f}, trace {t0:.3f}-{t1:.3f} (start {sd})')
    allP = union([x for P in cov.values() for x in P]); lo, hi = allP[0][0] - a.search - 0.1, allP[-1][1] + a.search + 0.1; A = clip(A, lo, hi)
    ov, d0 = best_shift(allP, A, -a.search, a.search, 2e-4)
    rows = []; miss = []; aiv = []; agap = []
    for f in sorted(cov):
        P = cov[f]; w0, w1 = P[0][0], P[-1][1]
        _, d = best_shift(P, clip(A, w0 - d0 - 0.004, w1 - d0 + 0.004), d0 - 3e-3, d0 + 3e-3, 1e-4)   # diagnostic only
        Aw = clip([[x + d0, y + d0] for x, y in A], w0, w1); act = sum(y - x for x, y in Aw); pb = sum(y - x for x, y in P); o = overlap(P, Aw, 0.0)
        rows.append((f, w0, w1, pb, act, o, d))
        aiv += [y - x for x, y in Aw[1:-1]]; agap += [Aw[i + 1][0] - Aw[i][1] for i in range(len(Aw) - 1)]
        for x, y in Aw:   # Active time in the window outside the probe's union
            cur = x; k = bisect.bisect_left([p[1] for p in P], x)
            while k < len(P) and P[k][0] < y:
                if P[k][0] - cur > 1e-7: miss.append(P[k][0] - cur)
                cur = max(cur, P[k][1]); k += 1
            if y - cur > 1e-7: miss.append(y - cur)
    if a.frames:
        for f, w0, w1, pb, act, o_, d in rows: print(f'  frame {f}: window {1e3 * (w1 - w0):6.2f} ms, probe {1e3 * pb:6.2f}, Active {1e3 * act:6.2f}, ratio {pb / act if act else float("nan"):.3f}, probe busy called Active {100 * o_ / pb if pb else 0:.0f} %')
    PB = sum(r[3] for r in rows); AC = sum(r[4] for r in rows); OV = sum(r[5] for r in rows); ratio = PB / AC if AC else float('nan')
    print(f'GPU busy known-answer test, {a.run}: {len(rows)} profiled frames inside the trace (of {len(fr)}), {sum(len(cov[f]) for f in cov)} busy intervals; '
          f'{sg[1].strip() if sg else "?"} start stamps, {sg[2] if sg else "?"}; frames {rows[0][0]}-{rows[-1][0]}')
    ds = [r[6] for r in rows]; slope = ''
    if len(rows) >= 3:
        mx = st.mean(r[1] for r in rows); my = st.mean(ds); sxx = sum((r[1] - mx) ** 2 for r in rows)
        if sxx > 0: slope = f', drift {1e6 * sum((r[1] - mx) * (r[6] - my) for r in rows) / sxx:+.1f} ppm'
    print(f'  clock shift {1e3 * d0:+.3f} ms, used for every frame (trace start-date {sd}); each frame\'s own best shift {1e3 * min(ds):+.3f} to {1e3 * max(ds):+.3f} ms{slope} (diagnostic)')
    print(f'  probe busy (union)            {1e3 * PB:9.2f} ms   (host frame lines: {sum(host[r[0]] for r in rows):.2f} ms)')
    print(f'  trace Active in the windows   {1e3 * AC:9.2f} ms')
    print(f'  probe / trace                 {ratio:9.3f}   {"PASS (within 3 %)" if abs(ratio - 1) <= 0.03 else "FAIL (more than 3 % apart)"}')
    fr_r = [r[3] / r[4] for r in rows if r[4] > 0]
    if len(fr_r) > 1: print(f'  per frame probe / trace       median {st.median(fr_r):.3f}, p10 {pct(fr_r, .1):.3f}, p90 {pct(fr_r, .9):.3f} ({len(fr_r)} frames)')
    print(f'  probe busy the trace calls Active  {100 * OV / PB:.1f} %   (below 100: the probe counts as busy what the trace calls idle, or the trace\'s intervals are coarse)')
    off = sum(x for x in miss if x >= 1e-3); r2 = PB / (AC - off) if AC > off else float('nan')
    print(f'  probe / (trace - missed blocks of 1 ms or more)  {r2:.3f}   {"PASS" if abs(r2 - 1) <= 0.03 else "FAIL"} (those {1e3 * off:.2f} ms: whole blocks with no probe encoder, i.e. command buffers the probe does not stamp: present, MetalFX, other processes)')
    tot = sum(miss); big = sorted(miss, reverse=True)
    print(f'  Active the probe misses       {1e3 * tot:9.2f} ms in {len(miss)} gaps ({100 * tot / AC if AC else 0:.1f} % of Active); largest: {", ".join(f"{1e6 * x:.0f} us" for x in big[:6])}')
    for lim in (20e-6, 100e-6, 500e-6):
        print(f'    gaps under {1e6 * lim:4.0f} us: {1e3 * sum(x for x in miss if x < lim):.2f} ms')
    if aiv and agap:
        q = lambda xs: ' / '.join(f'{1e6 * pct(xs, p):.0f}' for p in (.1, .5, .9))
        near1 = sum(1 for x in aiv if abs(x - 1e-3) < 5e-5) / len(aiv)
        print(f'  trace resolution: Active intervals p10/p50/p90 {q(aiv)} us ({100 * near1:.0f} % within 50 us of 1 ms), idle gaps {q(agap)} us, shortest gap {1e6 * min(agap):.0f} us')
    if a.keep_active:
        with open(a.keep_active, 'w') as o:
            for x, y in clip(A, allP[0][0] - 0.05, allP[-1][1] + 0.05): o.write(f'{x:.7f}\t{y:.7f}\n')

if __name__ == '__main__': main()
