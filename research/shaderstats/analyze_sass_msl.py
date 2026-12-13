#!/usr/bin/env python3
"""Aggregate SASS vs translated MSL metrics across several games' hot shaders.

Reads <root>/disasm_manifest.tsv (columns game, rank, key, stage, status, inst_bytes), <root>/<game>/sass/<key>.sass
(nvdisasm output) and <root>/<game>/msl/<key>_b.metal (filled from --img / --msl-dir when missing).
Writes <root>/summary.tsv (one row per shader) and prints a per-game summary."""
import argparse
import csv
import math
import os
import re
import statistics
import sys
from collections import Counter, defaultdict

OUT_ROOT = None                 # --root: holds disasm_manifest.tsv, <game>/sass/<key>.sass; <game>/msl/ and summary.tsv are written here
IMG_PATHS = defaultdict(list)   # --img game=<b-<chain>.img>: translated libraries to pull <key>_b.metal from (needs romfs: NXNATIVE_TOOLS)
FALLBACK_MSL_DIRS = defaultdict(list)   # --msl-dir game=<dir>: plain folders of <key>_b.metal / <key>.metal, tried after the images

# Match nvdisasm instruction lines like: /*0000*/  @P0 FFMA.FTZ R0, R1, R2, R3 ;
SASS_LINE_RE = re.compile(
    r'^\s*/\*[0-9a-fA-F]+\*/\s+(?:(?P<pred>@!?U?P\d+)\s+)?(?P<op>[A-Z][A-Z0-9_.]*)\b(?P<rest>.*)$'
)


def extract_msl_for_game(game, keys):
    out_dir = os.path.join(OUT_ROOT, game, 'msl')
    os.makedirs(out_dir, exist_ok=True)
    needed = {k for k in keys if not os.path.exists(os.path.join(out_dir, f'{k}_b.metal'))}
    if not needed:
        return
    for img in IMG_PATHS.get(game, []):
        if not os.path.exists(img):
            continue
        romfs = _romfs()
        names = set(romfs.os.listdir(img))
        for k in list(needed):
            for cand in (f'{k}_b.metal', f'{k}.metal'):
                if cand in names:
                    with romfs.open(os.path.join(img, cand), 'rb') as src, open(os.path.join(out_dir, f'{k}_b.metal'), 'wb') as dst:
                        dst.write(src.read())
                    needed.discard(k)
                    break
    for fdir in FALLBACK_MSL_DIRS.get(game, []):
        if not os.path.isdir(fdir):
            continue
        for k in list(needed):
            for cand in (f'{k}_b.metal', f'{k}.metal'):
                p = os.path.join(fdir, cand)
                if os.path.exists(p):
                    with open(p, 'rb') as src, open(os.path.join(out_dir, f'{k}_b.metal'), 'wb') as dst:
                        dst.write(src.read())
                    needed.discard(k)
                    break


def _romfs():
    d = os.environ.get('NXNATIVE_TOOLS')
    if d:
        sys.path.insert(0, d)
    try:
        import romfs
    except ImportError:
        sys.exit("[RED] --img needs romfs: set NXNATIVE_TOOLS to an nxnative checkout's dm/tools")
    return romfs


def parse_sass(path):
    c = Counter()
    op_base_counts = Counter()
    insns = 0
    pred_insns = 0
    upred_insns = 0
    with open(path) as f:
        for line in f:
            m = SASS_LINE_RE.match(line)
            if not m:
                continue
            insns += 1
            pred = m.group('pred')
            if pred:
                if 'UP' in pred:
                    upred_insns += 1
                else:
                    pred_insns += 1
            full_op = m.group('op')
            parts = full_op.split('.')
            base = parts[0]
            mods = set(parts[1:])
            op_base_counts[base] += 1

            # Modifiers
            if 'FTZ' in mods:
                c['mod_ftz'] += 1
            if 'SAT' in mods:
                c['mod_sat'] += 1
            if 'NAN' in mods:
                c['mod_nan'] += 1
            if mods & {'RZ', 'RM', 'RP'}:
                c['mod_rmode'] += 1

            # FP16 / FP32 (T-254)
            if base in ('HADD2', 'HFMA2', 'HMUL2', 'HSET2', 'HSETP2', 'HMNMX2', 'HABS2', 'HNEG2'):
                c['fp16_packed'] += 1
                if base == 'HFMA2':
                    c['hfma2'] += 1
                elif base == 'HADD2':
                    c['hadd2'] += 1
                elif base == 'HMUL2':
                    c['hmul2'] += 1
                elif base in ('HSET2', 'HSETP2'):
                    c['hset2'] += 1
            if base == 'F2FP':
                c['f2fp'] += 1
            if base == 'F2F':
                c['f2f'] += 1
                if 'F16' in mods:
                    c['f2f_f16'] += 1
            if base in ('F2I', 'I2F'):
                c['f2i_i2f'] += 1

            # FP32 ALU & select/minmax
            if base in ('FFMA', 'FADD', 'FMUL'):
                c['fp32_alu'] += 1
            if base in ('FMNMX', 'FSEL', 'FSETP'):
                c['fp32_cmp_sel'] += 1
                c[f'op_{base.lower()}'] += 1
            if base == 'MUFU':
                c['mufu'] += 1

            # Integer / Bitwise / Pack
            if base == 'LOP3':
                c['lop3'] += 1
            if base in ('BFE', 'BFI', 'PRMT'):
                c['bfe_bfi_prmt'] += 1
                c[f'op_{base.lower()}'] += 1
            if base in ('IMAD', 'ISCADD', 'IADD3', 'LEA', 'SHF'):
                c['int_alu'] += 1
                if base == 'IMAD':
                    c['imad'] += 1

            # Uniform datapath
            if base.startswith('U') and base not in ('UNDEF',):
                c['u_ops'] += 1
                if base == 'ULDC':
                    c['uldc'] += 1
                elif base == 'UISETP':
                    c['uisetp'] += 1
            if base in ('S2UR', 'R2UR'):
                c['u_xfer'] += 1

            # Warp / Subgroup
            if base in ('SHFL', 'VOTE', 'MATCH', 'REDUX', 'WARPSYNC'):
                c['warp_ops'] += 1
                if base == 'SHFL':
                    c['shfl'] += 1
                elif base == 'VOTE':
                    c['vote'] += 1

            # Texture & Memory
            if base in ('TEX', 'TLD', 'TXD', 'TLD4', 'TXQ', 'TMML'):
                c['tex_ops'] += 1
            if base in ('LDG', 'STG', 'LDC', 'LDS', 'STS', 'LD', 'ST'):
                c['mem_ops'] += 1
                if base == 'LDC':
                    c['ldc'] += 1
                elif base == 'LDG':
                    c['ldg'] += 1
            if base in ('BRA', 'BSSY', 'BSYNC', 'BREAK', 'CALL', 'RET', 'EXIT', 'KILL'):
                c['cf_ops'] += 1

    c['sass_insns'] = insns
    c['pred_insns'] = pred_insns
    c['upred_insns'] = upred_insns
    return c, op_base_counts


def parse_msl(path):
    c = Counter()
    if not os.path.exists(path):
        return c
    text = open(path, errors='replace').read()
    lines = text.splitlines()
    c['msl_lines'] = len(lines)
    c['msl_stmts'] = sum(1 for l in lines if l.strip().endswith(';'))
    # FP16 / FP32 & casts
    c['msl_half_tok'] = len(re.findall(r'\bhalf[234]?\b', text))
    c['msl_as_half2'] = len(re.findall(r'as_type<\s*half2\s*>', text))
    c['msl_unpack_half'] = len(re.findall(r'unpack_half|pack_half|half\(|half2\(', text))
    c['msl_float_cast'] = len(re.findall(r'\bfloat\(', text))
    c['msl_as_type'] = len(re.findall(r'\bas_type<', text))
    # Modifiers / guards / idioms
    c['msl_isnan'] = len(re.findall(r'\bisnan\(', text))
    c['msl_ftz_const'] = len(re.findall(r'1\.175494|0x00800000|0x7f800000|ftz', text, re.I))
    c['msl_saturate'] = len(re.findall(r'\bsaturate\(', text))
    c['msl_clamp'] = len(re.findall(r'\bclamp\(', text))
    c['msl_fma'] = len(re.findall(r'\bfma\(', text))
    c['msl_select'] = len(re.findall(r'\bselect\(', text))
    c['msl_fmin_fmax'] = len(re.findall(r'\b(?:fmin|fmax|min|max)\(', text))
    c['msl_precise'] = len(re.findall(r'\bprecise::', text))
    c['msl_simd'] = len(re.findall(r'\bsimd_(?:shuffle|ballot|broadcast|active|prefix|sum|min|max)', text))
    c['msl_bitfield'] = len(re.findall(r'\b(?:extract_bits|insert_bits)\(', text))
    c['msl_tex_call'] = len(re.findall(r'\.(?:sample|read|gather|get_width|get_height|calculate_lod)\(', text))
    c['msl_ternary'] = text.count(' ? ')
    return c


def pct(vals, p):
    if not vals:
        return 0.0
    s = sorted(vals)
    k = (len(s) - 1) * p / 100.0
    f = math.floor(k)
    c = math.ceil(k)
    if f == c:
        return s[int(k)]
    return s[f] + (s[c] - s[f]) * (k - f)


def pairs(vals, dest, flag):
    for v in vals or []:
        g, sep, path = v.partition('=')
        if not sep:
            sys.exit(f'{flag} takes game=path, got {v!r}')
        dest[g].append(path)


def main(argv=None):
    global OUT_ROOT
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--root', default=os.environ.get('SASS_MSL_ROOT'), help='work folder with disasm_manifest.tsv and <game>/sass/ (SASS_MSL_ROOT)')
    ap.add_argument('--img', action='append', metavar='GAME=IMG', help='a translated library image for that game (repeatable)')
    ap.add_argument('--msl-dir', action='append', metavar='GAME=DIR', help='a folder of translated MSL for that game (repeatable)')
    a = ap.parse_args(argv)
    if not a.root:
        ap.error('--root (or SASS_MSL_ROOT) is required')
    OUT_ROOT = a.root
    pairs(a.img, IMG_PATHS, '--img')
    pairs(a.msl_dir, FALLBACK_MSL_DIRS, '--msl-dir')
    manifest = list(csv.DictReader(open(os.path.join(OUT_ROOT, 'disasm_manifest.tsv')), delimiter='\t'))
    by_game_keys = defaultdict(list)
    for row in manifest:
        by_game_keys[row['game']].append(row['key'])

    for g, keys in by_game_keys.items():
        extract_msl_for_game(g, keys)

    cols = [
        'game', 'rank', 'key', 'stage', 'status', 'inst_bytes',
        'sass_insns', 'msl_lines', 'msl_stmts', 'ratio_stmts', 'ratio_lines',
        'pred_insns', 'upred_insns',
        'mod_ftz', 'mod_sat', 'mod_nan', 'mod_rmode',
        'fp16_packed', 'hfma2', 'hadd2', 'hmul2', 'hset2', 'f2fp', 'f2f', 'f2f_f16', 'f2i_i2f',
        'fp32_alu', 'fp32_cmp_sel', 'op_fmnmx', 'op_fsel', 'op_fsetp', 'mufu',
        'lop3', 'bfe_bfi_prmt', 'op_bfe', 'op_bfi', 'op_prmt', 'int_alu', 'imad',
        'u_ops', 'uldc', 'uisetp', 'u_xfer',
        'warp_ops', 'shfl', 'vote',
        'tex_ops', 'mem_ops', 'ldc', 'ldg', 'cf_ops',
        'msl_half_tok', 'msl_as_half2', 'msl_unpack_half', 'msl_float_cast', 'msl_as_type',
        'msl_isnan', 'msl_ftz_const', 'msl_saturate', 'msl_clamp', 'msl_fma', 'msl_select',
        'msl_fmin_fmax', 'msl_precise', 'msl_simd', 'msl_bitfield', 'msl_tex_call', 'msl_ternary',
    ]

    rows = []
    global_ops = defaultdict(Counter)
    for m in manifest:
        g, k = m['game'], m['key']
        sass_p = os.path.join(OUT_ROOT, g, 'sass', f'{k}.sass')
        msl_p = os.path.join(OUT_ROOT, g, 'msl', f'{k}_b.metal')
        sc, op_c = parse_sass(sass_p) if os.path.exists(sass_p) else (Counter(), Counter())
        mc = parse_msl(msl_p)
        global_ops[g].update(op_c)
        sass_n = sc['sass_insns']
        msl_s = mc['msl_stmts']
        msl_l = mc['msl_lines']
        r = {
            'game': g, 'rank': int(m['rank']), 'key': k, 'stage': m['stage'],
            'status': m['status'], 'inst_bytes': int(m['inst_bytes']),
            'ratio_stmts': round(msl_s / sass_n, 2) if sass_n and msl_s else 0.0,
            'ratio_lines': round(msl_l / sass_n, 2) if sass_n and msl_l else 0.0,
        }
        for col in cols:
            if col not in r:
                r[col] = sc[col] if col in sc else mc[col]
        rows.append(r)

    tsv_path = os.path.join(OUT_ROOT, 'summary.tsv')
    with open(tsv_path, 'w', newline='') as f:
        w = csv.DictWriter(f, fieldnames=cols, delimiter='\t')
        w.writeheader()
        w.writerows(rows)

    print(f'Wrote {len(rows)} rows to {tsv_path}')
    for g in by_game_keys:   # games in manifest order
        gr = [r for r in rows if r['game'] == g]
        with_msl = [r for r in gr if r['msl_stmts'] > 0]
        si = [r['sass_insns'] for r in gr]
        ms = [r['msl_stmts'] for r in with_msl]
        rt = [r['ratio_stmts'] for r in with_msl]
        stages = Counter(r['stage'] for r in gr)
        cuts = sum(1 for r in gr if r['status'] == 'cut')
        print(f'\n=== {g.upper()} (n={len(gr)}, msl={len(with_msl)}, cuts={cuts}, stages={dict(stages)}) ===')
        print(f'  SASS insns : sum={sum(si)} med={pct(si,50):.0f} p90={pct(si,90):.0f} max={max(si)}')
        if with_msl:
            print(f'  MSL stmts  : sum={sum(ms)} med={pct(ms,50):.0f} p90={pct(ms,90):.0f} max={max(ms)}')
            print(f'  Ratio s/i  : med={pct(rt,50):.2f}x p90={pct(rt,90):.2f}x max={max(rt):.2f}x')
        # Key totals
        tot = lambda k: sum(r[k] for r in gr)
        print(f'  Mods       : FTZ={tot("mod_ftz")} SAT={tot("mod_sat")} NAN={tot("mod_nan")} RMode={tot("mod_rmode")} | pred={tot("pred_insns")} upred={tot("upred_insns")}')
        print(f'  FP16/T-254 : packed={tot("fp16_packed")} (HFMA2={tot("hfma2")} HADD2={tot("hadd2")} HMUL2={tot("hmul2")} HSET2={tot("hset2")}) F2FP={tot("f2fp")} F2F.F16={tot("f2f_f16")}/{tot("f2f")} | MSL half_tok={tot("msl_half_tok")} as_half2={tot("msl_as_half2")}')
        print(f'  FP32/Int   : FP32_ALU={tot("fp32_alu")} FMNMX={tot("op_fmnmx")} FSEL={tot("op_fsel")} FSETP={tot("op_fsetp")} MUFU={tot("mufu")} | LOP3={tot("lop3")} PRMT={tot("op_prmt")} BFE={tot("op_bfe")} BFI={tot("op_bfi")} IMAD={tot("imad")}')
        print(f'  Uniform/W  : U*={tot("u_ops")} (ULDC={tot("uldc")} UISETP={tot("uisetp")}) S2UR/R2UR={tot("u_xfer")} | SHFL={tot("shfl")} VOTE={tot("vote")} | TEX={tot("tex_ops")} LDC={tot("ldc")} LDG={tot("ldg")}')
        print(f'  MSL idioms : as_type={tot("msl_as_type")} select={tot("msl_select")} ternary={tot("msl_ternary")} isnan={tot("msl_isnan")} ftz_const={tot("msl_ftz_const")} fma={tot("msl_fma")} sat={tot("msl_saturate")} clamp={tot("msl_clamp")} bitf={tot("msl_bitfield")} simd={tot("msl_simd")}')
        top5 = sorted(with_msl, key=lambda r: r['ratio_stmts'], reverse=True)[:5]
        print('  Top5 ratio : ' + ', '.join(f'{r["key"][:8]}({r["stage"]}:{r["sass_insns"]}->{r["msl_stmts"]}={r["ratio_stmts"]}x)' for r in top5))
        top5_fp16 = sorted(gr, key=lambda r: r['fp16_packed'] + r['f2fp'] + r['f2f_f16'], reverse=True)[:3]
        print('  Top3 FP16  : ' + ', '.join(f'{r["key"][:8]}({r["stage"]}:pk={r["fp16_packed"]},f2fp={r["f2fp"]},f2f16={r["f2f_f16"]},half={r["msl_half_tok"]})' for r in top5_fp16))
        print('  Top12 ops  : ' + ', '.join(f'{k}:{v}' for k, v in global_ops[g].most_common(12)))


if __name__ == '__main__':
    main()
