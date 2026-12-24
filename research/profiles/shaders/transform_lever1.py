#!/usr/bin/env python3
"""T-476 Lever 1 offline prototype: emit A0/A1/A2/A3 MSL arms for the OoT `Model.Product.110` pixel shaders.

  A0  the image's MSL, unchanged
  A1  dmsh_half_storage.apply_storage_half (v4_carbon)
  A2  v4_carbon with one gap closed: the exit-read test of the accumulator web looks at the whole copy/exit closure,
      not only the intra-loop cycle (these shaders leave the loop through `_acc = _tmp; _exit = _tmp;` in the body)
  A3  v4_carbon's Phase D cleanups, then every `float _N` of dm_body_main0 narrowed to `half` except a keep-FP32 taint set

A1/A2 make implicit precise min/max promotions explicit for the cast checker.
LEVER1_LIVE=1 prints FP32 live-ins with first protecting rule (* means reassigned in loop).
Usage: transform_lever1.py <outdir> [--img IMG | --msl-dir DIR] [--keys k8,k8,...] [--arms A0,A1,A2,A3]
Writes <outdir>/<arm>/<key16>_b.{metal,json} and <outdir>/stats.{json,tsv}. CPU only; compiles nothing.
"""
import argparse
import json
import os
import pathlib
import re
import sys
import types
from collections import Counter

IMG = '/Volumes/2TB/nxnative-external/OoT/p12-b8e43bbd5791/lib/b-b8e43bbd5791.img'
PASS = '/Users/d/Games/OOT/0400486024DEC000-work/scratch/t428/wt/dm/gfx/tools/dmsh_half_storage.py'
SHADER_LIB_DIR = os.environ.get('SHADER_LIB_DIR', '/Users/d/GitHub/nxnative-toolkit/dm/tools')
KEYS = ['1e4d2630', '774e5025', 'f14f0f88', 'c7727299', 'f2ea38de', '5684f5e6', 'b41a4c84',
        '0b72436d', '237e79c5', '7ae6fbf6', 'af1c341f']
ARMS = ['A0', 'A1', 'A2', 'A3']

NAME = r'_\d+(?:_rm\d*)?(?:_h)?'
REF_RE = re.compile(rf'(?<![\w.])({NAME})\b')
FLOAT_DECL_RE = re.compile(rf'^(\s*)float\s+({NAME})(?:\s*=\s*(.+))?;(\s*(?://.*)?)$')
ANY_DECL_RE = re.compile(rf'^(\s*)(?:const\s+)?([A-Za-z_][\w:]*)\s+({NAME})(?:\s*=\s*(.+))?;(\s*(?://.*)?)$')
ASSIGN_RE = re.compile(rf'^(\s*)({NAME})\s*(=|\+=|-=|\*=|/=)(?!=)\s*(.+);(\s*(?://.*)?)$')
NUM_RE = re.compile(r'(?<![\w.])(0x[0-9a-fA-F]+[uUlL]*|(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?[fFuUlLh]*)(?![\w.])')


# ---------------------------------------------------------------- pass modules (A1 / A2)
def load_module(name, source):
    mod = types.ModuleType(name)
    sys.modules[name] = mod
    exec(compile(source, name, 'exec'), mod.__dict__)
    return mod


def scoped_pass(src):
    # D7 moves function-scope declarations. A loop can end inside an if.
    anchor = '    # Collect `_rm` variables declared at top scope'
    assert src.count(anchor) == 1
    return src.replace(anchor, """    depth = 0
    for i in range(body_start, body_end):
        code = _strip_comment(lines[i])
        depth += code.count('{') - code.count('}')
        if i >= sink_after and depth == 0:
            sink_after = i
            break
    else:
        raise ValueError('no function-scope sink point')

""" + anchor)


def declaration_errors(src):
    """Check generated MSL locals, including storage aliases and nested blocks."""
    lines = re.sub(r'/\*.*?\*/', lambda m: '\n' * m[0].count('\n'), src, flags=re.S).splitlines()
    start, end = body_range(lines)
    token = re.compile(r'[{}]|(?<![\w.])_\d+(?:_rm\d*)?(?:_h)?\b')
    scopes = [set(token.findall(lines[start - 2]))]
    errors = []
    for i in range(start, end):
        code = lines[i].split('//')[0]
        for m in token.finditer(code):
            v = m[0]
            if v == '{':
                scopes.append(set())
            elif v == '}':
                scopes.pop()
            elif re.search(r'(?:^|[;{(])\s*(?:const\s+)?(?!return\b)[\w:]+(?:<[^;]+>)?\s+[*&]?\s*$', code[:m.start()]):
                scopes[-1].add(v)
            elif not any(v in scope for scope in reversed(scopes)):
                errors.append((i + 1, v))
    return errors


def a2_source(src):
    """v4_carbon rejects a web when no member of the intra-loop cycle is read after the loop. The light loops here write
    the exit phi inside the body (`_1656 = _3418; _1596 = _3418;`), so only the forward closure has the post-loop read."""
    a = src.index('            # Must have at least one post-loop exit read (`> l1`) on `cycle_copies`!')
    b = src.index('            # Collect forward copy/exit closure')
    src = src[:a] + src[b:]
    anchor = '            # Downstream sink safety'
    assert src.count(anchor) == 1
    return src.replace(anchor, '            if not any(uln > l1 for cw in full_web for uln in use_lines.get(cw, ())):\n'
                               '                continue\n\n' + anchor)


# ---------------------------------------------------------------- small expression helpers
def mask_numbers(s):
    return NUM_RE.sub(lambda m: '0' * len(m.group(0)), s)


def match_paren(s, i):
    depth = 0
    for j in range(i, len(s)):
        if s[j] in '([':
            depth += 1
        elif s[j] in ')]':
            depth -= 1
            if depth == 0:
                return j
    return -1


def strip_parens(s):
    s = s.strip()
    n = 0
    while s.startswith('(') and match_paren(s, 0) == len(s) - 1:
        s = s[1:-1].strip()
        n += 1
    return s, n


def split_args(s):
    out, depth, last = [], 0, 0
    for i, c in enumerate(s):
        if c in '([':
            depth += 1
        elif c in ')]':
            depth -= 1
        elif c == ',' and depth == 0:
            out.append(s[last:i].strip())
            last = i + 1
    out.append(s[last:].strip())
    return out


def depths(m):
    d, out = 0, []
    for c in m:
        if c in ')]':
            d -= 1
        out.append(d)
        if c in '([':
            d += 1
    return out


def split_ternary(s):
    d = depths(s)
    q = next((i for i, c in enumerate(s) if c == '?' and d[i] == 0), -1)
    if q < 0:
        return None
    nest = 0
    for i in range(q + 1, len(s)):
        if d[i] or s[i] not in '?:':
            continue
        if s[i - 1:i + 1] == '::' or s[i:i + 2] == '::':
            continue
        if s[i] == '?':
            nest += 1
        elif nest:
            nest -= 1
        else:
            return s[:q].strip(), s[q + 1:i].strip(), s[i + 1:].strip()
    return None


def split_binary(s, ops):
    m = mask_numbers(s)
    d = depths(m)
    for i in range(len(m) - 1, 0, -1):
        if m[i] in ops and d[i] == 0:
            prev = m[:i].rstrip()
            if not prev or not (prev[-1].isalnum() or prev[-1] in '_)]'):
                continue   # unary
            if m[i:i + 2] == '->' or m[i + 1:i + 2] == '=':
                continue
            return s[:i].strip(), m[i], s[i + 1:].strip()
    return None


CALL_RE = re.compile(r'^([A-Za-z_][\w:]*)\s*\(')


def whole_call(s):
    m = CALL_RE.match(s)
    if not m:
        return None
    o = m.end() - 1
    if match_paren(s, o) != len(s) - 1:
        return None
    return m.group(1), split_args(s[o + 1:-1])


HALF_FNS = {'fma', 'max', 'min', 'clamp', 'saturate', 'abs', 'fabs', 'mix', 'exp2', 'log2', 'sqrt', 'rsqrt', 'fract',
            'floor', 'ceil', 'rint', 'round', 'trunc', 'sign', 'select', 'fmax', 'fmin'}


def base_fn(name):
    return re.sub(r'^(?:metal::)?(?:precise::|fast::)', '', name)


def lit_value(s):
    m = re.fullmatch(r'((?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+)[fF]?', s)
    return float(m.group(1)) if m else None


class Rewriter:
    def __init__(self, half):
        self.half = half

    def fwrap(self, text):
        """FP32 context: every narrowed variable is read back as float()."""
        return REF_RE.sub(lambda m: f'float({m.group(1)})' if m.group(1) in self.half else m.group(1), text)

    def native(self, s):
        """(class, half text). class: 'H' computable in half, 'L' literals only, 'F' needs FP32."""
        s, n = strip_parens(s)
        c, t = self._native(s)
        return c, '(' * n + t + ')' * n if c != 'F' else ''

    @staticmethod
    def join(classes):
        return 'F' if 'F' in classes else ('H' if 'H' in classes else 'L')

    def _native(self, s):
        if re.fullmatch(NAME, s):
            return ('H', s) if s in self.half else ('F', '')
        v = lit_value(s)
        if v is not None:
            return ('L', f'half({s})') if v == 0.0 or 6.2e-5 <= abs(v) <= 65504.0 else ('F', '')
        t = split_ternary(s)
        if t:
            (ca, a), (cb, b) = self.native(t[1]), self.native(t[2])
            c = self.join((ca, cb))
            return c, f'{self.fwrap(t[0])} ? {a} : {b}' if c != 'F' else ''
        m = mask_numbers(s)
        d = depths(m)
        for i, ch in enumerate(m):
            if d[i] == 0 and (ch in '<>&|^%~' or m[i:i + 2] in ('==', '!=')):
                return 'F', ''
        for ops in ('+-', '*/'):
            sp = split_binary(s, ops)
            if sp:
                (ca, a), (cb, b) = self.native(sp[0]), self.native(sp[2])
                c = self.join((ca, cb))
                return c, f'{a} {sp[1]} {b}' if c != 'F' else ''
        if s.startswith('-'):
            c, x = self.native(s[1:])
            return c, '-' + x if c != 'F' else ''
        call = whole_call(s)
        if call and base_fn(call[0]) in HALF_FNS:
            fn, args = base_fn(call[0]), call[1]
            values = args[:2] if fn == 'select' else args
            res = [self.native(a) for a in values]
            c = self.join([r[0] for r in res])
            if c == 'F':
                return c, ''
            out = [r[1] for r in res] + ([self.fwrap(args[2])] if fn == 'select' else [])
            # no precise:: / fast:: on half: those namespaces have float overloads only
            return c, f'{fn}({", ".join(out)})'
        return 'F', ''

    def to_half(self, rhs):
        c, t = self.native(rhs)
        return t if c != 'F' else f'half({self.fwrap(rhs)})'


# ---------------------------------------------------------------- A3 keep-FP32 taint
def body_range(lines):
    start = next(i for i, l in enumerate(lines) if l.startswith('static') and 'dm_body_main0(' in l)
    end = next(i for i in range(start + 1, len(lines)) if lines[i] == '}')
    return start + 2, end


def calls_in(text, pattern):
    """Argument strings of every call whose name matches pattern."""
    for m in re.finditer(pattern, text):
        o = text.index('(', m.end() - 1)
        c = match_paren(text, o)
        if c > 0:
            yield m, text[o + 1:c]


def arms_of(rhs):
    """The values an expression can copy unchanged: itself, or the arms of a ternary / select."""
    s = strip_parens(rhs)[0]
    t = split_ternary(s)
    if t:
        return arms_of(t[1]) + arms_of(t[2])
    call = whole_call(s)
    if call and base_fn(call[0]) == 'select' and len(call[1]) == 3:
        return arms_of(call[1][0]) + arms_of(call[1][1])
    return [s]


def loop_live(body):
    """Scalar live-ins including values used only after the loop (including loop exits)."""
    start = next((i for i, line in enumerate(body) if line.strip() == 'do'), None)
    if start is None:
        return set(), set()
    end = next(i for i in range(start, len(body)) if 'while (true)' in body[i])
    before, written, read = set(), set(), set()
    for i, line in enumerate(body):
        m = ASSIGN_RE.match(line) or ANY_DECL_RE.match(line)
        if m:
            name = m[2] if ASSIGN_RE.match(line) else m[3]
            if m[4] is None:
                continue
            if i < start:
                before.add(name)
            elif i <= end:
                written.add(name)
            line = m[4] if m[3] in ('=', name) else line
        if i >= start:
            read.update(REF_RE.findall(line))
    return before & read, written


def keep_set(body):
    floats, defs = set(), {}
    for line in body:
        m = FLOAT_DECL_RE.match(line)
        if m:
            floats.add(m.group(2))
            if m.group(3) is not None:
                defs.setdefault(m.group(2), []).append(m.group(3))
            continue
        m = ASSIGN_RE.match(line)
        if m:
            rhs = m.group(4) if m.group(3) == '=' else f'{m.group(2)} {m.group(3)[0]} ({m.group(4)})'
            defs.setdefault(m.group(2), []).append(rhs)
            continue
        m = ANY_DECL_RE.match(line)
        if m and m.group(4) is not None:
            defs.setdefault(m.group(3), []).append(m.group(4))

    def refs(text):
        return set(REF_RE.findall(text))

    copy_src = {v: {a for rhs in ds for a in arms_of(rhs) if re.fullmatch(NAME, a) and a != v} for v, ds in defs.items()}
    copy_dst = {}
    for v, srcs in copy_src.items():
        for s in srcs:
            copy_dst.setdefault(s, set()).add(v)

    def copies(seeds, both=False):
        out, work = set(seeds), list(seeds)
        while work:
            v = work.pop()
            for u in copy_src.get(v, set()) | (copy_dst.get(v, set()) if both else set()):
                if u not in out:
                    out.add(u)
                    work.append(u)
        return out

    def hops(seeds, k):
        out = copies(seeds)
        front = set(out)
        for _ in range(k):
            step = {r for v in front for rhs in defs.get(v, ()) for r in refs(rhs)}
            front = copies(step) - out
            out |= front
        return out

    def through_vectors(seeds):
        """Follow non-float (vector / int) variables down to the float scalars that build them."""
        out, seen, work = set(), set(), list(seeds)
        while work:
            v = work.pop()
            if v in seen:
                continue
            seen.add(v)
            if v in floats:
                out.add(v)
            else:
                for rhs in defs.get(v, ()):
                    work.extend(refs(rhs))
        return out

    text = '\n'.join(body)
    keep = {}

    def add(reason, names):
        for v in names:
            if v in floats:
                keep.setdefault(v, reason)

    # 1. bit-packed state
    produced, bits = set(), set()
    for v, ds in defs.items():
        for rhs in ds:
            for a in arms_of(rhs):
                if re.match(r'as_type\s*<\s*float\s*>\s*\(', a) and whole_call(re.sub(r'^as_type\s*<\s*float\s*>', 'f', a)):
                    produced.add(v)
                x = lit_value(a.lstrip('-'))
                if x not in (None, 0.0) and (abs(x) < 9e-8 or abs(x) > 1e30):
                    bits.add(v)
    passed = set()
    for _, args in calls_in(text, r'as_type\s*<[^<>]*>\s*\('):
        passed |= refs(args)
    add('as_type', produced)
    add('as_type', copies(passed))
    add('bits_literal', copies(bits, both=True))

    # 2. per-pixel inputs, and positions transformed from them by constant-buffer matrices
    inputs = {v for v, ds in defs.items() if any(re.search(r'\bin\.m_\d+|\bgl_FragCoord\b', r) for r in ds)}
    add('input', inputs)
    geom = set(inputs)
    changed = True
    while changed:
        changed = False
        for v, ds in defs.items():
            if v in geom or v not in floats:
                continue
            for rhs in ds:
                r = refs(rhs)
                affine = r and r <= geom and ('spvDescriptorSet0.fp_c' in rhs) and not re.search(r'rsqrt|sqrt|/|sample|read', rhs)
                if affine:
                    geom.add(v)
                    changed = True
                    break
    # View translation is a separate constant-only matrix product. The
    # projected rows must also survive until perspective division.
    matrix = {v for v, ds in defs.items() for rhs in ds
              if re.search(r'fp_c3\)._m0\[(?:[012]|3[5-9]|40)\]', rhs)}
    geom |= matrix
    geom |= {v for v, ds in defs.items() for rhs in ds
             if ' + ' in rhs and refs(rhs) and refs(rhs) <= matrix}
    add('position', geom)
    live, written = loop_live(body)
    invariant = live - written

    # 3. denominators (two hops back), and the tiny-guarded reciprocals that can exceed half's range
    seeds, guarded, direct = set(), set(), set()
    for m in re.finditer(r'/\s*', mask_numbers(text)):
        rest = text[m.end():]
        head = re.match(r'[\w:.]*', rest).group(0)
        if rest[len(head):].startswith('('):
            c = match_paren(rest, len(head))
            seeds |= refs(rest[:c + 1])
        else:
            seeds |= refs(head)
    for _, args in calls_in(text, r'(?<![\w])(?:(?:fast|precise)::)?rsqrt\s*\('):
        seeds |= refs(args)
    for v, ds in defs.items():
        for rhs in ds:
            for _, args in calls_in(rhs, r'(?<![\w])(?:(?:fast|precise)::)?max\s*\('):
                a = split_args(args)
                eps = lit_value(a[-1]) if len(a) == 2 else None
                if eps is not None and 0 < eps <= 2e-4:
                    seeds |= refs(a[0])
                    direct.add(v)
                    guarded.add(v)
    seeds |= direct
    # Keep the denominator itself, including phi copies. Do not follow
    # its secondary dependencies back into invariant material parameters.
    add('denom', copies(seeds) | (hops(seeds, 1) - invariant))
    gcl = set(guarded)
    for v, ds in defs.items():
        if any(copy_src.get(v, set()) & gcl for _ in ds):
            gcl.add(v)
    recip = {v for v, ds in defs.items() for rhs in ds
             if any(re.search(rf'/\s*{g}\b', rhs) or re.search(rf'rsqrt\s*\(\s*{g}\b', rhs) for g in refs(rhs) & gcl)
             or re.search(r'rsqrt\s*\(\s*(?:precise::|fast::)?max\s*\(.*,\s*[0-9.]+e-0*[4-9]', rhs)}
    add('recip_range', recip)
    for v, ds in defs.items():
        for rhs in ds:
            if refs(rhs) & recip and re.search(r'\*|\bfma\s*\(', rhs):
                add('recip_range', {v} | refs(rhs))

    # A tiny GGX denominator can yield a finite ratio above 256. Its
    # square overflows half before the 1/pi and visibility factors apply.
    ratios = {v for v, reason in keep.items() if reason == 'recip_range'} | recip
    squares = {v for v, ds in defs.items() for rhs in ds
               if (m := re.fullmatch(r'(_\d+)\s*\*\s*\1', rhs)) and m[1] in ratios}
    add('specular', squares)
    front = squares
    # Continue through visibility, Fresnel and radiance to the multiply
    # immediately before accumulation. The intermediate can exceed 65504.
    while front:
        front = {v for v, ds in defs.items() for rhs in ds
                 if '*' in rhs and refs(rhs) & front and v not in squares}
        squares |= front
        add('specular', front)

    # Protect normalization sums and nonlinear operations across storage casts.
    nonlinear = {v for v, ds in defs.items() for rhs in ds
                 if re.search(r'\b(?:rsqrt|sqrt|exp2|log2|pow)\s*\(|1\.0\s*/', rhs)}
    add('nonlinear', nonlinear | (hops(nonlinear, 1) - invariant))
    roots = {v for v in nonlinear if any('sqrt(' in rhs for rhs in defs[v])}
    # Walk the full dot chain. A fixed hop count treats x differently
    # from z in fma(z,z,fma(y,y,x*x)). Keep the delta and its signed
    # operands, without following a normalized direction into its inputs.
    dot = set()
    todo = list(roots)
    while todo:
        v = todo.pop()
        if v in dot:
            continue
        dot.add(v)
        for rhs in defs.get(v, ()):
            if 'sqrt(' in rhs or 'max(' in rhs:
                todo.extend(refs(rhs))
                continue
            m = re.fullmatch(r'fma\((_[0-9]+), \1, (_[0-9]+)\)', rhs)
            if m:
                todo.append(m[2])
            else:
                m = re.fullmatch(r'(_[0-9]+) \* \1', rhs)
            if m:
                component = m[1]
                add('delta', {component})
                for expr in defs.get(component, ()):
                    if ' + ' in expr or ' - ' in expr:
                        add('delta', copies(refs(expr)))
    add('norm', dot)
    # Keep range falloff through the quartic, before saturate.
    distances = {v for v in roots if any(r.startswith('sqrt(') for r in defs[v])}
    scaled = {v for v, ds in defs.items() for r in ds if '*' in r and refs(r) & distances}
    for v, ds in defs.items():
        for r in ds:
            m = re.fullmatch(r'(_[0-9]+) \* \1', r)
            if m and m[1] in scaled:
                add('falloff', {v, m[1]})
                add('falloff', {u for u, exprs in defs.items() if '-' + v in exprs})
    outputs = set().union(*(refs(line) for line in body if line.strip().startswith('out.')))
    add('output', outputs | (hops(outputs, 1) - live))

    # 4. integer / LUT quantizers
    q = set()
    for _, args in calls_in(text, r'(?<![\w.<])(?:(?:metal|fast|precise)::)?(?:trunc|floor|ceil|round|rint|int|uint)\s*\('):
        q |= refs(args)
    add('quantizer', through_vectors(q) | (hops(through_vectors(q), 1) - invariant))

    # 5. texture / shadow / cube coordinates and derivatives
    coords = set()
    for _, args in calls_in(text, r'(?:\.(?:sample|sample_compare|read|gather|gather_compare)|\bdm_bs|\bdfdx|\bdfdy|\bfwidth)\s*\('):
        for a in split_args(args):
            if not re.match(r'(?:level|bias)\s*\(', a):
                coords |= refs(a)
    add('coord', through_vectors(coords) | (hops(through_vectors(coords), 1) - invariant))

    # 6. address taken
    add('address', set(re.findall(rf'(?<![&\w])&({NAME})\b(?!\s*&)', re.sub(r'\s&\s|&&', ' ', text))))
    if os.getenv('LEVER1_LIVE'):
        names = sorted(live & keep.keys(), key=lambda v: int(v[1:].split('_')[0]))
        print('live', len(names), ' '.join(v + ':' + keep[v] + ('*' if v in written else '') for v in names))
    return floats, keep


def a3_transform(src, pass_mod):
    src = pass_mod._apply_phase_d_cleanups(src, pass_mod.Stats())
    lines = src.split('\n')
    s, e = body_range(lines)
    floats, keep = keep_set(lines[s:e])
    half = floats - set(keep)
    rw = Rewriter(half)
    for i in range(s, e):
        line = lines[i]
        m = FLOAT_DECL_RE.match(line)
        if m:
            ind, v, rhs, tail = m.groups()
            ty = 'half' if v in half else 'float'
            if rhs is None:
                lines[i] = f'{ind}{ty} {v};{tail}'
            else:
                lines[i] = f'{ind}{ty} {v} = {rw.to_half(rhs) if v in half else rw.fwrap(rhs)};{tail}'
            continue
        m = ASSIGN_RE.match(line)
        if m and m.group(2) in half:
            ind, v, op, rhs, tail = m.groups()
            if op != '=':
                rhs = f'{v} {op[0]} ({rhs})'
            lines[i] = f'{ind}{v} = {rw.to_half(rhs)};{tail}'
            continue
        m = ASSIGN_RE.match(line) or ANY_DECL_RE.match(line)
        if m:   # keep the declared / assigned name, rewrite what it reads
            g = 4
            if m.group(g) is not None:
                a, b = m.span(g)
                lines[i] = line[:a] + rw.fwrap(line[a:b]) + line[b:]
            continue
        lines[i] = rw.fwrap(line)
    stats = {'floats': len(floats), 'half': len(half), 'kept': len(keep), 'kept_by': dict(Counter(keep.values()))}
    return '\n'.join(lines), stats, half


# ---------------------------------------------------------------- independent output checks
def type_of(s, half):
    """'h', 'f', 'l' (literal), 'o' (other) of an emitted expression."""
    s = strip_parens(s)[0]
    if re.fullmatch(NAME, s):
        return 'h' if s in half else 'f'
    if lit_value(s.lstrip('-')) is not None:
        return 'l'
    t = split_ternary(s)
    if t:
        return combine([type_of(t[1], half), type_of(t[2], half)])
    for ops in ('+-', '*/'):
        sp = split_binary(s, ops)
        if sp:
            return combine([type_of(sp[0], half), type_of(sp[2], half)])
    if s.startswith('-'):
        return type_of(s[1:], half)
    call = whole_call(s)
    if call:
        name, args = call
        if name in ('half', 'float'):
            return name[0]
        if name.startswith(('precise::', 'fast::')):
            return 'f'
        if base_fn(name) in HALF_FNS:
            return combine([type_of(a, half) for a in (args[:2] if name == 'select' else args)])
    return 'o'


def combine(ts):
    for t in ('f', 'h', 'l'):
        if t in ts:
            return t
    return 'o'


def check(src, half):
    lines = src.split('\n')
    s, e = body_range(lines)
    errs = []
    for n in range(s, e):
        line = lines[n]
        if line.count('(') != line.count(')') and line.strip().endswith(';'):
            errs.append(f'{n + 1}: unbalanced parens')
        for m, args in calls_in(line, r'(?<![\w.<])((?:(?:metal|precise|fast)::)?(?:fma|max|min|clamp|mix|select|fmax|fmin))\s*\('):
            a = split_args(args)
            if m.group(1) == 'select':
                a = a[:2]
            ts = [type_of(x, half) for x in a]
            if 'h' in ts and ('f' in ts or 'l' in ts):
                errs.append(f'{n + 1}: mixed {m.group(1)}({", ".join(ts)})')
            if 'h' in ts and '::' in m.group(1):
                errs.append(f'{n + 1}: {m.group(1)} on half')
        m = FLOAT_DECL_RE.match(line)
        if m and m.group(2) in half:
            errs.append(f'{n + 1}: {m.group(2)} still declared float')
        m = ASSIGN_RE.match(line) or ANY_DECL_RE.match(line)
        if m and m.group(4) is not None:
            v = m.group(2) if ASSIGN_RE.match(line) else m.group(3)
            if v in half and type_of(m.group(4), half) not in ('h', 'l') and not m.group(4).startswith('half('):
                errs.append(f'{n + 1}: half target {v} takes an uncast value')
            if v in half and type_of(m.group(4), half) == 'l' and 'half(' not in m.group(4):
                errs.append(f'{n + 1}: half target {v} takes a bare literal')
    return errs


# ---------------------------------------------------------------- main
def fetch(key, args):
    if args.msl_dir:
        hits = sorted(pathlib.Path(args.msl_dir).glob(key + '*_b.metal'))
        if len(hits) != 1:
            raise SystemExit(f'{key}: {len(hits)} sources in {args.msl_dir}')
        meta = hits[0].with_suffix('.json')
    else:
        sys.path.insert(0, SHADER_LIB_DIR)
        import shader_lib
        view = shader_lib.view(args.img)
        hits = sorted(view.glob(key + '*_b.metal'))
        if len(hits) != 1:
            raise SystemExit(f'{key}: {len(hits)} sources in {args.img}')
        meta = next(view.glob(hits[0].name[:-len('.metal')] + '.json'))
    return hits[0].name[:-len('_b.metal')], hits[0].read_text(), meta.read_bytes()


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('outdir')
    ap.add_argument('--img', default=IMG)
    ap.add_argument('--msl-dir', help='read <key>*_b.metal/.json from a folder instead of the image')
    ap.add_argument('--pass-file', default=PASS)
    ap.add_argument('--keys', default=','.join(KEYS))
    ap.add_argument('--arms', default=','.join(ARMS))
    args = ap.parse_args()
    pass_src = scoped_pass(pathlib.Path(args.pass_file).read_text())
    a1 = load_module('hs_a1', pass_src)
    a2 = load_module('hs_a2', a2_source(pass_src))
    out = pathlib.Path(args.outdir)
    arms = args.arms.split(',')
    for arm in arms:
        (out / arm).mkdir(parents=True, exist_ok=True)
    report, failed = {}, []
    for key in args.keys.split(','):
        try:
            key16, src, meta = fetch(key, args)
            row, texts = {}, {}
            if 'A0' in arms:
                texts['A0'] = src
            for arm, mod in (('A1', a1), ('A2', a2)):
                if arm in arms:
                    texts[arm], st = mod.apply_storage_half(src)
                    # The storage pass leaves implicit half -> float -> half
                    # conversions around precise min/max. Preserve rounding.
                    texts[arm] = re.sub(
                        rf'(half {NAME} = )(precise::m(?:in|ax))\(([^,;]+), ([^;]+)\);',
                        r'\1half(\2(float(\3), float(\4)));', texts[arm])
                    aliases = set(re.findall(rf'\bhalf\s+({NAME})\b', texts[arm]))
                    errors = check(texts[arm], aliases)
                    if errors:
                        failed.append(f'{key}/{arm}: {len(errors)} cast errors, first {errors[0]}')
                    row[arm] = {'half_decls': len(re.findall(r'\bhalf\s+_\d', texts[arm])), 'accum': st.narrowed_accum}
            if 'A3' in arms:
                if os.getenv('LEVER1_LIVE'):
                    print(key, end=' ')
                texts['A3'], row['A3'], half = a3_transform(src, a1)
                errs = check(texts['A3'], half)
                row['A3']['check_errors'] = len(errs)
                row['A3']['errors'] = errs[:5]
                if errs:
                    failed.append(f'{key}: {len(errs)} check errors, first {errs[0]}')
            for arm, text in texts.items():
                errors = declaration_errors(text)
                if errors:
                    failed.append(f'{key}/{arm}: {len(errors)} undeclared references {errors[:4]}')
                (out / arm / f'{key16}_b.metal').write_text(text)
                (out / arm / f'{key16}_b.json').write_bytes(meta)
            report[key] = row
        except Exception as ex:   # one key never stops the others
            failed.append(f'{key}: {type(ex).__name__}: {ex}')
    (out / 'stats.json').write_text(json.dumps(report, indent=1))
    head = 'key\tA1_half\tA1_accum\tA2_half\tA2_accum\tA3_floats\tA3_kept\tA3_half\tA3_pct\tcheck_errs\tkept_by'
    rows = [head]
    for key, r in report.items():
        a, b, c = r.get('A1', {}), r.get('A2', {}), r.get('A3', {})
        rows.append('\t'.join(str(x) for x in (
            key, a.get('half_decls', '-'), a.get('accum', '-'), b.get('half_decls', '-'), b.get('accum', '-'),
            c.get('floats', '-'), c.get('kept', '-'), c.get('half', '-'),
            f"{100 * c['half'] / c['floats']:.0f}" if c.get('floats') else '-', c.get('check_errors', '-'),
            ' '.join(f'{k}={v}' for k, v in sorted(c.get('kept_by', {}).items())))))
    (out / 'stats.tsv').write_text('\n'.join(rows) + '\n')
    print('\n'.join(rows))
    for f in failed:
        print('FAIL', f, file=sys.stderr)
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
