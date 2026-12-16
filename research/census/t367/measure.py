"""T-367 post-main spill + near-104r census (stock chain 78da4208e6ca, origin/main 8cd1c1e91b). Compiler statistics only, no dispatches.
Method = T-349 P10 (toolkit research/uma/performance/spill, a6f580e4c) without the direct/dense arms:
- every program of the T-333 Kokiri (runs/t333-kk4) and Castle Town (runs/t333-ct) traces, plus P10's 12 mesh + 1 object keys
  (paired by stats_chain.mesh_pairs with the profile's shader_pairs.tsv; partners in meshpairs.json);
- own-stage reflection: ps stats, vs vstats, cs cstats (FSBENCH_MAXTG = shader_facts local size), ms/ts mstats (T-337 hint);
- each vertex shader with its most frequent recorded fragment partner (both traces summed), vpair_stats rg11b10/d32f (T-326).
Usage: measure.py [check]. Library subset: /Volumes/2TB/nxnative-external/OoT/libs/78da4208e6ca/hot-kk-ct (extracted from
imac:~/kit/builds/0400486024DEC000-78da4208e6ca/b-78da4208e6ca.img by key; names.txt = full image listing)."""
import json, os, re, subprocess, sys, collections
from pathlib import Path
sys.path[:0] = ['/Users/d/Games/OOT/0400486024DEC000-work/t323/vsfix']
import stats_chain_vs as vs
sc = vs.sc
W = Path('/Users/d/Games/OOT/0400486024DEC000-work')
L = Path('/Volumes/2TB/nxnative-external/OoT/libs/78da4208e6ca')
lib = L / 'hot-kk-ct'
root = Path(os.environ.get('T367_ROOT', W / 't367/census'))
FACTS = '/Users/d/Games/OOT/nxC/dm/games/0400486024DEC000/shader_facts.tsv'
fc = os.environ['FSBENCH_FC']
VPAIR = str(W / 'scratch/t326/vpair_stats')
stage = {l.split('\t')[0]: l.split('\t')[1] for l in open(L / 'stages.tsv')}
mp = json.load(open(L / 'meshpairs.json'))
keys = sorted({l.split('\t')[0] for l in list(open(L / 'hot.tsv'))[1:]} | set(mp))
if os.environ.get('T367_ONLY'): keys = os.environ['T367_ONLY'].split(',')
by8 = {k[:8]: k for k in stage}
pairs = collections.Counter()
for run in ('t333-kk4', 't333-ct'):
    for line in open(W / 'runs' / run / 'progs.tsv'):
        f = line.rstrip('\n').split('\t')
        if not f[0].isdigit(): continue
        m = re.fullmatch(r'v([0-9a-f]{8})/f([0-9a-f]{8})', f[4])
        if m and m[1] in by8 and m[2] in by8: pairs[(by8[m[1]], by8[m[2]])] += int(f[5])
tg = sc.local_sizes(FACTS)
miss = [k for k in keys if not (lib / f'{k}_b.metallib').exists()]
print('keys', len(keys), collections.Counter(stage[k] for k in keys), 'missing', len(miss), 'pairs', len(pairs), 'fc', fc, flush=True)
if 'check' in sys.argv:
    assert not miss and all(Path(x).is_file() for x in [sc.FSBENCH_BATCH, sc.FSBENCH_TG, VPAIR]), (miss[:5],)
    print('tools ready', sc.FSBENCH_BATCH, sc.FSBENCH_TG, VPAIR); sys.exit()
tmp = root / 'tmp'; tmp.mkdir(exist_ok=True)
def reflect(k):
    st = stage[k]
    if st in ('ms', 'ts'): return sc.one_mesh(lib, k, st, mp[k], sc.FSBENCH_TG, fc, tmp, 240, True)
    return vs.one(lib, k, st, sc.FSBENCH_BATCH, fc, tmp, 240, tg.get(k, 0) if st == 'cs' else 0)
def paired(a, b):
    p = subprocess.run([VPAIR, str(lib / f'{a}_b.metallib'), str(lib / f'{b}_b.metallib'), 'rg11b10', 'd32f', 't367'], capture_output=True, text=True, timeout=240)
    out = {}
    for st, name in (('vs', 'Vertex Shader'), ('ps', 'Fragment Shader')):
        line = next((l for l in p.stdout.splitlines() if name in l), '')
        out[st] = dict(re.findall(r'(\w+)=(\d+)', line))
    return dict(ok=p.returncode == 0 and all('spill' in x for x in out.values()), stages=out, err=p.stderr[:180], fc=fc)
def collect(name, events):
    f = root / name
    done = {tuple(json.loads(l)['id']) for l in f.open()} if f.exists() else set()
    with f.open('a') as out:
        for key, fn in events:
            if key in done: continue
            try: r = fn()
            except subprocess.TimeoutExpired: r = {'ok': False, 'timeout': True}
            print(json.dumps(dict(id=key, **r)), file=out, flush=True)
            done.add(key)
            if len(done) % 50 == 0: print(name, len(done), flush=True)
def pair_events():
    used = set()
    lim = int(os.environ.get('T367_PAIRS', 10**9))
    for (a, b), n in pairs.most_common()[:lim]:
        if a in used: continue
        used.add(a)
        yield (a, b, n), (lambda a=a, b=b: paired(a, b))
collect('stats.jsonl', (((k,), (lambda k=k: reflect(k))) for k in keys))
collect('pairs.jsonl', pair_events())
print('done', flush=True)
