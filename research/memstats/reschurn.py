#!/usr/bin/env python3
"""reschurn.py <run dir> [--brief]   (2026-11-13; for the kernel-submit stall)
Residency churn per 300-frame window from game.log's line "[nvn] residency set up to frame N: commits c / t ms, added a, M MB (line L: n, M MB, ...), removed r, S allocations in
the set (MB)", set against the SYNC-STALL frames of frames.tsv (STALL_MS / STALL_SHARE: runcond's, else env). Per window: commits, commit ms, ms per commit (in the stall windows the
total commit ms rose 6-10x at the same commit count), adds + removes per frame, MB added, the set's size. Windows are tagged stall (one holds a SYNC-STALL frame) or pre (the window
before a stall window). The summary gives medians for other / pre / stall and the top sites by function: each line number is resolved to its enclosing function in the run's own host
source (the app's manifest commit -> git show <commit>:dm/gfx/nvn/nvn_mtl.m), so sites compare across builds; cached in RESCHURN_CACHE.
--brief prints the one-line summary runcond appends to SYNC-STALL.
Env: NXNATIVE_REPO (an nxnative clone, for git show), RESCHURN_MANIFESTS (folder of <app name>.md manifests with a 'meta<TAB>commit<TAB><sha>' row),
RESCHURN_APP_PREFIX (a prefix stripped from the app name before the lookup, e.g. 'OoT '), RESCHURN_CACHE (default ~/.cache/reschurn_sites.json),
RUNCOND_DIR (runcond.py, for its STALL_MS / STALL_SHARE; without it RESCHURN_STALL_MS / RESCHURN_STALL_SHARE, default 300 / 70)."""
import json, os, re, statistics as st, subprocess, sys
HERE = os.path.dirname(os.path.abspath(__file__))
for _d in (os.environ.get('RUNCOND_DIR'), HERE):
    if _d and _d not in sys.path: sys.path.insert(0, _d)
try:
    import runcond
except ImportError:   # the stall rule alone: frames of STALL_MS or more spent STALL_SHARE % or more in nvnSyncWait
    class runcond:
        STALL_MS = float(os.environ.get('RESCHURN_STALL_MS', 300)); STALL_SHARE = float(os.environ.get('RESCHURN_STALL_SHARE', 70))
REPO = os.environ.get('NXNATIVE_REPO', ''); MAN = os.environ.get('RESCHURN_MANIFESTS', ''); PREFIX = os.environ.get('RESCHURN_APP_PREFIX', '')
CACHE = os.environ.get('RESCHURN_CACHE') or os.path.join(os.path.expanduser('~'), '.cache', 'reschurn_sites.json')
LINE = re.compile(r'residency set up to frame (\d+): commits (\d+) / ([\d.]+) ms, added (\d+), ([\d.]+) MB \(([^)]*)\), removed (\d+), (\d+) allocations in the set \(([\d.]+) MB\)')
SITE = re.compile(r'line (\d+): (\d+), ([\d.]+) MB')
FUNC = re.compile(r'^(?:static\s+|inline\s+|__attribute__\S*\s+)*[A-Za-z_][\w<>\s\*]*?\b([A-Za-z_]\w*)\s*\([^;]*$')


def windows(r):
    out = []
    try: txt = open(os.path.join(r, 'game.log'), errors='replace').read()
    except OSError: return out
    for m in LINE.finditer(txt):
        f, c, ms, a, mb, sites, rm, sn, smb = m.groups()
        out.append({'frame': int(f), 'commits': int(c), 'ms': float(ms), 'added': int(a), 'mb': float(mb), 'removed': int(rm), 'set_n': int(sn), 'set_mb': float(smb),
                    'sites': [(int(l), int(n), float(b)) for l, n, b in SITE.findall(sites)]})
    return out


def stall_frames(r):
    v = {}
    try:
        for l in open(os.path.join(r, 'frames.tsv'), errors='replace'):
            p = l.rstrip('\n').split('\t')
            if len(p) == 3 and p[1] in ('@frame_ms', '@sync_ms') and p[0].isdigit():
                try: v.setdefault(int(p[0]), {})[p[1]] = float(p[2])
                except ValueError: pass
    except OSError: return []
    return sorted(f for f, x in v.items() if x.get('@frame_ms', 0) >= runcond.STALL_MS and 100 * x.get('@sync_ms', 0) / x['@frame_ms'] >= runcond.STALL_SHARE)


def commit_of(r):
    """The run's host commit: run.env's app -> manifests/<name>.md's 'meta commit' row (first hex word)."""
    try:
        app = next(l.split('\t', 1)[1].strip() for l in open(os.path.join(r, 'run.env')) if l.startswith('app\t'))
        name = os.path.basename(app.rstrip('/'))
        name = name[len(PREFIX):] if PREFIX and name.startswith(PREFIX) else name
        name = name[:-4] if name.endswith('.app') else name
        for l in open(os.path.join(MAN, name + '.md')):
            if l.startswith('meta\tcommit\t'):
                m = re.match(r'([0-9a-f]{7,40})', l.split('\t')[2]); return m.group(1) if m else None
    except (OSError, StopIteration): return None


def site_names(commit, lines):
    """{line: function} for res_add sites of nvn_mtl.m at commit (cached); '' when unresolved"""
    try: cache = json.load(open(CACHE))
    except (OSError, ValueError): cache = {}
    have = cache.setdefault(commit or '', {})
    need = [l for l in lines if str(l) not in have]
    if need and commit and REPO:
        try: src = subprocess.run(['git', '-C', REPO, 'show', f'{commit}:dm/gfx/nvn/nvn_mtl.m'], capture_output=True, text=True, timeout=30).stdout.split('\n')
        except (OSError, subprocess.SubprocessError): src = []
        for l in need:
            fn = ''
            for i in range(min(l, len(src)) - 1, -1, -1):   # the nearest definition above at column 0
                s = src[i]
                if s and not s[0].isspace() and not s.startswith(('//', '#', '}', '@')):
                    m = FUNC.match(s)
                    if m and '{' in s or (m and i + 1 < len(src) and src[i + 1].lstrip().startswith('{')): fn = m.group(1); break
            have[str(l)] = fn
        try: os.makedirs(os.path.dirname(CACHE), exist_ok=True); json.dump(cache, open(CACHE, 'w'), indent=0)
        except OSError: pass
    return {l: have.get(str(l), '') for l in lines}


def analyse(r):
    w = windows(r)
    if not w: return None
    sf = stall_frames(r)
    for i, x in enumerate(w):
        lo = w[i - 1]['frame'] if i else x['frame'] - 300; x['span'] = max(1, x['frame'] - lo)
        x['stall'] = sum(1 for f in sf if lo < f <= x['frame'])
        x['ms_per_commit'] = x['ms'] / x['commits'] if x['commits'] else 0.0
        x['ops_per_frame'] = (x['added'] + x['removed']) / x['span']
    for i, x in enumerate(w): x['tag'] = 'stall' if x['stall'] else ('pre' if i + 1 < len(w) and w[i + 1]['stall'] else 'other')
    lines = sorted({l for x in w for l, _, _ in x['sites']}); names = site_names(commit_of(r), lines)
    return {'windows': w, 'stall_frames': sf, 'names': names, 'commit': commit_of(r)}


def med(xs): return st.median(xs) if xs else float('nan')


def groups(a):
    g = {}
    for t in ('other', 'pre', 'stall'):
        xs = [x for x in a['windows'] if x['tag'] == t]
        g[t] = {'n': len(xs), 'commits': med([x['commits'] for x in xs]), 'ms': med([x['ms'] for x in xs]), 'mpc': med([x['ms_per_commit'] for x in xs]),
                'ops': med([x['ops_per_frame'] for x in xs]), 'mb': med([x['mb'] for x in xs]), 'set_mb': med([x['set_mb'] for x in xs])}
    return g


def brief(r):
    a = analyse(r)
    if not a or not a['stall_frames']: return ''
    g = groups(a); o, p, s = g['other'], g['pre'], g['stall']
    f = lambda d: f"{d['mpc']:.2f} ms/commit, {d['commits']:.0f} commits, {d['ops']:.1f} ops/frame" if d['n'] else 'none'
    return f"churn per 300 frames (median): stall {f(s)}; pre {f(p)}; other {f(o)}"


def main():
    if len(sys.argv) < 2: sys.exit(__doc__)
    r = sys.argv[1]
    if '--brief' in sys.argv: print(brief(r)); return
    a = analyse(r)
    if not a: print(f'{r}: no residency lines in game.log'); return
    nm = lambda l: a['names'].get(l) or f'line {l}'
    print(f"residency churn ({r}; host {a['commit'] or '?'}; SYNC-STALL frames {len(a['stall_frames'])}{' at ' + str(a['stall_frames'][0]) + '..' + str(a['stall_frames'][-1]) if a['stall_frames'] else ''})")
    print(f"{'to frame':>8} {'tag':5} {'stall':>5} {'commits':>7} {'ms':>7} {'ms/c':>6} {'ops/f':>6} {'add MB':>7} {'set MB':>7}  top sites")
    for x in a['windows']:
        top = ', '.join(f'{nm(l)} {n}/{b:.0f}MB' for l, n, b in x['sites'][:3])
        print(f"{x['frame']:8} {x['tag']:5} {x['stall']:5} {x['commits']:7} {x['ms']:7.1f} {x['ms_per_commit']:6.2f} {x['ops_per_frame']:6.1f} {x['mb']:7.0f} {x['set_mb']:7.0f}  {top}")
    g = groups(a)
    print('medians per window:')
    for t in ('other', 'pre', 'stall'):
        d = g[t]
        if d['n']: print(f"  {t:5} ({d['n']:2} windows): {d['commits']:.0f} commits, {d['ms']:.1f} ms, {d['mpc']:.2f} ms/commit, {d['ops']:.1f} adds+removes/frame, {d['mb']:.0f} MB added, set {d['set_mb']:.0f} MB")
    tot = {}
    for x in a['windows']:
        for l, n, b in x['sites']:
            k = nm(l); t = tot.setdefault(k, [0, 0.0, 0, 0.0]); t[0] += n; t[1] += b
            if x['tag'] == 'stall': t[2] += n; t[3] += b
    print('top sites over the run (adds, MB; in stall windows) — the host line prints the four largest per window:')
    for k, t in sorted(tot.items(), key=lambda kv: -kv[1][1])[:6]: print(f"  {k:28} {t[0]:6} adds {t[1]:7.0f} MB   stall: {t[2]} / {t[3]:.0f} MB")


if __name__ == '__main__':
    main()
