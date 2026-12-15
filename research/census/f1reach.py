#!/usr/bin/env python3
"""T-204 F1 reach: per translated MSL file, the chain's FTZ flushes (`bool c = <abs> < 1.17549435e-38; float f = c ? 0.0 : x;`) and their uses.
A flush is removable (F1) when every use of f is a binary * + - (not with a literal 1.0 / 0.0 partner), an fma argument, or a float compare (< <= > >= == !=).
Anything else (min / max / clamp / precise::, as_type, select, a call, a store, a conversion, a lone negate, an assignment copy) keeps it.  f1reach.py <file.metal>...  -> tsv"""
import re, sys
FL = re.compile(r'^\s*float (_\d+) = (_\d+) \? 0\.0 : (.+);$')
import os
def sources(args):   # .metal files, or --lib <library .img or dir> [tools dir]: every <key>_b.metal of a library (T-204 full-library certification)
    if args[:1] == ['--lib']:
        sys.path.insert(0, args[2] if len(args) > 2 else os.environ.get('CENSUS_TOOLS', os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..', 'dm', 'tools'))); import shader_lib
        v = shader_lib.view(args[1])
        for q in sorted(v.iterdir()):
            if q.name.endswith('_b.metal'): yield q.name[:16], q.read_bytes().decode(errors='replace')
    else:
        for q in args: yield q, open(q, errors='replace').read()
print('file\tflushes\tremovable\tkeep')
tot = [0, 0]
for p, text in sources(sys.argv[1:]):
    L = text.split('\n'); fl = {}
    for i, l in enumerate(L):
        m = FL.match(l)
        if m and i and '1.1754943508' in L[i - 1]: fl[m[1]] = i
    rem = 0
    for v, i in fl.items():
        ok, n = True, 0
        for l in L[i + 1:]:
            for m in re.finditer(rf'(?<![\w.]){v}(?![\w\d])', l):
                n += 1
                a, b = l[:m.start()].rstrip(), l[m.end():].lstrip()
                prev, nxt = a[-1:] if a else '', b[:1]
                binop = re.match(r'^[*+\-/]\s*(?!1\.0\b|0\.0\b)', b) or re.search(r'[\w)\]]\s*[*+\-]$', a) and not re.search(r'(^|[^\w.])(1\.0|0\.0)\s*[*+\-]$', a)   # a binary operator with a real left operand (a unary minus, `= -x`, is a sign flip: keep)
                in_fma = re.search(r'fma\([^;]*$', a) is not None and not re.search(r'(min|max|clamp|as_type|select)\([^()]*$', a)
                cmp = re.match(r'^(<=|>=|==|!=|<|>)', b) or re.search(r'(<=|>=|==|!=|<|>)$', a)
                isn = re.search(r'isnan\($', a) is not None   # a flush never changes whether a value is NaN (Nutmeg, 11-25)
                if not (binop or in_fma or cmp or isn): ok = False
        if ok and n: rem += 1
    tot[0] += len(fl); tot[1] += rem
    print(f"{p.split('/')[-1][:16]}\t{len(fl)}\t{rem}\t{len(fl) - rem}")
print(f'# total\t{tot[0]}\t{tot[1]}\t{tot[0] - tot[1]}', file=sys.stderr)
