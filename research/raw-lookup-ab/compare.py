#!/usr/bin/env python3
"""T-350 (raw-lookup-cost) Air quick job: AGX stats and pixel bit-exactness of main vs B3 libraries (author 12-14).
compare.py <lib root> <out dir> [--fsbench BIN] [--sample N] [--seed S] [--only-keys FILE] [--no-run]
<lib root>/manifest.tsv rows: game key stage entry tg same|diff (flatten.py, on the iMac); libraries in <lib root>/<game>/<arm>/<key>_b.{metallib,metal,json}.
1. Stats, FSBENCH_FC = IN_GAME_FC (fsbench_fc.py): every row of dk/sr/orb/prag, OoT's forced rows (scene keys, #3524) and N seeded random OoT diff rows
   (OoT's raw shaders are mostly copies of one template). ps -> stats, vs -> vstats, cs -> cstats (FSBENCH_MAXTG = threadgroup size), ms -> mstats <lib> -
   (null fragment). One stats-batch per arm; a timed-out line restarts the batch after it. Writes stats.tsv: game key stage arm regs spill instr + raw text.
2. Pixel bit-exactness: each OoT pixel key drawn at F2400 of runs/t191sc2-<scene> (first scene with >= 1 draw): fsbench.py scene (main's reflection and MSL),
   then one fsbench run of main, b3 and a byte copy of main (A/A), R=1, under Metal API + shader validation. Writes exact.tsv: key scene diff_b3 diff_aa note.
Summary to stdout and summary.txt."""
import sys, os, re, random, subprocess, shutil, collections
W = os.environ.get('OOT_WORK', '/Users/d/Games/OOT/0400486024DEC000-work')
sys.path.insert(0, W + '/harness'); from fsbench_fc import IN_GAME_FC
PY = '/Users/d/Games/macnative-venv/bin/python'; FSPY = W + '/toolkit/research/fsbench/fsbench.py'
a = sys.argv[1:]
def opt(n, d):
    return type(d)(a[a.index(n) + 1]) if n in a else d
ROOT, OUT = a[0], a[1]; FB = opt('--fsbench', W + '/toolkit-bin/fsbench-' + open(W + '/toolkit/PIN').read().strip()[:9]); N = opt('--sample', 150); SEED = opt('--seed', 'T350')
ARMS = opt('--arms', 'main,b3').split(','); PART = opt('--part', 'all'); SH = tuple(map(int, opt('--shard', '0/1').split('/'))); TAG = '' if SH == (0, 1) else f'-s{SH[0]}of{SH[1]}'   # quick jobs (300 s cap): --part stats --arms main | b3, --part exact; then --part summary
ONLY = set(open(opt('--only-keys', '')).read().split()) if '--only-keys' in a else None
os.makedirs(OUT, exist_ok=True); FORCE = set(open(ROOT + '/force.txt').read().split()) if os.path.exists(ROOT + '/force.txt') else set()
rows = [l.rstrip('\n').split('\t') for l in open(ROOT + '/manifest.tsv') if l.strip()]
if ONLY is not None: rows = [r for r in rows if r[1] in ONLY]
oot_diff = sorted(r[1] for r in rows if r[0] == 'oot' and r[5] == 'diff' and r[1] not in FORCE)
pick = set(random.Random(SEED).sample(oot_diff, min(N, len(oot_diff))))
sel = [r for r in rows if r[0] != 'oot' or r[1] in FORCE or r[1] in pick]
sel = [r for n, r in enumerate(sel) if n % SH[1] == SH[0]]   # --shard i/n: every n-th row from i (stats and pixel keys)
MODE = {'ps': 'stats', 'fs': 'stats', 'vs': 'vstats', 'cs': 'cstats', 'ms': 'mstats'}   # ts (task/object) rows: no stats mode, skipped and counted
print(f'FSBENCH_FC={IN_GAME_FC} fsbench={FB} rows {len(rows)} selected {len(sel)} part {PART} arms {ARMS} shard {SH} (oot diff {len(oot_diff)}, sampled {len(pick)}, seed {SEED}; no stats mode, skipped: {sum(1 for r in sel if r[2] not in MODE)})', flush=True)
def lib(r, arm): return f'{ROOT}/{r[0]}/{arm}/{r[1]}_b.metallib'
def parse(txt, mode):   # the AGX stage row: the fragment line for stats/cstats, the "Vertex"/"Mesh" row for vstats/mstats
    ls = [l for l in txt.splitlines() if 'regs=' in l]
    want = {'vstats': 'ertex', 'mstats': 'esh'}.get(mode)
    if want: ls = [l for l in ls if want in l] or ls
    if not ls: return None
    g = lambda k: (re.search(r'\b' + k + r'=(\d+)', ls[0]) or [0, -1])[1]
    return g('regs'), g('spill'), g('instr')
if '--dry' in a:   # smoke at the desk (no Metal compile): libraries present, the batch lists, the scene of each pixel key
    miss = [lib(r, x) for r in sel for x in ('main', 'b3') if not os.path.exists(lib(r, x))]
    print('modes', collections.Counter(MODE.get(r[2], '?' + r[2]) for r in sel), 'missing libs', len(miss), miss[:3])
    sc = collections.Counter()
    for s in ('kokiri', 'zora', 'town', 'dodongo', 'house'):
        lg = f'{W}/runs/t191sc2-{s}/game.log'
        ks = {m[1] for l in open(lg, errors='replace') for m in [re.match(r'\[pass\] F2400 j \d+ draw-entry .*fs=([0-9a-f]{16})_b', l)] if m} if os.path.exists(lg) else set()
        for r in rows:
            if r[0] == 'oot' and r[2] in ('ps', 'fs') and r[1] in FORCE and r[1] in ks and r[1] not in sc: sc[r[1]] = s
    print('pixel keys with a scene', len(sc), 'of', sum(1 for r in rows if r[0] == 'oot' and r[2] in ('ps', 'fs') and r[1] in FORCE)); sys.exit(0)
SF = OUT + '/stats.tsv' if PART == 'all' else OUT + '/stats-' + '-'.join(ARMS) + TAG + '.tsv'
if PART in ('all', 'stats'):
  S = open(SF, 'w'); S.write('game\tkey\tstage\tarm\tregs\tspill\tinstr\n'); RAW = open(SF[:-4] + '-raw.txt', 'w')
  for arm in ARMS:
      batch = [r for r in sel if MODE.get(r[2]) in ('stats', 'vstats', 'cstats')]
      i = 0
      while i < len(batch):
          L = OUT + f'/batch-{arm}{TAG}.txt'
          with open(L, 'w') as f:
              for r in batch[i:]:
                  ex = [f'FSBENCH_FC={IN_GAME_FC}']
                  if MODE[r[2]] == 'cstats' and r[4]:
                      n = 1
                      for x in re.split(r'[x, ]+', r[4]):
                          n *= int(x) if x.isdigit() else 1
                      ex.append(f'FSBENCH_MAXTG={n}')
                  f.write('\t'.join([MODE[r[2]], lib(r, arm), r[3] or '-'] + ex) + '\n')
          q = subprocess.run([FB, 'stats-batch', L], capture_output=True, text=True, timeout=7200)
          RAW.write(q.stdout + q.stderr); done = -1
          for m in re.finditer(r'@@begin\t(\d+)\t[^\n]*\n(.*?)@@end\t\d+\trc=(\d+)', q.stdout, re.S):
              j = int(m[1]); r = batch[i + j]; done = j; v = parse(m[2], MODE[r[2]])
              S.write('\t'.join([r[0], r[1], r[2], arm] + ([str(x) for x in v] if v and m[3] == '0' else ['ERR rc=' + m[3], '', ''])) + '\n')
          if i + done + 1 < len(batch):   # the process ended at line done+1 (a timeout or a crash): record it, restart after it
              r = batch[i + done + 1]; S.write('\t'.join([r[0], r[1], r[2], arm, 'ERR batch end', '', '']) + '\n')
          S.flush(); i += done + 2
      for r in [r for r in sel if r[2] == 'ms']:
          q = subprocess.run([FB, 'mstats', lib(r, arm), '-'], capture_output=True, text=True, timeout=1200, env=dict(os.environ, FSBENCH_FC=IN_GAME_FC))
          RAW.write(f'@@mstats {r[1]} {arm}\n' + q.stdout + q.stderr); v = parse(q.stdout, 'mstats')
          S.write('\t'.join([r[0], r[1], r[2], arm] + ([str(x) for x in v] if v and q.returncode == 0 else [f'ERR rc={q.returncode}', '', ''])) + '\n')
  S.close()
# 2. bit-exactness
E = open(OUT + f'/exact{TAG}.tsv', 'w') if PART in ('all', 'exact') else open(os.devnull, 'w'); E.write('key\tscene\tdiff_b3\tdiff_aa\tnote\n')
pix = [r for r in rows if r[0] == 'oot' and r[2] in ('ps', 'fs') and r[1] in FORCE]
pix = [r for n, r in enumerate(pix) if n % SH[1] == SH[0]]
if '--no-run' in a or PART not in ('all', 'exact'): pix = []
where = {}
for sc in ('kokiri', 'zora', 'town', 'dodongo', 'house'):
    lg = f'{W}/runs/t191sc2-{sc}/game.log'
    if not os.path.exists(lg): continue
    for l in open(lg, errors='replace'):
        m = re.match(r'\[pass\] F2400 j (\d+) draw-entry .*fs=([0-9a-f]{16})_b', l)
        if m and m[2] not in where: where[m[2]] = (sc, m[1])
for r in pix:
    k = r[1]
    if k not in where: E.write(f'{k}\t\t\t\tnot drawn at F2400\n'); continue
    sc, pas = where[k]; D = f'{OUT}/run/{k[:8]}'; shutil.rmtree(D, ignore_errors=True); os.makedirs(D)
    libs = []
    for arm, src in (('A', 'main'), ('V', 'b3'), ('aa', 'main')):
        os.makedirs(f'{D}/{arm}'); p = f'{D}/{arm}/{k}.{arm}.metallib'; shutil.copy(lib(r, src), p)
        shutil.copy(lib(r, src)[:-9] + '.metal', p[:-9] + '.metal'); libs.append(p + '@spec')
    rd = f'{W}/runs/t191sc2-{sc}'
    p = subprocess.run([PY, FSPY, 'scene', '--log', rd + '/game.log', '--frame', '2400', '--pass', pas, '--key', k, '--json', lib(r, 'main')[:-9] + '.json',
                        '--msl', lib(r, 'main')[:-9] + '.metal', '--cb', rd + '/cb', '--out', D + '/scene.json'], capture_output=True, text=True)
    if p.returncode: E.write(f'{k}\t{sc}\t\t\tno scene: {(p.stderr or p.stdout).strip().splitlines()[-1][:100]}\n'); E.flush(); continue
    env = dict(os.environ, FSBENCH_FC=IN_GAME_FC, FSBENCH_R='1', MTL_DEBUG_LAYER='1', MTL_SHADER_VALIDATION='1', MTL_SHADER_VALIDATION_REPORT_TO_STDERR='1')
    try: q = subprocess.run([FB, 'run', D + '/scene.json', D + '/t', *libs], capture_output=True, text=True, env=env, timeout=600)
    except subprocess.TimeoutExpired: E.write(f'{k}\t{sc}\t\t\ttimeout\n'); E.flush(); continue
    diff = {m[1]: (m[2], m[3]) for m in re.finditer(r'^diff\t\S*\.(V|aa)(?:@spec)?\t([^\t\n]*)\t?([^\n]*)', q.stdout, re.M)}
    bad = next((x.strip() for x in (q.stdout + q.stderr).splitlines() if re.search(r'Invalid Metal usage|failed assertion|missing \w+ binding', x)), '')
    # raw lookups read a VA table fsbench fills at random (no guest VA map), so a shader-validation load error is expected on every arm alike (smoke 12-14:
    # same address in main and B3 run alone); the note keeps the first one, and the B3 detail when it is not bit-exact
    dv, da = diff.get('V', ('', '')), diff.get('aa', ('', ''))
    note = ' | '.join(x for x in (dv[1] if dv[0] != 'bit-exact' else '', bad[:100], 'exit %d' % q.returncode if q.returncode else '') if x)
    E.write(f'{k}\t{sc}\t{dv[0]}\t{da[0]}\t{note}\n'); E.flush()
E.close()
# summary
st = collections.defaultdict(dict)
import glob as _g
for l in [l for f in sorted(_g.glob(OUT + '/stats*.tsv')) for l in list(open(f))[1:]]:
    f = l.rstrip('\n').split('\t'); st[(f[0], f[1], f[2])][f[3]] = f[4:]
out = []
for g in ('oot', 'prag', 'dk', 'sr', 'orb'):
    ks = [(k, v) for k, v in st.items() if k[0] == g and all(x in v and v[x][0].isdigit() for x in ('main', 'b3'))]
    err = sum(1 for k, v in st.items() if k[0] == g) - len(ks)
    if not ks and not err: continue
    d = [[int(v['b3'][i]) - int(v['main'][i]) for i in range(3)] for _, v in ks]
    tm = [sum(int(v['main'][i]) for _, v in ks) for i in range(3)]
    out.append(f'{g}: n {len(ks)} err {err} | instr {tm[2]} {sum(x[2] for x in d):+d} ({sum(x[2] for x in d) / max(tm[2], 1) * 100:+.1f} %) '
               f'| regs sum {tm[0]} {sum(x[0] for x in d):+d}, up {sum(x[0] > 0 for x in d)} down {sum(x[0] < 0 for x in d)} '
               f'| spill B {tm[1]} {sum(x[1] for x in d):+d}, up {sum(x[1] > 0 for x in d)} down {sum(x[1] < 0 for x in d)}')
ex = [l.rstrip('\n').split('\t') for f in sorted(_g.glob(OUT + '/exact*.tsv')) for l in list(open(f))[1:]]
out.append(f'pixel bit-exact: {sum(1 for e in ex if e[2].startswith("bit-exact"))} of {len(ex)} b3 vs main; A/A bit-exact {sum(1 for e in ex if e[3].startswith("bit-exact"))}; '
           f'not run {sum(1 for e in ex if not e[2])}')
open(OUT + '/summary.txt', 'w').write('\n'.join(out) + '\n'); print('\n'.join(out))
