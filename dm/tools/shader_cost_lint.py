#!/usr/bin/env python3
"""Translation cost lint: count the patterns where Maxwell / Ampere code maps badly onto Apple GPUs in a game's translated MSL, and weight them by
measured GPU time.

    shader_cost_lint.py --db <build>/shader/cache/cas.db --out <work>/shader_lint [--hot hot.tsv] [--jobs 6] [--limit N] [--keys k1,k2] [--force]

Reads every `shader/<hash>/mac/<key>_b.metal` and its `_b.json` from the shader cache (sqlite, streamed: nothing is extracted to disk) and writes:
  per_shader.tsv   one row per shader: the pattern counts below, its size, its stage, its pc_paired archive and program
  patterns.tsv     each pattern: shaders that have it, total count, the hot shaders' share and an estimated ms a frame (see COST)
  hot.tsv          the hot shaders (--hot) with their counts and each pattern's estimated ms
  ubershaders.tsv  programs (archive#BNSH@offset) ranked by their variations' constant-buffer switches
  report.md        the summary

--hot is a TSV `key<TAB>ms<TAB>note`: the GPU time a frame measured (or apportioned) for a shader key; the estimates are only as good as it is.

The counts are taken from the shader's own code up to its first entry point's end, without spirv-cross's spv* helpers (a pixel shader's _u / alpha /
logic entry points repeat its body at some chains, a mesh shader's main0_z wraps it).

Patterns (MSL signature in brackets):
  raw_pool      global memory traced to no storage buffer, resolved through the memory pool table at each access (json note count; calls of the
                lookup helper `int _N(thread const int&, thread const int&, thread const int&, device _T&, ...)`)
  cas_store     compare-and-swap loops (atomic_compare_exchange_weak_explicit): byte / half-word stores, ATOMS.INC/DEC, ATOMG.CAS
  subword_rmw   threadgroup byte / half-word stores as an atomic and + or pair on their word
  mulx          spvMulExtended (a [[clang::optnone]] helper) and mulhi: IMAD.HI / IMAD.WIDE / XMAD chains
  shfl          spvSubgroupShuffle / simd_shuffle calls; shfl_lane = literal-lane broadcasts (lane-by-lane reads of a whole subgroup);
                shfl_emul = calls of helpers that rebuild SHFL's clamp / segment mask from gl_SubgroupInvocationID
  mma           simdgroup_matrix use (HMMA) and simdgroup_barrier fences (LDSM)
  i64           lines with 64-bit integer types in the body
  idiv          integer division / modulo by a non-constant (no integer divider on Apple GPUs: a software sequence)
  fdiv          float division a / b that is not 1.0 / b
  gather_dyn    gathers whose offset is not a literal (spvGatherConstOffsets loops)
  nan_scrub     select(x, 0, isnan(x)) on coordinates and values
  clamp         precise::clamp / min / max (fast:: rewritten to precise::)
  border        dm_bs: border colour emulation, one branch and a possible second sample per sample
  pool_mark     dm_pool_mark: a device atomic read (and rare fetch_or) per texture pool access
  bitcast       as_type<> (free on Apple GPUs: registers are untyped; listed for completeness)
  conv          int() / uint() / float() / half() conversions; *_loop: the same inside loops
  half_unpack   as_type<half2>(...) unpacks
  tg_bytes      threadgroup memory declared; mesh payload / threads from the json
  loop_phi      the most plain copies at the head of one loop (spirv-cross's phi copies): a live-value proxy for register pressure
  ssa           assignments in the body: the size proxy every estimate divides by
Ubershader flags: if / break / switch whose condition comes only from constant-buffer loads (cb_if, cb_exit), samples inside branches
(cond_samples), body size.
"""
import argparse, collections, json, multiprocessing, os, re, sqlite3, subprocess, sys

PATTERNS = ['raw_pool', 'raw_calls', 'cas_store', 'subword_rmw', 'mulx', 'shfl', 'shfl_lane', 'shfl_emul', 'mma', 'i64', 'idiv', 'fdiv', 'gather_dyn', 'nan_scrub',
            'clamp', 'border', 'pool_mark', 'bitcast', 'conv', 'conv_loop', 'half_unpack', 'tg_bytes', 'loop_phi']

# Cost of one occurrence in simple ALU operations (one fma = 1), and the share a translator fix could remove. Rough, from Apple GPU facts
# (Asahi's AGX notes: untyped registers, no integer divider, native simd shuffles, saturate as a free modifier, device loads ~ hundreds of cycles of
# latency hidden only by occupancy) and from what the chain's own fixes measured (#1464, #1752, #1663). Used only to rank, not to promise.
COST = {
    'raw_calls': (40, 0.6),   # table walk: 2+ device loads, 64-bit compares; #1752 resolves once per run
    'cas_store': (25, 0.8),   # load, merge, CAS, retry
    'subword_rmw': (6, 0.8),  # threadgroup byte / half-word store as atomic and + or
    'mulx': (4, 0.5),         # optnone helper; #1663 measured no gain on the culling kernels
    'shfl': (2, 0.3),
    'shfl_emul': (8, 0.7),    # mask math around a shuffle the SHFL mode could name directly
    'shfl_lane': (2, 0.5),    # 32 broadcasts that could be one threadgroup read or fewer shuffles
    'i64': (3, 0.5),
    'idiv': (30, 0.7),
    'fdiv': (3, 0.5),         # IEEE division vs reciprocal-multiply
    'gather_dyn': (8, 0.9),
    'nan_scrub': (2, 0.8),
    'clamp': (1, 0.5),        # precise:: may lose the free saturate modifier
    'border': (3, 0.8),       # uniform branch and a bit test per sample when no border sampler is bound
    'pool_mark': (10, 0.9),   # device atomic load per access
    'conv_loop': (1, 0.3),
    'half_unpack': (1, 0.3),
}
SAMPLE_COST = 8               # a texture sample in ALU-op units, for the denominator

_ENTRY = re.compile(r'^(?:\[\[(?:early_fragment_tests|mesh|object)\]\]\s*)?(?:fragment |vertex |kernel |void )[^\n]*\bmain0\w*\(', re.M)
_SPV_FN = re.compile(r'^(?:template<[^\n]*>\n)?(?:\[\[clang::optnone\]\] |static |inline )+[^\n]*\b(?:spv\w+|dm_bmix|dm_bs|dm_pool_mark)\([^\n]*\n\{.*?\n\}\n', re.M | re.S)
_LOOKUP = re.compile(r'^(?:int|void|uint|float|bool) (_\d+)\(thread const int& _\d+, thread const int& _\d+, thread const int& _\d+, (?:const )?device', re.M)
_SHFL_FN = re.compile(r'^(?:static inline[^\n]*\n)?(?:int|uint|float) (_\d+)\(([^)]*)\)\n\{(.*?)\n\}', re.M | re.S)
_CB = re.compile(r'\(\*spvDescriptorSet0\.[a-z]p_c\d+\)\._m\d+\[\d+\](?:\.[xyzw]+)?|spvDescriptorSet0\.[a-z]p_c\d+->_m\d+\[\d+\](?:\.[xyzw]+)?')
_DECL = re.compile(r'^\s*(?:const\s+)?(?:bool|int|uint|float|half|short|ushort|u?long)\d?\s+(_\d+)\s*=\s*(.*);\s*$')
_ASSIGN = re.compile(r'^\s*(_\d+)\s*=\s*(.*);\s*$')
_ID = re.compile(r'\b_\d+\b')
_LIT = re.compile(r'\b\d+(?:\.\d+)?(?:[eE][-+]?\d+)?[uUfh]?\b|\b0x[0-9a-fA-F]+u?\b|\btrue\b|\bfalse\b')
_NONUNI = re.compile(r'\bin\.|gl_|spvDescriptorSet0|\.sample|\.read|\.gather|simd_|spvSubgroup|atomic|\bdm_|\bout\.|_lid|_tg')
_IF = re.compile(r'^\s*(?:else\s+)?if \((!?)\(?(_\d+)\)?\)\s*$')
_SAMPLE = re.compile(r'\.(?:sample|sample_compare|gather|gather_compare|read)\(')
_TG = re.compile(r'^\s*threadgroup\s+(?:spvUnsafeArray<(\w+), (\d+)>\s+\w+;|(\w+?)(\d?)\s+\w+\[(\d+)\];)', re.M)
_SIZE = {'uint': 4, 'int': 4, 'float': 4, 'half': 2, 'ushort': 2, 'short': 2, 'uchar': 1, 'char': 1, 'bool': 1, 'ulong': 8, 'long': 8}


def body_of(msl):
    """(the shader's own code: its helper functions, stage body and first entry point, without spirv-cross's spv* helpers and without the
    entry points after the first, which repeat or wrap it; the text before the first entry point)."""
    m = list(_ENTRY.finditer(msl))
    b = m[1].start() if len(m) > 1 else len(msl)
    a = m[0].start() if m else 0
    return _SPV_FN.sub('', msl[:b]), msl[:a]


def loops(lines):
    """[(first, last)] line ranges of `do {...} while` and `for (...) {...}` loops."""
    out = []; i = 0; n = len(lines)
    for i, l in enumerate(lines):
        s = l.strip()
        if s == 'do' or s.startswith('for (') or s.startswith('while ('):
            j = i + 1; d = 0; started = False
            while j < n:
                d += lines[j].count('{') - lines[j].count('}')
                if '{' in lines[j]: started = True
                if started and d <= 0: break
                j += 1
            out.append((i, min(j, n - 1)))
    return out


def lint(name, msl, js):
    r = collections.Counter()
    body, head = body_of(msl)
    lines = body.split('\n')
    r['lines'] = len(lines); r['bytes'] = len(body)
    try: j = json.loads(js) if js else {}
    except ValueError: j = {}
    notes = j.get('notes') or []
    r['raw_pool'] = sum('memory pool table' in n for n in notes)
    r['gptr'] = sum('gptr' in n for n in notes)
    fns = _LOOKUP.findall(head)
    r['raw_calls'] = sum(len(re.findall(r'\b' + f + r'\(', body)) - 1 for f in fns)
    emul = [f for f, args, b in _SHFL_FN.findall(head) if 'spvSubgroupShuffle' in b and 'gl_SubgroupInvocationID' in args]
    r['shfl_emul'] = sum(len(re.findall(r'\b' + f + r'\(', body)) - 1 for f in emul)
    r['subword_rmw'] = len(re.findall(r'atomic_fetch_(?:and|or)_explicit\(\(threadgroup', body))
    whole = body
    r['cas_store'] = whole.count('atomic_compare_exchange_weak_explicit')
    r['mulx'] = body.count('spvMulExtended<') + len(re.findall(r'\bmulhi\(', body))
    r['shfl'] = len(re.findall(r'\bspvSubgroupShuffle\w*\(|\bsimd_shuffle\w*\(|\bsimd_broadcast\(', body))
    r['shfl_lane'] = len(re.findall(r'spvSubgroupShuffle\([^;]*, \d+u\)', body))
    r['mma'] = len(re.findall(r'\bsimdgroup_(?:multiply|load|store|barrier)\w*\(', body))
    r['i64'] = sum(1 for l in lines if re.search(r'\bu?long[234]?\b', l))
    r['idiv'] = sum(1 for l in lines if re.match(r'^\s*u?int\d? _\d+ = ', l) and re.search(r'_\d+\)? [/%] (?!\d)', l))
    r['fdiv'] = sum(1 for l in lines if re.match(r'^\s*(?:float|half)\d? _\d+ = ', l) and ' / ' in l and not re.search(r'= 1\.0h? / ', l))
    r['gather_dyn'] = whole.count('spvGatherConstOffsets') and body.count('spvGatherConstOffsets')
    r['nan_scrub'] = len(re.findall(r'select\((_\d+), \w+\(0\.0\), isnan\(\1\)\)', body)) + len(re.findall(r'isnan\(', body)) // 4
    r['clamp'] = len(re.findall(r'\bprecise::(?:clamp|min|max)\(', body))
    r['border'] = body.count('dm_bs(')
    r['pool_mark'] = body.count('dm_pool_mark(')
    r['bitcast'] = body.count('as_type<')
    r['half_unpack'] = len(re.findall(r'as_type<half[24]>', body))
    conv = re.compile(r'\b(?:int|uint|float|half)\d?\((?!0\.0\))')
    r['conv'] = len(conv.findall(body))
    r['samples'] = len(_SAMPLE.findall(body))
    r['ssa'] = sum(1 for l in lines if ' = ' in l)
    lp = loops(lines)
    inloop = set()
    for a, b in lp: inloop.update(range(a, b + 1))
    r['loops'] = len(lp)
    r['conv_loop'] = sum(len(conv.findall(lines[i])) for i in inloop)
    phi = 0
    for a, b in lp:
        k = a + 2; c = 0
        while k < len(lines) and re.match(r'^\s*(?:bool|int|uint|float|half)\d? _\d+ = (?:as_type<\w+>\()?_\d+\)?;\s*$', lines[k]): c += 1; k += 1
        phi = max(phi, c)
    r['loop_phi'] = phi
    tg = 0
    for t1, n1, t2, w, n2 in _TG.findall(whole):
        if t1: tg += _SIZE.get(t1, 4) * int(n1)
        else: tg += _SIZE.get(t2, 4) * max(int(w or 1), 1) * int(n2)
    r['tg_bytes'] = tg
    # ubershader flags: conditions that come only from constant-buffer loads
    uni = set(); depth = 0; cond_depth = []; base = None
    for i, l in enumerate(lines):
        m = _DECL.match(l) or _ASSIGN.match(l)
        if m:
            v, e = m.groups()
            e2 = _CB.sub(' C ', e)
            ok = ('C' in e2 or any(x in uni for x in _ID.findall(e2))) and not _NONUNI.search(e2) and all(x in uni for x in _ID.findall(e2))
            if ok and (_DECL.match(l) or v in uni): uni.add(v)
            elif v in uni: uni.discard(v)
        m = _IF.match(l)
        if m and m.group(2) in uni:
            nxt = lines[i + 2].strip() if i + 2 < len(lines) else ''
            if nxt == 'break;' and i in inloop: r['cb_exit'] += 1
            else: r['cb_if'] += 1
        if re.match(r'^\s*switch \((_\d+)\)', l) and re.match(r'^\s*switch \((_\d+)\)', l).group(1) in uni: r['cb_switch'] += 1
        if base is None and '{' in l: base = depth + 1
        if base is not None and depth > base and _SAMPLE.search(l): r['cond_samples'] += 1
        depth += l.count('{') - l.count('}')
    ms = j.get('mesh_stage') or {}
    r['mesh_threads'] = ms.get('threads') or 0
    r['mesh_payload'] = ms.get('payload') or 0
    key = name.rsplit('/', 1)[-1].split('_b.')[0]
    pc = j.get('pc_paired') or ''
    archive = pc.split('#')[0].rsplit('/', 1)[-1] if pc else ''
    program = pc.rsplit('#var', 1)[0] if pc else ''
    return key, j.get('stage') or '', archive, program, pc, dict(r)


def _work(item):
    name, msl, js = item
    try: return lint(name, msl, js)
    except Exception as e:
        import traceback; traceback.print_exc()
        return (name.rsplit('/', 1)[-1].split('_b.')[0], 'error', '', '', str(e)[:80], {})


def stream(db, keys=None, limit=None):
    con = sqlite3.connect('file:' + db + '?mode=ro', uri=True)
    q = ("select e.name, b.data from entry e join blob b on b.id = e.blob where e.name >= 'shader/' and e.name < 'shader0' "
         "and (e.name like '%\\_b.metal' escape '\\' or e.name like '%\\_b.json' escape '\\') order by e.name")
    pend = {}; n = 0
    for name, data in con.execute(q):
        k = name.rsplit('/', 1)[-1].split('_b.')[0]
        if keys and k not in keys: continue
        stem = name.rsplit('.', 1)[0]
        d = pend.setdefault(stem, {})
        d[name.rsplit('.', 1)[1]] = data.decode('utf-8', 'replace') if isinstance(data, bytes) else data
        if 'metal' in d and 'json' in d:
            yield stem + '.metal', d['metal'], d['json']; del pend[stem]; n += 1
            if limit and n >= limit: return
    for stem, d in pend.items():
        if 'metal' in d: yield stem + '.metal', d['metal'], d.get('json', '')


def busy(work):
    if subprocess.run(['pgrep', '-x', 'dmhost'], capture_output=True).returncode == 0: return 'a game (dmhost) is running'
    lock = os.path.join(work, 'run.lock')
    if os.path.exists(lock) and subprocess.run(['lsof', lock], capture_output=True).returncode == 0: return lock + ' is held'
    return None


def est(r, hot_ms):
    """{pattern: estimated ms a frame removable} for one shader with hot_ms of GPU time."""
    base = r.get('ssa', 0) + SAMPLE_COST * r.get('samples', 0)
    cost = {p: r.get(p, 0) * c for p, (c, _) in COST.items()}
    tot = base + sum(cost.values())
    if tot <= 0: return {}
    return {p: hot_ms * cost[p] / tot * COST[p][1] for p in COST if cost[p]}


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--db', required=True); ap.add_argument('--out', required=True); ap.add_argument('--hot')
    ap.add_argument('--jobs', type=int, default=6); ap.add_argument('--limit', type=int); ap.add_argument('--keys')
    ap.add_argument('--force', action='store_true', help='scan while a game runs (distorts its measurements)')
    a = ap.parse_args()
    why = busy(os.path.dirname(os.path.normpath(a.out)))
    if why and not a.force: sys.exit(f'not scanning: {why} (the scan reads the whole cache; wait, or --force)')
    os.makedirs(a.out, exist_ok=True)
    hot = {}
    if a.hot:
        for l in open(a.hot):
            if l.startswith('#') or not l.strip(): continue
            f = l.rstrip('\n').split('\t'); hot[f[0]] = (float(f[1]), f[2] if len(f) > 2 else '')
    keys = set(a.keys.split(',')) if a.keys else None
    rows = []
    with multiprocessing.Pool(a.jobs) as pool:
        for i, row in enumerate(pool.imap_unordered(_work, stream(a.db, keys, a.limit), chunksize=16)):
            rows.append(row)
            if i % 2000 == 0: print(f'{i} shaders', file=sys.stderr, flush=True)
    cols = ['lines', 'ssa', 'samples', 'loops'] + PATTERNS + ['gptr', 'cb_if', 'cb_exit', 'cb_switch', 'cond_samples', 'mesh_threads', 'mesh_payload']
    with open(os.path.join(a.out, 'per_shader.tsv'), 'w') as f:
        f.write('key\tstage\tarchive\tpc_paired\t' + '\t'.join(cols) + '\n')
        for key, st, ar, prog, pc, r in sorted(rows):
            f.write(f'{key}\t{st}\t{ar}\t{pc}\t' + '\t'.join(str(r.get(c, 0)) for c in cols) + '\n')
    by = {r[0]: r for r in rows}
    # patterns
    tot = collections.Counter(); nsh = collections.Counter(); hot_est = collections.Counter(); hot_hit = collections.defaultdict(list)
    for key, st, ar, prog, pc, r in rows:
        for p in PATTERNS:
            if r.get(p): tot[p] += r[p]; nsh[p] += 1
    hrows = []
    for k, (ms, note) in hot.items():
        if k not in by: hrows.append((k, ms, note, None, {})); continue
        e = est(by[k][5], ms); hrows.append((k, ms, note, by[k], e))
        for p, v in e.items():
            hot_est[p] += v
            if by[k][5].get(p): hot_hit[p].append(k)
    with open(os.path.join(a.out, 'patterns.tsv'), 'w') as f:
        f.write('pattern\tshaders\ttotal\thot_shaders\test_ms\tunit_cost\tremovable\n')
        for p in sorted(PATTERNS, key=lambda p: (-hot_est[p], -tot[p])):
            c = COST.get(p, ('', ''))
            f.write(f'{p}\t{nsh[p]}\t{tot[p]}\t{",".join(hot_hit[p])}\t{hot_est[p]:.3f}\t{c[0]}\t{c[1]}\n')
    with open(os.path.join(a.out, 'hot.tsv'), 'w') as f:
        f.write('key\tms\tnote\tstage\tarchive\tlines\tsamples\t' + '\t'.join(PATTERNS) + '\tcb_if\tcb_exit\test\n')
        for k, ms, note, row, e in sorted(hrows, key=lambda x: -x[1]):
            if row is None: f.write(f'{k}\t{ms}\t{note}\tmissing\n'); continue
            r = row[5]
            f.write(f'{k}\t{ms}\t{note}\t{row[1]}\t{row[2]}\t{r.get("lines", 0)}\t{r.get("samples", 0)}\t' + '\t'.join(str(r.get(p, 0)) for p in PATTERNS)
                    + f'\t{r.get("cb_if", 0)}\t{r.get("cb_exit", 0)}\t' + ' '.join(f'{p}={v:.3f}' for p, v in sorted(e.items(), key=lambda x: -x[1]) if v >= 0.005) + '\n')
    # ubershaders: by program
    prog = collections.defaultdict(list)
    for key, st, ar, pg, pc, r in rows:
        if pg: prog[pg].append((key, st, r))
    with open(os.path.join(a.out, 'ubershaders.tsv'), 'w') as f:
        f.write('program\tvariations\tstages\tmax_cb_if\tmax_cb_exit\tmax_cond_samples\tmax_lines\thot_keys\tkeys\n')
        def score(v): return max(r.get('cb_if', 0) + 2 * r.get('cb_exit', 0) + r.get('cb_switch', 0) for _, _, r in v)
        for pg, v in sorted(prog.items(), key=lambda x: -score(x[1])):
            hk = [k for k, _, _ in v if k in hot]
            f.write(f'{pg}\t{len(v)}\t{",".join(sorted({s for _, s, _ in v}))}\t{max(r.get("cb_if", 0) for _, _, r in v)}\t{max(r.get("cb_exit", 0) for _, _, r in v)}'
                    f'\t{max(r.get("cond_samples", 0) for _, _, r in v)}\t{max(r.get("lines", 0) for _, _, r in v)}\t{",".join(hk)}\t{",".join(k for k, _, _ in v[:12])}\n')
    with open(os.path.join(a.out, 'report.md'), 'w') as f:
        f.write(f'# Translation cost lint\n\n{len(rows)} shaders from {a.db}; hot table {a.hot or "none"} ({sum(m for m, _ in hot.values()):.2f} ms named).\n\n')
        f.write('| pattern | shaders | total | est. ms (hot) | hot shaders |\n|---|---|---|---|---|\n')
        for p in sorted(PATTERNS, key=lambda p: (-hot_est[p], -tot[p])):
            f.write(f'| {p} | {nsh[p]} | {tot[p]} | {hot_est[p]:.2f} | {", ".join(hot_hit[p][:6])} |\n')
    print(f'{len(rows)} shaders → {a.out}', file=sys.stderr)


if __name__ == '__main__':
    main()
