#!/usr/bin/env python3
"""outscan: static reach of an exact vertex-output strip rule (T-326 output-rule spec §4). Desk only: no GPU, no chain.

For every vertex shader in a game's translated library it compares the bytes the VS declares (= writes: vs_init and
vs_pad make every declared component written) with the bytes a pixel shader can read, under:
  Tier G   keep (loc, comp) if ANY pixel shader in the library reads it (holds for any runtime pairing)
  Tier P   keep (loc, comp) if a PS paired with this VS (shader_pairs ∪ pso_pairs ∪ manifest R rows) reads it;
           eligible only when every paired PS has MSL and no manifest R pair of the VS is outside the tables (closure)
  best     the smallest single-PS live set over its pairs (what per-pair variants would reach; rejected by the spec)
Live bytes use Form W (trailing trim): a location keeps components x..k where k is the highest read component;
interior holes stay. Builtins (position, point size, clip/cull, layer, viewport) are always kept. Never stripped:
VS with a transform feedback entry, a layer entry, or a geometry/mesh pairing (geo_pairs / mesh_pairs / manifest G).
The proposed rule = Tier P where eligible, else Tier G, else (never-strip) declared.

A PS input counts as read per component from `in.<member>.<swizzle>`; any other use of `in.<member>` (whole vector)
or of `in` itself (passed on) counts as all components (conservative).

Sources: --img <b-<chain>.img> (DMROMFS1) or --dir <folder of <key>_b.metal/_b.json> (smoke tests).
Weights (optional): --ct-draws t326_draws.tsv (vs, fs, vc, inst, group: B x verts/f) and --progs progs.tsv
(T-301 R rows v<8hex>/f<8hex> with draw counts: B x draws/f, verts unknown).
Outputs in --out: <game>_vs.tsv (per VS), <game>_summary.txt (library + weighted + closure + kill line inputs).
"""
import argparse, collections, csv, gzip, json, os, re, struct, sys, time

COMP = {'x': 0, 'y': 1, 'z': 2, 'w': 3, 'r': 0, 'g': 1, 'b': 2, 'a': 3}
TYPE_W = re.compile(r'^(float|half|int|uint|short|ushort|bool|char|uchar)(\d?)$')
MEMBER = re.compile(r'^\s*([A-Za-z_]\w*)\s+(\w+)\s*\[\[([^\]]*)\]\]\s*;', re.M)
SLOPE_PS = 10.9   # ps per byte*vertex: dg2 X-R -0.444 ms for ~95 B x ~430 k verts on OoT main (spec §4 projection)

def struct_body(src, name):
    i = src.find('struct ' + name + '\n{\n')
    if i < 0: return None
    j = src.find('\n};', i)
    return src[i:j] if j > 0 else None

def tsize(ty):
    m = TYPE_W.match(ty)
    if not m: return 4, 4
    w = int(m.group(2) or 1)
    b = 2 if m.group(1) in ('half', 'short', 'ushort') else 1 if m.group(1) in ('bool', 'char', 'uchar') else 4
    return w, b

def ps_reads(src):
    """{loc: component mask} a pixel shader's main0_in members are read with; None if it has no user inputs."""
    body = struct_body(src, 'main0_in')
    if body is None: return {}
    mem = {}
    for ty, nm, attr in MEMBER.findall(body):
        m = re.search(r'user\(locn(\d+)\)', attr)
        if m: mem[nm] = (int(m.group(1)), tsize(ty)[0])
    if not mem: return {}
    rest = src[:src.find('struct main0_in\n{\n')] + src[src.find('\n};', src.find('struct main0_in\n{\n')):]
    rest = re.sub(r'/\*.*?\*/', ' ', re.sub(r'//[^\n]*', ' ', rest), flags=re.S)   # comments may say "in"
    rd = collections.defaultdict(int)
    full = lambda w: (1 << w) - 1
    # `in` used other than as in.<member> (passed whole) → everything read. Passing it on to a function whose own
    # parameter is `main0_in in` (dmsh's dm_body_main0 wrapper) is fine: that body's in.<member> reads are scanned too.
    fwd = set(re.findall(r'(\w+)\s*\(\s*main0_in\s+in\b', rest))
    for m in re.finditer(r'(?<![\w.])in\b(?!\s*\[\[)(?!\.)', rest):
        ctx = rest[max(0, m.start() - 80):m.start()]
        if ctx.rstrip().endswith('main0_in'): continue   # the parameter declaration
        c = re.search(r'(\w+)\s*\(\s*$', ctx)
        if c and c.group(1) in fwd: continue
        for nm, (loc, w) in mem.items(): rd[loc] |= full(w)
        return dict(rd)
    for m in re.finditer(r'(?<![\w.])in\.(\w+)(\.([xyzwrgba]{1,4})(?![\w(]))?', rest):
        if m.group(1) not in mem: continue
        loc, w = mem[m.group(1)]
        if m.group(3):
            for c in m.group(3): rd[loc] |= 1 << COMP[c]
        else: rd[loc] |= full(w)
    for nm, (loc, w) in mem.items(): rd.setdefault(loc, 0)
    return dict(rd)

def vs_outputs(src):
    """→ (user outputs {loc: (width, bytes per comp)}, builtin bytes, flags) from main0_out"""
    body = struct_body(src, 'main0_out')
    if body is None: return None
    outs, bi, flags = {}, 0, set()
    for ty, nm, attr in MEMBER.findall(body):
        w, b = tsize(ty)
        m = re.search(r'user\(locn(\d+)\)', attr)
        if m: outs[int(m.group(1))] = (w, b)
        else:
            mm = re.search(r'\[(\d+)\]$', nm)
            bi += w * b
            if 'render_target_array_index' in attr or 'viewport_array_index' in attr: flags.add('layer')
    # arrays like clip distance: float gl_ClipDistance [[clip_distance]] [N]; MEMBER misses "[N]" forms
    for m in re.finditer(r'^\s*float\s+\w+\s*\[\[(clip|cull)_distance\]\]\s*\[(\d+)\];', body, re.M):
        bi += 4 * int(m.group(2))
    if 'main0_l(' in src or 'main0_lz(' in src: flags.add('layer')
    return outs, bi, flags

def live_bytes(outs, bi, keep):
    """Form W bytes: builtins + per location the components up to the highest kept one."""
    tot, locs_cut, comps_cut, exact = bi, 0, 0, bi
    for loc, (w, b) in outs.items():
        msk = keep.get(loc, 0) & ((1 << w) - 1)
        k = msk.bit_length()
        tot += k * b; exact += bin(msk).count('1') * b
        if k == 0: locs_cut += 1
        else: comps_cut += w - k
    return tot, locs_cut, comps_cut, exact

class Img:
    def __init__(self, path):
        self.f = open(path, 'rb'); h = self.f.read(32); ioff, isz, n = struct.unpack('<QQQ', h[8:32])
        self.f.seek(ioff); ix = self.f.read(isz); E = struct.Struct('<QQIHBB'); pool = ix[n * E.size:]; self.ent = {}
        for k in range(n):
            a, b, nm, nl, t, fl = E.unpack_from(ix, k * E.size)
            if t == 1: self.ent[pool[nm:nm + nl].decode()] = (a, b)
    def names(self): return self.ent.keys()
    def read(self, name):
        a, b = self.ent[name]; self.f.seek(a); return self.f.read(b)

class Dir:
    def __init__(self, path): self.p = path; self.n = set(os.listdir(path))
    def names(self): return self.n
    def read(self, name):
        with open(os.path.join(self.p, name), 'rb') as f: return f.read()

def key16(s): return s.split('_')[0].split('/')[-1][:16]

def load_pairs(paths):
    pr = collections.defaultdict(set)
    for p in paths:
        if not p or not os.path.exists(p): continue
        for line in open(p):
            if line.startswith('#'): continue
            c = line.rstrip('\n').split('\t')
            if len(c) >= 2 and len(c[0]) >= 16: pr[key16(c[0])].add(key16(c[1]))
    return pr

def opener(p): return gzip.open(p, 'rt') if p.endswith('.gz') else open(p)

def load_manifest(p):
    """→ (set of (vs, fs) from R rows, set of VS keys in G rows)"""
    rp, g = set(), set()
    if not p or not os.path.exists(p): return None, g
    for line in opener(p):
        c = line.rstrip('\n').split('\t')
        if c[0] == 'R' and len(c) > 1:
            raw = bytes.fromhex(c[1][:96])
            vs, fs = raw[:24].split(b'\0')[0].decode(errors='replace'), raw[24:48].split(b'\0')[0].decode(errors='replace')
            if vs and fs: rp.add((key16(vs), key16(fs)))
        elif c[0] == 'G' and len(c) > 1: g.add(key16(c[1]))
    return rp, g

def pct(v, q):
    if not v: return 0
    v = sorted(v); return v[min(len(v) - 1, int(q * (len(v) - 1) + 0.5))]

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--game', required=True); ap.add_argument('--out', required=True)
    ap.add_argument('--img'); ap.add_argument('--dir')
    ap.add_argument('--pairs', nargs='*', default=[]); ap.add_argument('--geo', nargs='*', default=[], help='geo_pairs/mesh_pairs tables: their VS are never stripped')
    ap.add_argument('--manifest'); ap.add_argument('--ct-draws'); ap.add_argument('--progs', nargs='*', default=[])
    ap.add_argument('--limit', type=int, default=0, help='smoke: stop after N shaders')
    a = ap.parse_args(); os.makedirs(a.out, exist_ok=True); t0 = time.time()
    src = Img(a.img) if a.img else Dir(a.dir)
    keys = sorted(n[:-7] for n in src.names() if n.endswith('_b.json'))
    if a.limit: keys = keys[:a.limit]
    stage, ps_rd, vs_o, never = {}, {}, {}, {}
    nbytes = 0
    for i, k in enumerate(keys):
        try: j = json.loads(src.read(k + '_b.json'))
        except Exception: continue
        st = j.get('stage'); stage[k] = st
        if st not in ('vs', 'ps') or (k + '_b.metal') not in src.names(): continue
        msl = src.read(k + '_b.metal').decode(errors='replace'); nbytes += len(msl)
        if st == 'ps': ps_rd[k] = ps_reads(msl)
        else:
            o = vs_outputs(msl)
            if o is None: continue
            vs_o[k] = o
            if j.get('entry_tf') or j.get('tf_strides'): never[k] = 'tf'
            elif 'layer' in o[2]: never[k] = 'layer'
        if i % 5000 == 0: print(f'[outscan] {a.game} {i}/{len(keys)} {nbytes >> 20} MB {time.time() - t0:.0f}s', flush=True)
    pairs = load_pairs(a.pairs)
    for g in load_pairs(a.geo): never.setdefault(g, 'geometry')
    man, mg = load_manifest(a.manifest)
    for g in mg: never.setdefault(g, 'geometry')
    # Tier G
    G = collections.defaultdict(int)
    for rd in ps_rd.values():
        for loc, m in rd.items(): G[loc] |= m
    open_vs = set()
    if man is not None:
        for vs, fs in man:
            if fs not in pairs.get(vs, ()): open_vs.add(vs)
    rows, lib = [], {}
    for k, (outs, bi, fl) in vs_o.items():
        decl = bi + sum(w * b for w, b in outs.values())
        g_live, g_loc, g_cmp, g_ex = live_bytes(outs, bi, G)
        ps = pairs.get(k, set()) | ({fs for vs, fs in man if vs == k} if man is not None and k in open_vs else set())
        have = [p for p in ps if p in ps_rd]; miss = len(ps) - len(have)
        p_live = best = ''
        if have and not miss:
            U = collections.defaultdict(int)
            for p in have:
                for loc, m in ps_rd[p].items(): U[loc] |= m
            p_live = live_bytes(outs, bi, U)
            best = min(live_bytes(outs, bi, ps_rd[p])[0] for p in have)
        if k in never: tier, live = 'never:' + never[k], (decl, 0, 0, decl)
        elif not outs: tier, live = 'no-user-outputs', (decl, 0, 0, decl)
        elif p_live and man is not None and k not in open_vs: tier, live = 'P', p_live
        elif p_live and man is None: tier, live = 'G(closure-unknown)', (g_live, g_loc, g_cmp, g_ex)
        else: tier, live = 'G' + ('(open)' if k in open_vs else '(no-pairs)' if not ps else '(ps-missing)' if miss else ''), (g_live, g_loc, g_cmp, g_ex)
        lib[k] = (decl, live[0], best if best != '' else live[0])
        rows.append([k, len(outs), decl, g_live, p_live[0] if p_live else '-', best if best != '' else '-', tier, live[0], decl - live[0], live[1], live[2], live[3], len(ps), miss])
    rows.sort(key=lambda r: -r[8])
    with open(os.path.join(a.out, a.game + '_vs.tsv'), 'w') as f:
        f.write('vs\tn_user_out\tdecl_B\ttierG_live_B\ttierP_live_B\tbest_pair_live_B\trule_tier\trule_live_B\tsaved_B\tlocs_removed\tcomps_trimmed\texact_comp_live_B\tn_pairs\tpairs_missing_msl\n')
        for r in rows: f.write('\t'.join(map(str, r)) + '\n')
    L = []; P = L.append
    sv = [r[8] for r in rows]; cnt = collections.Counter(r[6].split('(')[0] for r in rows)
    P(f'# outscan {a.game}  src={a.img or a.dir}  {len(keys)} shaders, {len(vs_o)} VS, {len(ps_rd)} PS, {nbytes >> 20} MB MSL, {time.time() - t0:.0f}s')
    P(f'pairs tables: {len(pairs)} VS with pairs, {sum(map(len, pairs.values()))} pairs; manifest: ' + (f'{len(man)} R pairs, {len(open_vs)} VS with a pair outside the tables (pushed to Tier G)' if man is not None else 'none (closure unknown: Tier P not applied)'))
    P('rule tiers: ' + ', '.join(f'{t} {n}' for t, n in cnt.most_common()))
    P('never stripped: ' + ', '.join(f'{t} {n}' for t, n in collections.Counter(never[k] for k in vs_o if k in never).items()))
    dec = [r[2] for r in rows]
    P(f'LIBRARY (unweighted, per VS): decl mean {sum(dec)/max(1,len(dec)):.1f} B; rule live mean {sum(r[7] for r in rows)/max(1,len(rows)):.1f} B; saved mean {sum(sv)/max(1,len(sv)):.1f} p50 {pct(sv,.5)} p90 {pct(sv,.9)} max {max(sv or [0])} B; '
      f'share saved>=16 B {sum(s >= 16 for s in sv)/max(1,len(sv))*100:.1f} %; share changed {sum(s > 0 for s in sv)/max(1,len(sv))*100:.1f} %; '
      f'Tier G only: saved mean {sum(r[2]-r[3] for r in rows)/max(1,len(rows)):.1f} B, >=16 B {sum(r[2]-r[3] >= 16 for r in rows)/max(1,len(rows))*100:.1f} %')
    hot = {}
    if a.ct_draws and os.path.exists(a.ct_draws):
        acc = collections.defaultdict(lambda: [0, 0, 0, 0, 0, 0, 0]); frames = set(); miss = 0
        for r in csv.DictReader(open(a.ct_draws), delimiter='\t'):
            frames.add(r['frame']); vs, fs = key16(r['vs']), key16(r['fs'])
            v = int(r['vc'] or 0) * max(1, int(r['inst'] or 1)); s = acc[r['group']]
            s[0] += 1; s[1] += v
            if vs not in lib: miss += 1; continue
            d, lv, _ = lib[vs]; s[2] += v * d; s[3] += v * lv
            bp = live_bytes(vs_o[vs][0], vs_o[vs][1], ps_rd[fs])[0] if fs in ps_rd and vs not in never else lv
            s[4] += v * bp; s[5] += 1 if d > lv else 0; s[6] += v if d > lv else 0
        nf = max(1, len(frames))
        P(f'HOT (draw-weighted by verts = vc x inst, {a.ct_draws}, {nf} frames, {miss} draws with VS not in library):')
        for g, s in acc.items():
            dv, vb = s[1] / nf, max(1, s[1])
            saved = (s[2] - s[3]) / nf; ms = saved * SLOPE_PS * 1e-9
            hot[g] = ms
            P(f'  {g}: {s[0]/nf:.1f} draws/f, {dv/1e3:.0f} k verts/f; decl {s[2]/vb:.1f} -> rule {s[3]/vb:.1f} B/vert (per-pair best {s[4]/vb:.1f}); draws changed {s[5]/max(1,s[0])*100:.0f} % (verts {s[6]/vb*100:.0f} %); '
              f'saved {saved/1e6:.2f} MB/f -> projected {ms:.3f} ms/f at {SLOPE_PS} ps/(B*vert)')
    vsk = collections.defaultdict(list)
    for k in vs_o: vsk[k[:8]].append(k)
    psk = collections.defaultdict(list)
    for k in ps_rd: psk[k[:8]].append(k)
    for pf in a.progs:
        if not os.path.exists(pf): continue
        acc = collections.defaultdict(lambda: [0, 0, 0, 0, 0]); frames = set(); amb = nov = 0
        for r in csv.DictReader(open(pf), delimiter='\t'):
            if r['kind'] != 'R': continue
            frames.add(r['frame']); p = r['program']; n = int(r['count'] or 0)
            if not p.startswith('v') or '/' not in p: continue
            v8, f8 = p.split('/')[0][1:], p.split('/')[1][1:]
            cands = vsk.get(v8, [])
            if len(cands) != 1: amb += n if len(cands) > 1 else 0; nov += n if not cands else 0; continue
            vs = cands[0]; d, lv, _ = lib[vs]; ps = psk.get(f8, [])
            bp = live_bytes(vs_o[vs][0], vs_o[vs][1], ps_rd[ps[0]])[0] if len(ps) == 1 and vs not in never else lv
            for g in ('all', r['label'].split()[0]):
                s = acc[g]; s[0] += n; s[1] += n * d; s[2] += n * lv; s[3] += n * bp; s[4] += n if d > lv else 0
        nf = max(1, len(frames)); top = sorted((g for g in acc if g != 'all'), key=lambda g: -(acc[g][1] - acc[g][2]))[:3]
        P(f'HOT (draw-weighted, verts unknown, {pf}, {nf} frames; draws with VS prefix not in library {nov/nf:.1f}/f, ambiguous {amb/nf:.1f}/f):')
        for g in ['all'] + top:
            s = acc[g]; dn = max(1, s[0])
            P(f'  {g}: {s[0]/nf:.1f} draws/f; decl {s[1]/dn:.1f} -> rule {s[2]/dn:.1f} B/draw-mean (per-pair best {s[3]/dn:.1f}); draws changed {s[4]/dn*100:.0f} %; saved {(s[1]-s[2])/nf:.0f} B*draws/f (not bytes moved: verts/draw unknown)')
    kill_lib = sum(s >= 16 for s in sv) / max(1, len(sv)) * 100
    P(f'KILL-LINE INPUTS: whole-library >=16 B share {kill_lib:.1f} % (line 10 %); projected hot ms ' + (', '.join(f'{g} {v:.3f}' for g, v in hot.items()) if hot else 'n/a (no verts capture)') + ' (line 0.1 ms/f)')
    P(f'TOP 15 VS by saved B: ' + '; '.join(f'{r[0][:8]} {r[2]}->{r[7]} ({r[6]})' for r in rows[:15]))
    txt = '\n'.join(L) + '\n'
    open(os.path.join(a.out, a.game + '_summary.txt'), 'w').write(txt); print(txt)

if __name__ == '__main__': main()
