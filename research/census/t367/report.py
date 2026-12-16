"""T-367 census report: stats.jsonl + pairs.jsonl joined with T-333 pass weights (hot.tsv: kk_ms / ct_ms = per-frame GPU ms of the
passes (counters_pass stages a+c) whose recorded program names this shader; a pass's ms counts for both its vs and ps, so weights rank,
they do not add up). Writes stats.tsv, spill.tsv (spill > 0), cliff.tsv (regs 105-120 / 85-96 / 65-72, or cs threads below 1024),
pairs.tsv, helpers.tsv (T-349 cross-check: raw-VA / noinline helper calls per shader) and summary.txt.
Static compiler numbers: compare keys and stages, not memory traffic or ms."""
import json, re, collections, os
from pathlib import Path
root = Path(os.environ.get('T367_ROOT', '/Users/d/Games/OOT/0400486024DEC000-work/t367/census'))
L = Path('/Volumes/2TB/nxnative-external/OoT/libs/78da4208e6ca'); lib = L / 'hot-kk-ct'
hot = {}
for l in list(open(L / 'hot.tsv'))[1:]:
    k, k8, roles, kk, ct = l.rstrip('\n').split('\t'); hot[k] = (float(kk), float(ct))
def kv_of(r):
    if r.get('ok'): return r['kv']
    if r.get('stage') == 'ps' and r.get('rc') == 0 and r.get('raw', '').count('\t') >= 1:   # fsbench stats: one unlabelled row (P10 report.py)
        kv = dict(re.findall(r'(\w+)=(\d+)', r['raw'].split('\t')[-1]))
        if {'instr', 'regs', 'spill'} <= kv.keys(): return kv
    return None
rows, fails = [], []
for l in open(root / 'stats.jsonl'):
    r = json.loads(l); k = r['id'][0]; kv = kv_of(r)
    if kv is None: fails.append((k, r.get('stage'), r.get('rc'), (r.get('raw') or '')[:120])); continue
    kk, ct = hot.get(k, (0.0, 0.0))
    rows.append(dict(key=k, stage=r['stage'], regs=int(kv['regs']), spill=int(kv['spill']), instr=int(kv['instr']), threads=kv.get('threads', '-'),
                     maxtg=kv.get('maxtg', r.get('maxtg', '-')), kk=kk, ct=ct, w=kk + ct))
cols = ['key', 'stage', 'regs', 'spill', 'instr', 'threads', 'maxtg', 'kk', 'ct', 'w']
def write(name, rs):
    with open(root / name, 'w') as f:
        f.write('\t'.join(cols) + '\n')
        for r in rs: f.write('\t'.join(f'{r[c]:.4f}' if isinstance(r[c], float) else str(r[c]) for c in cols) + '\n')
rows.sort(key=lambda r: -r['w'])
write('stats.tsv', rows)
spill = [r for r in rows if r['spill'] > 0]; write('spill.tsv', spill)
def band(r):
    g = r['regs']
    return '105-120>104' if 105 <= g <= 120 else '85-96>84' if 85 <= g <= 96 else '65-72>64' if 65 <= g <= 72 else None
cliff = [dict(r, band=band(r)) for r in rows if band(r) and r['spill'] == 0]
cols.append('band'); write('cliff.tsv', cliff); cols.pop()
prs = []
if (root / 'pairs.jsonl').exists():
    for l in open(root / 'pairs.jsonl'):
        r = json.loads(l); a, b, n = r['id']
        if not r.get('ok'): fails.append((a + '/' + b, 'pair', None, r.get('err', '')[:120])); continue
        s = r['stages']; prs.append((a, b, n, int(s['vs']['regs']), int(s['vs']['spill']), int(s['ps']['regs']), int(s['ps']['spill']), hot.get(a, (0, 0))))
with open(root / 'pairs.tsv', 'w') as f:
    f.write('vs\tps\tdraws\tvs_regs\tvs_spill\tps_regs\tps_spill\tvs_kk_ms\tvs_ct_ms\n')
    for a, b, n, vr, vsp, pr, psp, (kk, ct) in sorted(prs, key=lambda p: -p[2]): f.write(f'{a}\t{b}\t{n}\t{vr}\t{vsp}\t{pr}\t{psp}\t{kk:.4f}\t{ct:.4f}\n')
# T-349 cross-check: helper calls in each translated body
# UMA classes (T-349): the guest-VA paths a unified-memory host would replace. raw_* = live raw-VA lookup / base; sparse_* = guarded sparse
# storage paths, specialized away under FC 219=1 (dm_sparse_off, IN_GAME_FC) so counted but marked dead; dm_atomic_add_f32 = emulated float atomic.
UMA = ['dmsh_raw_find', 'dmsh_raw_base', 'dmsh_raw_last', 'dmsh_storage_offset']
SPARSE = ['dmsh_sparse_storage_load', 'dmsh_sparse_storage_store', 'dmsh_sparse_storage_address']
OTHER = ['dm_atomic_add_f32', 'dm_lg_read_abort']
DEF = lambda n: re.compile(r'^[ \t]*(?:static[ \t]+)?(?:inline[ \t]+)?(?:__attribute__\(\(\w+\)\)[ \t]+)?[\w:<>, ]+?[ \t*&]' + n + r'\s*\(', re.M)
def calls(src, n): return len(re.findall(r'\b' + n + r'\s*\(', src)) - len(DEF(n).findall(src))
pat = {n: None for n in UMA + SPARSE + OTHER}
pat['spvUnsafeArray'] = r'spvUnsafeArray<'   # thread arrays: stack on AGX whatever the memory model
pat['raw_cache_refs'] = r'dmsh_raw_base\([^;]*'   # placeholder, replaced below
pat['noinline_defs'] = r'__attribute__\(\(noinline\)\)|\[\[\s*clang::noinline\s*\]\]'
hel = collections.Counter(); helper_names = collections.Counter(); per = []
for r in rows:
    src = (lib / f"{r['key']}_b.metal").read_text(errors='replace')
    c = {n: (calls(src, n) if p is None else len(re.findall(p, src))) for n, p in pat.items()}
    m = re.search(r'\bdmsh_raw_base\(([^)]*)\)\s*\n\{', src); c['raw_cache_refs'] = m[1].count('thread uint&') if m else 0   # range-cache registers passed by reference into dmsh_raw_base
    c['uma_live'] = sum(c[n] for n in UMA); c['sparse_dead'] = sum(c[n] for n in SPARSE)
    for m in re.finditer(r'(?:__attribute__\(\(noinline\)\)|\[\[\s*clang::noinline\s*\]\])[^\n(]*?\b(\w+)\s*\(', src): helper_names[m[1]] += 1
    per.append((r['key'], r['stage'], r['spill'], c)); hel.update({n: v for n, v in c.items()})
with open(root / 'helpers.tsv', 'w') as f:
    f.write('key\tstage\tspill\t' + '\t'.join(list(pat) + ['uma_live', 'sparse_dead']) + '\n')
    for k, st, sp, c in per: f.write(f'{k}\t{st}\t{sp}\t' + '\t'.join(str(c[n]) for n in list(pat) + ['uma_live', 'sparse_dead']) + '\n')
out = []
P = lambda *a: out.append(' '.join(str(x) for x in a))
P('T-367 census chain 78da4208e6ca main 8cd1c1e91b FC', json.loads(open(root / 'stats.jsonl').readline()).get('fc'))
P('stats ok', len(rows), 'failed', len(fails))
for st in sorted({r['stage'] for r in rows}):
    rs = [r for r in rows if r['stage'] == st]; sp = [r for r in rs if r['spill']]
    cof = {k: c for k, s, _, c in per}
    rawsp = [r for r in sp if cof[r['key']]['uma_live']]
    P(f'{st}: keys {len(rs)} spilling {len(sp)} spill_B {sum(r["spill"] for r in sp)} | in shaders with live UMA calls: {len(rawsp)} keys {sum(r["spill"] for r in rawsp)} B | without: {len(sp)-len(rawsp)} keys {sum(r["spill"] for r in sp)-sum(r["spill"] for r in rawsp)} B'
      f' regs>=128 {sum(r["regs"] >= 128 for r in rs)} 105-120 {sum(105 <= r["regs"] <= 120 for r in rs)} 85-96 {sum(85 <= r["regs"] <= 96 for r in rs)}')
P('pairs ok', len(prs), 'vs spilling', sum(p[4] > 0 for p in prs), 'B', sum(p[4] for p in prs), 'ps spilling', sum(p[6] > 0 for p in prs), 'B', sum(p[6] for p in prs))
P('helper calls (all shaders):', dict(hel)); P('noinline helper names:', helper_names.most_common(20))
P('\ntop 25 spilling by weight (kk+ct pass ms):')
cof = {k: c for k, s, _, c in per}
for r in spill[:25]: P(f"  {r['key']} {r['stage']} regs {r['regs']} spill {r['spill']} instr {r['instr']} thr {r['threads']} kk {r['kk']:.3f} ct {r['ct']:.3f} uma_live {cof[r['key']]['uma_live']}")
P('\ntop 25 spilling with NO live UMA call (T-367 targets):')
for r in [r for r in spill if not cof[r['key']]['uma_live']][:25]: P(f"  {r['key']} {r['stage']} regs {r['regs']} spill {r['spill']} instr {r['instr']} thr {r['threads']} kk {r['kk']:.3f} ct {r['ct']:.3f}")
P('\ntop 25 near-cliff (spill 0) by weight:')
for r in cliff[:25]: P(f"  {r['key']} {r['stage']} regs {r['regs']} band {r['band']} instr {r['instr']} thr {r['threads']} kk {r['kk']:.3f} ct {r['ct']:.3f}")
P('\nfailures:'); [P('  ', *f) for f in fails[:40]]
(root / 'summary.txt').write_text('\n'.join(out) + '\n'); print('\n'.join(out[:60]))
