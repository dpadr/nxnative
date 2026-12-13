#!/usr/bin/env python3
"""abinrun_bands.py <run dir>... [--from 1800] [--boot 4000]   (2026-11-10)
abinrun.py's in-run estimate split by CPU clock band: for each B phase with A phases on both sides (past --from), d = B - (A_before + A_after) / 2, and the triple's
clock = the mean of the submit thread's 'translation detail ... mean clock' readings inside its three phases. The d's are pooled over the runs and binned (~1.7 /
~2.0 / ~2.3 / >= 2.5 GHz); per band: median and bootstrap 95% of frame p50 / mean, GPU p50 and submit M cycles a frame, with the [burn] lines' ms a burn and GHz in
that band (the DM_BURN control), and the frame delta as a share of the burn's own time (100 % = the burn lands fully on the frame)."""
import argparse, collections as C, os, random, re, statistics as st
AB = re.compile(r'\[ab\] phase (\d+) (\S+): (\d+) frames, GPU p50 ([\d.]+) / p90 ([\d.]+) / mean ([\d.]+) ms, frame p50 ([\d.]+) / p90 ([\d.]+) / mean ([\d.]+) ms;')
PCYC = re.compile(r'\[ab\] phase (\d+) \S+:.*?submit ([\d.]+) M cycles')
LEN = re.compile(r'DM_AB: switches set to ab alternate every (\d+) frames')
CLK = re.compile(r'translation detail up to frame (\d+):.*?mean clock ([\d.]+) GHz')
BURN = re.compile(r'\[burn\] frame (\d+): (\d+) frames burnt, ([\d.]+) Mcycles ([\d.]+) ms a burn \(([\d.]+) GHz\)')
BANDS = [(0, 1.85, '~1.7'), (1.85, 2.15, '~2.0'), (2.15, 2.5, '~2.3'), (2.5, 9, '>= 2.5')]
def main():
    ap = argparse.ArgumentParser(); ap.add_argument('runs', nargs='+'); ap.add_argument('--from', dest='frm', type=int, default=1800); ap.add_argument('--boot', type=int, default=4000)
    a = ap.parse_args(); rnd = random.Random(1); trip = []; burns = []
    for r in a.runs:
        L = open(os.path.join(r, 'game.log'), errors='replace').read(); m = LEN.search(L)
        if not m: print(f'{r}: no DM_AB line'); continue
        n = int(m[1]); ph = {}
        pc = {int(x[1]): float(x[2]) for x in PCYC.finditer(L)}
        for x in AB.finditer(L):
            v = [float(y) for y in x.groups()[3:9]]; v.append(pc.get(int(x[1]), float('nan'))); ph[int(x[1])] = (x[2], v)   # GPU p50 p90 mean, frame p50 p90 mean, Mcyc
        clk = C.defaultdict(list)
        for x in CLK.finditer(L):
            f = int(x[1]); c = float(x[2])
            for k in range((f - 300) // n, (f - 1) // n + 1): clk[k].append(c)   # a 300-frame reading covers the phases it overlaps
        first = (a.frm + n - 1) // n
        for k, (lab, v) in ph.items():
            if lab == 'base' or k < first: continue
            if ph.get(k - 1, ('',))[0] != 'base' or ph.get(k + 1, ('',))[0] != 'base': continue
            cs = clk.get(k - 1, []) + clk.get(k, []) + clk.get(k + 1, [])
            if not cs: continue
            d = [v[i] - (ph[k - 1][1][i] + ph[k + 1][1][i]) / 2 for i in range(7)]
            trip.append((st.mean(cs), d, os.path.basename(r.rstrip('/'))))
        for x in BURN.finditer(L): burns.append((float(x[5]), float(x[4]), float(x[3])))
    print(f'{len(trip)} B phases with A on both sides from {len(a.runs)} runs; clock {min(t[0] for t in trip):.2f}-{max(t[0] for t in trip):.2f} GHz' if trip else 'no B phases')
    names = [('frame p50', 3), ('frame mean', 5), ('GPU p50', 0), ('submit Mcyc', 6)]
    for lo, hi, lab in BANDS:
        b = [t for t in trip if lo <= t[0] < hi]
        if not b: print(f'{lab} GHz: no phases'); continue
        bu = [x for x in burns if lo <= x[0] < hi]; ms = st.median(x[1] for x in bu) if bu else float('nan')
        print(f'{lab} GHz: {len(b)} B phases (clock median {st.median(t[0] for t in b):.2f}); burn {ms:.2f} ms each in this band ({len(bu)} [burn] lines)')
        for nm, i in names:
            d = [t[1][i] for t in b if t[1][i] == t[1][i]]
            if len(d) < 3: print(f'   {nm:12} too few ({len(d)})'); continue
            md = st.median(d); bs = sorted(st.median(rnd.choices(d, k=len(d))) for _ in range(a.boot)); lo2, hi2 = bs[int(.025 * a.boot)], bs[int(.975 * a.boot) - 1]
            ex = f'  = {100 * md / ms:.0f} % of a burn' if nm.startswith('frame') and ms == ms and ms > 0 else ''
            print(f'   {nm:12} {md:+7.2f} [{lo2:+.2f}, {hi2:+.2f}]  {"noise" if lo2 <= 0 <= hi2 else ("B higher" if lo2 > 0 else "B lower")}{ex}')
if __name__ == '__main__': main()
