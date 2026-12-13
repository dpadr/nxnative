#!/usr/bin/env python3
"""runcond.py <run dir or name>...   (2026-11-12): the conditions a run played under, one line per run, so a paging- or heat-confounded run is visible.
  env.txt   the DM_ lines route4 applied (run.env 'envtxt', when the route script records it). Older runs: 'not recorded'. With ENVTXT_SINCE='YYYY-MM-DD HH:MM'
            (the time the route script started recording envtxt), GUEST_FILE reads 'off' for older runs that do not set it, else '?'.
  power     power.tsv's start and end source; thermal: therm.tsv's min..max level (when the job logged it)
  swap-in   vm_stat Swapins over the run (vmstat.tsv, 16 KB pages) in MB and MB/s; swap used at start -> end. No PAGING flag: on 11-12 the clean LKG run lp-main-ccd834e0-R1
            swapped in 6.4 MB/s and the failing main runs 2-3 MB/s, so the Mac-wide rate does not tell a confounded run by itself (SWAP_FLAG=<MB/s> sets one).
  area      where the run played (run.env 'area', written by the route scripts from 2026-11-12 ~15:00; older runs: derived the same way from run.env's save):
            the save folder's name (.../<place>/save -> <place>), renamed by AREA_ALIAS='<folder>=<area>,...'; runs with no save and a
            route in ROUTE_AREA's list take its area (ROUTE_AREA='<area>:<route>,<route>')
  input     run.env 'input': 'scripted: <keys file> (<route>, to frame N)', 'held still (title keys only, then no input)' (keys that end by frame TITLE_END, env, default 0 = off), or 'none'
runcond.py --info <save> <keys> <end> <route>   prints the two run.env lines (area, input); the route scripts call it.
Import: cond(run_dir) -> dict; line(run_dir) -> str; area_of(save); input_of(keys, end, route)."""
import os, sys, re
RUNS = os.environ.get('RUNS_DIR', '')   # where a bare run name is looked up (<RUNS_DIR>/<name>); a path is used as is
FIX = os.environ.get('ENVTXT_SINCE', '')   # the route script records envtxt from here ('YYYY-MM-DD HH:MM'); '' = unknown
AREA_ALIAS = dict(x.split('=', 1) for x in os.environ.get('AREA_ALIAS', '').split(',') if '=' in x)   # save folder name -> area name
_ra = os.environ.get('ROUTE_AREA', '')   # '<area>:<route>,<route>': runs with no save on these routes played in <area>
ROUTE_AREA, ROUTES_IN_AREA = (_ra.split(':', 1)[0], set(_ra.split(':', 1)[1].split(','))) if ':' in _ra else ('?', set())
SWAP_FLAG = float(os.environ.get('SWAP_FLAG', 'inf'))


def area_of(save):
    save = (save or '').rstrip('/')
    if not save: return '?'
    d = os.path.basename(save[:-5] if save.endswith('/save') else save)
    return AREA_ALIAS.get(d, d)


TITLE_END = int(os.environ.get('TITLE_END', '0'))   # keys that all end by this frame are the title's (menu to a save), not gameplay input; 0 = off


def input_of(keys, end, route):
    try:
        fr = [int(m) for m in re.findall(r'^f(\d+):', open(keys, errors='replace').read(), re.M)]
    except (OSError, TypeError):
        fr = []
    if not fr: return 'none'
    if max(fr) <= TITLE_END: return 'held still (title keys only, then no input)'
    return f'scripted: {os.path.basename(keys)} ({route}, to frame {end})'


LOAD_PCT, LOAD_SUM, LOAD_S = 100, 200, 30   # other processes together at >= 100 % CPU for >= 30 s: the run is "loaded" (rule 2; 11-13 chunkAB3: clang, codesign, git at 490 %)
NOT_LOAD = {'dmhost', 'MTLCompilerService', 'gpustate', 'procsample.sh', 'ps', 'awk', 'xctrace', 'com.apple.dt.instruments.dtsecurity', 'xctrace_helper'}   # the host and its own compiles, the harness's samplers and its traces
LOAD_SKIP = 90   # the first seconds of a run (boot, the title, macOS's launch-time work) are not measured, so not judged


def loaded_windows(r):
    """The LOADED windows of a run as (start, end, peak %, top processes) in epoch seconds: other processes (total - dmhost - the host's compiler, our samplers and traces)
    at >= LOAD_PCT for >= LOAD_S in a row, after the first LOAD_SKIP s. cpu.tsv's clock times are placed on run.env's start date (a time before the start is the next day)"""
    try:
        rows = [l.rstrip('\n').split('\t') for l in open(os.path.join(r, 'cpu.tsv')).read().split('\n')[1:] if l.count('\t') >= 2]
        started = next(l.rstrip('\n').split('\t', 1)[1] for l in open(os.path.join(r, 'run.env')) if l.startswith('started\t'))
    except (OSError, StopIteration):
        return []
    import datetime as dt
    try: s0 = dt.datetime.strptime(started[:19], '%Y-%m-%d %H:%M:%S')
    except ValueError: return []
    def ep(h):
        try: t = dt.datetime.combine(s0.date(), dt.datetime.strptime(h, '%H:%M:%S').time())
        except ValueError: return None
        if t < s0 - dt.timedelta(minutes=5): t += dt.timedelta(days=1)
        return t.timestamp()
    out = []; st0 = None; last = None; peak = 0.0; names = {}; t_first = None
    def close():
        if st0 is not None and last - st0 >= LOAD_S: out.append((st0, last + 5, peak, ', '.join(f'{n} {p:.0f} %' for n, p in sorted(names.items(), key=lambda kv: -kv[1])[:4])))
    for x in rows:
        t = ep(x[0])
        try: tot, dm = float(x[1]), float(x[2])
        except ValueError: continue
        if t is None: continue
        if t_first is None: t_first = t
        if t - t_first < LOAD_SKIP: continue
        mine = 0.0; top = []
        for o in (x[3].split() if len(x) > 3 else []):
            pid, _, rest = o.partition(':'); name, _, pct = rest.rpartition(':')
            try: pct = float(pct)
            except ValueError: continue
            if name in NOT_LOAD: mine += pct
            elif pct >= 10: top.append((pct, name))
        oth = tot - dm - mine
        if oth >= LOAD_PCT:
            if st0 is None: st0, peak, names = t, 0.0, {}
            last = t; peak = max(peak, oth)
            for pct, n in top: names[n] = max(names.get(n, 0), pct)
        else:
            close(); st0 = None
    close()
    return out


OCC_S = 2   # another app's window on screen this long (s) over a fullscreen run: OCCLUDED (11-13, the user: a popup drops the game out of direct-to-display)


def occluded_windows(r):
    """Windows of other apps over a fullscreen run, from winwatch.tsv (route4 runs winwatch with DM_FULLSCREEN=1): (start, end, owner) for each owner's stretch on screen of
    at least OCC_S s (samples about 1 s apart; a gap over 2.5 s ends a stretch). [] for a run without winwatch.tsv (windowed or headless: nothing to occlude)"""
    try:
        rows = [l.rstrip('\n').split('\t') for l in open(os.path.join(r, 'winwatch.tsv')).read().split('\n')[1:] if l.count('\t') >= 3]
    except OSError:
        return []
    # The run's own host is not another app (11-16: t098-a1 was flagged OCCLUDED for 277 s by its own game window). The game's window is the one whose owner is
    # the app's bundle name (winwatch cuts it, e.g. a long title cut to its first 32 characters). With no such window the run had no game window (11-24: DM_FULLSCREEN=1
    # without DM_WINDOW=1 runs headless; taking the most-sampled pid as the game flagged the desktop's own windows OCCLUDED for whole runs): nothing to occlude
    gp = game_pids(r, rows)
    if not gp: return []
    cnt = {}
    for x in rows:
        if len(x) > 2 and x[2] in gp: cnt.setdefault(x[2], set()).add(x[0])
    own_pid = max(cnt, key=lambda k: len(cnt[k]))
    # and only while the game's window is up (its first sample + 2 s to its last - 1 s): before launch and after exit the desktop's windows cover nothing
    gt = sorted(float(t) for t in cnt.get(own_pid, ()))
    g0, g1 = (gt[0] + 2, gt[-1] - 1) if gt else (float('-inf'), float('inf'))
    by = {}
    for x in rows:
        if len(x) > 2 and x[2] == own_pid: continue
        try:
            if not g0 <= float(x[0]) <= g1: continue
        except ValueError: continue
        try: by.setdefault(x[1], []).append(float(x[0]))
        except ValueError: pass
    out = []
    for own, ts in by.items():
        ts = sorted(set(ts)); s0 = p = ts[0]
        for t in ts[1:] + [None]:
            if t is None or t - p > 2.5:
                if p - s0 + 1 >= OCC_S: out.append((s0, p + 1, own))
                if t is not None: s0 = t
            if t is not None: p = t
    return sorted(out)


def bundle_name(r):
    """The run's app's CFBundleName (run.env's app line), or ''"""
    import plistlib
    try:
        app = next(l.split('\t', 1)[1].strip() for l in open(os.path.join(r, 'run.env')) if l.startswith('app\t'))
        return plistlib.load(open(os.path.join(app, 'Contents', 'Info.plist'), 'rb')).get('CFBundleName', '')
    except (OSError, StopIteration, ValueError, plistlib.InvalidFileException):
        return ''


def game_pids(r, rows):
    """The pids of the game's windows in winwatch rows: windows owned by the app's bundle name; when the app is gone (deleted since), the windows of pids that
    were not on screen in the first sample (the desktop's windows are there from the start; the game's appears a few seconds after launch). Empty: no game window"""
    bn = bundle_name(r)
    if bn: return {x[2] for x in rows if len(x) > 2 and len(x[1]) >= 8 and bn.startswith(x[1])}
    if not rows: return set()
    t0 = rows[0][0]; first = {x[2] for x in rows if x[0] == t0}
    cnt = {}
    for x in rows:
        if len(x) > 2 and x[2] not in first: cnt[x[2]] = cnt.get(x[2], 0) + 1
    return {max(cnt, key=cnt.get)} if cnt else set()


def not_fullscreen(r):
    """'' or why a run that asked for fullscreen had no game window (11-24): route4 runs headless without DM_WINDOW=1, and a windowed run whose
    window never showed (a refused or crashed launch) has none either. A label, not a spoil: such runs compare with each other, not with fullscreen runs"""
    try:
        rows = [l.rstrip('\n').split('\t') for l in open(os.path.join(r, 'winwatch.tsv')).read().split('\n')[1:] if l.count('\t') >= 3]
    except OSError:
        return ''
    if not rows or game_pids(r, rows): return ''
    return 'no game window (DM_FULLSCREEN=1 without DM_WINDOW=1 runs headless)'


def occluded(r):
    """'' or the windows that occluded a fullscreen run, described"""
    import datetime as dt
    w = occluded_windows(r)
    return '; '.join(f'{o} from {dt.datetime.fromtimestamp(s).strftime("%H:%M:%S")} for {e - s:.0f} s' for s, e, o in w[:3]) + (f' (+{len(w) - 3} more)' if len(w) > 3 else '') if w else ''


def spoiled_windows(r):
    """Every window that spoils timing: LOADED (other processes' CPU) and OCCLUDED (another app's window over a fullscreen run), as (start, end, what) in epoch seconds"""
    return [(s, e, f'loaded: {d}') for s, e, _, d in loaded_windows(r)] + [(s, e, f'occluded: {o}') for s, e, o in occluded_windows(r)]


def loaded(r):
    """'' or the first LOADED window of the run, described (loaded_windows)"""
    import datetime as dt
    w = loaded_windows(r)
    if not w: return ''
    a = w[0]; tot = sum(e - s for s, e, _, _ in w)
    return (f'other processes at {LOAD_PCT}-{a[2]:.0f} % CPU for {a[1] - a[0] - 5:.0f} s from {dt.datetime.fromtimestamp(a[0]).strftime("%H:%M:%S")}: {a[3]}'
            + (f' (+{len(w) - 1} more windows, {tot:.0f} s in all)' if len(w) > 1 else ''))


def guest_off(r):
    """'' or why the host left the guest anonymous although DM_GUEST_FILE asked for files (11-14, from discussion #1789): hle_svc.c's
    '[RED] [mem] guest memory: anonymous (DM_GUEST_FILE: <why>)', mostly a disk under ~10 GB free (13 GB on some builds). Its only sign is that one line; the run then pages
    anonymous memory to swap, so its timing is not comparable with GUEST_FILE runs"""
    try:
        with open(os.path.join(r, 'game.log'), errors='replace') as g:
            for _, l in zip(range(20000), g):
                if 'guest memory: anonymous' in l:
                    m = re.search(r'anonymous \((?:DM_GUEST_FILE: )?(.*)\)\s*$', l)
                    return (m[1] if m else l.split('anonymous', 1)[1]).strip()[:120] or 'anonymous'
    except OSError:
        pass
    return ''


def _rd(r):
    return r if os.path.isdir(r) or not RUNS else os.path.join(RUNS, r)


STALL_MS, STALL_SHARE = 300, 70   # the kernel-submit stall (the harness's stalltag.py uses the same rule): frames of 300 ms or more spent 70 % or more in nvnSyncWait


def sync_stall(r):
    """SYNC-STALL (11-13, the coordinator: it spoiled runs on three teams): frames.tsv's frames of STALL_MS or more and their @sync_ms share of @frame_ms. '' when the share
    is under STALL_SHARE or there are no such frames; else '<n> frames >= 300 ms, <s> s, sync wait <p> %, GPU median <g> ms' (the GPU span stays ~50 ms in it). Same rule as stalltag.py"""
    v = {}
    try:
        for l in open(os.path.join(r, 'frames.tsv')):
            p = l.rstrip('\n').split('\t')
            if len(p) == 3 and p[1] in ('@frame_ms', '@sync_ms', '@gpu_ms') and p[0].isdigit():
                try: v.setdefault(int(p[0]), {})[p[1]] = float(p[2])
                except ValueError: pass
    except OSError:
        return ''
    fs = [f for f in v if v[f].get('@frame_ms', 0) >= STALL_MS]
    if not fs: return ''
    fr = sum(v[f]['@frame_ms'] for f in fs); sy = sum(v[f].get('@sync_ms', 0) for f in fs); sh = 100 * sy / fr if fr else 0
    if sh < STALL_SHARE: return ''
    g = sorted(v[f]['@gpu_ms'] for f in fs if '@gpu_ms' in v[f])
    return f"{len(fs)} frames >= {STALL_MS} ms, {fr / 1000:.1f} s, sync wait {sh:.0f} %, GPU median {g[len(g) // 2]:.1f} ms" if g else f"{len(fs)} frames >= {STALL_MS} ms, {fr / 1000:.1f} s, sync wait {sh:.0f} %"


def cond(r):
    r = _rd(r); c = {'run': os.path.basename(r.rstrip('/'))}
    env = {}
    try:
        for l in open(os.path.join(r, 'run.env'), errors='replace'):
            k, _, v = l.rstrip('\n').partition('\t'); env[k] = v
    except OSError:
        pass
    c['started'] = env.get('started', '')
    c['area'] = env.get('area') or (area_of(env['save']) if env.get('save') else (ROUTE_AREA if env.get('route') in ROUTES_IN_AREA else '?'))
    c['input'] = env.get('input') or (input_of(env.get('keys'), env.get('end', '?'), env.get('route', 'route4')) if env.get('keys') else '?')
    c['app'] = env.get('app', '')
    c['extra'] = env.get('extra', '')
    if 'envtxt' in env:
        c['envtxt'] = env['envtxt'] or '(empty)'
        g = re.findall(r'DM_GUEST_FILE=(\S*)', env['envtxt'] + ' ' + c['extra'])   # the last one wins: the job's extra overrides env.txt (11-14: b2213-gf0's =0 read 'on')
        c['guest'] = 'on' if g and g[-1] not in ('0', '') else 'off'
    else:
        c['envtxt'] = 'not recorded'
        g = re.search(r'DM_GUEST_FILE=(\S+)', c['extra'])
        c['guest'] = ('on' if g[1] != '0' else 'off') if g else ('off' if FIX and c['started'] and c['started'] < FIX else '?')
    try:
        rows = [l.rstrip('\n').split('\t') for l in open(os.path.join(r, 'power.tsv')) if l.count('\t') >= 2]
        src = [x[2] for x in rows]; c['power'] = src[0] if len(set(src)) == 1 else ' -> '.join(src)
    except (OSError, IndexError):
        c['power'] = '?'
    try:
        lv = [int(l.split('\t')[1]) for l in open(os.path.join(r, 'therm.tsv')) if l.count('\t') and l.split('\t')[1].strip().isdigit()]
        c['therm'] = f'{min(lv)}..{max(lv)}' if lv else '-'
    except OSError:
        c['therm'] = '-'
    c['swapin_mb'] = c['swapin_mbs'] = float('nan'); c['swap'] = '?'
    try:
        vv = [l.rstrip('\n').split('\t') for l in open(os.path.join(r, 'vmstat.tsv')).read().split('\n')[1:] if l.count('\t') >= 7]
        vv = [x for x in vv if x[3].isdigit()]
        if len(vv) > 5:
            pages = int(vv[-1][3]) - int(vv[0][3]); c['swapin_mb'] = pages * 16 / 1024; c['swapin_mbs'] = c['swapin_mb'] / len(vv)
            c['swap'] = f'{vv[0][7]} -> {vv[-1][7]}'
    except OSError:
        pass
    try:   # a run guard's abort (memguard.sh, guards.conf): reason <TAB> detail
        c['abort'], _, c['abort_detail'] = open(os.path.join(r, 'abort.txt')).read().strip().partition('\t')
    except OSError:
        c['abort'] = c['abort_detail'] = ''
    c['harness_bad'] = ''   # the run had no scripted input because its harness failed to copy the keys (11-12 19:10-19:17: a comment cut route4's setup line)
    try:
        with open(os.path.join(r, 'game.log'), errors='replace') as g:
            if any('DM_KEYS: cannot read' in l for _, l in zip(range(4000), g)):
                c['harness_bad'] = 'harness: route4 line 30' if c['started'] >= '2026-11-12 19:10' else 'harness: no input (DM_KEYS could not read its keys)'
    except OSError:
        pass
    c['loaded'] = loaded(r)
    c['sync_stall'] = sync_stall(r)
    if c['sync_stall']:   # residency churn beside it (11-13: ms per commit rises in the stall windows at the same commit count; reschurn.py has the full table)
        try:
            import reschurn; b = reschurn.brief(r)
            if b: c['sync_stall'] += '; ' + b
        except Exception: pass
    c['occluded'] = occluded(r)
    c['not_fullscreen'] = not_fullscreen(r)
    c['guest_off'] = guest_off(r)   # GUEST_FILE OFF (11-14): the host fell back to anonymous memory (low disk); asked-for files that never came
    if c['guest_off']: c['guest'] = 'OFF (anonymous)'
    # the Mac's state at the start (route4, 11-13): uptime, the 1-minute load and its wait, swap, free + inactive memory, the top 3 non-system CPU users; long uptime flagged
    c['start'] = ''; c['long_uptime'] = ''
    if env.get('boot'):
        import re as _re
        m = _re.search(r'\(up (\d+) h\)', env['boot']); uh = int(m[1]) if m else 0
        c['start'] = f"up {uh} h, load {env.get('load_start', '?')}, swap {env.get('swap_start', '?')}, free+inactive {env.get('free_inactive_start', '?')}, top: {env.get('top3_start', '?')}"
        try:
            lim = float(os.environ.get('UPTIME_LONG_H', '72'))
        except ValueError:
            lim = 72.0
        if uh >= lim: c['long_uptime'] = f'up {uh} h (over {lim:g} h: stale memory likely)'
    # swap already used at the start (11-13): flagged over SWAP_NOTE_GB (1.5), information only (route4 gates on paging now, not swap used)
    c['swap_high'] = ''
    m = _re.match(r'\s*([0-9.]+) GB', env.get('swap_start', '')) if env.get('boot') else None
    if m:
        try: note = float(os.environ.get('SWAP_NOTE_GB', '1.5'))
        except ValueError: note = 1.5
        if float(m[1]) > note: c['swap_high'] = f'{float(m[1]):.2f} GB (over {note:g}; information: swap used only ratchets up)'
    c['focus'] = env.get('focus', '')
    # wired memory and swap just before the host starts and just after it exits (route4, 11-13), and the peak wired during the run (vmstat.tsv's wired column, 16 KB pages)
    c['mem'] = ''
    mb, ma = env.get('mem_before', '').split('\t'), env.get('mem_after', '').split('\t')
    if len(mb) == 2 and len(ma) == 2:
        pk = ''
        try:
            vw = [int(l.rstrip('\n').split('\t')[8]) for l in open(os.path.join(r, 'vmstat.tsv')).read().split('\n')[1:] if l.count('\t') >= 8 and l.rstrip('\n').split('\t')[8].isdigit()]
            if vw: pk = f', peak {max(vw) * 16384 / 2**30:.2f}'
        except OSError:
            pass
        c['mem'] = f'wired {mb[0]} -> {ma[0]} GB{pk}, swap {mb[1]} -> {ma[1]}'
        if env.get('wired_wait'): c['mem'] += f" (waited {env['wired_wait'].split(' (')[0]} for wired to fall)"
    c['paging'] = c['swapin_mbs'] == c['swapin_mbs'] and c['swapin_mbs'] > SWAP_FLAG
    return c


def env_settings(r):
    try:
        for l in open(os.path.join(_rd(r), 'run.env'), errors='replace'):
            if l.startswith('settings\t'): return l.rstrip('\n').split('\t', 1)[1]
    except OSError: pass
    return ''
def line(r):
    c = cond(r)
    sw = f"swap-in {c['swapin_mb']:.0f} MB ({c['swapin_mbs']:.2f} MB/s), swap {c['swap']}" if c['swapin_mb'] == c['swapin_mb'] else 'swap-in ? (no vmstat.tsv)'
    ab = re.search(r'(?:^| )DM_AB=([1-9]\d*)', c.get('extra', '')); abo = re.findall(r'DM_AB_ORDER=(\S+)', c.get('extra', ''))   # in-run A/B: its phase length and order (11-27: rand:<seed> by default)
    abs_ = f" A/B DM_AB={ab[1]} order {abo[-1] if abo else 'abba (host default; before 11-27)'};" if ab else ''
    st_ = env_settings(r)   # route4's test settings line (11-27: cap 60, hold off, FG off, DR off unless a reason is given)
    return (f"{c['run']}: area {c['area']}; input {c['input']};{(' settings ' + st_ + ';') if st_ else ''}{abs_} GUEST_FILE {c['guest']};{(' ' + c['mem'] + ';') if c.get('mem') else ''} env.txt {c['envtxt']}; power {c['power']}; thermal {c['therm']}; {sw}"
            + ('  << PAGING' if c['paging'] else '') + (f"  << ABORTED: {c['abort']} ({c['abort_detail']})" if c['abort'] else '') + (f"  << INVALID: {c['harness_bad']}" if c['harness_bad'] else '') + (f"  << LOADED: {c['loaded']}" if c.get('loaded') else '') + (f"  << SYNC-STALL: {c['sync_stall']}" if c.get('sync_stall') else '') + (f"  << OCCLUDED: {c['occluded']}" if c.get('occluded') else '') + (f"  << NOT-FULLSCREEN: {c['not_fullscreen']}" if c.get('not_fullscreen') else '') + (f"  << GUEST_FILE OFF: {c['guest_off']} (anonymous guest memory: not comparable with GUEST_FILE runs)" if c.get('guest_off') else '') + (f"  << LONG UPTIME: {c['long_uptime']}" if c.get('long_uptime') else '') + (f"  << SWAP AT START: {c['swap_high']}" if c.get('swap_high') else '') + (f"  [start: {c['start']}]" if c.get('start') else ''))


if __name__ == '__main__':
    if sys.argv[1:2] == ['--info']:
        sv, ky, en, ro = (sys.argv[2:] + ['', '', '?', 'route4'])[:4]
        print(f'area\t{area_of(sv)}'); print(f'input\t{input_of(ky, en, ro)}'); sys.exit(0)
    for a in sys.argv[1:]:
        print(line(a))
