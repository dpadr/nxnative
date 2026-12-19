#!/usr/bin/env python3
"""General bounded `half` storage-checkpoint narrowing pass for fragment MSL (v2).

Targets `spirv-cross`-emitted fragment shaders under high register pressure
(>= 8 texture samples OR >= 250 body lines / loop present). Narrows strictly
non-FP32-tainted, long-lived storage variables to `half`/`half2`/`half3`/`half4`
across their live range while unpacking back to `float` at consumer expressions
so Metal overload resolution is 100% preserved with minimal cast churn.

Three candidate classes:
  - Class A: safe non-depth, non-int `texture.sample()` returns (including
    `dm_bs(...)` border wrappers and bindless `spvPool_*` pools).
  - Class B: fixed-point boundedness propagation (up to 8 passes) over
    non-tainted SSA vars built from Class A, `clamp`/`saturate`/`normalize`,
    and safe bounded-preserving ops (`mix`, `select`, `min`, `max`, `abs`,
    `sqrt`, `fma`, `+`, `-`, `*`, `dot`, swizzles/ctors). Filtered by live
    span / cross-loop gate so short-lived temporaries stay untouched.
  - Class C: non-tainted mutable/phi loop-carried accumulators initialized to
    bounded literals (e.g. `0.0`, `1.0`), updated without forbidden ops, and
    never feeding FP32-tainted sinks (clamped to `[-65504, 65504]` on update).

Opt-in via `DMSH_HALF=1` in `dmsh_build.py`. Not part of `DMSH_CHAIN` while
experimental.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

# Matches fragment main0 signature and dmsh_side shared body wrapper
_RE_FRAG_ENTRY = re.compile(r'\bfragment\s+\S+\s+main0\s*\(')
_RE_FRAG_BODY = re.compile(r'\bstatic\b.*\bmain0_out\s+dm_body_main0\s*\(')

# Matches texture declarations inside descriptor structs or params
_RE_TEX_DECL = re.compile(
    r'\b(texture(?:2d|3d|cube|2d_array|cube_array)|depth(?:2d|cube|2d_array|cube_array))'
    r'\s*<\s*(float|half|uint|int)\s*>\s+(\w+)'
)
_RE_ARRAY_TEX_STRUCT = re.compile(
    r'struct\s+(\w+)\s*\{[^}]*?'
    r'array<\s*(texture(?:2d|3d|cube|2d_array|cube_array)|depth(?:2d|cube|2d_array|cube_array))'
    r'\s*<\s*(float|half|uint|int)\s*>\s*,\s*\d+\s*>\s+\w+\s*;\s*\}',
    re.DOTALL,
)
_RE_STRUCT_FIELD = re.compile(r'\b(?:const\s+|constant\s+)?(\w+)\s*\*\s*(\w+)\s*\[\[id\(')

# SSA-style float declaration with initializer: `float4 _123 = ...;`
_RE_DECL_INIT = re.compile(
    r'^(\s*)(float[234]?)\s+(_\d+)\s*=\s*(.+?)\s*;\s*$'
)
# Uninitialized float declaration (loop phi / mutable): `float _123;`
_RE_DECL_UNINIT = re.compile(
    r'^(\s*)(float[234]?)\s+(_\d+)\s*;\s*$'
)
# Assignment to existing variable: `_123 = ...;`
_RE_ASSIGN = re.compile(
    r'^(\s*)(_\d+)\s*=\s*(.+?)\s*;\s*$'
)
# Compound add/sub assignment: `_123 += ...;`
_RE_COMPOUND_ADD = re.compile(
    r'^(\s*)(_\d+)\s*(\+|-)=\s*(.+?)\s*;\s*$'
)
# Variable token (spirv-cross temporaries `_N`)
_RE_VAR = re.compile(r'\b(_\d+)\b')
# Variable token with optional swizzle: `_123` or `_123.xy`
_RE_VAR_SWZ = re.compile(r'\b(_\d+)(?:\.([xyzwrgba]{1,4}))?\b')
# Any numeric literal
_RE_NUM_LIT = re.compile(r'(?<![A-Za-z0-9_])(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?f?)(?![A-Za-z0-9_])')

# Forbidden source patterns (FP32-required)
_RE_BAD_SRC = re.compile(
    r'sample_compare|\.gather\s*\(|\.read\s*\(|spvDepthCast|depth(?:2d|cube)'
    r'|\bin\.\w+_pos\b|\[position\]|\bposition\b'
    r'|\bfp_s\d+\b|\bdevice\s+|\b_c\d+\[|\bspvDescriptorSet\d+\.fp_c'
    r'|\bdm_uma\b|\bas_type<|\batomic_'
)

# Forbidden ops for fixed-point boundedness propagation (Class B)
_RE_UNBOUNDED_OP = re.compile(
    r'/|\brsqrt\s*\(|\blog2?\s*\(|\bexp2?\s*\(|\bpowr?\s*\(|\btan\s*\('
    r'|\basin\s*\(|\bacos\s*\(|\batan2?\s*\(|\bsinh\s*\(|\bcosh\s*\('
    r'|\bas_type<|\btrunc\s*\(|\bfloor\s*\(|\bceil\s*\(|\bfract\s*\('
    r'|\bfmod\s*\(|\bmodf\s*\(|\brint\s*\(|\bround\s*\(|\bternary|\bin\.'
    r'|\bspvDescriptorSet\d+\.'
)

# Allowed function names inside Class B boundedness propagation
_SAFE_B_FUNCS = {
    'float', 'float2', 'float3', 'float4', 'half', 'half2', 'half3', 'half4',
    'mix', 'select', 'min', 'max', 'clamp', 'saturate', 'precise', 'abs',
    'sqrt', 'fma', 'dot', 'normalize', 'length', 'cross', 'isnan', 'isinf',
    'sign', 'step', 'smoothstep',
}
_RE_CALL_NAME = re.compile(r'\b([A-Za-z_]\w*)\s*\(')

# Forbidden sink call patterns (propagate taint backward to operands inside call)
_SINK_FUNCS = (
    'as_type<', 'trunc(', 'floor(', 'ceil(', 'fract(', 'fmod(', 'modf(',
    'rint(', 'round(', 'rsqrt(', 'log(', 'log2(', 'exp(', 'exp2(', 'pow(',
    'powr(', 'discard_fragment(', 'sample(', 'read(', 'gather(',
    'sample_compare(', 'dfdx(', 'dfdy(', 'fwidth(',
)

# Texture sample pattern on RHS
_RE_SAMPLE_CALL = re.compile(r'\.sample\s*\(')
# Reference to a descriptor texture name
_RE_DESC_TEX = re.compile(r'spvDescriptorSet\d+\.(\w+)')

# Bounded derived value patterns (Class B seeds)
_RE_CLAMP_CALL = re.compile(
    r'\b(?:precise::)?clamp\s*\((.+),\s*(-?\d+(?:\.\d+)?f?)\s*,\s*(-?\d+(?:\.\d+)?f?)\s*\)'
)
_RE_SATURATE = re.compile(r'\bsaturate\s*\(')
_RE_NORMALIZE = re.compile(r'\bnormalize\s*\(')

# Tiny threshold comparison guard
_RE_TINY_CMP = re.compile(r'(?:<|>|<=|>=|==|!=)\s*-?(?:0\.0+f?|1e-\d+f?|0\.000\d+f?)')
_RE_DIV_VAR = re.compile(r'/\s*\(?[^;\n]*\b(_\d+)\b')
_RE_INDEX_EXPR = re.compile(r'\[([^\[\]]+)\]')
_RE_OUT_DEPTH = re.compile(r'\bout\.\w*depth\w*\b|\[\[depth\(')

_FLOAT_TO_HALF = {
    'float': 'half',
    'float2': 'half2',
    'float3': 'half3',
    'float4': 'half4',
}
_LEN_TO_FLOAT = {1: 'float', 2: 'float2', 3: 'float3', 4: 'float4'}


@dataclass
class _VarInfo:
    name: str
    ftype: str
    first_def: int
    def_lines: list[int] = field(default_factory=list)
    def_rhs: list[str] = field(default_factory=list)
    use_lines: list[int] = field(default_factory=list)
    is_uninit: bool = False
    is_mutable: bool = False
    has_bad_op: bool = False
    cls: str = ''  # 'A', 'B', 'C'
    tainted: bool = False


def _find_main0_span(lines: list[str]) -> tuple[int, int] | None:
    """Return (body_start_line, body_end_line) for fragment `main0` (or `dm_body_main0`)."""
    is_frag = any(_RE_FRAG_ENTRY.search(line) for line in lines)
    if not is_frag:
        return None
    start_sig = -1
    for i, line in enumerate(lines):
        if _RE_FRAG_BODY.search(line):
            start_sig = i
            break
    if start_sig < 0:
        for i, line in enumerate(lines):
            if _RE_FRAG_ENTRY.search(line):
                start_sig = i
                break
    if start_sig < 0:
        return None
    depth = 0
    opened = False
    body_start = -1
    for i in range(start_sig, len(lines)):
        line = lines[i]
        for ch in line:
            if ch == '{':
                if not opened:
                    opened = True
                    body_start = i
                depth += 1
            elif ch == '}':
                depth -= 1
                if opened and depth == 0:
                    return (body_start, i)
    return None


def _compute_loop_ranges(lines: list[str], start: int, end: int) -> list[tuple[int, int]]:
    """Return (loop_start, loop_end) line pairs inside main0."""
    loops: list[tuple[int, int]] = []
    stack: list[tuple[int, bool]] = []
    pending_loop = False
    re_loop = re.compile(r'\b(for|while|do)\b')
    for i in range(start, end + 1):
        line = lines[i]
        stripped = line.strip()
        if re_loop.match(stripped) and not stripped.startswith('//'):
            pending_loop = True
        for ch in line:
            if ch == '{':
                stack.append((i, pending_loop))
                pending_loop = False
            elif ch == '}':
                if stack:
                    open_line, is_loop = stack.pop()
                    if is_loop:
                        loops.append((open_line, i))
        if pending_loop and ';' in stripped and '{' not in stripped:
            pending_loop = False
    return loops


def _collect_bad_textures(header_text: str) -> tuple[set[str], set[str]]:
    """Return (good_tex_fields, bad_tex_fields) from descriptor definitions."""
    good: set[str] = set()
    bad: set[str] = set()
    bad_structs: set[str] = set()
    good_structs: set[str] = set()

    for m in _RE_ARRAY_TEX_STRUCT.finditer(header_text):
        sname, kind, elem = m.group(1), m.group(2), m.group(3)
        if kind.startswith('depth') or elem in ('uint', 'int'):
            bad_structs.add(sname)
        else:
            good_structs.add(sname)

    for m in _RE_STRUCT_FIELD.finditer(header_text):
        sname, fname = m.group(1), m.group(2)
        if sname in bad_structs:
            bad.add(fname)
        elif sname in good_structs:
            good.add(fname)

    for m in _RE_TEX_DECL.finditer(header_text):
        kind, elem, fname = m.group(1), m.group(2), m.group(3)
        if kind.startswith('depth') or elem in ('uint', 'int'):
            bad.add(fname)
        else:
            good.add(fname)

    return good, bad


def _extract_call_arg_vars(line: str, func_token: str) -> set[str]:
    """Extract `_N` variables appearing inside arguments of `func_token...`."""
    found: set[str] = set()
    pos = 0
    while True:
        idx = line.find(func_token, pos)
        if idx < 0:
            break
        paren = line.find('(', idx)
        if paren < 0:
            break
        depth = 0
        end = len(line)
        for j in range(paren, len(line)):
            if line[j] == '(':
                depth += 1
            elif line[j] == ')':
                depth -= 1
                if depth == 0:
                    end = j
                    break
        found.update(_RE_VAR.findall(line[paren:end]))
        pos = idx + len(func_token)
    return found


def _is_safe_bounded_sample(rhs: str, good_tex: set[str], bad_tex: set[str]) -> bool:
    if not _RE_SAMPLE_CALL.search(rhs):
        return False
    if _RE_BAD_SRC.search(rhs):
        return False
    tex_refs = _RE_DESC_TEX.findall(rhs)
    tex_refs = [t for t in tex_refs if 'Smplr' not in t and t != 'dm_border' and not t.startswith('fp_s')]
    if not tex_refs:
        return False
    for t in tex_refs:
        if t in bad_tex:
            return False
        if t.startswith('depth') or 'depth' in t.lower():
            return False
        if good_tex and t not in good_tex:
            if not re.match(r'^fp_t(?:2d|3d|cube|2da|cubea|_|cb)', t):
                return False
    return True


def _is_bounded_clamp(rhs: str) -> bool:
    if _RE_SATURATE.search(rhs):
        return True
    m = _RE_CLAMP_CALL.search(rhs)
    if m:
        try:
            lo = float(m.group(2).rstrip('f'))
            hi = float(m.group(3).rstrip('f'))
            if -10.0 <= lo <= hi <= 10.0:
                return True
        except ValueError:
            pass
    return False


def _is_bounded_float_lit(rhs: str) -> bool:
    s = rhs.strip()
    if re.fullmatch(r'-?\d+(?:\.\d+)?f?', s):
        try:
            return abs(float(s.rstrip('f'))) <= 10.0
        except ValueError:
            return False
    m = re.fullmatch(r'float[234]?\(\s*(-?\d+(?:\.\d+)?f?(?:\s*,\s*-?\d+(?:\.\d+)?f?)*)\s*\)', s)
    if m:
        try:
            vals = [float(x.strip().rstrip('f')) for x in m.group(1).split(',')]
            return all(abs(v) <= 10.0 for v in vals)
        except ValueError:
            return False
    return False


def _rhs_is_bounded_expr(rhs: str, bounded_vars: set[str], vars_info: dict[str, _VarInfo]) -> bool:
    """True if `rhs` combines only bounded vars/literals via bounded-preserving ops."""
    if _RE_BAD_SRC.search(rhs) or _RE_UNBOUNDED_OP.search(rhs):
        return False
    if '?' in rhs and ':' in rhs:
        # Allow ternary only if both branches are simple (no nested calls/ops)
        pass
    for fn in _RE_CALL_NAME.findall(rhs):
        if fn not in _SAFE_B_FUNCS:
            return False
    # All numeric literals must be reasonably bounded
    for lm in _RE_NUM_LIT.findall(rhs):
        try:
            if abs(float(lm.rstrip('f'))) > 10.0:
                return False
        except ValueError:
            return False
    # All referenced `_N` vars must already be in `bounded_vars` (except bools inside select/ternary)
    refs = _RE_VAR.findall(rhs)
    if not refs:
        return False
    for r in refs:
        if r in bounded_vars:
            continue
        vi = vars_info.get(r)
        if vi is not None:
            return False
        # Unknown `_N` (could be bool/int/struct/param) -> conservatively reject
        return False
    return True


def _span_crosses_loop(first_def: int, last_use: int, loops: list[tuple[int, int]]) -> bool:
    for ls, le in loops:
        if first_def < ls and last_use > ls:
            return True
        if first_def < le and last_use > le:
            return True
    return False


def _rewrite_uses_to_float(expr: str, var_types: dict[str, str]) -> str:
    """Replace uses of narrowed `half{k}` vars with `float{k}(var)` / `float(var.x)`."""
    def repl(m: re.Match[str]) -> str:
        name = m.group(1)
        swz = m.group(2)
        if name not in var_types:
            return m.group(0)
        ftype = var_types[name]
        if swz:
            ret_t = _LEN_TO_FLOAT.get(len(swz), 'float')
            return f'{ret_t}({name}.{swz})'
        return f'{ftype}({name})'

    return _RE_VAR_SWZ.sub(repl, expr)


def narrow_bounded_half(msl_src: str) -> tuple[str, dict]:
    """Run bounded `half` storage-checkpoint narrowing (v2) on fragment MSL.

    Returns `(new_msl_src, stats_dict)`.
    """
    stats = {
        'applied': False,
        'skip_reason': '',
        'tex_samples': 0,
        'body_lines': 0,
        'loops': 0,
        'narrowed': 0,
        'class_a': 0,
        'class_b': 0,
        'class_c': 0,
        'bounded_pool': 0,
    }

    lines = msl_src.splitlines(keepends=True)
    raw_lines = [l.rstrip('\r\n') for l in lines]
    span = _find_main0_span(raw_lines)
    if span is None:
        stats['skip_reason'] = 'not_fragment'
        return msl_src, stats

    body_start, body_end = span
    body_len = body_end - body_start + 1
    loops = _compute_loop_ranges(raw_lines, body_start, body_end)
    tex_samples = sum(1 for i in range(body_start, body_end + 1) if '.sample(' in raw_lines[i])

    stats['body_lines'] = body_len
    stats['loops'] = len(loops)
    stats['tex_samples'] = tex_samples

    # Pressure gate: leave small/simple shaders untouched
    if tex_samples < 8 and body_len < 250 and not loops:
        stats['skip_reason'] = 'below_pressure_gate'
        return msl_src, stats

    header_text = '\n'.join(raw_lines[:body_start])
    good_tex, bad_tex = _collect_bad_textures(header_text)

    # Pass 1: parse declarations, assignments, and uses
    vars_info: dict[str, _VarInfo] = {}
    assign_lines: dict[int, tuple[str, str, str]] = {}

    for i in range(body_start, body_end + 1):
        line = raw_lines[i]
        m = _RE_DECL_INIT.match(line)
        if m:
            ftype, name, rhs = m.group(2), m.group(3), m.group(4)
            if name not in vars_info:
                vars_info[name] = _VarInfo(name=name, ftype=ftype, first_def=i)
            else:
                vars_info[name].is_mutable = True
            vi = vars_info[name]
            vi.def_lines.append(i)
            vi.def_rhs.append(rhs)
            assign_lines[i] = ('decl_init', name, rhs)
            for u in _RE_VAR.findall(rhs):
                if u in vars_info and u != name:
                    vars_info[u].use_lines.append(i)
            continue

        m = _RE_DECL_UNINIT.match(line)
        if m:
            ftype, name = m.group(2), m.group(3)
            if name not in vars_info:
                vars_info[name] = _VarInfo(name=name, ftype=ftype, first_def=i, is_uninit=True, is_mutable=True)
            assign_lines[i] = ('decl_uninit', name, '')
            continue

        m = _RE_ASSIGN.match(line)
        if m and m.group(2) in vars_info:
            name, rhs = m.group(2), m.group(3)
            vi = vars_info[name]
            vi.is_mutable = True
            vi.def_lines.append(i)
            vi.def_rhs.append(rhs)
            assign_lines[i] = ('assign', name, rhs)
            for u in _RE_VAR.findall(rhs):
                if u in vars_info:
                    vars_info[u].use_lines.append(i)
            continue

        m = _RE_COMPOUND_ADD.match(line)
        if m and m.group(2) in vars_info:
            name, op, rhs = m.group(2), m.group(3), m.group(4)
            vi = vars_info[name]
            vi.is_mutable = True
            vi.def_lines.append(i)
            vi.def_rhs.append(f'{name} {op} ({rhs})')
            vi.use_lines.append(i)
            assign_lines[i] = (f'compound_{op}', name, rhs)
            for u in _RE_VAR.findall(rhs):
                if u in vars_info:
                    vars_info[u].use_lines.append(i)
            continue

        for u in _RE_VAR.findall(line):
            if u in vars_info:
                vars_info[u].use_lines.append(i)
                if re.search(rf'&\s*{re.escape(u)}\b|\b{re.escape(u)}\s*(?:\*=|/=|%=|\+\+|--)', line):
                    vars_info[u].has_bad_op = True

    # Pass 2: hard FP32 taint marking
    tainted: set[str] = set()
    for i in range(body_start, body_end + 1):
        line = raw_lines[i]
        for fn in _SINK_FUNCS:
            if fn in line:
                tainted.update(_extract_call_arg_vars(line, fn))
        for idx_m in _RE_INDEX_EXPR.finditer(line):
            tainted.update(_RE_VAR.findall(idx_m.group(1)))
        for div_m in _RE_DIV_VAR.finditer(line):
            tainted.add(div_m.group(1))
        if _RE_TINY_CMP.search(line) or _RE_OUT_DEPTH.search(line):
            tainted.update(_RE_VAR.findall(line))

    for name, vi in vars_info.items():
        if vi.has_bad_op or not vi.def_rhs:
            tainted.add(name)
        for rhs in vi.def_rhs:
            if re.search(r'\bas_type<|\batomic_|\bdm_uma\b|\bdepth(?:2d|cube)|\bsample_compare\b|\.gather\s*\(|\.read\s*\(', rhs):
                tainted.add(name)

    for _ in range(2):
        added: set[str] = set()
        for tname in list(tainted):
            vi = vars_info.get(tname)
            if not vi:
                continue
            if vi.def_rhs and all(_is_safe_bounded_sample(r, good_tex, bad_tex) for r in vi.def_rhs):
                continue
            for rhs in vi.def_rhs:
                if _RE_SAMPLE_CALL.search(rhs):
                    added.update(_extract_call_arg_vars(rhs, 'sample('))
        tainted.update(added)

    for tname in tainted:
        if tname in vars_info:
            vars_info[tname].tainted = True

    # Pass 2b: seed & fixed-point propagate boundedness (up to 8 passes)
    class_a_vars: set[str] = set()
    bounded_vars: set[str] = set()
    for name, vi in vars_info.items():
        if vi.tainted or vi.is_mutable or len(vi.def_rhs) != 1:
            continue
        rhs = vi.def_rhs[0]
        if _is_safe_bounded_sample(rhs, good_tex, bad_tex):
            class_a_vars.add(name)
            bounded_vars.add(name)
        elif not _RE_BAD_SRC.search(rhs) and (_is_bounded_clamp(rhs) or _RE_NORMALIZE.search(rhs) or _is_bounded_float_lit(rhs)):
            bounded_vars.add(name)

    for _ in range(8):
        changed = False
        for name, vi in vars_info.items():
            if name in bounded_vars or vi.tainted or vi.is_mutable or len(vi.def_rhs) != 1:
                continue
            if _rhs_is_bounded_expr(vi.def_rhs[0], bounded_vars, vars_info):
                bounded_vars.add(name)
                changed = True
        if not changed:
            break

    stats['bounded_pool'] = len(bounded_vars)

    # Pass 3: classify safe bounded storage candidates (Classes A, B, C)
    candidates: dict[str, _VarInfo] = {}
    high_tex = tex_samples >= 12
    has_loops = len(loops) > 0
    min_span_a = 8 if high_tex else 15
    # Longer span threshold in looped shaders to avoid short-lived cast churn (E3 lesson)
    min_span_b = 16 if (high_tex and not has_loops) else 45

    for name, vi in vars_info.items():
        if vi.tainted or not vi.use_lines:
            continue
        last_use = max(vi.use_lines)
        span_len = last_use - vi.first_def
        cross_loop = _span_crosses_loop(vi.first_def, last_use, loops)

        # Class A: safe non-depth, non-int texture.sample() returns
        if name in class_a_vars:
            if span_len >= min_span_a or cross_loop or high_tex:
                vi.cls = 'A'
                candidates[name] = vi
                continue

        # Class B: fixed-point bounded derived material/normal/albedo values
        if name in bounded_vars and not vi.is_mutable:
            if cross_loop or span_len >= min_span_b:
                vi.cls = 'B'
                candidates[name] = vi
                continue

        # Class C: bounded mutable/phi loop-carried RGB/lighting accumulators
        if vi.is_mutable and vi.def_rhs:
            init_ok = _is_bounded_float_lit(vi.def_rhs[0]) or _is_bounded_clamp(vi.def_rhs[0])
            defs_safe = all(
                not re.search(r'\bas_type<|\batomic_|\bdm_uma\b|/|\brsqrt\s*\(|\bpowr?\s*\(|\bexp2?\s*\(', r)
                for r in vi.def_rhs
            )
            if init_ok and defs_safe and (cross_loop or span_len >= min_span_b):
                vi.cls = 'C'
                candidates[name] = vi
                continue

    if not candidates:
        stats['skip_reason'] = 'no_candidates'
        return msl_src, stats

    # Pass 4: rewrite declarations, assignments, and consumer uses
    var_types = {name: vi.ftype for name, vi in candidates.items()}
    out_lines = list(lines)

    for i in range(body_start, body_end + 1):
        raw = raw_lines[i]
        nl = lines[i][len(raw):]

        if i in assign_lines:
            kind, name, rhs = assign_lines[i]
            if name in candidates:
                vi = candidates[name]
                htype = _FLOAT_TO_HALF[vi.ftype]
                if kind == 'decl_uninit':
                    out_lines[i] = raw.replace(f'{vi.ftype} {name};', f'{htype} {name};', 1) + nl
                    continue
                rhs_rw = _rewrite_uses_to_float(rhs, var_types)
                if vi.cls == 'C' and ('+' in rhs or '-' in rhs or 'fma(' in rhs):
                    lim = '65504.0f'
                    rhs_val = f'{htype}(precise::clamp({rhs_rw}, {vi.ftype}(-{lim}), {vi.ftype}({lim})))'
                else:
                    rhs_val = f'{htype}({rhs_rw})'
                if kind == 'decl_init':
                    indent = raw[:len(raw) - len(raw.lstrip())]
                    out_lines[i] = f'{indent}{htype} {name} = {rhs_val};{nl}'
                elif kind == 'assign':
                    indent = raw[:len(raw) - len(raw.lstrip())]
                    out_lines[i] = f'{indent}{name} = {rhs_val};{nl}'
                elif kind.startswith('compound_'):
                    op = kind.split('_', 1)[1]
                    indent = raw[:len(raw) - len(raw.lstrip())]
                    lim = '65504.0f'
                    expr = f'{vi.ftype}({name}) {op} ({rhs_rw})'
                    out_lines[i] = f'{indent}{name} = {htype}(precise::clamp({expr}, {vi.ftype}(-{lim}), {vi.ftype}({lim})));{nl}'
                continue
            else:
                eq_pos = raw.find('=')
                if eq_pos >= 0:
                    lhs = raw[:eq_pos + 1]
                    rhs_part = raw[eq_pos + 1:]
                    rhs_rw = _rewrite_uses_to_float(rhs_part, var_types)
                    if rhs_rw != rhs_part:
                        out_lines[i] = lhs + rhs_rw + nl
                continue

        rw = _rewrite_uses_to_float(raw, var_types)
        if rw != raw:
            out_lines[i] = rw + nl

    stats['applied'] = True
    stats['narrowed'] = len(candidates)
    stats['class_a'] = sum(1 for vi in candidates.values() if vi.cls == 'A')
    stats['class_b'] = sum(1 for vi in candidates.values() if vi.cls == 'B')
    stats['class_c'] = sum(1 for vi in candidates.values() if vi.cls == 'C')

    return ''.join(out_lines), stats


def narrow_loop_surviving_half(msl_src: str, max_fanout: int = 6) -> tuple[str, dict]:
    """Narrow loop-surviving pre-loop bounded `half` storage pass (R12).

    Fragment shaders with >= 1 loop (for/while/do): narrow ONLY non-tainted,
    non-mutable bounded float SSA variables defined strictly BEFORE a loop and
    still live ACROSS that loop (last_use >= loop_start), with consumer fan-out <= max_fanout.
    Zero Class C mutable accumulators, zero inner-loop precise::clamp, zero short-lived ALU.
    """
    stats = {'applied': False, 'narrowed': 0, 'loops': 0, 'skip_reason': ''}
    lines = msl_src.splitlines(keepends=True)
    raw_lines = [l.rstrip('\r\n') for l in lines]

    span = _find_main0_span(raw_lines)
    if span is None:
        stats['skip_reason'] = 'not_fragment'
        return msl_src, stats
    body_start, body_end = span

    loops = _compute_loop_ranges(raw_lines, body_start, body_end)
    stats['loops'] = len(loops)
    if not loops:
        stats['skip_reason'] = 'no_loops'
        return msl_src, stats

    header_text = '\n'.join(raw_lines[:body_start])
    good_tex, bad_tex = _collect_bad_textures(header_text)

    vars_info: dict[str, _VarInfo] = {}
    assign_lines: dict[int, tuple[str, str, str]] = {}

    for i in range(body_start + 1, body_end):
        line = raw_lines[i]
        m = _RE_DECL_INIT.match(line)
        if m:
            ftype, name, rhs = m.group(2), m.group(3), m.group(4)
            vi = _VarInfo(name=name, ftype=ftype, first_def=i)
            vi.def_lines.append(i)
            vi.def_rhs.append(rhs)
            vars_info[name] = vi
            assign_lines[i] = ('decl_init', name, rhs)
            for u in _RE_VAR.findall(rhs):
                if u in vars_info:
                    vars_info[u].use_lines.append(i)
            continue

        m = _RE_DECL_UNINIT.match(line)
        if m:
            ftype, name = m.group(2), m.group(3)
            vi = _VarInfo(name=name, ftype=ftype, first_def=i, is_uninit=True, is_mutable=True)
            vars_info[name] = vi
            assign_lines[i] = ('decl_uninit', name, '')
            continue

        m = _RE_ASSIGN.match(line)
        if m and m.group(2) in vars_info:
            name, rhs = m.group(2), m.group(3)
            vi = vars_info[name]
            vi.is_mutable = True
            vi.def_lines.append(i)
            vi.def_rhs.append(rhs)
            assign_lines[i] = ('assign', name, rhs)
            for u in _RE_VAR.findall(rhs):
                if u in vars_info:
                    vars_info[u].use_lines.append(i)
            continue

        m = _RE_COMPOUND_ADD.match(line)
        if m and m.group(2) in vars_info:
            name, op, rhs = m.group(2), m.group(3), m.group(4)
            vi = vars_info[name]
            vi.is_mutable = True
            vi.def_lines.append(i)
            vi.def_rhs.append(f'{name} {op} ({rhs})')
            vi.use_lines.append(i)
            assign_lines[i] = (f'compound_{op}', name, rhs)
            for u in _RE_VAR.findall(rhs):
                if u in vars_info:
                    vars_info[u].use_lines.append(i)
            continue

        for u in _RE_VAR.findall(line):
            if u in vars_info:
                vars_info[u].use_lines.append(i)
                if re.search(rf'&\s*{re.escape(u)}\b|\b{re.escape(u)}\s*(?:\*=|/=|%=|\+\+|--)', line):
                    vars_info[u].has_bad_op = True

    tainted: set[str] = set()
    for i in range(body_start, body_end + 1):
        line = raw_lines[i]
        for fn in _SINK_FUNCS:
            if fn in line:
                tainted.update(_extract_call_arg_vars(line, fn))
        for idx_m in _RE_INDEX_EXPR.finditer(line):
            tainted.update(_RE_VAR.findall(idx_m.group(1)))
        for div_m in _RE_DIV_VAR.finditer(line):
            tainted.add(div_m.group(1))
        if _RE_TINY_CMP.search(line) or _RE_OUT_DEPTH.search(line):
            tainted.update(_RE_VAR.findall(line))

    for name, vi in vars_info.items():
        if vi.has_bad_op or not vi.def_rhs:
            tainted.add(name)
        for rhs in vi.def_rhs:
            if re.search(r'\bas_type<|\batomic_|\bdm_uma\b|\bdepth(?:2d|cube)|\bsample_compare\b|\.gather\s*\(|\.read\s*\(', rhs):
                tainted.add(name)

    for _ in range(2):
        added: set[str] = set()
        for tname in list(tainted):
            vi = vars_info.get(tname)
            if not vi:
                continue
            if vi.def_rhs and all(_is_safe_bounded_sample(r, good_tex, bad_tex) for r in vi.def_rhs):
                continue
            for rhs in vi.def_rhs:
                if _RE_SAMPLE_CALL.search(rhs):
                    added.update(_extract_call_arg_vars(rhs, 'sample('))
        tainted.update(added)

    for tname in tainted:
        if tname in vars_info:
            vars_info[tname].tainted = True

    bounded_vars: set[str] = set()
    for name, vi in vars_info.items():
        if vi.tainted or vi.is_mutable or len(vi.def_rhs) != 1:
            continue
        rhs = vi.def_rhs[0]
        if _is_safe_bounded_sample(rhs, good_tex, bad_tex):
            bounded_vars.add(name)
        elif not _RE_BAD_SRC.search(rhs) and (
            _is_bounded_clamp(rhs)
            or _RE_NORMALIZE.search(rhs)
            or _is_bounded_float_lit(rhs)
        ):
            bounded_vars.add(name)

    for _ in range(8):
        changed = False
        for name, vi in vars_info.items():
            if name in bounded_vars or vi.tainted or vi.is_mutable or len(vi.def_rhs) != 1:
                continue
            if _rhs_is_bounded_expr(vi.def_rhs[0], bounded_vars, vars_info):
                bounded_vars.add(name)
                changed = True
        if not changed:
            break

    candidates: dict[str, _VarInfo] = {}
    for name in bounded_vars:
        vi = vars_info[name]
        if vi.tainted or vi.is_mutable or not vi.use_lines:
            continue
        if len(vi.use_lines) > max_fanout:
            continue
        last_use = max(vi.use_lines)
        survives_loop = any(vi.first_def < ls and last_use >= ls for ls, le in loops)
        if not survives_loop:
            continue
        candidates[name] = vi

    if not candidates:
        stats['skip_reason'] = 'no_candidates'
        return msl_src, stats

    var_types = {name: vi.ftype for name, vi in candidates.items()}
    out_lines = list(lines)

    for i in range(body_start, body_end + 1):
        raw = raw_lines[i]
        nl = lines[i][len(raw):]
        if i in assign_lines:
            kind, name, rhs = assign_lines[i]
            if name in candidates and kind == 'decl_init':
                vi = candidates[name]
                htype = _FLOAT_TO_HALF[vi.ftype]
                rhs_rw = _rewrite_uses_to_float(rhs, var_types)
                indent = raw[:len(raw) - len(raw.lstrip())]
                out_lines[i] = f'{indent}{htype} {name} = {htype}({rhs_rw});{nl}'
                continue
            else:
                eq_pos = raw.find('=')
                if eq_pos >= 0:
                    lhs = raw[:eq_pos + 1]
                    rhs_part = raw[eq_pos + 1:]
                    rhs_rw = _rewrite_uses_to_float(rhs_part, var_types)
                    if rhs_rw != rhs_part:
                        out_lines[i] = lhs + rhs_rw + nl
                continue
        rw = _rewrite_uses_to_float(raw, var_types)
        if rw != raw:
            out_lines[i] = rw + nl

    stats['applied'] = True
    stats['narrowed'] = len(candidates)
    return ''.join(out_lines), stats
