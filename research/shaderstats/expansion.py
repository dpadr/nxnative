#!/usr/bin/env python3
"""Static expansion ratio of a game's shaders: guest Ampere instructions against our translation. Static only: nothing is built into an app.
usage: expansion.py <keys file or -> --game <profile dir> --pkg <shader pkg dir> --cas <cas.db> [--jobs 8]
  (keys: one dm_ctl key (16 hex) per line, optionally '<key>\t<weight>'; --game/--pkg/--cas default to EXPANSION_GAME / EXPANSION_PKG / EXPANSION_CAS)
Per key: stage, guest instructions (16-byte Ampere instructions in the code area, NOPs and the trailing self-branch left out), MSL lines, AIR instructions
(the MSL compiled to LLVM IR with dmsh_build's Mac flags, -O1 -fpreserve-invariance -fwrapv, then instruction lines counted), the ratio AIR / guest,
raw pool lookups (helpers taking two address words, the pool table `device _N& cp_sN` and the last entry `thread uint&`) and their call sites. Output: tsv on stdout."""
import sys, os, re, collections, sqlite3, struct, subprocess, tempfile, argparse, concurrent.futures as cf

HELPER = re.compile(r'(?m)^(?:static inline __attribute__\(\(always_inline\)\)\n)?(?:int|uint|void|int4|uint4) (_\d+)\((thread const int& _\d+, thread const int& _\d+, device _\d+& cp_s\d+, thread uint& _\d+[^)]*)\)\n\{')   # the raw pool lookup: two address words, the pool table, the last entry (thread uint&); other helpers taking a bound buffer (SSBO byte loads, range matches, #1833's direct store) are not lookups
HEADER = 'key\tstage\tguest_insts\tmsl_lines\tair_insts\tratio_air_per_guest\traw_helpers\traw_helper_calls'


def read_keys(f):
    return [l.split('\t')[0].strip()[:16] for l in f if re.match(r'^[0-9a-f]{16}', l.strip())]


def load_map(game):
    """{key: (package, record index, stage)} from the profile's shader_map.tsv (first row per key)"""
    loc = {}
    for ln in open(os.path.join(game, 'shader_map.tsv')):
        c = ln.rstrip('\n').split('\t')
        if len(c) > 3 and c[0].endswith('.bin'): loc.setdefault(c[3], (c[0], int(c[1]), c[2]))
    return loc


class Guest:
    def __init__(self, loc, pkg_dir):
        self.loc, self.pkg_dir, self.idx = loc, pkg_dir, {}

    def record(self, pkg, k):
        if pkg not in self.idx:
            d = open(os.path.join(self.pkg_dir, pkg), 'rb').read(); self.idx[pkg] = (d, [m.start() for m in re.finditer(b'BTCDBTCD', d)] + [len(d)])
        d, off = self.idx[pkg]; return d[off[k]:off[k + 1]]

    def insts(self, key):
        if key not in self.loc: return None, None
        pkg, k, stage = self.loc[key]; rec = self.record(pkg, k); ci = rec.find(bytes.fromhex('34127698'))
        code, ctl = rec[0x38:ci], rec[ci:]
        n = struct.unpack_from('<I', ctl, 0x38)[0] if len(ctl) >= 0x48 else len(code)   # NVN2: instruction area length (SPH included)
        start = 0 if pkg.startswith('cs') else 0x80
        ins = [struct.unpack_from('<Q', code, o)[0] for o in range(start, min(n, len(code)) - 15, 16)]
        while ins and (ins[-1] & 0xfff) in (0x947, 0x918): ins.pop()   # trailing BRA-to-self and NOP padding
        return pkg[:2], sum(1 for w in ins if (w & 0xfff) != 0x918)


def msl_reader(cas):
    db = sqlite3.connect('file:' + cas + '?mode=ro&immutable=1', uri=True)
    def msl(key):
        r = db.execute("select b.data from entry e join blob b on b.id=e.blob where e.name like ? limit 1", (f'shader/%/mac/{key}_b.metal',)).fetchone()
        return bytes(r[0]).decode() if r else None
    return msl


def air_count(src):
    with tempfile.TemporaryDirectory() as t:
        p = os.path.join(t, 'k.metal'); open(p, 'w').write(src)
        r = subprocess.run(['xcrun', '-sdk', 'macosx', 'metal', '-O1', '-fpreserve-invariance', '-fwrapv', '-S', '-emit-llvm', p, '-o', p + '.ll'], capture_output=True)
        if r.returncode: return None
        # instructions per defined function; the translator emits variants of the entry (main0_u, main0_z, main0_gs, main0_m, main0_discard)
        # and only one runs per pipeline, so count main0 and the helpers that are not inlined, not the variants
        fn, n = None, collections.Counter()
        for l in open(p + '.ll'):
            m = re.match(r'^define [^@]*@"?([\w.]+)"?\(', l)
            if m: fn = m[1]; continue
            if l.startswith('}'): fn = None; continue
            if fn and re.match(r'^\s+(%[\w.]+ = |call |store |br |ret |switch |unreachable)', l): n[fn] += 1
        return sum(v for f, v in n.items() if not re.match(r'^main0_[A-Za-z]+$', f))


def helpers_of(src):
    helpers = [m[1] for m in HELPER.finditer(src)]
    return len(helpers), sum(len(re.findall(r'\b' + h + r'\(', src)) - 1 for h in helpers)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('keys')
    ap.add_argument('--game', default=os.environ.get('EXPANSION_GAME'), help='game profile dir holding shader_map.tsv (dm/games/<title ID>)')
    ap.add_argument('--pkg', default=os.environ.get('EXPANSION_PKG'), help="the build's shader/pkg dir (the game's shader packages)")
    ap.add_argument('--cas', default=os.environ.get('EXPANSION_CAS'), help="the build's shader/cache/cas.db (translated MSL)")
    ap.add_argument('--jobs', type=int, default=8)
    a = ap.parse_args(argv)
    for k in ('game', 'pkg', 'cas'):
        if not getattr(a, k): ap.error(f'--{k} (or EXPANSION_{k.upper()}) is required')
    keys = read_keys(sys.stdin if a.keys == '-' else open(a.keys))
    guest, msl = Guest(load_map(a.game), a.pkg), msl_reader(a.cas)
    print(HEADER)
    with cf.ThreadPoolExecutor(a.jobs) as ex:
        # sqlite and the package cache are read on this thread; only the compiles run in parallel
        pre = [(k, guest.insts(k), msl(k)) for k in keys]
        def work(item):
            k, (stage, g), src = item
            if src is None: return k, stage, g, None, None, None, None
            nh, nc = helpers_of(src)
            return k, stage, g, src.count('\n'), air_count(src), nh, nc
        for k, stage, g, lines, air, nh, nc in ex.map(work, pre):
            ratio = f'{air / g:.1f}' if air and g else '-'
            print(f'{k}\t{stage}\t{g}\t{lines}\t{air}\t{ratio}\t{nh}\t{nc}', flush=True)


if __name__ == '__main__':
    main()
