#!/usr/bin/env python3
"""T-348 layer ledger, the report half: for each shader, counts at every layer of the chain, one row per (shader, layer).

Layers (in chain order):
  SASS     the guest NVN2 / SM86 record from the game's package: instructions (NOP padding and the trailing self-branch
           left out), regs = the record's register count (control +0x4c), live = highest GPR named + 1, branches (BRA/BRX),
           loads = LDG + LDS + LDL, cbuf = LDC/ULDC instructions (inline c[] operands go to notes), tex = TEX/TLD/TXQ/SULD/SUST.
  IR.ssa / IR.opt / IR.xform / IR.final
           Ryujinx's IR (DMSH_IRDUMP of the research translator, ryujinx/0001-ir-ledger-dump.patch): after SSA renaming, after
           Optimizer, after TransformPasses, and after everything (helper functions included). instr = operations without
           DebugMode's Comment nodes (one per guest instruction), live = SSA live-at-once peak (each IR local is one 32-bit
           value), loads = Load.*, cbuf = Load.ConstantBuffer, addr64 = Load/Store/Atomic on GlobalMemory (raw VA, before
           lowering), tex = texture / image operations.
  SPIRV    the translator's .spv: instructions inside functions (OpLabel left out), branches = OpBranchConditional + OpSwitch,
           loads = OpLoad, cbuf = OpAccessChain, tex = OpImage*, addr64 = instructions whose result type is a 64-bit integer.
  MSL      the library's <key>_b.metal: instr = SSA statements and live = live_peak from agx_check.py (T-173's crude
           register-pressure proxy), branches = `if (`, loads = descriptor-set / device reads, tex = sample/read/gather/write,
           addr64 = ulong mentions.
  AIR      `xcrun metal -O1 -S -emit-llvm` instruction count of main0 + non-inlined helpers (shaderstats/expansion.py air_count).
  AGX      fsbench stats (T-323's stats_chain.py stats.jsonl, or a T-323 join / stats TSV): instr, regs, spill (notes),
           br, ld, tex. Needs an Apple GPU, so it comes from a file (the Air), labelled with its source.

Usage: ledger.py --cap OUT/cap --lib OUT/lib/b-<chain> --pkg PKG --game PROFILE --keys KEYS --out LEDGER.tsv
                 [--sm86 t315/sm86_audit.py] [--ryu-inst <ryujinx>/src/Ryujinx.Graphics.Shader/Instructions]
                 [--agx-check agx_check.py] [--shaderstats research/shaderstats] [--agx LABEL=FILE ...] [--no-air]
Prints a jump table (instr and live/regs ratio layer to layer) after writing the TSV.
"""
import argparse, collections, glob, importlib.util, json, os, re, struct, sys

COLS = ['key', 'stage', 'layer', 'instr', 'regs', 'live', 'branches', 'loads', 'cbuf', 'tex', 'addr64', 'notes']
TEX_IR = re.compile(r'^(Texture|Image|Lod|Sample)')


def load_mod(path, name):
    spec = importlib.util.spec_from_file_location(name, path); m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m


def sass_row(rec, stage, sm, tables):
    d = sm.decode_nvn_blob(rec, stage, *tables)
    cats = d['cats']
    return dict(instr=d['insts'] - cats.get('NOP/SCHED', 0), regs=d['sm86_regs'], live=d['max_r'] + 1, branches=d['bra'],
                loads=d['ldg'] + d['lds'] + d['ldl'], cbuf=cats.get('CBUF_LOAD', 0), tex=d['tex'], addr64='',
                notes=f"cbuf_inline={d['cbuf_inline']} pred%={d['pred_pct']} fp16={d['fp16']} ur={d['max_ur'] + 1} lmem={d['sph_lmem']}")


def ir_rows(path):
    snaps = [json.loads(l) for l in open(path)]
    if not snaps: return []
    last = snaps[-1]['ctx']   # the translator may translate twice (texture-type retry, FP64): the last context is the output
    out = []
    for phase in ('ssa', 'opt', 'xform', 'final'):
        fs = [s for s in snaps if s['ctx'] == last and s['phase'] == phase]
        if not fs: continue
        bi, bs = collections.Counter(), collections.Counter()
        for s in fs: bi.update(s['by_inst']); bs.update(s['by_storage'])
        ops = sum(s['ops'] for s in fs) - bi.get('Comment', 0)
        out.append(dict(layer='IR.' + phase, instr=ops, regs='', live=max(s['live_peak'] for s in fs),
                        branches=bi.get('BranchIfTrue', 0) + bi.get('BranchIfFalse', 0), loads=sum(v for k, v in bs.items() if k.startswith('Load.')),
                        cbuf=bs.get('Load.ConstantBuffer', 0), tex=sum(v for k, v in bi.items() if TEX_IR.match(k)),
                        addr64=sum(v for k, v in bs.items() if '.GlobalMemory' in k),
                        notes=f"funcs={len(fs)} blocks={sum(s['blocks'] for s in fs)} phi={sum(s['phi'] for s in fs)} locals={sum(s['locals'] for s in fs)} "
                              f"sbuf_ld={bs.get('Load.StorageBuffer', 0)} cmp={sum(v for k, v in bi.items() if k.startswith('Compare'))} sel={bi.get('ConditionalSelect', 0)} call={bi.get('Call', 0)}"))
    return out


def spirv_row(path):
    b = open(path, 'rb').read(); w = struct.unpack_from(f'<{len(b) // 4}I', b)
    i64 = set(); types = {}; boolt = set(); infn = False; c = collections.Counter(); funcs = 0
    i = 5
    while i < len(w):
        n, op = w[i] >> 16, w[i] & 0xffff
        if n == 0: break
        if op == 21 and w[i + 2] == 64: i64.add(w[i + 1])                     # OpTypeInt 64
        elif op == 23 and w[i + 2] in i64: i64.add(w[i + 1])                  # OpTypeVector of it
        elif op == 20: boolt.add(w[i + 1])                                    # OpTypeBool
        elif op == 23 and w[i + 2] in boolt: boolt.add(w[i + 1])
        if op == 54: infn = True; funcs += 1
        elif op == 56: infn = False
        elif infn and op != 248:                                              # not OpLabel
            c['instr'] += 1
            if op in (250, 251): c['br'] += 1
            if op == 61: c['ld'] += 1
            if op in (65, 66): c['ac'] += 1
            if op == 245: c['phi'] += 1
            if op == 57: c['call'] += 1
            if 86 <= op <= 107 or op in (263, 264): c['tex'] += 1
            if op == 59: c['var'] += 1
            if n >= 3 and op not in (62, 245, 247, 246, 249, 250, 251, 252, 253, 254, 255) and w[i + 1] in i64: c['i64'] += 1
            if n >= 3 and op not in (62, 247, 246, 249, 250, 251) and w[i + 1] in boolt: c['bool'] += 1
        i += n
    return dict(layer='SPIRV', instr=c['instr'], regs='', live='', branches=c['br'], loads=c['ld'], cbuf=c['ac'], tex=c['tex'], addr64=c['i64'],
                notes=f"funcs={funcs} ids={w[3]} phi={c['phi']} bool={c['bool']} call={c['call']} fnvar={c['var']}")


VARIANT = re.compile(r'^(?:vertex|fragment|kernel)\s[^\n]*\bmain0_\w+\(', re.M)


def msl_row(text, agxc):
    m = VARIANT.search(text)   # the entry variants (main0_u, main0_z, main0_gs, ...) follow main0; one runs per pipeline: count preamble, helpers and main0
    full_lines = text.count('\n')
    if m: text = text[:m.start()]
    r = agxc.check(text) if agxc else {}
    temps = len(set(re.findall(r'^\s+(?:const\s+)?\w+\s+(_\d+)\s*[=;]', text, re.M)))
    helpers = len(re.findall(r'^(?:static\s+)?(?:inline\s+)?[\w:<>, ]+\s+\w+\(.*\)\s*$', text, re.M))
    return dict(layer='MSL', instr=r.get('stmts', ''), regs='', live=r.get('live_peak', ''), branches=len(re.findall(r'\bif \(', text)),
                loads=len(re.findall(r'spvDescriptorSet\d|\bdevice\b[^;]*\*\)|\]\)?\.load\(', text)), cbuf=len(re.findall(r'spvDescriptorSet\d', text)),
                tex=len(re.findall(r'\.(sample\w*|read|gather\w*|write)\(', text)), addr64=len(re.findall(r'\bulong\d?\b', text)),
                notes=f"lines={text.count(chr(10))}/{full_lines} temps={temps} helper_calls={len(re.findall(r'= _[0-9]+[(]', text))} raw64={text.count('as_type<ulong>(')} helpers~{helpers} dynarr={r.get('dynarr', '')} predsm={r.get('predsm', '')} uniform={r.get('uniform', '')} isnan={text.count('isnan(')}")


def load_agx(spec):
    label, _, path = spec.partition('='); rows = {}
    if path.endswith('.jsonl'):
        for l in open(path):
            r = json.loads(l)
            if r.get('ok'): rows[r['key']] = {k: v for k, v in r['kv'].items()}
    else:
        hdr = None
        for l in open(path):
            c = l.rstrip('\n').split('\t')
            if hdr is None: hdr = c; continue
            d = dict(zip(hdr, c)); pre = 'agx_' if 'agx_regs' in d else ''
            if d.get(pre + 'ok', '1') in ('1', 'True', 'true'):
                rows[d['key']] = {k[len(pre):]: v for k, v in d.items() if k.startswith(pre)}
    return label, rows


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for a in ('cap', 'lib', 'pkg', 'game', 'keys', 'out'): ap.add_argument('--' + a, required=True)
    here = os.path.dirname(os.path.abspath(__file__))
    ap.add_argument('--sm86'); ap.add_argument('--ryu-inst'); ap.add_argument('--agx-check')
    ap.add_argument('--shaderstats', default=os.path.join(here, '..', 'shaderstats'))
    ap.add_argument('--tools', default=os.environ.get('NXNATIVE_TOOLS'), help='<nxnative>/dm/tools, for --lib as a packed .img (NXNATIVE_TOOLS)')
    ap.add_argument('--agx', action='append', default=[]); ap.add_argument('--no-air', action='store_true')
    a = ap.parse_args(argv)
    ex = load_mod(os.path.join(a.shaderstats, 'expansion.py'), 'expansion')
    guest = ex.Guest(ex.load_map(a.game), a.pkg)
    sm = tables = None
    if a.sm86:
        sm = load_mod(a.sm86, 'sm86_audit')
        if a.ryu_inst: sm.RYU_INST = a.ryu_inst
        tables = sm.load_ampere_tables()
    agxc = load_mod(a.agx_check, 'agx_check') if a.agx_check else None
    agx = [load_agx(s) for s in a.agx]
    keys = ex.read_keys(open(a.keys))
    if a.tools:   # a packed library (b-<chain>.img, main from 12-13) is read in place through nxnative's shader_lib
        sys.path.insert(0, a.tools); import shader_lib; lib = shader_lib.view(a.lib)
    else:
        import pathlib; lib = pathlib.Path(a.lib)
    rows = []
    for key in keys:
        pkg, k, stage = guest.loc.get(key, (None, None, None))
        st = {'pixel': 'ps', 'vertex': 'vs', 'compute': 'cs', 'geometry': 'gs'}.get(stage, stage)
        def add(d): rows.append({'key': key, 'stage': st, **d})
        if pkg and sm:
            try:
                rec = guest.record(pkg, k); d = sass_row(rec, st, sm, tables)
                # the record must be what the translator got: a shader_map from another package split shifts indices (T-348, 12-13: nxC's map on the Dec 1 package)
                cb = os.path.join(a.cap, key + '.code.bin')
                if os.path.exists(cb):
                    ci = rec.find(bytes.fromhex('34127698')); code, got = rec[0x38:ci], open(cb, 'rb').read()[:64]
                    d['notes'] += ' rec=' + ('ok' if any(code[o:o + 64] == got for o in (0, 0x30, 0x80, 0x100)) else 'MISMATCH')
                add({'layer': 'SASS', **d})
            except Exception as e: add({'layer': 'SASS', 'notes': f'decode failed: {e}'})
        irp = os.path.join(a.cap, key + '.ir.jsonl')
        if os.path.exists(irp):
            for d in ir_rows(irp): add(d)
        spv = os.path.join(a.cap, key + '.spv')
        if os.path.exists(spv): add(spirv_row(spv))
        mp = lib / (key + '_b.metal')
        if mp.is_file():
            text = mp.read_text(errors='replace'); add(msl_row(text, agxc))
            if not a.no_air: add({'layer': 'AIR', 'instr': ex.air_count(text), 'notes': 'main0 + non-inlined helpers, -O1'})
        for label, r in agx:
            if key in r:
                v = r[key]
                add({'layer': 'AGX', 'instr': v.get('instr', ''), 'regs': v.get('regs', ''), 'branches': v.get('br', ''), 'loads': v.get('ld', ''),
                     'tex': v.get('tex', ''), 'notes': f"src={label} spill={v.get('spill', '')} alu={v.get('alu', '')} f16={v.get('f16', '')} f32={v.get('f32', '')} wait={v.get('wait', '')} ureg={v.get('ureg', '')} cregs={v.get('cregs', '')}"})
    with open(a.out, 'w') as f:
        f.write('\t'.join(COLS) + '\n')
        for r in rows: f.write('\t'.join(str(r.get(c, '')) for c in COLS) + '\n')
    # jump table: instr and pressure (regs or live) from layer to layer
    by = collections.defaultdict(list)
    for r in rows: by[r['key']].append(r)
    for key in keys:
        seq = [r for r in by[key] if r.get('instr') not in ('', None)]
        if not seq: continue
        parts = []
        for r in seq:
            p = r.get('regs') or r.get('live') or ''
            parts.append(f"{r['layer']}:{r['instr']}" + (f"/{p}" if p != '' else ''))
        print(key, seq[0]['stage'], ' -> '.join(parts))


if __name__ == '__main__':
    main()
