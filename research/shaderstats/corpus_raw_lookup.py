#!/usr/bin/env python3
"""T-326 (vertex-stage-stall): raw global lookup tag for the T-200 shader corpus (one TSV per game, keyed by shader key).

Static scan of a game's translated library (b-<chain>.img or folder; no runs, no translator builds). Per shader (<key>_b.metal):
  p_raw_lookup  raw lookup sites: in the entry point with the most, calls of dmsh_raw_find / dmsh_raw_base or of any helper
                that reaches them (the per-access raw load/store helpers). 0 = no raw lookup.
  p_raw_base    of those, direct dmsh_raw_base calls (coalesced groups: one lookup for a run of loads on one base).
  p_raw_find_fn 1 when the shader defines dmsh_raw_find (the miss search; noinline outside mesh stages).
Names from origin/main GlobalToStorage.cs (dmsh_raw_find, dmsh_raw_base; PR #2769 and later). A library with no
dmsh_raw_find anywhere predates that lowering and is reported stale, not merged as zeros.

  corpus_raw_lookup.py scan  <lib> <out.tsv>            write key, stage, p_raw_lookup, p_raw_base, p_raw_find_fn (+ '# lib' header)
  corpus_raw_lookup.py merge <scan.tsv> <corpus.tsv>    add/replace those columns in a corpus TSV (keys missing from the scan: blank);
                                                        backs up the corpus once as <corpus>.bak-t326; writes <corpus base>.raw_lookup.src
scan imports shader_lib from an nxnative checkout's dm/tools: set NXNATIVE_TOOLS to that folder (a tree with shader_lib.py).
"""
import os, re, sys, csv, json, time


def _shader_lib():
    d = os.environ.get('NXNATIVE_TOOLS')
    if d: sys.path.insert(0, d)
    try:
        import shader_lib
    except ImportError:
        sys.exit('[RED] scan needs shader_lib: set NXNATIVE_TOOLS to an nxnative checkout\'s dm/tools')
    return shader_lib

COLS = ('p_raw_lookup', 'p_raw_base', 'p_raw_find_fn')
SEEDS = ('dmsh_raw_find', 'dmsh_raw_base')
HDR = re.compile(r'^(?:(vertex|fragment|kernel|static|inline|\[\[[^\]]*\]\])\s+)*[A-Za-z_][\w:<>,\s]*?[\s&*]([A-Za-z_]\w*)\(', re.M)
CALL = re.compile(r'\b([A-Za-z_]\w*)\(')


def functions(src):
    """[(name, is_entry, body)] for column-0 function definitions (SPIRV-Cross layout: header at col 0, body ends at a col-0 '}')."""
    out = []
    for m in HDR.finditer(src):
        line_end = src.find('\n', m.start())
        hdr = src[m.start():line_end]
        if hdr.rstrip().endswith(';') or hdr.startswith(('struct', 'constant ', 'typedef', 'template', '#', 'using')):
            continue
        if m.group(2) == '__attribute__':   # 'static __attribute__((noinline))' on its own line before the real header
            continue
        semi, start = src.find(';', m.end()), src.find('{', m.end())
        if start < 0 or (0 <= semi < start):
            continue   # a declaration
        depth, i = 0, start
        for i in range(start, len(src)):   # the body by brace matching (one-line helpers such as dm_cw end on their own line)
            ch = src[i]
            if ch == '{': depth += 1
            elif ch == '}':
                depth -= 1
                if depth == 0: break
        out.append((m.group(2), bool(re.match(r'(vertex|fragment|kernel)\s', hdr)), src[start:i + 1]))
    return out


def count(src):
    if 'dmsh_raw_find' not in src and 'dmsh_raw_base' not in src:
        return 0, 0, 0
    fns = functions(src)
    reach = set(SEEDS)
    helpers = [(n, b) for n, e, b in fns if not e and n not in reach]
    grew = True
    while grew:
        grew = False
        for n, b in helpers:
            if n not in reach and any(c in reach for c in CALL.findall(b)):
                reach.add(n); grew = True
    best = (0, 0)
    for n, e, b in fns:
        if not e:
            continue
        calls = CALL.findall(b)
        sites = sum(1 for c in calls if c in reach)
        base = sum(1 for c in calls if c == 'dmsh_raw_base')
        best = max(best, (sites, base))
    return best[0], best[1], int(bool(re.search(r'\bdmsh_raw_find\(thread', src)))


def scan(lib, out):
    shader_lib = _shader_lib()
    v = shader_lib.view(lib)
    t0 = time.time(); n = hits = 0
    stage_of = {}
    with open(out + '.tmp', 'w') as o:
        o.write(f'# lib\t{os.path.abspath(shader_lib.image_of(lib)) if os.path.isfile(shader_lib.image_of(lib)) else os.path.abspath(lib)}\n')
        o.write(f'# chain\t{shader_lib.name_of(lib)}\n# stamp\t{json.dumps(shader_lib.read_stamp(lib))}\n')
        o.write('key\tstage\t' + '\t'.join(COLS) + '\n')
        for p in v.iterdir():
            nm = p.name
            if not nm.endswith('_b.metal'):
                continue
            key = nm[:-8]
            try:
                src = p.read_bytes().decode(errors='replace')
            except OSError as e:
                print(f'[RED] read {nm}: {e}', file=sys.stderr); continue
            st = '?'
            try:
                st = json.loads((v / f'{key}_b.json').read_bytes()).get('stage', '?')
            except Exception:
                pass
            s, b, f = count(src)
            n += 1; hits += s > 0
            o.write(f'{key}\t{st}\t{s}\t{b}\t{f}\n')
            if n % 5000 == 0:
                print(f'  {n} shaders, {hits} with raw lookups, {time.time() - t0:.0f} s', flush=True)
    os.replace(out + '.tmp', out)
    print(f'{lib}: {n} shaders, {hits} with raw lookups ({time.time() - t0:.0f} s) -> {out}')
    if n and not hits:
        print(f'[RED] {lib}: no dmsh_raw_find/dmsh_raw_base anywhere: stale (predates the raw lowering) or no raw access')


def merge(scan_tsv, corpus):
    meta, rows = {}, {}
    with open(scan_tsv) as f:
        lines = [l for l in f]
    for l in lines:
        if l.startswith('# '):
            k, _, val = l[2:].rstrip('\n').partition('\t'); meta[k] = val
    for r in csv.DictReader((l for l in lines if not l.startswith('#')), delimiter='\t'):
        rows[r['key'][:16]] = r
    if not any(int(r['p_raw_find_fn']) or int(r['p_raw_lookup']) for r in rows.values()):
        sys.exit(f'[RED] {scan_tsv}: library has no raw lookups at all (stale?): not merging zeros into {corpus}')
    bak = corpus + '.bak-t326'
    if not os.path.exists(bak):
        os.system(f'cp -c "{corpus}" "{bak}" 2>/dev/null || cp "{corpus}" "{bak}"')
    with open(corpus, errors='replace') as f:
        rd = csv.DictReader(f, delimiter='\t'); cols = [c for c in rd.fieldnames if c not in COLS]; body = list(rd)
    got = 0
    with open(corpus + '.tmp', 'w', newline='') as o:
        w = csv.writer(o, delimiter='\t', lineterminator='\n')
        w.writerow(cols + list(COLS))
        for r in body:
            s = rows.get((r.get('key') or '')[:16])
            got += s is not None
            w.writerow([r.get(c, '') for c in cols] + [s[c] if s else '' for c in COLS])
    os.replace(corpus + '.tmp', corpus)
    src = os.path.splitext(corpus)[0] + '.raw_lookup.src'
    with open(src, 'w') as o:
        o.write(f'lib\t{meta.get("lib", "?")}\nchain\t{meta.get("chain", "?")}\nscan\t{os.path.abspath(scan_tsv)}\n'
                f'matched\t{got}/{len(body)} corpus rows ({len(rows)} library shaders)\nwritten\t{time.strftime("%Y-%m-%d %H:%M")}\n')
    print(f'{corpus}: {got}/{len(body)} rows tagged from {meta.get("chain")} ({len(rows)} library shaders); source in {src}')


if __name__ == '__main__':
    if len(sys.argv) != 4 or sys.argv[1] not in ('scan', 'merge'):
        sys.exit(__doc__)
    (scan if sys.argv[1] == 'scan' else merge)(sys.argv[2], sys.argv[3])
