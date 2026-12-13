#!/usr/bin/env python3
"""Replay A/B: one capture replayed with configuration A and with B, interleaved, per encoder (pass / dispatch) B - A with a 95 % confidence interval.
usage: abreplay.py <capture> --a 'A=DM_X=1 DM_Y=2' --b 'B=DM_MSL_DIR=/path' [--n 6] [--warm 5] [--replay nvn_replay] [--out tag] [--top 25]
Each cycle runs one nvn_replay process per configuration, in ABBA order across cycles (A B, B A, A B ...), each with DM_NVN_GPUPROF=every:1 and --warm <warm>; the first
replay of each process is a warm-up and is left out, the rest give that process's per-encoder median. Pairs are formed within a cycle, as gpuprof.py --ab-paired
(PR #1686) pairs DM_AB phases, so a GPU clock that drifts across the run cancels; the CI is a bootstrap over cycles of the median difference. Encoders are matched by their
index in the frame and must have the same kind and size in both (a capture replays the same frame, so they do). The A-A spread (A's processes against each other) is the
repeat noise: an effect inside it is noise. Library A / B: DM_MSL_DIR or DM_NVN_SHMAP (nvn_replay applies the live run's DM_* settings; the command line's win).
Writes <out>.ab.tsv (per encoder) and prints the summary."""
import sys, os, re, subprocess, argparse, random, statistics as st, collections as C
sys.path.insert(0, os.environ.get('GPUPROF_DIR') or os.path.join(os.environ.get('NXNATIVE', ''), 'dm', 'tools')); import gpuprof   # nxnative's parser (Enc, parse): GPUPROF_DIR or $NXNATIVE/dm/tools (the main checkout; a removed worktree breaks it)
ap = argparse.ArgumentParser(); ap.add_argument('capture'); ap.add_argument('--a', required=True); ap.add_argument('--b', required=True)
ap.add_argument('--n', type=int, default=6); ap.add_argument('--warm', type=int, default=5); ap.add_argument('--replay', default=os.environ.get('NVN_REPLAY') or os.path.join(os.environ.get('NXNATIVE', ''), 'dm', 'gfx', 'tests', 'nvn_replay'), help='nvn_replay binary (default $NVN_REPLAY, else $NXNATIVE/dm/gfx/tests/nvn_replay)')
ap.add_argument('--out'); ap.add_argument('--top', type=int, default=25); ap.add_argument('--boot', type=int, default=4000); ap.add_argument('--from-logs', nargs='*', help='re-analyse saved process logs')
a = ap.parse_args()
def cfg(s):
    name, _, env = s.partition('='); kv = dict(x.split('=', 1) for x in env.split()); return name, kv
A, B = cfg(a.a), cfg(a.b); out = a.out or os.path.splitext(a.capture)[0] + f'.{A[0]}-{B[0]}'
REPLAY_GPU = re.compile(r'replay (\d+): digest \S+ (==|!=) live .*GPU ([\d.]+) ms; (\d+) passes')
def run(name, env, i):
    log = f'{out}.{i:02d}.{name}.log'
    e = dict(os.environ); e.update(env); e['DM_NVN_GPUPROF'] = 'every:1'
    with open(log, 'w') as f: rc = subprocess.run([a.replay, a.capture, '--warm', str(a.warm)], env=e, stdout=f, stderr=subprocess.STDOUT).returncode
    return log, rc
def summarise(log):
    lines = open(log, errors='replace').readlines()
    frames, _ = gpuprof.parse(lines)
    reps = [REPLAY_GPU.search(l) for l in lines]; reps = [m for m in reps if m]
    fs = list(frames.items())[1:]   # the first replay warms up
    if not fs: return None
    per = C.defaultdict(list); shape = {}
    for _, es in fs:
        for e in es: per[e.idx].append(e.us); shape[e.idx] = (e.kind, e.w, e.h, e.colors, e.depth, e.draws, e.dispatches)
    span = [gpuprof.frame_stats(es)['span_us'] for _, es in fs]
    return {'enc': {i: st.median(v) for i, v in per.items()}, 'shape': shape, 'span': st.median(span), 'sum': sum(st.median(v) for v in per.values()),
            'gpu': st.median([float(m[3]) for m in reps[1:]]) if len(reps) > 1 else None, 'match': all(m[2] == '==' for m in reps), 'nrep': len(fs)}
procs = []   # (cycle, config, summary)
if a.from_logs:
    for log in a.from_logs:
        m = re.search(r'\.(\d+)\.([^.]+)\.log$', log); procs.append((int(m[1]) // 2, m[2], summarise(log)))
else:
    for c in range(a.n):
        order = [A, B] if c % 2 == 0 else [B, A]
        for k, (name, env) in enumerate(order):
            log, rc = run(name, env, 2 * c + k); s = summarise(log)
            print(f'cycle {c} {name}: rc {rc}, {s["nrep"] if s else 0} replays, span {s["span"]/1000 if s else float("nan"):.2f} ms, sum {s["sum"]/1000 if s else float("nan"):.2f} ms, replay GPU {s and s["gpu"]} ms, picture {"==" if s and s["match"] else "!="} live', flush=True)
            procs.append((c, name, s))
cyc = C.defaultdict(dict)
for c, name, s in procs:
    if s: cyc[c][name] = s
pairs = [(v[A[0]], v[B[0]]) for c, v in sorted(cyc.items()) if A[0] in v and B[0] in v]
if not pairs: sys.exit('no complete cycle')
def ci(d):
    if len(d) < 2: return (d[0], d[0], d[0]) if d else (float('nan'),) * 3
    bs = sorted(st.median(random.choices(d, k=len(d))) for _ in range(a.boot)); return st.median(d), bs[int(0.025 * a.boot)], bs[int(0.975 * a.boot)]
random.seed(1)
ref = pairs[0][0]
rows = []
for i in sorted(ref['enc']):
    if any(i not in x['enc'] or x['shape'].get(i) != ref['shape'][i] for p in pairs for x in p): continue
    d = [b['enc'][i] - a_['enc'][i] for a_, b in pairs]; am = st.median([a_['enc'][i] for a_, _ in pairs])
    m, lo, hi = ci(d); rows.append((i, ref['shape'][i], am, m, lo, hi))
aa = [pairs[k + 1][0]['span'] - pairs[k][0]['span'] for k in range(len(pairs) - 1)]   # A against the next cycle's A: the repeat noise
span = ci([b['span'] - a_['span'] for a_, b in pairs]); tot = ci([b['sum'] - a_['sum'] for a_, b in pairs])
gpu = ci([b['gpu'] - a_['gpu'] for a_, b in pairs if a_['gpu'] is not None and b['gpu'] is not None])
asp = [p[0]['span'] for p in pairs]
print(f'{len(pairs)} cycles, {A[0]} = {A[1]}, {B[0]} = {B[1]}')
print(f'{A[0]} span median {st.median(asp)/1000:.3f} ms (process spread {min(asp)/1000:.3f}..{max(asp)/1000:.3f}; A-A cycle to cycle median |d| {st.median([abs(x) for x in aa])/1000 if aa else float("nan"):.3f} ms)')
f = lambda t, s=1000: f'{t[0]/s:+.3f} ms [{t[1]/s:+.3f}, {t[2]/s:+.3f}]' + ('  (noise: the CI crosses 0)' if t[1] <= 0 <= t[2] else '')
print(f'{B[0]} - {A[0]}: frame span {f(span)}; sum of encoders {f(tot)}; replay GPU {f(gpu, 1)}')
print(f'pictures: {A[0]} {"all ==" if all(p[0]["match"] for p in pairs) else "some !="} live, {B[0]} {"all ==" if all(p[1]["match"] for p in pairs) else "some !="} live')
with open(out + '.ab.tsv', 'w') as o:
    o.write('enc\tkind\tw\th\tcolors\tdepth\tdraws\tdispatches\tA_us\tB_minus_A_us\tci_lo\tci_hi\n')
    for i, sh, am, m, lo, hi in rows: o.write('\t'.join(map(str, (i, *sh, f'{am:.1f}', f'{m:.1f}', f'{lo:.1f}', f'{hi:.1f}'))) + '\n')
print(f'| enc | what | {A[0]} us | {B[0]}-{A[0]} us | 95 % CI |')
print('|---|---|---|---|---|')
for i, sh, am, m, lo, hi in sorted(rows, key=lambda r: -abs(r[3]))[:a.top]:
    what = f'pass {sh[1]}x{sh[2]} c{sh[3]} d{sh[4]} draws {sh[5]}' if sh[0] == 'R' else f'compute disp {sh[6]}'
    print(f'| {i} | {what} | {am:.1f} | {m:+.1f} | [{lo:+.1f}, {hi:+.1f}]{" noise" if lo <= 0 <= hi else ""} |')
