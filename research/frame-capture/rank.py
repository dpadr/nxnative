#!/usr/bin/env python3
"""Ranked per-pass / per-dispatch GPU table of one run, from DM_NVN_GPUPROF=<f1>-<f2> and DM_NVN_PASSDUMP=<keyframe> (+ DM_NVN_PASSDUMP_ALL=1).
usage: rank.py <game.log> --key-frame 2400 [--frames 2400-2459] [--top 40] [--keys-out keys.tsv] [--exp expansion.tsv] [--md]
Encoders are matched across frames by their frame-local index, kept only where kind and size match the key frame; each row's time is the median over those frames.
Shader keys come from the key frame's [pass] K (draw shaders by stage) and X (dispatches, with their groups) lines; a pass's time is split over its fragment
(else vertex / mesh) keys in proportion to their K-line counts (with PASSDUMP_ALL one per binding change), a compute encoder's over its dispatches' groups."""
import re, sys, argparse, statistics as st, collections as C
ap = argparse.ArgumentParser(); ap.add_argument('log'); ap.add_argument('--key-frame', type=int, required=True); ap.add_argument('--frames')
ap.add_argument('--top', type=int, default=40); ap.add_argument('--keys-out'); ap.add_argument('--exp'); ap.add_argument('--tsv', help='also write every encoder of the key frame with all its shader keys (for switch-trace/join.py)'); ap.add_argument('--passes', help='lo-hi: keep only these pass serials (a ranged DM_NVN_GPUPROF window labels every frame with its first)'); a = ap.parse_args()
GP = re.compile(r'\[gpuprof\] F(\d+) +(\d+) +([0-9.]+) us (render pass (\d+) (\d+x\d+) colors (\d+) depth (\d+) loads (\d+) draws (\d+)|compute / copy after pass (\d+))(.*)')
FR = re.compile(r'\[gpuprof\] frame (\d+): render ([0-9.]+) ms, compute / copy ([0-9.]+) ms over (\d+) encoders.*first start to last end ([0-9.]+) ms')
PD = re.compile(r'\[pass\] F(\d+) (.*)')
f1, f2 = (map(int, a.frames.split('-')) if a.frames else (a.key_frame, a.key_frame))
enc = C.defaultdict(dict); frames = {}; K = C.defaultdict(C.Counter); X = C.defaultdict(list); passsize = {}
for ln in open(a.log, errors='replace'):
    m = GP.search(ln)
    if m:
        f = int(m[1])
        if f1 <= f <= f2:
            rest = m[12]; geom = re.search(r'geom ([0-9.]+)', rest); disp = re.search(r'dispatches (\d+)', rest); cop = re.search(r'copies (\d+)', rest)
            e = dict(us=float(m[3]), kind='R' if m[5] else 'C', pass_=int(m[5] or m[11]), size=m[6] or '', colors=m[7], depth=m[8], draws=int(m[10] or 0),
                     disp=int(disp[1]) if disp else 0, copies=int(cop[1]) if cop else 0, geom=float(geom[1]) if geom else None)
            i = int(m[2])
            while i in enc[f]: i += 100000   # a second block under the same frame label (a frame the pass dump slowed): kept, not overwritten
            enc[f][i] = e
        continue
    m = FR.search(ln)
    if m and f1 <= int(m[1]) <= f2: frames[int(m[1])] = dict(render=float(m[2]), cc=float(m[3]), n=int(m[4]), span=float(m[5])); continue
    m = PD.search(ln)
    if m and int(m[1]) == a.key_frame:
        s = m[2]
        k = re.match(r'K (\d+) st(\d) key=(\S+)', s)
        if k: K[int(k[1])][(int(k[2]), k[3])] += 1; continue
        x = re.match(r'X (\d+) dispatch (\S+) groups (\d+)x(\d+)x(\d+)', s)
        if x: X[int(x[1])].append((x[2], int(x[3]) * int(x[4]) * int(x[5])))
kf = enc.get(a.key_frame)
if not kf: sys.exit(f'no [gpuprof] lines for frame {a.key_frame}')
if a.passes:
    lo, hi = map(int, a.passes.split('-'))
    kf = {i: e for i, e in kf.items() if (lo <= e['pass_'] <= hi if e['kind'] == 'R' else lo - 1 <= e['pass_'] <= hi)}
    enc = {a.key_frame: kf}; frames = {}
exp = {}
if a.exp:
    for ln in open(a.exp):
        c = ln.rstrip('\n').split('\t')
        if c[0] != 'key': exp[c[0]] = c
STAGE = {0: 'vs', 1: 'fs', 2: 'gs', 3: 'ts', 4: 'ms', 5: 'cs'}   # the replay layer's stage index in [pass] K lines (task 3, mesh 4)
rows = []; keyw = C.Counter()
for i, e in sorted(kf.items()):
    same = [enc[f][i]['us'] for f in enc if i in enc[f] and enc[f][i]['kind'] == e['kind'] and enc[f][i]['size'] == e['size']]
    med = st.median(same); g = [enc[f][i]['geom'] for f in enc if i in enc[f] and enc[f][i]['kind'] == e['kind'] and enc[f][i]['size'] == e['size'] and enc[f][i]['geom'] is not None]
    if e['kind'] == 'R':
        ks = K.get(e['pass_'], C.Counter())
        fs = {k: n for (s, k), n in ks.items() if s == 1}; other = {f'{STAGE.get(s, s)}:{k}': n for (s, k), n in ks.items() if s not in (1, 5)}
        share = fs or {k.split(':')[1]: n for k, n in other.items()}
        label = f"pass {e['size']} c{e['colors']} d{e['depth']} draws {e['draws']}"
        keys = ' '.join(f'{k}×{n}' for k, n in sorted(fs.items(), key=lambda t: -t[1])[:4]) + ('  [' + ' '.join(f'{k}×{n}' for k, n in sorted(other.items(), key=lambda t: -t[1])[:4]) + ']' if other else '')
    else:
        ds = [d for d in X.get(e['pass_'], [])]
        share = C.Counter()
        indirect = any(g_ == 0 for _, g_ in ds)   # indirect dispatches log no group count: split the encoder evenly over its dispatches then
        for k, g_ in ds: share[k] += 1 if indirect else g_
        label = f"compute after {e['pass_']} disp {e['disp']} copies {e['copies']}"
        keys = ' '.join(f'{k}×{n}' + ('' if indirect else 'g') for k, n in sorted(share.items(), key=lambda t: -t[1])[:4]) + (' (indirect: even split)' if indirect else '')
    tot = sum(share.values())
    for k, n in share.items(): keyw[k] += med * n / tot if tot else 0
    allkeys = sorted({k[:16] for (s_, k) in K.get(e['pass_'], {})} if e['kind'] == 'R' else {k[:16] for k, _ in X.get(e['pass_'], [])})
    rows.append(dict(i=i, kind=e['kind'], us=med, n=len(same), kf=e['us'], geom=st.median(g) if g else None, label=label, keys=keys, share=share, e=e, allkeys=allkeys))
tot_us = sum(r['us'] for r in rows)
fr = list(frames.values())
print(f"frames {f1}-{f2}: {len(enc)} profiled, key frame {a.key_frame} with {len(kf)} encoders; per-encoder medians sum {tot_us/1000:.2f} ms")
if fr:
    print(f"frame medians: render {st.median([x['render'] for x in fr]):.2f} ms, compute / copy {st.median([x['cc'] for x in fr]):.2f} ms, encoders {st.median([x['n'] for x in fr]):.0f}, first start to last end {st.median([x['span'] for x in fr]):.2f} ms")
print()
print('| # | enc | kind | median us | % | cum % | geom us | what | shader keys |')
print('|---|---|---|---|---|---|---|---|---|')
cum = 0
for r, row in enumerate(sorted(rows, key=lambda r: -r['us'])[:a.top], 1):
    cum += row['us']; gs = '' if row['geom'] is None else '%.0f' % row['geom']
    print(f"| {r} | {row['i']} | {row['kind']} | {row['us']:.1f} | {100*row['us']/tot_us:.1f} | {100*cum/tot_us:.1f} | {gs} | {row['label']} | {row['keys']} |")
print()
print('| # | shader key | attributed ms | % |' + (' stage | guest | AIR | AIR/guest | raw helpers | raw calls |' if exp else ''))
print('|---|---|---|---|' + ('---|---|---|---|---|---|' if exp else ''))
for r, (k, w) in enumerate(keyw.most_common(a.top), 1):
    x = exp.get(k[:16])
    ext = (' ' + ' | '.join(x[1:2] + x[2:3] + x[4:6] + x[6:8]) + ' |') if x else (' | | | | | |' if exp else '')
    print(f'| {r} | {k} | {w/1000:.3f} | {100*w/tot_us:.1f} |{ext}')
if a.tsv:
    with open(a.tsv, 'w') as o:
        o.write('frame\tidx\tus\tkind\tw\th\tcolors\tdepth\tdraws\tdispatches\tkeys\n')
        for r in sorted(rows, key=lambda r: r['i']):
            e = r['e']; w, h = (e['size'].split('x') + ['', ''])[:2] if e['size'] else ('', '')
            o.write(f"{a.key_frame}\t{r['i']}\t{r['us']:.1f}\t{e['kind']}\t{w}\t{h}\t{e['colors'] or ''}\t{e['depth'] or ''}\t{e['draws']}\t{e['disp']}\t{','.join(r['allkeys'])}\n")
if a.keys_out:
    with open(a.keys_out, 'w') as o:
        for k, w in keyw.most_common(): o.write(f'{k}\t{w:.1f}\n')
