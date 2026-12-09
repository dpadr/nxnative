#!/usr/bin/env python3
"""loadstore_table.py <run dir> [first frame] [frames]  (T-301 step 2c, 12-07, author; for T-294's main-target census)

Reads <run>/cmdlog.tsv (host f975cf49+: pass rows name each attachment's Metal texture, ,t<id>) and writes
  <run>/loadstore.tsv       one row per render pass attachment: frame, eid, ord (render pass ordinal in the frame), label, slot, tex, fmt, size,
                            load (dontcare/load/clear), store (dontcare/store/resolve/...; S4 resolved by the pass's store row), MB loaded, MB stored, main (c/d/-)
  <run>/loadstore_main.tsv  per main-target pass ordinal (k-th pass of the frame that attaches the main colour or depth target): label mode, colour / depth
                            load / store action mode with its share, mean MB loaded / stored, frames seen
and prints a summary (per-frame means). Main target: per frame, the colour texture attached to the most render passes (ties: larger), and the depth
texture attached to the most passes of the same size. Bytes are estimates: width x height x bytes per pixel x samples (no compression, no tile-skips).
Metal codes: load 0 dontcare 1 load 2 clear; store 0 dontcare 1 store 2 resolve 3 store+resolve 4 unknown (decided at the pass end: store row) 5 custom.
"""
import sys, os, collections

BPP = {10: 1, 11: 1, 12: 1, 13: 1, 14: 1, 20: 2, 22: 2, 23: 2, 24: 2, 25: 2, 30: 2, 31: 2, 32: 2, 33: 2, 34: 2, 40: 2, 41: 2, 42: 2, 43: 2,
       53: 4, 54: 4, 55: 4, 60: 4, 62: 4, 63: 4, 64: 4, 65: 4, 70: 4, 71: 4, 72: 4, 73: 4, 74: 4, 80: 4, 81: 4, 90: 4, 91: 4, 92: 4, 93: 4, 94: 4,
       103: 8, 104: 8, 105: 8, 110: 8, 112: 8, 113: 8, 114: 8, 115: 8, 123: 16, 124: 16, 125: 16, 250: 2, 252: 4, 253: 1, 255: 4, 260: 5, 261: 1, 262: 1}
LN = {0: 'dontcare', 1: 'load', 2: 'clear'}
SN = {0: 'dontcare', 1: 'store', 2: 'resolve', 3: 'store+resolve', 4: 'unknown', 5: 'custom'}


def kv(s):
    d = {}
    for x in s.split(';'):
        if '=' in x:
            k, v = x.split('=', 1); d[k] = v
    return d


def main(run, f0=None, nf=None):
    passes = []   # dicts
    open_by_tid = {}
    unk_fmt = collections.Counter()
    for ln in open(os.path.join(run, 'cmdlog.tsv')):
        if ln[0] == '#' or ln.startswith('t_ns'):
            continue
        p = ln.rstrip('\n').split('\t')
        op, tid = p[4], p[1]
        if op == 'pass':
            d = kv(p[7])
            if d.get('kind') != 'R':
                open_by_tid.pop(tid, None); continue
            fr = int(p[3])
            if f0 is not None and not (f0 <= fr < f0 + nf):
                open_by_tid.pop(tid, None); continue
            atts = []
            for k, v in d.items():
                if k[:1] in 'cds' and k[1:].isdigit():
                    f = v.split(',')
                    fmt = int(f[0][1:]) if f[0][1:].isdigit() else 0
                    w, h = (int(x) for x in f[1].split('x'))
                    L = int(f[2][1:]); S = int(f[3][1:])
                    ms = next((int(x[2:]) for x in f if x[:2] == 'ms' and x[2:].isdigit()), 1)
                    tex = next((x[1:] for x in f[4:] if x[:1] == 't' and len(x) > 1), '-')
                    if fmt not in BPP:
                        unk_fmt[fmt] += 1
                    mb = w * h * BPP.get(fmt, 4) * ms / 1e6
                    atts.append(dict(slot=k, fmt=fmt, w=w, h=h, L=L, S=S, mless='mless' in f, tex=tex, mb=mb))
            rec = dict(frame=fr, eid=int(p[9]) >> 8, atts=atts, label='', stored=None, nots=None)
            passes.append(rec); open_by_tid[tid] = rec
        elif op == 'store':
            r = open_by_tid.get(tid)
            if r is not None and r['eid'] == int(p[9]) >> 8:
                r['stored'], r['nots'] = int(p[6]), int(p[8])
        elif op == 'enc_end':
            r = open_by_tid.pop(tid, None)
            if r is not None:
                r['label'] = p[7]
    if not passes:
        print('loadstore: no render pass rows'); return 1
    have_tex = sum(1 for r in passes for a in r['atts'] if a['tex'] != '-')
    byf = collections.defaultdict(list)
    for r in passes:
        byf[r['frame']].append(r)

    def bit(slot):
        return int(slot[1:]) if slot[0] == 'c' else 8 if slot[0] == 'd' else 9

    rows = []
    main_rows = collections.defaultdict(list)   # ordinal among main passes -> list of (label, cL, cS, dL, dS, mbl, mbs)
    tot = collections.defaultdict(float)
    for fr in sorted(byf):
        ps = byf[fr]
        cc = collections.Counter(); dc = collections.Counter(); size = {}
        for r in ps:
            for a in r['atts']:
                if a['tex'] == '-' or a['mless']:
                    continue
                size[a['tex']] = (a['w'], a['h'])
                (cc if a['slot'][0] == 'c' else dc)[a['tex']] += 1
        mc = max(cc, key=lambda t: (cc[t], size[t][0] * size[t][1])) if cc else None
        md = max((t for t in dc if size[t] == size.get(mc)), key=lambda t: dc[t], default=None) if mc else None
        k = 0
        for o, r in enumerate(ps):
            mrow = None
            for a in r['atts']:
                S = a['S']
                if S == 4 and r['stored'] is not None:
                    S = 1 if r['stored'] >> bit(a['slot']) & 1 else 0
                ld = a['mb'] if a['L'] == 1 and not a['mless'] else 0.0
                st = a['mb'] if S in (1, 3, 5) and not a['mless'] else 0.0
                m = 'c' if a['tex'] == mc and a['slot'][0] == 'c' else 'd' if a['tex'] == md and a['slot'][0] in 'ds' else '-'
                rows.append([fr, r['eid'], o, r['label'], a['slot'], a['tex'], a['fmt'], f"{a['w']}x{a['h']}", LN.get(a['L'], a['L']), SN.get(S, S), f'{ld:.3f}', f'{st:.3f}', m])
                key = 'main' if m != '-' else 'other'
                tot[key + '_ld'] += ld; tot[key + '_st'] += st
                if m != '-':
                    mrow = mrow or dict(label=r['label'], c=None, d=None, ld=0.0, st=0.0)
                    mrow['c' if m == 'c' else 'd'] = (LN.get(a['L'], a['L']), SN.get(S, S)); mrow['ld'] += ld; mrow['st'] += st
            if mrow:
                main_rows[k].append(mrow); k += 1; tot['main_passes'] += 1
        tot['passes'] += len(ps)
    nfr = len(byf)
    with open(os.path.join(run, 'loadstore.tsv'), 'w') as o:
        o.write('frame\teid\tord\tlabel\tslot\ttex\tfmt\tsize\tload\tstore\tmb_load\tmb_store\tmain\n')
        for r in rows:
            o.write('\t'.join(map(str, r)) + '\n')

    def mode(xs):
        c = collections.Counter(xs); v, n = c.most_common(1)[0]; return v, n / len(xs)

    with open(os.path.join(run, 'loadstore_main.tsv'), 'w') as o:
        o.write('k\tframes\tlabel\tcolour_load\tcolour_store\tdepth_load\tdepth_store\tmb_load\tmb_store\n')
        for k in sorted(main_rows):
            xs = main_rows[k]
            lab, _ = mode([' '.join(x['label'].split()[:2]) for x in xs])   # pNN WxH (the rest is a hash and a draw count)
            cell = []
            for which in ('c', 'd'):
                for i in (0, 1):
                    vals = [x[which][i] if x[which] else '-' for x in xs]; v, s = mode(vals); cell.append(f'{v} {s * 100:.0f}%')
            o.write(f"{k}\t{len(xs)}\t{lab}\t" + '\t'.join(cell) + f"\t{sum(x['ld'] for x in xs) / len(xs):.2f}\t{sum(x['st'] for x in xs) / len(xs):.2f}\n")
    print(f"LOADSTORE {run}: {nfr} frames, {len(passes)} render passes ({tot['passes'] / nfr:.1f} a frame), attachments with a texture id {have_tex}"
          f"{' (pre-f975cf49 capture: no main target)' if not have_tex else ''}")
    print(f"  main target passes a frame {tot['main_passes'] / nfr:.1f}; MB a frame loaded / stored: main {tot['main_ld'] / nfr:.1f} / {tot['main_st'] / nfr:.1f}, "
          f"other {tot['other_ld'] / nfr:.1f} / {tot['other_st'] / nfr:.1f} (estimates, uncompressed)")
    if unk_fmt:
        print(f"  formats without a size (4 B assumed): {dict(unk_fmt)}")
    print(f"  wrote loadstore.tsv ({len(rows)} rows), loadstore_main.tsv ({len(main_rows)} ordinals)")
    return 0


if __name__ == '__main__':
    a = sys.argv[1:]
    sys.exit(main(a[0], int(a[1]) if len(a) > 1 else None, int(a[2]) if len(a) > 2 else None))
