#!/usr/bin/env python3
"""Time two chains' libraries of the same fragment shaders, straight from their library images (no translation or compile) (T-191; T-269 order-normalised columns).
  pairbench.py <run name>[,<run name>...] <out dir> [--max N] [--var DIR TAG] [--keys FILE]
--var: compare the R2 image against DIR/<key>.TAG.metallib (+ .metal) for the keys DIR holds (a rule variant on top of R2), instead of base vs R2.
--keys: only these keys (first column).
For each fragment shader drawn at frame PAIR_FRAME of the named runs (PAIR_RUNS/<name>/game.log, PASSDUMP_ALL + CBDUMP), whose MSL differs between the base image and the R2 image:
extract <key>_b.{metallib,metal,json} of both, build its scene (fsbench.py scene, the base reflection), then fsbench run base vs R2 and R2 vs base (FC PAIR_FC, FSBENCH_R=20).
Writes <out dir>/summary.tsv: key, run, draws, time variant vs ref per order (cols 4/5), diff per order (6/7), order of col 4 (rf = ref first).
Environment (see README): PAIR_REF (base image, required), PAIR_R2 (R2 image, default PAIR_REF), PAIR_RUNS (folder of run folders, required), PAIR_FRAME (required),
PAIR_FB (fsbench binary, required), PAIR_SHADER_LIB (folder holding shader_lib.py, default <repo>/dm/tools), PAIR_PY (python for fsbench.py, default this one),
PAIR_FC (default 216=1), PAIR_MODE, PAIR_SEED (default 1202)."""
import sys, os, re, subprocess, collections
HERE = os.path.dirname(os.path.abspath(__file__))
def need(v):
    if not os.environ.get(v): sys.exit(f'pairbench: set {v} (see README)')
    return os.environ[v]
sys.path.insert(0, os.environ.get('PAIR_SHADER_LIB', os.path.join(HERE, '..', '..', 'dm', 'tools'))); import shader_lib
sys.path.insert(0, os.path.join(HERE, '..')); from rq_progress import Progress
RUNS = need('PAIR_RUNS'); FRAME = need('PAIR_FRAME'); FB = need('PAIR_FB'); F = os.path.join(HERE, 'fsbench.py'); PY = os.environ.get('PAIR_PY', sys.executable)
IMG = {'base': need('PAIR_REF'), 'r2': os.environ.get('PAIR_R2', os.environ['PAIR_REF'])}   # PAIR_REF: the reference image in --var mode (e.g. R2+N3+O12)
runs, out = sys.argv[1].split(','), sys.argv[2]; mx = int(sys.argv[sys.argv.index('--max') + 1]) if '--max' in sys.argv else 10 ** 9
VAR = (sys.argv[sys.argv.index('--var') + 1], sys.argv[sys.argv.index('--var') + 2]) if '--var' in sys.argv else None
KEYS = {l.split()[0][:16] for l in open(sys.argv[sys.argv.index('--keys') + 1]) if l.strip()} if '--keys' in sys.argv else None
# PAIR_MODE=spec (T-224, 11-25): every arm in the game's pipeline form (fsbench <lib>@spec: an MTL4 base with open colour state, then specialized); PAIR_FB: the fsbench binary
MODE = os.environ.get('PAIR_MODE', ''); SUF = '@' + MODE if MODE else ''
os.makedirs(out, exist_ok=True); V = {t: shader_lib.view(p) for t, p in IMG.items()}; env = dict(os.environ, FSBENCH_FC=os.environ.get('PAIR_FC', '216=1'), FSBENCH_R='20')   # dec1: PAIR_FC (Dec 1 chain: 216=1,218=1, dm_pool_mark_off as the host's common draw)
def const_ref(D, lib):   # the first arm's kept output (fsbench writes <arm name>.rgba32f): one distinct pixel value?
    import struct
    f = f'{D}/t/{os.path.splitext(os.path.basename(lib))[0]}{SUF}.rgba32f'
    if not os.path.exists(f): return False
    b = open(f, 'rb').read(); v = struct.unpack('<%df' % (len(b) // 4), b)
    return len({v[i:i + 4] for i in range(0, len(v), 4)}) == 1
import random; RNG = random.Random(int(os.environ.get('PAIR_SEED', '1202')))
draws = collections.Counter(); where = {}
for r in runs:
    for l in open(f'{RUNS}/{r}/game.log', errors='replace'):
        m = re.match(rf'\[pass\] F{FRAME} j (\d+) draw-entry .*fs=([0-9a-f]{{16}})_b', l)
        if m: draws[m[2]] += 1; where.setdefault(m[2], (r, m[1]))
done = {l.split('\t')[0] for l in open(out + '/summary.tsv')} if os.path.exists(out + '/summary.tsv') else set()
n = 0
_cands = [k for k, _ in draws.most_common() if k not in done and (KEYS is None or k in KEYS)]
prog = Progress('pairbench', min(mx, len(_cands)), unit='shaders')
prog.update(0, force=True)
with open(out + '/summary.tsv', 'a') as S:
    for k, d in draws.most_common():
        if n >= mx: break
        if k in done or (KEYS is not None and k not in KEYS): continue
        if VAR and not os.path.exists(f'{VAR[0]}/{k}.{VAR[1]}.metallib'): continue
        try: srcs = {t: (V[t] / f'{k}_b.metal').read_bytes() for t in V}
        except Exception: continue
        if not VAR and srcs['base'] == srcs['r2']: continue
        D = f'{out}/{k[:8]}'; os.makedirs(D, exist_ok=True)
        for t in V:
            for suf in ('_b.metallib', '_b.metal', '_b.json'): open(f'{D}/{t}{suf}', 'wb').write((V[t] / f'{k}{suf}').read_bytes())
            os.makedirs(f'{D}/{t}', exist_ok=True)   # stats-style layout: the run reads <lib> with its .metal beside it
            open(f'{D}/{t}/{k}.{t}.metallib', 'wb').write((V[t] / f'{k}_b.metallib').read_bytes()); open(f'{D}/{t}/{k}.{t}.metal', 'wb').write(srcs[t])
        r, pas = where[k]
        p = subprocess.run([PY, F, 'scene', '--log', f'{RUNS}/{r}/game.log', '--frame', FRAME, '--pass', pas, '--key', k, '--json', f'{D}/base_b.json', '--msl', f'{D}/base_b.metal',
                            '--cb', f'{RUNS}/{r}/cb', '--out', f'{D}/scene.json'], capture_output=True, text=True)
        if p.returncode: S.write(f'{k}\t{r}\t{d}\tno scene: {(p.stderr or p.stdout).strip().splitlines()[-1][:80]}\n'); S.flush(); continue
        lb, lr = f'{D}/base/{k}.base.metallib', f'{D}/r2/{k}.r2.metallib'; res = []
        if VAR:   # R2 vs the variant: the R2 library in the first slot, the variant (with its MSL beside it) in the second
            os.makedirs(f'{D}/v', exist_ok=True); subprocess.run(['cp', f'{VAR[0]}/{k}.{VAR[1]}.metallib', f'{VAR[0]}/{k}.{VAR[1]}.metal', f'{D}/v/'])
            lb, lr = f'{D}/r2/{k}.r2.metallib', f'{D}/v/{k}.{VAR[1]}.metallib'
        # T-230 (11-26): the reference once under Metal API + shader validation first; a missing binding or an invalid access (an unbound buffer, an out-of-range pool read) fails
        # the scene instead of timing an undefined read (the 'black references': fsbench left a buffer unbound and its pools one entry short)
        vq = subprocess.run([FB, 'run', f'{D}/scene.json', f'{D}/tv', lb + SUF], capture_output=True, text=True,
                            env=dict(env, FSBENCH_R='1', MTL_DEBUG_LAYER='1', MTL_SHADER_VALIDATION='1', MTL_SHADER_VALIDATION_REPORT_TO_STDERR='1')); subprocess.run(['rm', '-rf', f'{D}/tv'])
        bad = next((x.strip() for x in (vq.stdout + vq.stderr).splitlines() if re.search(r'Invalid Metal usage|failed assertion|missing \w+ binding', x)), None)
        if bad or vq.returncode:
            S.write(f'{k}\t{r}\t{d}\tvalidation: {(bad or f"exit {vq.returncode}")[:150]} (not timed)\n'); S.flush(); print(f'{k[:8]} {r}: validation failed, skipped', flush=True); continue
        orders = [(lb, lr), (lr, lb)]; RNG.shuffle(orders)   # dec1: seeded random order of the two arm orders
        for order in orders:
            dt = f'{VAR[0]}/{k}.{VAR[1]}.direct.txt' if VAR else ''   # T-230: a direct-binding variant's slot plan (every arm gets the same bindings)
            q = subprocess.run([FB, 'run', f'{D}/scene.json', f'{D}/t', *[x + SUF for x in order]], capture_output=True, text=True, env=dict(env, FSBENCH_DIRECT=dt) if dt and os.path.exists(dt) else env)
            t = [x.split('\t') for x in q.stdout.splitlines() if x.startswith('time\t') and 'library' not in x and 'null' not in x]
            cr = not res and const_ref(D, order[0]); subprocess.run(['rm', '-rf', f'{D}/t'])
            if cr:   # T-230 (11-26): a reference that renders one constant value is a degenerate scene: fail it, don't time it
                res = None; break
            ch = t[1][4] if len(t) > 1 else '?'
            if ch != '?' and order[0] == lr:   # T-269 (12-06): this order ran the variant first; its change is ref vs variant: turn it into variant vs ref
                try: x = float(ch.rstrip('%')); ch = '%+.1f%%' % ((1 / (1 + x / 100) - 1) * 100)
                except ValueError: ch = '?'
            res.append((ch, next((x.split('\t')[2] for x in q.stdout.splitlines() if x.startswith('diff\t') and 'null' not in x), '?'), 'rf' if order[0] == lb else 'vf'))
        if res is None:
            S.write(f'{k}\t{r}\t{d}\tconstant reference: the first arm renders one value on every pixel (degenerate scene, not timed)\n'); S.flush(); print(f'{k[:8]} {r}: constant reference, skipped', flush=True); continue
        S.write(f'{k}\t{r}\t{d}\t{res[0][0]}\t{res[1][0]}\t{res[0][1]}\t{res[1][1]}\t{res[0][2]}\n'); S.flush(); n += 1   # T-269: cols 4/5 = variant vs ref in run order (col 8: rf = ref first), cols 6/7 = diff per order
        prog.update(n)
        print(f'{k[:8]} {r} draws {d}: second vs first {res[0][0]} | first vs second {res[1][0]} | {res[0][1]}', flush=True)
prog.update(n, force=True)
print(f'{n} timed into {out}/summary.tsv')
