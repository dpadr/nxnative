#!/usr/bin/env python3
# Encoder-boundary audit and frame-graph bound from one DM_NVN_PASSDUMP(_ALL) frame (2026-11-09).
# usage: framegraph.py <game.log> <frame> [--raw KEYS|@FILE] [--sites FILE] [--list] [--trans] [--optimistic]
#   --raw: compute shader key prefixes whose dispatches access raw memory (comma list, or @file with one per line); env FRAMEGRAPH_RAW. Default none.
#   --sites: TSV '<end site>\t<reason>' replacing the built-in SITE table (host source line numbers of one host version; see README).
# Nodes, in program order: render passes (P lines; an M "same-target continuation" stays in its pass), dispatches (X ... dispatch), texture copies (t), buffer copies
# (Y copy_b2b) and texture clears (X ser=). Accesses: attachments (written; read when loaded), sampled textures (B tex), storage images (W, read+write), storage buffers
# (B sbufp, address ranges; ro = read, rw = read+write). A dispatch of a shader with raw memory access (RAW below) reads and writes every buffer.
# Edges: read-after-write, write-after-read and write-after-write on the same texture serial or overlapping buffer ranges. Weights: the frame's [gpuprof] encoder times
# (a render pass's time on its node; a compute / copy encoder's time split over its dispatches and copies).
# Reports: the host's encoder sequence and why each boundary is there; the critical path against the sum of the nodes; and a greedy schedule's encoder count, where a
# compute encoder takes any ready dispatch or copy (it orders them by barriers inside it) and a render encoder takes ready passes on the same attachments that sample none of them.
import sys, re, collections
def _opt(name):   # pop '--name VALUE' from argv
    if name in sys.argv:
        i = sys.argv.index(name); v = sys.argv[i + 1]; del sys.argv[i:i + 2]; return v
    return None
_raw = _opt('--raw'); _sites = _opt('--sites')
_raw = _raw if _raw is not None else __import__('os').environ.get('FRAMEGRAPH_RAW', '')
if _raw.startswith('@'): _raw = ','.join(l.split()[0] for l in open(_raw[1:]) if l.strip() and not l.startswith('#'))
_pos = [x for x in sys.argv[1:] if not x.startswith('--')]
if len(_pos) < 2: sys.exit('usage: framegraph.py <game.log> <frame> [--raw KEYS|@FILE] [--sites FILE] [--list] [--trans] [--optimistic]')
LOG, FR = _pos[0], _pos[1]
RAW = tuple(k for k in _raw.split(',') if k)   # compute shaders with direct raw stores (#1833); example for OoT in the README
SITE = {'draw_:13217': 'MTK split (task/mesh draw ends the pass; host workaround)', 'draw_:13296': 'continued pass samples its attachment (host split)',
        'mdx_run:12891': 'indirect-count multi-draw masking (host split)', 'lc_land:12970': 'pending clears landed in a pass of their own (host)',
        'clear_tex:14424': 'texture clear / copy (host)', 'mtl_exec:14819': 'game barrier after shader writes (game)'}
if _sites: SITE = dict(l.rstrip('\n').split('\t', 1) for l in open(_sites) if '\t' in l and not l.startswith('#'))
pre = f'[pass] F{FR} '
lines = [l.split(pre, 1)[1].rstrip('\n') for l in open(LOG, errors='replace') if pre in l]
gp = [l for l in open(LOG, errors='replace') if f'[gpuprof] F{FR} ' in l]
class N:
    def __init__(s, kind, pn, label): s.kind, s.pn, s.label, s.rt, s.wt, s.rb, s.wb, s.raw, s.sig, s.end, s.w = kind, pn, label, set(), set(), [], [], False, (), None, 0.0
nodes = []; bypn = {}; pend = None; pendraw = False
def rnode(pn):
    n = bypn.get(pn)
    if n is None: n = N('R', pn, f'pass {pn}'); nodes.append(n); bypn[pn] = n
    return n
cur_r = None; att = collections.defaultdict(list)
for l in lines:
    t = l.split()
    if not t: continue
    k = t[0]
    if k == 'P' and len(t) > 2:
        pn = int(t[1]); n = rnode(pn); cur_r = n
        m = re.search(r'ser=(\d+)', l)
        if m:
            s = int(m.group(1)); n.wt.add(('t', s)); att[pn].append((t[2], s, re.search(r'lv(\d+) sl(\d+)', l).groups() if 'lv' in l else ('?', '?')))   # the depth line (P .. d ser=) carries no level / slice: unknown
            if re.search(r'\bload\b', l): n.rt.add(('t', s))
    elif k == 'Z' and len(t) > 4 and t[2] in ('d', 's'):   # the attachment's store line: the depth / stencil plane's level and slice, which its P line lacks
        m = re.search(r'ser=(\d+) lv(\d+) sl(\d+)', l)
        if m:
            pz, sz = int(t[1]), int(m.group(1))
            att[pz] = [(a, s_, m.group(2, 3) if (a == t[2] and s_ == sz and lvsl == ('?', '?')) else lvsl) for a, s_, lvsl in att[pz]]
    elif k == 'M' and 'same-target continuation' in l:
        pn = int(t[1])
        if cur_r is not None and pn not in bypn: bypn[pn] = cur_r
    elif k == 'K':
        pn, st = int(t[1]), t[2]
        if st == 'st5': pend = N('C', pn, re.search(r'key=(\S+)', l).group(1)); pendraw = pend.label.startswith(RAW)
        else: pend = None
    elif k == 'B' and len(t) > 3:
        pn, st, what = int(t[1]), t[2], t[3]
        tgt = pend if st == 'st5' else bypn.get(pn)
        if tgt is None: continue
        if what == 'tex':
            m = re.search(r'ser=(\d+)', l)
            if m: tgt.rt.add(('t', int(m.group(1))))
        elif what == 'sbufp':
            a = int(re.search(r'addr=0x([0-9a-f]+)', l).group(1), 16); z = int(re.search(r'size=(\d+)', l).group(1))
            tgt.rb.append((a, a + z))
            if l.rstrip().endswith('rw'): tgt.wb.append((a, a + z))
    elif k == 'W' and len(t) > 3:
        pn, st = int(t[1]), t[2]; tgt = pend if st == 'st5' else bypn.get(pn); m = re.search(r'ser=(\d+)', l)
        if tgt is not None and m: tgt.rt.add(('t', int(m.group(1)))); tgt.wt.add(('t', int(m.group(1))))
    elif k in ('X', 'g') and len(t) > 3 and t[2] == 'dispatch':   # cut9 hosts print a dispatch as 'g <last pass> dispatch <key> ...' (nvn_mtl.m dispatch); older ones as 'X'
        n = pend if pend is not None else N('C', int(t[1]), t[3])
        n.label = t[3]; n.raw = t[3].startswith(RAW); n.pn = int(t[1]); nodes.append(n); pend = None; cur_r = None
    elif k == 'X' and t[1].startswith('ser='):
        n = N('X', None, 'texture clear'); n.wt.add(('t', int(t[1][4:]))); nodes.append(n); cur_r = None
    elif k == 't' and l.startswith('t src='):
        m = re.search(r'src=(\d+).*dst=(\d+)', l); n = N('T', None, 'texture copy'); n.rt.add(('t', int(m.group(1)))); n.wt.add(('t', int(m.group(2)))); nodes.append(n); cur_r = None
    elif k == 'Y' and t[1] == 'copy_b2b':
        s = int(re.search(r'src=0x([0-9a-f]+)', l).group(1), 16); d = int(re.search(r'dst=0x([0-9a-f]+)', l).group(1), 16); z = int(re.search(r'bytes=(\d+)', l).group(1))
        n = N('T', None, 'buffer copy'); n.rb.append((s, s + z)); n.wb.append((d, d + z)); nodes.append(n); cur_r = None
    elif k == 'E' and 'pass ends in' in l:
        n = bypn.get(int(t[1]))
        if n is not None: n.end = re.search(r'pass ends in (\S+)', l).group(1)
# Correction (11-15): a pass whose depth attachment has no level / slice in the dump could be on another slice of a layered depth texture (shadow cascades), so merging
# it with a pass on the same depth serial is not proven. CONSERVATIVE gives such a pass a signature of its own (it merges with nothing); --optimistic keeps the old bound (slice 0 assumed).
CONSERVATIVE = '--optimistic' not in sys.argv
for n in nodes:
    if n.kind == 'R':
        n.sig = tuple(sorted(att.get(n.pn, [])))
        if CONSERVATIVE and any(lvsl == ('?', '?') for _, _, lvsl in n.sig): n.sig = n.sig + (('unknown slice', n.pn, ('?', '?')),)
# weights from gpuprof
rw = collections.defaultdict(float); cw = []
for l in gp:
    m = re.search(r'([0-9.]+) us render pass (\d+)', l)
    if m: rw[int(m.group(2))] += float(m.group(1)); continue
    m = re.search(r'([0-9.]+) us compute / copy after pass (\d+).*copies (\d+).*dispatches (\d+)', l)
    if m: cw.append((int(m.group(2)), float(m.group(1)), int(m.group(3)) + int(m.group(4))))
for n in nodes:
    if n.kind == 'R': n.w = rw.get(n.pn, 0.0)
cr = collections.defaultdict(list)
for i, n in enumerate(nodes):
    if n.kind != 'R':
        prev = next((nodes[j].pn for j in range(i - 1, -1, -1) if nodes[j].kind == 'R'), None); cr[prev].append(n)
for pn, us, k in cw:
    g = cr.get(pn, [])
    for n in g: n.w += us / max(1, len(g))
# ---- 1. the host's encoder sequence and its boundaries
seq = []
for n in nodes:
    if n.kind == 'R': seq.append(('R', n))
    elif seq and seq[-1][0] == 'C': seq[-1][1].append(n)
    else: seq.append(('C', [n]))
nR = sum(1 for s in seq if s[0] == 'R'); nC = len(seq) - nR
why = collections.Counter()
for i, (k, v) in enumerate(seq):
    if k == 'C': why['compute / copy encoder ends: a render pass follows' if i + 1 < len(seq) else 'compute / copy encoder: frame end'] += 1; continue
    nx = seq[i + 1] if i + 1 < len(seq) else None
    if v.end in SITE: why[SITE[v.end]] += 1
    elif nx is None: why['render pass: frame end'] += 1
    elif nx[0] == 'C': why['render pass ends: a dispatch / copy follows (compute alternation)'] += 1
    elif nx[1].sig == v.sig: why['render pass ends: the next pass has the same attachments'] += 1
    else: why['render pass ends: the game changes render targets'] += 1
if '--list' in sys.argv:
    for i, (k, v) in enumerate(seq):
        if k != 'R': continue
        nx = seq[i + 1] if i + 1 < len(seq) else None
        c = SITE.get(v.end) if v.end in SITE else ('same attachments as the next pass' if nx and nx[0] == 'R' and nx[1].sig == v.sig else None)
        if c and '(game)' not in c: print(f'  F{FR} pass {v.pn} ({v.end}): {c}; attachments {" ".join(f"{a}:{s}" for a, s, _ in v.sig) or "none"}; next {"pass " + str(nx[1].pn) if nx and nx[0] == "R" else "compute" if nx else "end"}')
print(f'frame {FR}: {len(nodes)} nodes ({sum(n.kind=="R" for n in nodes)} render passes, {sum(n.kind=="C" for n in nodes)} dispatches, {sum(n.kind in "TX" for n in nodes)} copies / clears; raw-memory dispatches {sum(n.raw for n in nodes)})')
print(f'host encoder sequence: {len(seq)} encoders = {nR} render + {nC} compute / copy  (gpuprof lists {len(gp)} encoder lines)')
for w, c in why.most_common(): print(f'  {c:4d}  {w}')
# ---- 2. dependency graph
def ov(a, b): return any(x0 < y1 and y0 < x1 for x0, x1 in a for y0, y1 in b)
def conflict(a, b):   # a before b
    if a.wt & (b.rt | b.wt) or a.rt & b.wt: return True
    ab = a.raw and (b.rb or b.wb or b.raw); ba = b.raw and (a.rb or a.wb)
    if ab or ba:
        if a.raw and b.raw: return True
        return (a.raw and (b.wb or (b.rb and True))) or (b.raw and (a.wb or a.rb))
    return ov(a.wb, b.rb + b.wb) or ov(a.rb, b.wb)
M = len(nodes); preds = [[] for _ in range(M)]
for j in range(M):
    for i in range(j):
        if conflict(nodes[i], nodes[j]): preds[j].append(i)
# transitive reduction is not needed for the longest path
fin = [0.0] * M
for j in range(M): fin[j] = nodes[j].w + max((fin[i] for i in preds[j]), default=0.0)
tot = sum(n.w for n in nodes); cp = max(fin)
print(f'graph: {sum(len(p) for p in preds)} edges; node time summed {tot/1e3:.2f} ms, critical path {cp/1e3:.2f} ms ({100*cp/max(tot,1):.0f} % of the sum)')
# ---- 3. greedy schedule: how few encoders the dependencies allow
done = [False] * M; indeg = [len(p) for p in preds]; succ = [[] for _ in range(M)]
for j in range(M):
    for i in preds[j]: succ[i].append(j)
ready = {j for j in range(M) if indeg[j] == 0}; encs = 0; kinds = collections.Counter()
def take(j):
    done[j] = True; ready.discard(j)
    for s in succ[j]:
        indeg[s] -= 1
        if indeg[s] == 0: ready.add(s)
while ready:
    first = min(ready); n0 = nodes[first]; encs += 1
    if n0.kind == 'R':
        sig = n0.sig; sers = {s for _, s, _ in sig}; kinds['render'] += 1; take(first)
        while True:
            cand = [j for j in sorted(ready) if nodes[j].kind == 'R' and nodes[j].sig == sig and sig and not ({s for _, s in nodes[j].rt - nodes[j].wt} & sers)]
            if not cand: break
            take(cand[0])
    else:
        kinds['compute / copy'] += 1
        while True:
            cand = [j for j in sorted(ready) if nodes[j].kind != 'R']
            if not cand: break
            for j in cand: take(j)
print(f'greedy schedule ({"depth slice unknown: never merged" if CONSERVATIVE else "optimistic: depth slice 0 assumed"}): {encs} encoders ({kinds["render"]} render, {kinds["compute / copy"]} compute / copy) against the host\'s {len(seq)}')
# ---- 4. transitions between the host's encoders that carry no dependency (sizing dependency-scoped barriers)
if '--trans' in sys.argv:
    idx = {id(n): i for i, n in enumerate(nodes)}
    def grp(e): return [e[1]] if e[0] == 'R' else e[1]
    cr = rc = cr_free = rc_free = 0; cr_w = rc_w = 0.0; cr_why = collections.Counter()
    for i in range(len(seq) - 1):
        a, b = seq[i], seq[i + 1]
        if a[0] == b[0]: continue
        A, B = grp(a), grp(b)
        dep = any(conflict(x, y) for x in A for y in B)
        if a[0] == 'C':
            cr += 1
            if not dep: cr_free += 1; cr_w += min(sum(x.w for x in A), sum(y.w for y in B))
            else: cr_why['raw dispatch in the compute run' if any(x.raw for x in A) else 'texture' if any(x.wt & (y.rt | y.wt) or x.rt & y.wt for x in A for y in B) else 'buffer'] += 1
        else:
            rc += 1
            if not dep: rc_free += 1; rc_w += min(sum(x.w for x in A), sum(y.w for y in B))
    print(f'compute -> render transitions {cr}, with no dependency {cr_free} (overlappable work, shorter side summed {cr_w/1e3:.2f} ms); dependent ones by kind: {dict(cr_why)}')
    print(f'render -> compute transitions {rc}, with no dependency {rc_free} (shorter side summed {rc_w/1e3:.2f} ms)')
if '--trans' in sys.argv:
    k = collections.Counter()
    for i in range(len(seq) - 1):
        a, b = seq[i], seq[i + 1]
        if a[0] != 'C' or b[0] != 'R': continue
        dep = any(conflict(x, b[1]) for x in a[1]); imgw = any(x.wt for x in a[1]); cp = any(x.kind in 'TX' for x in a[1]); raw = any(x.raw for x in a[1]); ind = False
        k[('dep' if dep else 'free', 'image writes' if imgw else 'buffers only', 'has copies' if cp else 'dispatches only', 'raw' if raw else '-')] += 1
    for kk, v in sorted(k.items()): print(f'  C->R {kk}: {v}')
