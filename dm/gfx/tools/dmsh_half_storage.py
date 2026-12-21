#!/usr/bin/env python3
"""
dmsh_half_storage.py (v4_carbon) — General, automatic storage-only `half`
register-file compression + strict self-reduction accumulator web + safe
post-loop native-`half` RGB/IBL island pass for SPIRV-Cross MSL shaders.

100% general — ZERO hardcoded shader keys or variable names, ZERO extra texture fetches.

Key improvements in v4_carbon over v4_neon:
  1. 0-loop early exit BEFORE any rewrite: 0-loop straight-line shaders
     (MKW 4744/7658, PRAGMATA dbfcd2cc) return 100% bit-identical (`0` narrowed).
  2. Scientific-notation literal bugfix: `_extract_float_literals` previously
     ran `re.sub(r'[A-Za-z_][A-Za-z0-9_]*', ' ', s)`, which corrupted `1e-07`
     into `[1.0, -7.0]` and allowed `1.0e-6` GGX denominators (`_5015`) into
     Phase C native `half`, causing `1 / _5015_h` -> `max_abs = 18,987` / 35.1 dB!
     Fixed + explicit denominator/reciprocal taint barrier (`denom_denied`).
  3. Phase D pre-cleanups (loop shaders only):
     - Balanced-paren `precise::clamp(x, 0.0, 1.0)` -> `saturate(x)`
     - 3-line software FTZ denorm-flush guard stripping
     - NVN/SM86 `FMNMX` signed-zero bit-twiddling `min`/`max` folding (4/5/6-line)
     - Pre-loop trivial single-assign `if (c) { x = y; }` -> `x = c ? y : x;`
     - Complementary-guard dead pre-init pruning (`x = dead` killed along `C` & `!C`)
     - Sound dead-cycle & guarded-join phantom loop-top phi pruning (`R10`, fast-capped)
     - Zero-cost bit-exact post-loop single-def sinking when all operands are
       already live post-loop or have R11 `_rm` twins in scope.
  4. Phase A provenance:
     - Keep `in.m_*` / unconstrained `fp_c*` strictly out of seeds (0 world-pos narrowed).
     - Keep texture `coord` (incl. cubemap reflection dir `R`) & `gradient*` in `prop_deny`
       for >= 80 dB reflection PSNR, while allowing scalar mip `level(...)`/`bias(...)`
       when proven bounded (unblocking PBR roughness!).
     - Inductive self-preserving ternary (`x = c ? safe : x` when initial def is safe).
  5. Phase B strict self-reduction closed `half` accumulator web:
     - Requires post-loop exit read (`> l1`), small-literal pre-loop init (`<= 16`),
       every intra-loop path to be an identity copy or genuine additive/FMA self-reduction
       (`fma(a, b, prev)` / `prev +- delta` / `mix`), and ZERO division/sqrt/comparison sinks.
     - Eliminates 100% of phantom guarded-join phis and unbounded weight/distance phis,
       while capturing full 5-hop copy/join/latch/exit accumulator cycles (`0` extra casts).
  6. Phase C safe post-loop native-`half` RGB/IBL island + non-inflating local unpacks:
     - Excludes any node reaching `/`, `rsqrt`, `sqrt`, `log*`, `exp*`, `pow`, or comparisons.
     - Allows pure-CB scalar precomputes inside post-loop islands; strict token check
       guarantees every operand is cast to `half` (0 Metal overload errors).
     - No long-span basic-block `const float` unpack hoisting (only `<= 4`-line local clusters
       with `>= 3` uses), preventing 32-bit float live-range re-inflation.
"""
from __future__ import annotations

import argparse
from bisect import bisect_left
from collections import defaultdict
import dataclasses
import math
import pathlib
import re
from typing import Dict, List, Optional, Set, Tuple

# ---------------------------------------------------------------------------
# Regex helpers
# ---------------------------------------------------------------------------
IDENT_RE = re.compile(r'\b(_\d+(?:_rm\d*)?)\b')
FLOAT_DECL_INIT_RE = re.compile(r'^(\s*)float\s+(_\d+(?:_rm\d*)?)\s*=\s*(.+?);(\s*(?://.*)?)$')
FLOAT_DECL_ONLY_RE = re.compile(r'^(\s*)float\s+(_\d+(?:_rm\d*)?)\s*;(\s*(?://.*)?)$')
BOOL_DECL_RE = re.compile(r'^\s*(?:const\s+)?bool\s+(_\d+(?:_rm\d*)?)\b')
BOOL_NEG_DECL_RE = re.compile(r'^\s*(?:const\s+)?bool\s+(_\d+)\s*=\s*!\s*(_\d+)\s*;')
ANY_DECL_INIT_RE = re.compile(
    r'^\s*(?:const\s+)?(?:float[234]?|u?int[234]?|half[234]?|bool[234]?)\s+(_\d+(?:_rm\d*)?)\s*=\s*(.+?);'
)
ASSIGN_RE = re.compile(r'^(\s*)(_\d+(?:_rm\d*)?)\s*=\s*(.+?);(\s*(?://.*)?)$')
COMPOUND_ASSIGN_RE = re.compile(r'^(\s*)(_\d+(?:_rm\d*)?)\s*(\+=|-=|\*=)\s*(.+?);(\s*(?://.*)?)$')
TEX_VEC_DECL_RE = re.compile(
    r'^(\s*)float[234]\s+(_\d+(?:_rm\d*)?)\s*=\s*(.*?(?:\.sample\(|\.read\(|dm_bs\().+?);(\s*(?://.*)?)$'
)
TEX_VEC_ASSIGN_RE = re.compile(
    r'^(\s*)(_\d+(?:_rm\d*)?)\s*=\s*(.*?(?:\.sample\(|\.read\(|dm_bs\().+?);(\s*(?://.*)?)$'
)
TEX_CHAN_DIRECT_RE = re.compile(r'(?:\.(?:sample|read)\s*\(.*?\)|dm_bs\s*\(.*?\))\s*\.[xyzw]\b')
TEX_CHAN_VAR_RE = re.compile(r'^(_\d+(?:_rm\d*)?)\s*\.[xyzw]$')
TEX_VEC_COMP_RE = re.compile(r'\b(_\d+(?:_rm\d*)?)\s*\.[xyzw]\b')

# Careful scientific-notation-preserving float literal matcher!
FLOAT_LIT_TOKEN_RE = re.compile(
    r'(?<![A-Za-z0-9_.])([+-]?(?:(?:\d+\.\d*|\.\d+)(?:[eE][+-]?\d+)?|\d+[eE][+-]?\d+|\d+))[fF]?(?![A-Za-z0-9_.])'
)
FLOAT_LIT_RE = re.compile(
    r'(?<![A-Za-z0-9_])([+-]?(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?)[fF]?(?![A-Za-z0-9_])'
)

DEPTH_TEX_RE = re.compile(
    r'\b(?:depth2d|depth2d_array|depthcube|depthcube_array|texture\w*<\s*(?:u?int|short|ushort))\b'
)
TEX_DECL_NAME_RE = re.compile(
    r'\b(?:depth\w*|texture\w*<[^>]+>)\s+([A-Za-z_][A-Za-z0-9_]*)'
)
CALL_ARG_RE = re.compile(r'\.(sample|sample_compare|read|write|gather)\s*\(')
SAMPLE_OR_READ_RE = re.compile(r'\.(?:sample|read)\s*\(')
LOOP_START_RE = re.compile(r'\b(?:for|while)\s*\(')
DO_LOOP_RE = re.compile(r'\bdo\s*\{?$')
OUT_RT_RE = re.compile(r'\bout\.m_\d+(?:\.[xyzw]+)?\s*=')
MEM_WRITE_RE = re.compile(
    r'(?:\(\s*\*\s*spvDescriptorSet|spvDescriptorSet\d*\.|->\s*_m\d+|\[[^\]]+\]\s*=)'
)
CB_SCALAR_RE = re.compile(
    r'\(\s*\*\s*spvDescriptorSet\d*\.(?:[cvfg]p_c\d+|support_buffer)\s*\)\._m\d+\[\d+\](?:\.[xyzw])?'
)
IN_ATTR_SCALAR_RE = re.compile(r'\bin\.m_\d+(?:\.[xyzw])?\b')
SPARSE_LOAD_RE = re.compile(r'as_type\s*<\s*float\s*>\s*\(\s*dmsh_sparse_storage_load\s*\(')

# Phase D cleanups
FTZ_3LINE_RE = re.compile(
    r'([ \t]+)float (_\d+) = abs\((_\d+)\);\n'
    r'[ \t]+bool (_\d+) = \2 < 1\.17549435\d*e-38f?;\n'
    r'[ \t]+float (_\d+) = \4 \? 0\.0f? : \3;\n'
)

# NVN/SM86 FMNMX signed-zero bit-twiddling min/max blocks (both `x << 1` and `-fwrapv` `int(uint(x) << uint(1))`)
FMNMX_BIN_6LINE_RE = re.compile(
    r'([ \t]+)int (_\d+) = ([^\n;|]+?) \| ([^\n;|]+?);\n'
    r'[ \t]+int (_\d+) = (?:\2 << 1|int\(uint\(\2\)\s*<<\s*uint\(1\)\));\n'
    r'[ \t]+bool (_\d+) = \5 == 0;\n'
    r'[ \t]+int (_\d+) = [^\n;&]+? & [^\n;&]+?;\n'
    r'[ \t]+float (_\d+) = (precise::(?:max|min)\([^\n;]+?\));\n'
    r'[ \t]+(float|int) (_\d+) = \6 \? (?:as_type<float>\(\7\)|\7) : (?:as_type<int>\(\8\)|\8);\n'
)
FMNMX_MIN_5LINE_RE = re.compile(
    r'([ \t]+)int (_\d+) = ([^\n;|]+?) \| ([^\n;|]+?);\n'
    r'[ \t]+int (_\d+) = (?:\2 << 1|int\(uint\(\2\)\s*<<\s*uint\(1\)\));\n'
    r'[ \t]+bool (_\d+) = \5 == 0;\n'
    r'[ \t]+float (_\d+) = (precise::min\([^\n;]+?\));\n'
    r'[ \t]+(float|int) (_\d+) = \6 \? (?:as_type<float>\(\2\)|\2) : (?:as_type<int>\(\7\)|\7);\n'
)
FMNMX_UNARY_4LINE_A_RE = re.compile(
    r'([ \t]+)int (_\d+) = as_type<int>\((_\d+)\) << 1;\n'
    r'[ \t]+bool (_\d+) = \2 == 0;\n'
    r'[ \t]+float (_\d+) = (precise::(?:max|min)\((?:0\.0f?,\s*\3|\3,\s*0\.0f?)\));\n'
    r'[ \t]+(float|int) (_\d+) = \4 \? (?:0\.0f?|0) : (?:as_type<int>\(\5\)|\5);\n'
)
FMNMX_UNARY_4LINE_B_RE = re.compile(
    r'([ \t]+)int (_\d+) = int\(uint\(as_type<int>\((_\d+)\)\)\s*<<\s*uint\(1\)\);\n'
    r'[ \t]+bool (_\d+) = \2 == 0;\n'
    r'[ \t]+float (_\d+) = (precise::(?:max|min)\((?:0\.0f?,\s*\3|\3,\s*0\.0f?)\));\n'
    r'[ \t]+(float|int) (_\d+) = \4 \? (?:0\.0f?|0) : (?:as_type<int>\(\5\)|\5);\n'
)

# IEEE sign-bit check patterns (P3 exemption from local_deny)
SIGNBIT_CHECK_RE = re.compile(
    r'(?:\bas_type\s*<\s*int\s*>\s*\(\s*(_\d+)\s*\)\s*(?:<<\s*1\b|<\s*0\b|>=\s*0\b|&\s*\(?\s*-2147483648\s*\)?|&\s*0x80000000\b))'
    r'|(?:\bas_type\s*<\s*uint\s*>\s*\(\s*(_\d+)\s*\)\s*(?:<<\s*1\b|&\s*(?:0x80000000u?|2147483648u?)\b))'
)

# R10 phantom loop-top phi regexes
_R10_BOOL_ASSIGN_RE = re.compile(r"^\s*(_\d+)\s*=\s*(true|false);\s*$")
_R10_INT_LIT_ASSIGN_RE = re.compile(
    r"^\s*(?:(?:const\s+)?(?:int|uint)\s+)?(_\d+)\s*=\s*(0[xX][0-9a-fA-F]+|\d+)u?;\s*$"
)
_R10_VAR_WRITE_RE = re.compile(
    r"(?<![=!<>])\b(_\d+)\s*(?:[+\-*/%&|^]|<<|>>)?=(?!=)"
    r"|\b(_\d+)\s*(?:\+\+|--)"
    r"|(?:\+\+|--)\s*(_\d+)\b"
    r"|(?<![&A-Za-z0-9_])&\s*(_\d+)\b"
)
_R10_VAR_RE = re.compile(r"\b(_\d+(?:_rm\d*)*|_dmw\d+(?:_\w+)?(?:_rm\d*)*)\b")
_R10_DECL_ASSIGN_RE = re.compile(
    r"^(?:(?:const\s+)?(?:float\d*|int\d*|uint\d*|bool|half\d*|packed_\w+)\s+)?"
    r"(_\d+|_dmw\d+(?:_\w+)?)\s*=(?!=)\s*(.*);$"
)
_R10_DECL_ONLY_RE = re.compile(
    r"^(?:float\d*|int\d*|uint\d*|bool|half\d*|packed_\w+)\s+(_\d+|_dmw\d+(?:_\w+)?)\s*;$"
)
_R10_TYPED_DEF_RE = re.compile(
    r"^(?:const\s+)?(?:float\d*|int\d*|uint\d*|bool|half\d*|packed_\w+)\s+(_\d+|_dmw\d+(?:_\w+)?)\b"
)
_R10_PURE_COPY_RE = re.compile(
    r"^\s*(?:(?:float|int|uint|bool|half)\s+)?(_\d+)\s*=\s*(?:as_type<\w+>\()?(_\d+)\)?;\s*$"
)
_R10_PHI_COPY_RE = re.compile(
    r"^\s*(float|int|uint|bool|half)\s+(_\d+)\s*=\s*(?:as_type<\w+>\()?(_\d+)\)?;\s*$"
)
_R10_IF_GUARD_RE = re.compile(r"^\s*if\s*\((!)?(_\d+)\)\s*(?:\{\s*)?$")
_R10_BOOL_NEG_RE = re.compile(r"^\s*(?:const\s+)?(?:bool\s+)?(_\d+)\s*=\s*!\s*(_\d+)\s*;\s*$")
_R10_BOOL_COPY_RE = re.compile(r"^\s*(?:const\s+)?(?:bool\s+)?(_\d+)\s*=\s*(_\d+)\s*;\s*$")
_R10_ZERO_CMP_RE = re.compile(
    r"^\s*(?:const\s+)?(?:bool\s+)?(_\d+)\s*=\s*"
    r"(?:\(\s*)?(?:as_type<(?:int|uint)>\(\s*|int\(\s*|uint\(\s*)?(_\d+)\s*\)?"
    r"\s*(!=|==)\s*0u?(?:\s*\))?\s*;\s*$"
)
_R10_INT_COPY_RE = re.compile(
    r"^\s*(?:const\s+)?(?:(?:int|uint)\s+)?(_\d+)\s*=\s*"
    r"(?:as_type<(?:int|uint)>\(\s*|int\(\s*|uint\(\s*)?(_\d+)\s*\)?\s*;\s*$"
)
_R10_BITMASK_L_RE = re.compile(
    r"^\s*(?:const\s+)?(?:(?:int|uint)\s+)?(_\d+)\s*=\s*"
    r"(?:as_type<(?:int|uint)>\(\s*|int\(\s*|uint\(\s*)?(_\d+)\s*\)?"
    r"\s*&\s*(0[xX][0-9a-fA-F]+|\d+)u?\s*;\s*$"
)
_R10_BITMASK_R_RE = re.compile(
    r"^\s*(?:const\s+)?(?:(?:int|uint)\s+)?(_\d+)\s*=\s*"
    r"(0[xX][0-9a-fA-F]+|\d+)u?\s*&\s*"
    r"(?:as_type<(?:int|uint)>\(\s*|int\(\s*|uint\(\s*)?(_\d+)\s*\)?\s*;\s*$"
)
_R10_ESCAPE_STMT_RE = re.compile(r"^(?:break|continue|return|discard_fragment)\b")
_ALL_ONES_MASK = 0xFFFFFFFFFFFFFFFF


@dataclasses.dataclass
class Stats:
    gated: bool = False
    reason: str = ""
    total_floats: int = 0
    long_live_floats: int = 0
    proven_floats: int = 0
    narrowed_tex_chan: int = 0
    narrowed_bounded: int = 0
    narrowed_unit_vec: int = 0
    narrowed_alu: int = 0
    narrowed_accum: int = 0
    narrowed_post_island: int = 0
    narrowed_total: int = 0
    bb_cse_emitted: int = 0
    dead_loop_phis_skipped: int = 0
    phantom_phis_broken: int = 0
    fmnmx_folded: int = 0
    pre_ifs_folded: int = 0
    dead_pre_inits_pruned: int = 0
    post_loop_sunk: int = 0
    saturate_folded: int = 0
    ftz_stripped: int = 0
    denied_count: int = 0
    tex_calls_before: int = 0
    tex_calls_after: int = 0
    loops: int = 0
    narrowed_vars: List[str] = dataclasses.field(default_factory=list)

    def to_dict(self) -> dict:
        d = dataclasses.asdict(self)
        d.pop('narrowed_vars', None)
        return d


# ---------------------------------------------------------------------------
# Basic parsing helpers
# ---------------------------------------------------------------------------
def _strip_comment(line: str) -> str:
    idx = line.find('//')
    return line if idx < 0 else line[:idx]


def _find_matching_paren(s: str, open_idx: int) -> int:
    depth = 0
    for i in range(open_idx, len(s)):
        c = s[i]
        if c == '(':
            depth += 1
        elif c == ')':
            depth -= 1
            if depth == 0:
                return i
    return -1


def _split_top_args(arg_str: str) -> List[str]:
    args: List[str] = []
    depth = 0
    cur: List[str] = []
    for c in arg_str:
        if c in '([{':
            depth += 1
            cur.append(c)
        elif c in ')]}':
            depth -= 1
            cur.append(c)
        elif c == ',' and depth == 0:
            args.append(''.join(cur).strip())
            cur = []
        else:
            cur.append(c)
    if cur:
        args.append(''.join(cur).strip())
    return args


def _strip_outer_parens(expr: str) -> str:
    s = expr.strip()
    while s.startswith('(') and s.endswith(')'):
        end = _find_matching_paren(s, 0)
        if end == len(s) - 1:
            s = s[1:-1].strip()
        else:
            break
    return s


def _split_top_ternary(expr: str) -> Optional[Tuple[str, str, str]]:
    """Split top-level `cond ? a : b` if present; else None."""
    s = _strip_outer_parens(expr)
    depth = 0
    q_idx = -1
    c_idx = -1
    for i, ch in enumerate(s):
        if ch in '([{':
            depth += 1
        elif ch in ')]}':
            depth -= 1
        elif depth == 0:
            if ch == '?' and q_idx < 0:
                q_idx = i
            elif ch == ':' and q_idx >= 0:
                if (i + 1 < len(s) and s[i + 1] == ':') or (i > 0 and s[i - 1] == ':'):
                    continue
                c_idx = i
                break
    if q_idx > 0 and c_idx > q_idx:
        return s[:q_idx].strip(), s[q_idx + 1 : c_idx].strip(), s[c_idx + 1 :].strip()
    return None


def _split_top_add_sub(expr: str) -> Optional[Tuple[str, str, str]]:
    """Split top-level binary `a + b` or `a - b` if present; else None."""
    s = _strip_outer_parens(expr)
    depth = 0
    for i in range(len(s) - 1, 0, -1):
        ch = s[i]
        if ch in ')]}':
            depth += 1
        elif ch in '([{':
            depth -= 1
        elif depth == 0 and ch in '+-':
            # Check not scientific notation e+ / e- and not unary operator
            prev = s[:i].rstrip()
            if not prev:
                continue
            if prev[-1] in 'eE' and len(prev) >= 2 and (prev[-2].isdigit() or prev[-2] == '.'):
                continue
            if prev[-1] in '(,[+-*/?:':
                continue
            return prev, ch, s[i + 1 :].strip()
    return None


def _extract_float_literals(expr: str) -> List[float]:
    """Extract numeric literals WITHOUT corrupting `e`/`E` in scientific notation!"""
    s = CB_SCALAR_RE.sub(' ', expr)
    s = IN_ATTR_SCALAR_RE.sub(' ', s)
    # Remove C/Metal identifiers (which ALWAYS start with [A-Za-z_], never a digit or '.')
    # Because scientific notation `1.23e-07` starts with a digit/dot, lookbehind `(?<![0-9.])`
    # ensures `e` inside `1.23e-07` is NEVER matched as an identifier!
    masked = re.sub(r'(?<![0-9.])[A-Za-z_][A-Za-z0-9_]*', ' ', s)
    vals: List[float] = []
    for m in FLOAT_LIT_TOKEN_RE.finditer(masked):
        try:
            vals.append(float(m.group(1)))
        except ValueError:
            pass
    return vals


def _has_tiny_epsilon_or_huge_const(expr: str) -> bool:
    for v in _extract_float_literals(expr):
        if v == 0.0:
            continue
        av = abs(v)
        if av < 1e-4 or av > 1024.0:
            return True
    return False


def _all_consts_small(expr: str, limit: float = 64.0) -> bool:
    for v in _extract_float_literals(expr):
        if abs(v) > limit:
            return False
    return True


def _parse_call(expr: str, fn_names: Tuple[str, ...]) -> Optional[Tuple[str, List[str]]]:
    s = _strip_outer_parens(expr)
    for fn in fn_names:
        prefix = fn + '('
        if s.startswith(prefix):
            end = _find_matching_paren(s, len(fn))
            if end == len(s) - 1:
                args = _split_top_args(s[len(fn) + 1 : end])
                return fn, args
    return None


def _is_depth_or_int_tex_expr(expr: str, bad_tex_names: Set[str]) -> bool:
    if '.sample_compare(' in expr or '.gather(' in expr:
        return True
    if any(k in expr for k in ('depth2d', 'depthcube', 'dm_bs_d(')):
        return True
    for m in re.finditer(r'([A-Za-z_][A-Za-z0-9_]*)\s*\.\s*(?:sample|read)\s*\(', expr):
        if m.group(1) in bad_tex_names:
            return True
    return False


def _find_entry_body(lines: List[str]) -> Tuple[int, int]:
    """Locate the main shader body (`dm_body_main0` or `fragment`/`kernel` entry)."""
    def _brace_span(start_i: int) -> Tuple[int, int]:
        brace_open = -1
        for i in range(start_i, len(lines)):
            if '{' in _strip_comment(lines[i]):
                brace_open = i
                break
        if brace_open < 0:
            return 0, 0
        depth = 0
        for i in range(brace_open, len(lines)):
            code = _strip_comment(lines[i])
            for c in code:
                if c == '{':
                    depth += 1
                elif c == '}':
                    depth -= 1
                    if depth == 0:
                        return brace_open + 1, i
        return brace_open + 1, len(lines)

    for i, line in enumerate(lines):
        code = _strip_comment(line)
        if 'dm_body_main0(' in code and not code.rstrip().endswith(';'):
            s, e = _brace_span(i)
            if e > s:
                return s, e

    entry_sig = -1
    for i, line in enumerate(lines):
        if re.search(r'\b(?:fragment|kernel)\b', _strip_comment(line)):
            entry_sig = i
            break
    if entry_sig >= 0:
        s, e = _brace_span(entry_sig)
        if e - s >= 30:
            return s, e

    best = (0, 0)
    i = 0
    n = len(lines)
    while i < n:
        code = _strip_comment(lines[i])
        if re.match(r'^(?:static\s+inline|inline|static|fragment|kernel|\[\[)', code):
            if '(' in code and not code.rstrip().endswith(';'):
                s, e = _brace_span(i)
                if e - s > best[1] - best[0]:
                    best = (s, e)
                if e > i:
                    i = e + 1
                    continue
        i += 1
    if best[1] > best[0]:
        return best
    return 0, len(lines)


def _compute_loop_ranges(lines: List[str], body_start: int, body_end: int) -> List[Tuple[int, int]]:
    """Return (loop_header_line, loop_end_line) pairs for do/for/while loops inside entry body."""
    loops: List[Tuple[int, int]] = []
    i = body_start
    while i < body_end:
        code = _strip_comment(lines[i])
        if LOOP_START_RE.search(code) or DO_LOOP_RE.match(code.strip()):
            bopen = -1
            for j in range(i, min(i + 5, body_end)):
                if '{' in _strip_comment(lines[j]):
                    bopen = j
                    break
            if bopen >= 0:
                depth = 0
                bend = bopen
                for j in range(bopen, body_end):
                    c2 = _strip_comment(lines[j])
                    for ch in c2:
                        if ch == '{':
                            depth += 1
                        elif ch == '}':
                            depth -= 1
                            if depth == 0:
                                bend = j
                                break
                    if depth == 0:
                        break
                loops.append((i, bend))
        i += 1
    return loops


def _count_tex_calls(text: str) -> int:
    return len(SAMPLE_OR_READ_RE.findall(text))


def _is_pure_fp32_alu(expr: str, allow_cb: bool = True, allow_tex_comp: bool = True) -> bool:
    """Return True if expr is pure FP32 ALU safe for storage-only half provenance.

    SAFETY INVARIANT: `in.m_*` is NEVER allowed here!
    """
    s = _strip_outer_parens(expr)
    if not s:
        return False
    if allow_cb:
        s = CB_SCALAR_RE.sub(' _1 ', s)
    if allow_tex_comp:
        s = TEX_VEC_COMP_RE.sub(r' \1 ', s)
    s = s.replace('precise::', 'precise_')
    if any(tok in s for tok in (
        'as_type', 'dfdx', 'dfdy', 'fwidth', 'pow(',
        'log', 'exp', 'sin(', 'cos(', 'tan(', 'atan', 'acos', 'asin',
        'normalize', 'length', 'distance', 'cross(', 'dot(',
        '.sample(', '.read(', '.write(', '.gather(', 'sample_compare',
        'spvDescriptorSet', 'in.', 'out.', 'gl_', '[', ']', 'uint', 'int(',
        '?', '==', '!=', '<', '>', '&&', '||', '&', '|', '^', '~',
        '/',
    )):
        return False
    allowed_fns = {
        'fma', 'mix', 'saturate', 'clamp', 'abs', 'fabs',
        'min', 'max', 'precise_min', 'precise_max', 'precise_clamp',
        'rsqrt', 'sqrt', 'float', 'half',
    }
    for m in re.finditer(r'\b([A-Za-z_][A-Za-z0-9_]*)\s*\(', s):
        if m.group(1) not in allowed_fns:
            return False
    return True


def _is_native_half_alu(expr: str, tex_vec_vars: Set[str], bad_tex_vec_vars: Set[str]) -> bool:
    """Strict token-exact check for Phase C native-half island.

    SAFETY INVARIANT: Unconstrained runtime CB scalars (`fp_c*`) are NEVER cast
    directly to `half(fp_c*)` in native-half arithmetic (prevents FP16 overflow/precision
    loss on large uniform scales like `fp_c6[76].w`). Only proven bounded/narrowed
    vars, valid `tex_vec.comp`, and small compile-time float literals (`<= 64`) may enter!
    """
    s = _strip_outer_parens(expr)
    if not s:
        return False
    for m in TEX_VEC_COMP_RE.finditer(s):
        tv = m.group(1)
        if tv not in tex_vec_vars or tv in bad_tex_vec_vars:
            return False
    s = TEX_VEC_COMP_RE.sub(' 1.0 ', s)
    s = s.replace('precise::', 'precise_')
    allowed_fns = {
        'fma', 'mix', 'saturate', 'clamp', 'abs', 'fabs',
        'min', 'max', 'precise_min', 'precise_max', 'precise_clamp',
    }
    for m in re.finditer(r'\b([A-Za-z_][A-Za-z0-9_]*)\s*\(', s):
        if m.group(1) not in allowed_fns:
            return False
    # Strip allowed function names
    s = re.sub(r'\b(?:fma|mix|saturate|clamp|abs|fabs|min|max|precise_min|precise_max|precise_clamp)\s*\(', '(', s)
    # Strip _N[_rm] identifiers
    s = IDENT_RE.sub(' 1.0 ', s)
    # Strip float literals
    s = FLOAT_LIT_TOKEN_RE.sub(' ', s)
    # Only whitespace, parens, commas, and +, -, * may remain!
    if re.search(r'[^0-9\s()+\-*,]', s):
        return False
    return True


def _is_bounded_expr(expr: str) -> Optional[float]:
    """If expr is saturate(...) or clamp/precise::clamp with |lo|,|hi|<=64, return bound."""
    c = _parse_call(expr, ('saturate',))
    if c is not None and len(c[1]) == 1:
        return 1.0
    c = _parse_call(expr, ('clamp', 'precise::clamp'))
    if c is not None and len(c[1]) == 3:
        try:
            lo = float(c[1][1].strip().rstrip('fF'))
            hi = float(c[1][2].strip().rstrip('fF'))
            if abs(lo) <= 64.0 and abs(hi) <= 64.0:
                return max(abs(lo), abs(hi))
        except ValueError:
            pass
    return None


def _is_simple_copy(expr: str) -> Optional[str]:
    s = _strip_outer_parens(expr)
    m = re.fullmatch(r'_\d+(?:_rm\d*)?', s)
    return m.group(0) if m else None


def _is_zero_or_small_lit(expr: str, limit: float = 64.0) -> bool:
    s = _strip_outer_parens(expr).rstrip('fF')
    try:
        v = float(s)
        return math.isfinite(v) and abs(v) <= limit
    except ValueError:
        return False


def _replace_ident(expr: str, replacements: Dict[str, str]) -> str:
    if not replacements:
        return expr
    def _sub(m: re.Match) -> str:
        name = m.group(1)
        return replacements.get(name, name)
    return IDENT_RE.sub(_sub, expr)


# ---------------------------------------------------------------------------
# Phase D1-D6: General Metal-native cleanups & phantom loop-phi pruning
# ---------------------------------------------------------------------------
def _fold_clamp01_to_saturate(src: str) -> Tuple[str, int]:
    """Balanced-paren replacement of `(precise::)?clamp(x, 0.0, 1.0)` -> `saturate(x)`."""
    pat = re.compile(r'\b(?:precise::)?clamp\s*\(')
    out: List[str] = []
    pos = 0
    count = 0
    while True:
        m = pat.search(src, pos)
        if not m:
            out.append(src[pos:])
            break
        open_p = m.end() - 1
        close_p = _find_matching_paren(src, open_p)
        if close_p < 0:
            out.append(src[pos:])
            break
        args = _split_top_args(src[open_p + 1 : close_p])
        if (
            len(args) == 3
            and re.fullmatch(r'0\.0f?', args[1].strip())
            and re.fullmatch(r'1\.0f?', args[2].strip())
        ):
            out.append(src[pos : m.start()])
            out.append(f'saturate({args[0].strip()})')
            pos = close_p + 1
            count += 1
        else:
            out.append(src[pos : m.end()])
            pos = m.end()
    return ''.join(out), count


def _prune_guarded_join_phis_fast(src: str) -> Tuple[str, int]:
    """Fast-capped R10/R10-ext sound dead-cycle & guarded-join phantom loop-top phi pruner."""
    lines = src.splitlines()
    body_s, body_e = _find_entry_body(lines)
    if body_e <= body_s:
        return src, 0
    # Adjust body_s back to opening brace line for _match_block_end consistency
    if body_s > 0:
        body_s -= 1

    def _r10_iter_writes(line: str):
        for m in _R10_VAR_WRITE_RE.finditer(line):
            v = m.group(1) or m.group(2) or m.group(3) or m.group(4)
            if v is not None:
                yield v

    def _find_block_open(start: int, limit: int) -> Optional[int]:
        if '{' in lines[start]:
            return start
        nxt = start + 1
        while nxt < limit and not lines[nxt].strip():
            nxt += 1
        if nxt < limit and lines[nxt].strip().startswith('{'):
            return nxt
        return None

    def _match_block_end(start: int, limit: int) -> int:
        d = 0
        opened = False
        for j in range(start, limit + 1):
            if '{' in lines[j]:
                d += lines[j].count('{')
                opened = True
            if '}' in lines[j]:
                d -= lines[j].count('}')
            if opened and d == 0:
                return j
        return limit

    def _enclosing_block(k: int, ls: int, le: int) -> Optional[Tuple[int, int]]:
        dep = 0
        bs = k
        for b in range(k - 1, ls, -1):
            dep += lines[b].count('}') - lines[b].count('{')
            if dep < 0:
                bs = b
                break
        if bs <= ls:
            return None
        return (bs, _match_block_end(bs, le))

    def _build_interval_map(lo: int, hi: int, intervals_by_tag: dict) -> dict:
        events_add = defaultdict(list)
        events_rem = defaultdict(list)
        for tag, ranges in intervals_by_tag.items():
            for rlo, rhi in ranges:
                a = max(rlo, lo)
                b = min(rhi, hi)
                if a <= b:
                    events_add[a].append(tag)
                    events_rem[b + 1].append(tag)
        if not events_add:
            return {}
        counts: dict = {}
        out: dict = {}
        cur_fs = frozenset()
        for k in range(lo, hi + 1):
            dirty = False
            rems = events_rem.get(k)
            if rems:
                for tag in rems:
                    nv = counts[tag] - 1
                    if nv == 0:
                        del counts[tag]
                    else:
                        counts[tag] = nv
                dirty = True
            adds = events_add.get(k)
            if adds:
                for tag in adds:
                    counts[tag] = counts.get(tag, 0) + 1
                dirty = True
            if dirty:
                cur_fs = frozenset(counts.keys())
            if cur_fs:
                out[k] = cur_fs
        return out

    total_broken = 0
    do_starts = [
        i for i in range(body_s + 1, body_e) if re.match(r"^\s*do\s*(?:\{\s*)?$", lines[i])
    ]

    for ls in do_starts:
        le = _match_block_end(ls, body_e)
        if le <= ls + 5:
            continue

        pairs: List[Tuple[str, str, str, int]] = []
        first_line = ls + 1 if '{' in lines[ls] else ls + 2
        for k in range(first_line, min(first_line + 120, le)):
            m = _R10_PHI_COPY_RE.match(lines[k])
            if m:
                pairs.append((m.group(3), m.group(2), m.group(1), k))
            elif pairs:
                break
        if len(pairs) < 2:
            continue

        post_loop_vars: Set[str] = set()
        for k in range(le + 1, body_e + 1):
            post_loop_vars |= set(_R10_VAR_RE.findall(lines[k]))
        for ols in do_starts:
            if ols < ls:
                ole = _match_block_end(ols, body_e)
                if ole > le:
                    for k in range(ols + 1, ls):
                        post_loop_vars |= set(_R10_VAR_RE.findall(lines[k]))

        # Fast-path: run 4-bit AST guarded-join analysis on loops <= 3500 lines
        # (dead-cycle pruning runs on ALL loops of any size in O(L)).
        enable_guarded = (le - ls) <= 3500

        guard_consumers = defaultdict(list)
        if enable_guarded:
            for k in range(ls + 1, le):
                m = _R10_IF_GUARD_RE.match(lines[k])
                if m:
                    bopen = _find_block_open(k, le)
                    if bopen is None:
                        continue
                    pol = m.group(1) is None
                    gvar = m.group(2)
                    bend = _match_block_end(bopen, le)
                    nxt = bend + 1
                    while nxt < le and not lines[nxt].strip():
                        nxt += 1
                    if nxt < le and lines[nxt].strip().startswith('else'):
                        continue
                    guard_consumers[(gvar, pol)].append((k, bend))

        var_writes = defaultdict(list)
        bool_assigns = defaultdict(list)
        int_lit_assigns = defaultdict(list)
        ssa_defs = defaultdict(list)
        ssa_def_lines = defaultdict(list)

        if enable_guarded:
            for k in range(ls + 1, le + 1):
                lk = lines[k]
                if '=' in lk:
                    mb = _R10_BOOL_ASSIGN_RE.match(lk)
                    if mb:
                        bool_assigns[(mb.group(1), mb.group(2))].append(k)
                    else:
                        mi = _R10_INT_LIT_ASSIGN_RE.match(lk)
                        if mi:
                            int_lit_assigns[mi.group(1)].append((k, int(mi.group(2), 0)))
                        else:
                            mn = _R10_BOOL_NEG_RE.match(lk)
                            if mn:
                                ssa_defs[mn.group(1)].append((k, 'bool_neg', mn.group(2), 0))
                                ssa_def_lines[mn.group(1)].append(k)
                            else:
                                mc = _R10_BOOL_COPY_RE.match(lk)
                                if mc:
                                    ssa_defs[mc.group(1)].append((k, 'bool_copy', mc.group(2), 0))
                                    ssa_def_lines[mc.group(1)].append(k)
                                else:
                                    mz = _R10_ZERO_CMP_RE.match(lk)
                                    if mz:
                                        kind = 'zcmp_ne' if mz.group(3) == '!=' else 'zcmp_eq'
                                        ssa_defs[mz.group(1)].append((k, kind, mz.group(2), 0))
                                        ssa_def_lines[mz.group(1)].append(k)
                                    else:
                                        mbl = _R10_BITMASK_L_RE.match(lk)
                                        if mbl:
                                            ssa_defs[mbl.group(1)].append((k, 'bitmask', mbl.group(2), int(mbl.group(3), 0)))
                                            ssa_def_lines[mbl.group(1)].append(k)
                                        else:
                                            mbr = _R10_BITMASK_R_RE.match(lk)
                                            if mbr:
                                                ssa_defs[mbr.group(1)].append((k, 'bitmask', mbr.group(3), int(mbr.group(2), 0)))
                                                ssa_def_lines[mbr.group(1)].append(k)
                                            else:
                                                mic = _R10_INT_COPY_RE.match(lk)
                                                if mic:
                                                    ssa_defs[mic.group(1)].append((k, 'int_copy', mic.group(2), 0))
                                                    ssa_def_lines[mic.group(1)].append(k)
                if '=' in lk or '++' in lk or '--' in lk or '&' in lk:
                    for wv in _r10_iter_writes(lk):
                        var_writes[wv].append(k)

        def _written_in(var: str, lo: int, hi: int) -> bool:
            ws = var_writes.get(var)
            if not ws or lo >= hi:
                return False
            idx_w = bisect_left(ws, lo)
            return idx_w < len(ws) and ws[idx_w] < hi

        def _latest_def_before(var: str, before_line: int):
            dlines = ssa_def_lines.get(var)
            if not dlines:
                return None
            pos = bisect_left(dlines, before_line) - 1
            return None if pos < 0 else ssa_defs[var][pos]

        def _skip_else_siblings(block_end: int, limit: int) -> int:
            cur = block_end
            while cur < limit:
                nxt = cur + 1
                while nxt < limit and not lines[nxt].strip():
                    nxt += 1
                if nxt < limit and re.match(r"^else\b", lines[nxt].strip()):
                    eopen = _find_block_open(nxt, limit)
                    if eopen is None:
                        return limit
                    cur = _match_block_end(eopen, limit)
                else:
                    break
            return cur

        def _may_be_written_after(var: str, assign_line: int, read_line: int) -> bool:
            ws = var_writes.get(var)
            if not ws or assign_line + 1 >= read_line:
                return False
            i0 = bisect_left(ws, assign_line + 1)
            if i0 >= len(ws) or ws[i0] >= read_line:
                return False
            enc = _enclosing_block(assign_line, ls, le)
            if enc is None:
                return True
            _, cur_be = enc
            if _written_in(var, assign_line + 1, min(cur_be, read_line)):
                return True
            while cur_be < read_line:
                pos = _skip_else_siblings(cur_be, read_line) + 1
                if pos >= read_line:
                    return False
                outer_enc = _enclosing_block(pos, ls, le)
                if outer_enc is None:
                    return _written_in(var, pos, read_line)
                _, outer_be = outer_enc
                if _written_in(var, pos, min(outer_be, read_line)):
                    return True
                cur_be = outer_be
            return False

        def _record_skip_for_assign(skip_map, gp, assign_line: int, var: str, read_line: int) -> bool:
            if assign_line >= read_line:
                return False
            enc = _enclosing_block(assign_line, ls, le)
            if enc is None:
                return False
            bs, be = enc
            hdr = lines[bs].strip()
            if hdr == '{' and bs - 1 > ls:
                prev = bs - 1
                while prev > ls and not lines[prev].strip():
                    prev -= 1
                hdr = lines[prev].strip()
            if re.match(r"^(?:switch|for|while|do)\b", hdr):
                return False
            if be >= read_line or _may_be_written_after(var, assign_line, read_line):
                return False
            skip_map[gp].append((bs, be))
            return True

        skip_ranges = defaultdict(list)
        guard_flags = defaultdict(list)
        loop_open_line = ls if '{' in lines[ls] else ls + 1
        top_depth_at: Dict[int, int] = {}

        if enable_guarded:
            _dp = 0
            for k in range(loop_open_line, le + 1):
                top_depth_at[k] = _dp
                _dp += lines[k].count('{') - lines[k].count('}')

            for (gvar, pol), cons_list in guard_consumers.items():
                first_cons = min(c[0] for c in cons_list)
                last_cons_end = max(c[1] for c in cons_list)
                if len(cons_list) > 1 and _written_in(gvar, first_cons, last_cons_end):
                    continue
                guard_flags[(gvar, pol)].append(('bool', gvar, pol, first_cons))
                skip_val = 'false' if pol else 'true'
                for k in bool_assigns.get((gvar, skip_val), ()):
                    if k >= first_cons:
                        break
                    _record_skip_for_assign(skip_ranges, (gvar, pol), k, gvar, first_cons)

            for (g2, pol2), cons2 in guard_consumers.items():
                skip_val2 = 'false' if pol2 else 'true'
                g2_skips = bool_assigns.get((g2, skip_val2))
                if not g2_skips:
                    continue
                first_cons2 = min(c[0] for c in cons2)
                last_cons_end2 = max(c[1] for c in cons2)
                if len(cons2) > 1 and _written_in(g2, first_cons2, last_cons_end2):
                    continue
                for (g1, pol1), cons1 in guard_consumers.items():
                    if g1 == g2:
                        continue
                    set_val1 = 'true' if pol1 else 'false'
                    g1_sets = bool_assigns.get((g1, set_val1))
                    if not g1_sets:
                        continue
                    for cs1, ce1 in cons1:
                        if ce1 >= first_cons2:
                            continue
                        i0 = bisect_left(g2_skips, cs1 + 1)
                        if i0 >= len(g2_skips) or g2_skips[i0] >= ce1:
                            continue
                        if _written_in(g2, ce1 + 1, first_cons2):
                            continue
                        bdepth = lines[cs1].count('{') - lines[cs1].count('}') if '{' in lines[cs1] else 0
                        opened = '{' in lines[cs1]
                        g2_skip_set = set(g2_skips[i0:])
                        found_top = False
                        for k in range(cs1 + 1, ce1):
                            if not opened:
                                if '{' in lines[k]:
                                    bdepth = lines[k].count('{') - lines[k].count('}')
                                    opened = True
                                continue
                            if bdepth == 1 and k in g2_skip_set:
                                found_top = True
                                break
                            bdepth += lines[k].count('{') - lines[k].count('}')
                        if found_top:
                            for k in g1_sets:
                                if k >= cs1:
                                    break
                                _record_skip_for_assign(skip_ranges, (g2, pol2), k, g1, cs1)

            for (gvar, pol), cons_list in guard_consumers.items():
                first_cons = min(c[0] for c in cons_list)
                last_cons_end = max(c[1] for c in cons_list)
                if len(cons_list) > 1 and _written_in(gvar, first_cons, last_cons_end):
                    continue
                want_skip_bool = not pol
                worklist = [('bool', gvar, want_skip_bool, first_cons, -1)]
                seen_states = set()
                steps = 0
                while worklist and steps < 64:
                    steps += 1
                    st_item = worklist.pop()
                    if st_item in seen_states:
                        continue
                    seen_states.add(st_item)
                    if st_item[0] == 'bool':
                        _, v, want_b, rl, top_dl = st_item
                        if v != gvar and top_dl >= 0:
                            if not (len(cons_list) > 1 and _written_in(v, first_cons, last_cons_end)):
                                guard_flags[(gvar, pol)].append(('bool', v, not want_b, top_dl))
                        d = _latest_def_before(v, rl)
                        if d is None:
                            continue
                        dl, kind, src_v, _ = d
                        if _written_in(v, dl + 1, rl):
                            continue
                        next_top_dl = top_dl
                        if v == gvar:
                            next_top_dl = dl if (top_depth_at.get(dl, -1) == 1 and not _written_in(gvar, dl + 1, last_cons_end)) else -1
                        elif top_dl >= 0 and (top_depth_at.get(dl, -1) != 1 or _written_in(v, dl + 1, first_cons)):
                            next_top_dl = -1
                        if kind == 'bool_neg':
                            worklist.append(('bool', src_v, not want_b, dl, next_top_dl))
                        elif kind == 'bool_copy':
                            worklist.append(('bool', src_v, want_b, dl, next_top_dl))
                        elif kind == 'zcmp_ne':
                            worklist.append(('int_mask', src_v, _ALL_ONES_MASK, not want_b, dl, next_top_dl))
                        elif kind == 'zcmp_eq':
                            worklist.append(('int_mask', src_v, _ALL_ONES_MASK, want_b, dl, next_top_dl))
                    else:
                        _, v, mask, want_zero, rl, top_dl = st_item
                        if top_dl >= 0:
                            if not (len(cons_list) > 1 and _written_in(v, first_cons, last_cons_end)):
                                guard_flags[(gvar, pol)].append(('int', v, mask, want_zero, top_dl))
                        lits = int_lit_assigns.get(v)
                        if lits:
                            for al, lit_val in lits:
                                if al >= rl:
                                    break
                                if ((lit_val & mask) == 0) == want_zero:
                                    _record_skip_for_assign(skip_ranges, (gvar, pol), al, v, rl)
                        d = _latest_def_before(v, rl)
                        if d is None:
                            continue
                        dl, kind, src_v, arg = d
                        if _written_in(v, dl + 1, rl):
                            continue
                        next_top_dl = -1 if (top_dl >= 0 and top_depth_at.get(dl, -1) != 1) else top_dl
                        if kind == 'int_copy':
                            worklist.append(('int_mask', src_v, mask, want_zero, dl, next_top_dl))
                        elif kind == 'bitmask':
                            worklist.append(('int_mask', src_v, mask & arg, want_zero, dl, next_top_dl))

            for gp in list(skip_ranges.keys()):
                skip_ranges[gp] = sorted(set(skip_ranges[gp]))
            for gp in list(guard_flags.keys()):
                filtered = []
                seen_f = set()
                for fs in guard_flags[gp]:
                    if fs in seen_f:
                        continue
                    seen_f.add(fs)
                    if fs[0] == 'int':
                        if int_lit_assigns.get(fs[1]):
                            filtered.append(fs)
                    else:
                        if bool_assigns.get((fs[1], 'true')) or bool_assigns.get((fs[1], 'false')):
                            filtered.append(fs)
                guard_flags[gp] = filtered

        def _parse_block_nodes(lo: int, hi: int) -> Tuple[list, bool]:
            nodes = []
            i = lo
            while i < hi:
                st_s = lines[i].strip()
                if not st_s or st_s in ('{', '}') or st_s.startswith('//'):
                    i += 1
                    continue
                if re.match(r"^if\s*\(", st_s):
                    if_start = i
                    branches = []
                    has_else = False
                    while True:
                        bopen = _find_block_open(i, hi)
                        if bopen is None:
                            return nodes, False
                        bend = _match_block_end(bopen, hi - 1)
                        if bend >= hi:
                            return nodes, False
                        sub_nodes, ok = _parse_block_nodes(bopen + 1, bend)
                        if not ok:
                            return nodes, False
                        branches.append(sub_nodes)
                        nxt = bend + 1
                        while nxt < hi and not lines[nxt].strip():
                            nxt += 1
                        if nxt < hi and re.match(r"^else\s+if\s*\(", lines[nxt].strip()):
                            i = nxt
                            continue
                        if nxt < hi and re.match(r"^else\b", lines[nxt].strip()):
                            has_else = True
                            eopen = _find_block_open(nxt, hi)
                            if eopen is None:
                                return nodes, False
                            eend = _match_block_end(eopen, hi - 1)
                            if eend >= hi:
                                return nodes, False
                            sub_nodes, ok = _parse_block_nodes(eopen + 1, eend)
                            if not ok:
                                return nodes, False
                            branches.append(sub_nodes)
                            i = eend + 1
                            break
                        i = nxt
                        break
                    nodes.append(('if', if_start, i - 1, branches, has_else))
                    continue
                if re.match(r"^(?:for|while|do|switch)\b", st_s):
                    bopen = _find_block_open(i, hi)
                    if bopen is None:
                        return nodes, False
                    bend = _match_block_end(bopen, hi - 1)
                    if bend >= hi:
                        return nodes, False
                    nodes.append(('opaque_range', i, bend + 1))
                    i = bend + 1
                    continue
                nodes.append(('stmt', i))
                i += 1
            return nodes, True

        loop_nodes, loop_ast_ok = _parse_block_nodes(loop_open_line + 1, le) if enable_guarded else ([], False)
        line_stripped = {k: lines[k].strip() for k in range(loop_open_line + 1, le)} if enable_guarded else {}
        escape_lines = {k for k, st_s in line_stripped.items() if _R10_ESCAPE_STMT_RE.match(st_s)}
        clobber_target: Dict[int, str] = {}
        for k, st_s in line_stripped.items():
            if '=' in st_s:
                m = _R10_DECL_ASSIGN_RE.match(st_s)
                if m and not re.search(rf"\b{m.group(1)}\b", m.group(2)):
                    clobber_target[k] = m.group(1)

        flag_action_cache: dict = {}

        def _get_flag_actions(fs: tuple) -> Dict[int, int]:
            cached = flag_action_cache.get(fs)
            if cached is not None:
                return cached
            fvar = fs[1]
            acts: Dict[int, int] = {}
            ws = var_writes.get(fvar)
            if ws:
                if fs[0] == 'bool':
                    for k in ws:
                        mb = _R10_BOOL_ASSIGN_RE.match(lines[k])
                        if mb and mb.group(1) == fvar:
                            acts[k] = 2 if (mb.group(2) == 'true') == fs[2] else 1
                        else:
                            acts[k] = 3
                else:
                    mask, want_zero = fs[2], fs[3]
                    for k in ws:
                        mi = _R10_INT_LIT_ASSIGN_RE.match(lines[k])
                        if mi and mi.group(1) == fvar:
                            is_nz = (int(mi.group(2), 0) & mask) != 0
                            acts[k] = 2 if is_nz == want_zero else 1
                        else:
                            acts[k] = 3
            flag_action_cache[fs] = acts
            return acts

        def _eval_nodes(nodes, s: int, fs: tuple, flag_acts, jvar: str, kl: int, limit_line: int, memo: dict) -> int:
            mk = (id(nodes), s)
            mv = memo.get(mk)
            if mv is not None:
                return mv
            for nd in nodes:
                if s == 0:
                    memo[mk] = 0
                    return 0
                kind = nd[0]
                if kind == 'stmt':
                    k = nd[1]
                    if k <= kl:
                        continue
                    if k >= limit_line:
                        break
                    if k in escape_lines:
                        memo[mk] = 0b1111
                        return 0b1111
                    if clobber_target.get(k) == jvar:
                        s = (s & 0b0011) | ((s >> 2) & 0b0011)
                    act = flag_acts.get(k, 0)
                    if act == 1:
                        s = (s & 0b0101) | ((s >> 1) & 0b0101)
                    elif act == 2:
                        s = (s & 0b1010) | ((s << 1) & 0b1010)
                    elif act == 3:
                        s = s | ((s & 0b0101) << 1) | ((s & 0b1010) >> 1)
                elif kind == 'opaque_range':
                    rlo, rhi = nd[1], nd[2]
                    if rhi <= kl:
                        continue
                    if rlo >= limit_line:
                        break
                    if _written_in(fs[1], max(rlo, kl + 1), min(rhi, limit_line)):
                        s = s | ((s & 0b0101) << 1) | ((s & 0b1010) >> 1)
                else:
                    _, first_k, last_k, branches, has_else = nd
                    if last_k <= kl:
                        continue
                    if first_k >= limit_line:
                        break
                    out_s = 0 if has_else else s
                    for bnodes in branches:
                        out_s |= _eval_nodes(bnodes, s, fs, flag_acts, jvar, kl, limit_line, memo)
                    s = out_s
            memo[mk] = s
            return s

        guarded_init_cache: dict = {}

        def _guarded_init_skips(kl: int, jvar: str):
            key = (kl, jvar)
            cached = guarded_init_cache.get(key)
            if cached is not None:
                return cached
            res = set()
            if loop_ast_ok and top_depth_at.get(kl, -1) == 1:
                for gp, flags in guard_flags.items():
                    if not flags:
                        continue
                    cons_list = guard_consumers.get(gp)
                    if not cons_list:
                        continue
                    first_cons = min(c[0] for c in cons_list)
                    last_cons = max(c[0] for c in cons_list)
                    last_cons_end = max(c[1] for c in cons_list)
                    if kl >= first_cons:
                        continue
                    for fs in flags:
                        flag_dl = fs[-1]
                        fs_core = fs[:-1]
                        if kl >= flag_dl:
                            continue
                        if _written_in(gp[0], flag_dl + 1, last_cons):
                            continue
                        if len(cons_list) > 1 and _written_in(gp[0], first_cons, last_cons_end):
                            continue
                        out_s = _eval_nodes(loop_nodes, 0b1100, fs_core, _get_flag_actions(fs_core), jvar, kl, flag_dl, {})
                        if (out_s & 0b1000) == 0:
                            res.add(gp)
                            break
            fres = frozenset(res)
            guarded_init_cache[key] = fres
            return fres

        line_skips = _build_interval_map(ls + 1, le, skip_ranges) if enable_guarded else {}
        line_in_cons = _build_interval_map(ls + 1, le, guard_consumers) if enable_guarded else {}

        pure_copy_at: Dict[int, Tuple[str, str]] = {}
        for k in range(ls + 1, le + 1):
            mp = _R10_PURE_COPY_RE.match(lines[k].strip())
            if mp:
                pure_copy_at[k] = (mp.group(1), mp.group(2))

        active_pairs = list(pairs)
        real_reads = defaultdict(list)
        for k in range(ls + 1, le + 1):
            if k in pure_copy_at:
                continue
            st_line = lines[k].strip()
            m = _R10_DECL_ASSIGN_RE.match(st_line)
            if m:
                rvs = set(_R10_VAR_RE.findall(m.group(2)))
            elif _R10_DECL_ONLY_RE.match(st_line):
                rvs = set()
            else:
                rvs = set(_R10_VAR_RE.findall(st_line))
            for rv in rvs:
                real_reads[rv].append(k)

        typed_decls_in_loop: Set[str] = set()
        for k in range(ls + 1, le + 1):
            mt_l = _R10_TYPED_DEF_RE.match(lines[k].strip())
            if mt_l:
                typed_decls_in_loop.add(mt_l.group(1))

        loop_broken = 0
        for _ in range(32):
            phi_to_copy = {phi: (copy, idx) for phi, copy, _typ, idx in active_pairs}
            copy_edges = defaultdict(list)
            rev_copy_edges = defaultdict(list)
            for kl, (dst, src_v) in pure_copy_at.items():
                copy_edges[src_v].append((kl, dst))
                rev_copy_edges[dst].append(src_v)

            live: Set[str] = set(post_loop_vars)
            for rv, rlines in real_reads.items():
                if rlines:
                    live.add(rv)
            wl_live = list(live)
            while wl_live:
                cur = wl_live.pop()
                for prev in rev_copy_edges.get(cur, ()):
                    if prev not in live:
                        live.add(prev)
                        wl_live.append(prev)

            def is_phantom_copy(phi: str, copy: str, idx: int) -> Optional[str]:
                if phi in post_loop_vars or copy in post_loop_vars:
                    return None
                if real_reads.get(phi):
                    return None
                if any(k != idx for k, _ in copy_edges.get(phi, ())):
                    return None
                if copy not in live:
                    return 'dead_cycle'
                if not enable_guarded:
                    return None
                visited = set()
                q = [(copy, frozenset())]
                while q:
                    if len(visited) > 256:
                        return None
                    u, sg = q.pop()
                    if (u, sg) in visited:
                        continue
                    visited.add((u, sg))
                    if u in post_loop_vars:
                        return None
                    for rl in real_reads.get(u, ()):
                        if rl > idx:
                            in_c = line_in_cons.get(rl, frozenset())
                            if not (sg & in_c):
                                return None
                        else:
                            return None
                    for kl, dst in copy_edges.get(u, ()):
                        if kl > idx:
                            in_c = line_in_cons.get(kl, frozenset())
                            if sg & in_c:
                                continue
                        new_sg = sg | line_skips.get(kl, frozenset())
                        if kl > idx and top_depth_at.get(kl, -1) == 1:
                            new_sg = new_sg | _guarded_init_skips(kl, dst)
                        if dst in phi_to_copy:
                            next_copy, next_idx = phi_to_copy[dst]
                            if real_reads.get(dst) or any(ek != next_idx for ek, _ in copy_edges.get(dst, ())):
                                return None
                            if dst in post_loop_vars:
                                return None
                            q.append((next_copy, frozenset()))
                        else:
                            q.append((dst, new_sg if dst in typed_decls_in_loop else frozenset()))
                return 'guarded_join'

            newly_broken = []
            remaining = []
            for p in active_pairs:
                phi, copy, typ, idx = p
                reason = is_phantom_copy(phi, copy, idx)
                if reason is not None:
                    newly_broken.append((p, reason))
                else:
                    remaining.append(p)
            if not newly_broken:
                break
            for (phi, copy, typ, idx), reason in newly_broken:
                zero = '0.0' if typ == 'float' else ('0.0h' if typ == 'half' else ('false' if typ == 'bool' else '0'))
                indent = re.match(r"^(\s*)", lines[idx]).group(1)
                lines[idx] = f"{indent}{typ} {copy} = {zero}; // R10 {reason} phi broken (was {phi})"
                pure_copy_at.pop(idx, None)
                loop_broken += 1
            active_pairs = remaining

        total_broken += loop_broken

    if not total_broken:
        return src, 0
    return '\n'.join(lines) + ('\n' if src.endswith('\n') else ''), total_broken


def _apply_phase_d_cleanups(src: str, st: Stats) -> str:
    """Phase D: general Metal-native algebraic & loop-pressure cleanups on loop shaders."""
    # D1. NVN/SM86 FMNMX signed-zero min/max bit-twiddling blocks -> precise::min/max
    #     (Run BEFORE saturate folding so `0.0 + _5111` -> `precise::clamp` stays intact)
    def _occ(v: str, text: str) -> int:
        return len(re.findall(rf'\b{re.escape(v)}\b', text))

    def _fmnmx6_repl(m: re.Match) -> str:
        ind, v_or, _, _, v_sh, v_z, v_and, v_m, call_expr, out_ty, v_out = m.groups()
        # Verify internal temps appear ONLY inside this 6-line block
        blk = m.group(0)
        for tv in (v_or, v_sh, v_z, v_and, v_m):
            if _occ(tv, src) != _occ(tv, blk):
                return blk
        st.fmnmx_folded += 1
        if out_ty == 'float':
            return f'{ind}float {v_out} = {call_expr};\n'
        return f'{ind}int {v_out} = as_type<int>({call_expr});\n'

    src = FMNMX_BIN_6LINE_RE.sub(_fmnmx6_repl, src)

    def _fmnmx5_repl(m: re.Match) -> str:
        ind, v_or, _, _, v_sh, v_z, v_m, call_expr, out_ty, v_out = m.groups()
        blk = m.group(0)
        for tv in (v_or, v_sh, v_z, v_m):
            if _occ(tv, src) != _occ(tv, blk):
                return blk
        st.fmnmx_folded += 1
        if out_ty == 'float':
            return f'{ind}float {v_out} = {call_expr};\n'
        return f'{ind}int {v_out} = as_type<int>({call_expr});\n'

    src = FMNMX_MIN_5LINE_RE.sub(_fmnmx5_repl, src)

    def _fmnmx4_repl(m: re.Match) -> str:
        ind, v_sh, _, v_z, v_m, call_expr, out_ty, v_out = m.groups()
        blk = m.group(0)
        for tv in (v_sh, v_z, v_m):
            if _occ(tv, src) != _occ(tv, blk):
                return blk
        st.fmnmx_folded += 1
        if out_ty == 'float':
            return f'{ind}float {v_out} = {call_expr};\n'
        return f'{ind}int {v_out} = as_type<int>({call_expr});\n'

    src = FMNMX_UNARY_4LINE_A_RE.sub(_fmnmx4_repl, src)
    src = FMNMX_UNARY_4LINE_B_RE.sub(_fmnmx4_repl, src)

    # D2. (precise::)?clamp(x, 0.0, 1.0) -> saturate(x)
    src, n_sat = _fold_clamp01_to_saturate(src)
    st.saturate_folded = n_sat

    # D3. 3-line software FTZ denorm-flush guard stripping
    def _ftz_repl(m: re.Match) -> str:
        indent, va, vx, vb, vc = m.group(1), m.group(2), m.group(3), m.group(4), m.group(5)
        if _occ(va, src) != 2 or _occ(vb, src) != 2:
            return m.group(0)
        st.ftz_stripped += 1
        return f'{indent}float {vc} = {vx};\n'

    src = FTZ_3LINE_RE.sub(_ftz_repl, src)

    # D4. Sound dead-cycle & guarded-join phantom loop-top phi pruning
    src, n_r10 = _prune_guarded_join_phis_fast(src)
    st.phantom_phis_broken = n_r10

    # D5. Pre-loop trivial single-statement `if (cond) { _X = _Y; }` -> `_X = (cond) ? (_Y) : _X;`
    lines = src.splitlines()
    body_start, body_end = _find_entry_body(lines)
    loops = _compute_loop_ranges(lines, body_start, body_end)
    if loops:
        first_loop = min(l0 for l0, _ in loops)
        outer_loop_end = max(l1 for _, l1 in loops)
        new_pre: List[str] = []
        i = body_start
        while i < first_loop:
            if i + 3 < first_loop:
                m_if = re.match(r'^([ \t]+)if \((!?_\d+)\)\s*$', lines[i])
                if m_if and lines[i + 1].strip() == '{' and lines[i + 3].strip() == '}':
                    # Ensure NOT followed by `else`!
                    nxt = i + 4
                    while nxt < first_loop and not lines[nxt].strip():
                        nxt += 1
                    has_else = nxt < first_loop and lines[nxt].lstrip().startswith('else')
                    m_as = re.match(r'^[ \t]+(_\d+) = ([^;{}\n]+);\s*$', lines[i + 2])
                    if not has_else and m_as:
                        ind, cond = m_if.group(1), m_if.group(2)
                        lhs, rhs_s = m_as.group(1), m_as.group(2).strip()
                        if not any(tok in rhs_s for tok in ('(', '[', '->', 'spvDescriptorSet', 'dm_', '.')):
                            new_pre.append(f'{ind}{lhs} = ({cond}) ? ({rhs_s}) : {lhs};')
                            st.pre_ifs_folded += 1
                            i += 4
                            continue
            new_pre.append(lines[i])
            i += 1
        lines = lines[:body_start] + new_pre + lines[first_loop:]

        # D6. Pre-loop complementary-guard dead pre-init pruning
        body_start, body_end = _find_entry_body(lines)
        loops = _compute_loop_ranges(lines, body_start, body_end)
        first_loop = min(l0 for l0, _ in loops)
        outer_loop_end = max(l1 for _, l1 in loops)

        lines = _prune_complementary_dead_pre_inits(lines, body_start, first_loop, st)

        # D7. Zero-cost bit-exact post-loop single-def sinking
        lines = _sink_zero_cost_post_loop_defs(lines, body_start, first_loop, outer_loop_end, body_end, st)

        src = '\n'.join(lines) + ('\n' if src.endswith('\n') else '')

    return src


def _prune_complementary_dead_pre_inits(
    lines: List[str], body_start: int, first_loop: int, st: Stats
) -> List[str]:
    """Prune dead pre-loop float initializations killed along complementary `C` / `!C` guards."""
    # Map bool negations `bool _nb = !_b;` -> `_nb: (_b, False)`, `_b: (_b, True)`
    bool_canon: Dict[str, Tuple[str, bool]] = {}
    bool_writes: Dict[str, List[int]] = defaultdict(list)
    var_occ_lines: Dict[str, List[int]] = defaultdict(list)
    top_depth: Dict[int, int] = {}
    dp = 0
    for i in range(body_start, first_loop):
        top_depth[i] = dp
        code = _strip_comment(lines[i])
        for v in IDENT_RE.findall(code):
            var_occ_lines[v].append(i)
        mn = BOOL_NEG_DECL_RE.match(code)
        if mn:
            dst, src_b = mn.group(1), mn.group(2)
            base_b, base_pol = bool_canon.get(src_b, (src_b, True))
            bool_canon[dst] = (base_b, not base_pol)
            bool_writes[dst].append(i)
        elif re.match(r'^\s*(?:bool\s+)?(_\d+)\s*=', code):
            bw = re.match(r'^\s*(?:bool\s+)?(_\d+)\s*=', code).group(1)
            bool_writes[bw].append(i)
        dp += code.count('{') - code.count('}')

    def _canon_cond(c: str) -> Tuple[str, bool]:
        c = c.strip()
        neg = c.startswith('!')
        v = c[1:].strip() if neg else c
        base_b, base_pol = bool_canon.get(v, (v, True))
        return (base_b, (not base_pol) if neg else base_pol)

    # Index top-level `if (C) { ... }` blocks in [body_start, first_loop)
    top_ifs: List[Tuple[int, int, Tuple[str, bool], Dict[str, int]]] = []
    for i in range(body_start, first_loop):
        if top_depth.get(i, 0) != 0:
            continue
        m_if = re.match(r'^\s*if \((!?_\d+)\)\s*$', _strip_comment(lines[i]))
        if not m_if or i + 1 >= first_loop or lines[i + 1].strip() != '{':
            continue
        # Find matching close brace
        d = 0
        bend = -1
        clobbers: Dict[str, int] = {}
        saw_escape = False
        for j in range(i + 1, first_loop):
            cj = _strip_comment(lines[j])
            if d == 1:
                if _R10_ESCAPE_STMT_RE.match(cj.strip()):
                    saw_escape = True
                ma = ASSIGN_RE.match(cj)
                if ma and not saw_escape and ma.group(2) not in IDENT_RE.findall(ma.group(3)):
                    clobbers.setdefault(ma.group(2), j)
            d += cj.count('{') - cj.count('}')
            if d == 0:
                bend = j
                break
        if bend > i:
            top_ifs.append((i, bend, _canon_cond(m_if.group(1)), clobbers))

    # Look for top-level `float _x = _dead;` where `_dead` is not a literal
    for i in range(body_start, first_loop):
        if top_depth.get(i, 0) != 0:
            continue
        dm = FLOAT_DECL_INIT_RE.match(_strip_comment(lines[i]))
        if not dm:
            continue
        ind, vx, rhs_init = dm.group(1), dm.group(2), dm.group(3)
        if _is_zero_or_small_lit(rhs_init, 64.0):
            continue
        occs = [ln for ln in var_occ_lines.get(vx, ()) if ln > i]
        if not occs:
            continue
        first_use = occs[0]
        # Expect `_x = (C1) ? (A) : _x;` at top depth
        if top_depth.get(first_use, -1) != 0:
            continue
        m_tern = re.match(
            rf'^\s*{re.escape(vx)}\s*=\s*\((!?_\d+)\)\s*\?\s*\(([^()]+)\)\s*:\s*{re.escape(vx)}\s*;',
            _strip_comment(lines[first_use]),
        )
        if not m_tern:
            continue
        c1 = _canon_cond(m_tern.group(1))
        # Walk single-use pure copy chain `float _y = _x; float _z = _y;`
        cur_v = vx
        cur_ln = first_use
        chain_ok = True
        while True:
            rem_occs = [ln for ln in var_occ_lines.get(cur_v, ()) if ln > cur_ln]
            if not rem_occs:
                chain_ok = False
                break
            nxt_ln = rem_occs[0]
            # Check if cur_v is clobbered in a complementary top_if before/at nxt_ln!
            killed = False
            for if_s, if_e, c2, clobs in top_ifs:
                if if_s > cur_ln and cur_v in clobs and clobs[cur_v] == nxt_ln:
                    if c2[0] == c1[0] and c2[1] == (not c1[1]):
                        # Ensure underlying bool base var wasn't written between first_use and if_s
                        bws = [w for w in bool_writes.get(c1[0], ()) if first_use <= w <= if_s]
                        if not bws:
                            killed = True
                            break
            if killed:
                break
            # Otherwise nxt_ln must be the ONLY remaining use of cur_v and a top-level copy `float _next = cur_v;`
            if len(rem_occs) != 1 or top_depth.get(nxt_ln, -1) != 0:
                chain_ok = False
                break
            mc = FLOAT_DECL_INIT_RE.match(_strip_comment(lines[nxt_ln]))
            if not mc or _is_simple_copy(mc.group(3)) != cur_v:
                chain_ok = False
                break
            cur_v = mc.group(2)
            cur_ln = nxt_ln

        if chain_ok:
            lines[i] = f'{ind}float {vx} = 0.0;'
            st.dead_pre_inits_pruned += 1

    return lines


def _sink_zero_cost_post_loop_defs(
    lines: List[str],
    body_start: int,
    first_loop: int,
    outer_loop_end: int,
    body_end: int,
    st: Stats,
) -> List[str]:
    """Sink top-level pre-loop single-def pure-ALU float vars used ONLY post-loop
    when every operand is already live post-loop or has an R11 `_rm` twin in scope."""
    # Find R11 block end if present right after outer_loop_end
    sink_after = outer_loop_end
    for i in range(outer_loop_end + 1, min(outer_loop_end + 120, body_end)):
        if 'end R11' in lines[i]:
            sink_after = i
            break

    # Collect `_rm` variables declared at top scope in [outer_loop_end + 1, sink_after]
    rm_avail: Set[str] = set()
    for i in range(outer_loop_end + 1, sink_after + 1):
        m = re.match(r'^\s*(?:const\s+)?(?:float|int|uint|bool)\w*\s+(_\d+_rm)\b', _strip_comment(lines[i]))
        if m:
            rm_avail.add(m.group(1))

    # Track brace depth in [body_start, first_loop)
    top_depth: Dict[int, int] = {}
    dp = 0
    for i in range(body_start, first_loop):
        top_depth[i] = dp
        code = _strip_comment(lines[i])
        dp += code.count('{') - code.count('}')

    # Index writes and uses across entire body
    write_counts: Dict[str, int] = defaultdict(int)
    use_lines: Dict[str, List[int]] = defaultdict(list)
    pre_single_floats: Dict[str, Tuple[int, str, str]] = {}

    for i in range(body_start, body_end):
        code = _strip_comment(lines[i])
        dm = FLOAT_DECL_INIT_RE.match(code)
        if dm:
            ind, v, rhs = dm.group(1), dm.group(2), dm.group(3)
            write_counts[v] += 1
            if i < first_loop and top_depth.get(i, -1) == 0:
                pre_single_floats[v] = (i, ind, rhs)
            for u in IDENT_RE.findall(rhs):
                use_lines[u].append(i)
            continue
        am = ANY_DECL_INIT_RE.match(code)
        if am:
            write_counts[am.group(1)] += 1
            for u in IDENT_RE.findall(am.group(2)):
                use_lines[u].append(i)
            continue
        cm = COMPOUND_ASSIGN_RE.match(code)
        if cm:
            write_counts[cm.group(2)] += 1
            use_lines[cm.group(2)].append(i)
            for u in IDENT_RE.findall(cm.group(4)):
                use_lines[u].append(i)
            continue
        asg = ASSIGN_RE.match(code)
        if asg:
            write_counts[asg.group(2)] += 1
            for u in IDENT_RE.findall(asg.group(3)):
                use_lines[u].append(i)
            continue
        for u in IDENT_RE.findall(code):
            use_lines[u].append(i)

    sunk_lines: Dict[int, str] = {}
    for v, (ln, ind, rhs) in sorted(pre_single_floats.items(), key=lambda x: x[1][0]):
        if write_counts[v] != 1:
            continue
        us = use_lines.get(v, [])
        if not us or min(us) <= sink_after:
            continue
        # Must be pure scalar ALU (no textures, no derivatives, no SSBO loads)
        if any(bad in rhs for bad in ('.sample(', '.read(', 'dm_bs', 'dfdx', 'dfdy', 'fwidth', 'fp_s', 'dmsh_sparse')):
            continue
        ops = set(IDENT_RE.findall(rhs))
        repl: Dict[str, str] = {}
        ok = True
        for op in ops:
            if f'{op}_rm' in rm_avail:
                repl[op] = f'{op}_rm'
            elif (
                write_counts.get(op, 0) == 1
                and any(u > outer_loop_end for u in use_lines.get(op, ()))
            ):
                pass  # Already live across loop!
            else:
                ok = False
                break
        if ok:
            new_rhs = _replace_ident(rhs, repl)
            sunk_lines[ln] = f'{ind}float {v} = {new_rhs};'
            st.post_loop_sunk += 1

    if not sunk_lines:
        return lines

    out: List[str] = []
    for i, line in enumerate(lines):
        if i in sunk_lines:
            continue
        out.append(line)
        if i == sink_after:
            for _, s_stmt in sorted(sunk_lines.items()):
                out.append(s_stmt)
    return out


# ---------------------------------------------------------------------------
# Unit-vector & native-half helpers
# ---------------------------------------------------------------------------
def _collect_squared_vars(
    expr: str,
    single_defs: Dict[str, str],
    depth: int = 0,
    visited: Optional[Set[str]] = None,
) -> Set[str]:
    if depth > 4:
        return set()
    if visited is None:
        visited = set()
    out: Set[str] = set()
    s = _strip_outer_parens(expr)
    for m in re.finditer(r'\b(_\d+)\s*\*\s*\1\b', s):
        out.add(m.group(1))
    for m in re.finditer(r'\bfma\s*\(\s*(_\d+)\s*,\s*\1\s*,', s):
        out.add(m.group(1))
    for v in IDENT_RE.findall(s):
        if v not in visited and v in single_defs:
            visited.add(v)
            rhs = single_defs[v]
            if any(op in rhs for op in ('+', 'fma(', 'max(', '*')):
                out.update(_collect_squared_vars(rhs, single_defs, depth + 1, visited))
    return out


def _detect_unit_vec_prod(rhs: str, rsqrt_vars: Dict[str, Set[str]]) -> bool:
    s = _strip_outer_parens(rhs)
    m = re.fullmatch(r'(_\d+)\s*\*\s*(_\d+)', s)
    if not m:
        return False
    a, b = m.group(1), m.group(2)
    return (b in rsqrt_vars and a in rsqrt_vars[b]) or (a in rsqrt_vars and b in rsqrt_vars[a])


def _to_native_half_expr(
    expr: str,
    native_vars: Set[str],
    tex_vec_vars: Set[str],
) -> str:
    """Rewrite a validated native-half-safe FP32 ALU expression into Metal `half`."""
    placeholders: Dict[str, str] = {}
    counter = [0]

    def _stash(val: str) -> str:
        key = f'__PH{counter[0]}__'
        counter[0] += 1
        placeholders[key] = val
        return key

    s = expr
    s = CB_SCALAR_RE.sub(lambda m: _stash(f'half({m.group(0)})'), s)

    def _tex_sub(m: re.Match) -> str:
        tv = m.group(1)
        if tv in tex_vec_vars:
            return _stash(f'half({m.group(0)})')
        return m.group(0)

    s = TEX_VEC_COMP_RE.sub(_tex_sub, s)

    def _id_sub(m: re.Match) -> str:
        v = m.group(1)
        if v in native_vars:
            return _stash(f'{v}_h')
        return _stash(f'half({v})')

    s = IDENT_RE.sub(_id_sub, s)
    s = FLOAT_LIT_RE.sub(lambda m: f'half({m.group(0)})', s)
    for key, val in placeholders.items():
        s = s.replace(key, val)
    return s


# ---------------------------------------------------------------------------
# Main pass
# ---------------------------------------------------------------------------
def apply_storage_half(
    src: str,
    min_live: int = 24,
) -> Tuple[str, Stats]:
    st = Stats()
    st.tex_calls_before = _count_tex_calls(src)

    # Check 0-loop early exit BEFORE touching anything so 0-loop walls are bit-identical!
    init_lines = src.splitlines(keepends=False)
    b_s0, b_e0 = _find_entry_body(init_lines)
    if b_e0 <= b_s0:
        st.tex_calls_after = st.tex_calls_before
        st.reason = "no_entry_body"
        return src, st

    init_loops = _compute_loop_ranges(init_lines, b_s0, b_e0)
    if not init_loops:
        st.gated = False
        st.loops = 0
        st.reason = "no_loops"
        st.tex_calls_after = st.tex_calls_before
        return src, st

    # Phase D pre-cleanups (safe on loop shaders)
    src = _apply_phase_d_cleanups(src, st)

    lines = src.splitlines(keepends=False)
    body_start, body_end = _find_entry_body(lines)
    loops = _compute_loop_ranges(lines, body_start, body_end)
    st.loops = len(loops)
    if not loops:
        st.gated = False
        st.reason = "no_loops"
        st.tex_calls_after = st.tex_calls_before
        return src, st

    # Identify depth/int textures and cubemap textures
    bad_tex_names: Set[str] = set()
    cube_tex_names: Set[str] = set()
    for i in range(body_end):
        code = _strip_comment(lines[i])
        if DEPTH_TEX_RE.search(code):
            for m in TEX_DECL_NAME_RE.finditer(code):
                bad_tex_names.add(m.group(1))
        if re.search(r'\btexturecube(?:_array)?\s*<', code):
            for m in TEX_DECL_NAME_RE.finditer(code):
                cube_tex_names.add(m.group(1))

    # ------------------------------------------------------------------
    # Pass 1: Gather declarations, defs, uses, deps, tex_vec_vars, sinks
    # ------------------------------------------------------------------
    float_vars: Set[str] = set()
    bool_vars: Set[str] = set()
    all_defs: Dict[str, List[Tuple[int, str, str]]] = {}
    use_lines: Dict[str, List[int]] = {}
    tex_vec_vars: Set[str] = set()
    bad_tex_vec_vars: Set[str] = set()
    float_deps: Dict[str, Set[str]] = {}
    all_deps: Dict[str, Set[str]] = {}
    rt_output_vars: Set[str] = set()
    sink_vars: Set[str] = set()

    for i in range(body_start, body_end):
        code = _strip_comment(lines[i])
        s_strip = code.strip()
        if not s_strip:
            continue

        if OUT_RT_RE.search(code):
            rhs_part = code.split('=', 1)[1]
            rvars = IDENT_RE.findall(rhs_part)
            rt_output_vars.update(rvars)
            sink_vars.update(rvars)
        elif (
            'discard_fragment' in code
            or 'atomic_' in code
            or '.write(' in code
            or (MEM_WRITE_RE.search(code) and '=' in code and not code.lstrip().startswith(('if', 'while', 'for', 'bool', 'float', 'int', 'uint', 'half')))
        ):
            sink_vars.update(IDENT_RE.findall(code))

        bm = BOOL_DECL_RE.match(code)
        if bm:
            bool_vars.add(bm.group(1))

        tm = TEX_VEC_DECL_RE.match(code)
        if tm:
            tv, trhs = tm.group(2), tm.group(3)
            if _is_depth_or_int_tex_expr(trhs, bad_tex_names):
                bad_tex_vec_vars.add(tv)
            else:
                tex_vec_vars.add(tv)
        else:
            ta = TEX_VEC_ASSIGN_RE.match(code)
            if ta and ta.group(2) not in float_vars:
                tv, trhs = ta.group(2), ta.group(3)
                if _is_depth_or_int_tex_expr(trhs, bad_tex_names):
                    bad_tex_vec_vars.add(tv)
                else:
                    tex_vec_vars.add(tv)

        dm = FLOAT_DECL_INIT_RE.match(code)
        if dm:
            v, rhs = dm.group(2), dm.group(3)
            float_vars.add(v)
            all_defs.setdefault(v, []).append((i, 'decl_init', rhs))
            rvars = set(IDENT_RE.findall(rhs))
            float_deps.setdefault(v, set()).update(rvars)
            all_deps.setdefault(v, set()).update(rvars)
            for rv in rvars:
                use_lines.setdefault(rv, []).append(i)
            continue

        do = FLOAT_DECL_ONLY_RE.match(code)
        if do:
            v = do.group(2)
            float_vars.add(v)
            all_defs.setdefault(v, []).append((i, 'decl_only', ''))
            continue

        am_any = ANY_DECL_INIT_RE.match(code)
        if am_any:
            lv, rhs = am_any.group(1), am_any.group(2)
            rvars = set(IDENT_RE.findall(rhs))
            all_deps.setdefault(lv, set()).update(rvars)
            for rv in rvars:
                use_lines.setdefault(rv, []).append(i)
            continue

        cm = COMPOUND_ASSIGN_RE.match(code)
        if cm:
            v, op, rhs = cm.group(2), cm.group(3), cm.group(4)
            all_defs.setdefault(v, []).append((i, f'compound:{op}', rhs))
            rvars = set(IDENT_RE.findall(rhs))
            float_deps.setdefault(v, set()).update(rvars)
            all_deps.setdefault(v, set()).update(rvars)
            for rv in rvars:
                use_lines.setdefault(rv, []).append(i)
            use_lines.setdefault(v, []).append(i)
            continue

        am = ASSIGN_RE.match(code)
        if am:
            v, rhs = am.group(2), am.group(3)
            all_defs.setdefault(v, []).append((i, 'assign', rhs))
            rvars = set(IDENT_RE.findall(rhs))
            float_deps.setdefault(v, set()).update(rvars)
            all_deps.setdefault(v, set()).update(rvars)
            for rv in rvars:
                use_lines.setdefault(rv, []).append(i)
            continue

        if re.match(r'^(?:if|else\s+if|while|for|switch)\b', s_strip):
            sink_vars.update(IDENT_RE.findall(code))

        for rv in IDENT_RE.findall(code):
            use_lines.setdefault(rv, []).append(i)

    # Backward liveness to RT outputs & side-effect sinks
    reaches_rt: Set[str] = set(rt_output_vars)
    rwork = list(rt_output_vars)
    while rwork:
        cur = rwork.pop()
        for d in all_deps.get(cur, ()):
            if d not in reaches_rt:
                reaches_rt.add(d)
                rwork.append(d)

    live_to_sink: Set[str] = set(sink_vars)
    lwork = list(sink_vars)
    while lwork:
        cur = lwork.pop()
        for d in all_deps.get(cur, ()):
            if d not in live_to_sink:
                live_to_sink.add(d)
                lwork.append(d)

    # ------------------------------------------------------------------
    # Pass 2: Targeted denylists (prop_deny, local_deny, non_linear_sinks)
    # ------------------------------------------------------------------
    prop_deny: Set[str] = set()
    cube_coord_seeds: Set[str] = set()
    local_deny: Set[str] = set()
    # Track vars directly used in `/`, `rsqrt`, `sqrt`, `log*`, `exp*`, `pow`, or comparisons
    # (used to block Phase B accumulators!)
    non_linear_use_vars: Set[str] = set()
    # Track vars directly used in division denominators (`/ denom`) or `rsqrt(...)`
    # (used to block Phase C native-half denominators like GGX `1.0 / _5015`!)
    denom_seed_vars: Set[str] = set()

    for i in range(body_start, body_end):
        code = _strip_comment(lines[i])
        s_strip = code.strip()
        if not s_strip:
            continue

        # 1. Texture / image coords & gradient* args -> prop_deny
        #    - Scalar mip `level(...)` / `bias(...)` are NOT added to prop_deny.
        #    - Cubemap (`texturecube`) direction `coord` arg 1 goes into `cube_coord_seeds`,
        #      which blocks narrowing back to the final normalized vector `N` (`rsqrt` barrier)
        #      without poisoning pre-normalization tangent basis vectors upstream of `normalize()`.
        for m in CALL_ARG_RE.finditer(code):
            op = m.group(1)
            paren_idx = m.end() - 1
            end_idx = _find_matching_paren(code, paren_idx)
            if end_idx > paren_idx:
                args = _split_top_args(code[paren_idx + 1 : end_idx])
                start_arg = 1 if op in ('sample', 'sample_compare', 'gather') else 0
                pre = code[:m.start()].rstrip()
                tm_name = re.search(r'([A-Za-z_][A-Za-z0-9_]*)\s*$', pre)
                is_cube = (
                    op == 'sample'
                    and tm_name is not None
                    and tm_name.group(1) in cube_tex_names
                )
                for idx_a, a in enumerate(args[start_arg:], start=start_arg):
                    a_s = a.strip()
                    if is_cube and idx_a == 1:
                        cube_coord_seeds.update(IDENT_RE.findall(a_s))
                        continue
                    if op == 'sample' and (a_s.startswith('level(') or a_s.startswith('bias(')):
                        continue
                    prop_deny.update(IDENT_RE.findall(a_s))

        # 2. dfdx / dfdy / fwidth AND discontinuous step-quantizers (trunc/floor/ceil/round/rint) -> prop_deny
        for m in re.finditer(r'\b(?:dfdx|dfdy|fwidth|trunc|floor|ceil|round|rint)\s*\(', code):
            end_idx = _find_matching_paren(code, m.end() - 1)
            if end_idx > m.end() - 1:
                prop_deny.update(IDENT_RE.findall(code[m.end() : end_idx]))

        # 3. gl_FragDepth / gl_FragCoord / gl_Position -> prop_deny
        if any(k in code for k in ('gl_FragDepth', 'gl_FragCoord', 'FragDepth', 'gl_Position')):
            prop_deny.update(IDENT_RE.findall(code))

        # 4. as_type<...>(v) -> local_deny (P3: exempt sparse load AND IEEE sign-bit checks!)
        signbit_exempt: Set[str] = set()
        for sm in SIGNBIT_CHECK_RE.finditer(code):
            v_sb = sm.group(1) or sm.group(2)
            if v_sb:
                signbit_exempt.add(v_sb)

        for m in re.finditer(r'\bas_type\s*<([^>]+)>\s*\(', code):
            end_idx = _find_matching_paren(code, m.end() - 1)
            if end_idx > m.end() - 1:
                inner = code[m.end() : end_idx]
                if m.group(1).strip() == 'float' and 'dmsh_sparse_storage_load(' in inner:
                    continue
                for rv in IDENT_RE.findall(inner):
                    if rv not in signbit_exempt:
                        local_deny.add(rv)

        # 5. int(v) / uint(v) casts -> local_deny
        for m in re.finditer(r'\b(?:u?int|short|ushort|char|uchar)\s*\(', code):
            end_idx = _find_matching_paren(code, m.end() - 1)
            if end_idx > m.end() - 1:
                local_deny.update(IDENT_RE.findall(code[m.end() : end_idx]))

        # 6. Array subscripts [...] -> local_deny
        for m in re.finditer(r'\[([^\]]+)\]', code):
            local_deny.update(IDENT_RE.findall(m.group(1)))

        # 7. Loop headers -> local_deny
        if LOOP_START_RE.search(code):
            local_deny.update(IDENT_RE.findall(code))

        # 8. Address-of (&_123) and atomics -> local_deny
        for m in re.finditer(r'&\s*(_\d+)\b', code):
            local_deny.add(m.group(1))
        if 'atomic_' in code:
            local_deny.update(IDENT_RE.findall(code))

        # 9. Non-linear / division / comparison / condition sinks (for Phase B & Phase C safety!)
        rhs_check = code.split('=', 1)[1] if (
            '=' in code and not re.search(r'[=!<>]=', code) and not s_strip.startswith(('if', 'while', 'for'))
        ) else code
        # Strip `as_type<T>` template angle brackets and `->` pointer arrows before checking `<`/`>`!
        rhs_no_tmpl = re.sub(r'\bas_type\s*<[^>]+>', 'as_type_cast', rhs_check).replace('->', '.')
        code_no_tmpl = re.sub(r'\bas_type\s*<[^>]+>', 'as_type_cast', code).replace('->', '.')
        if (
            '/' in rhs_no_tmpl
            or any(fn in rhs_no_tmpl for fn in ('rsqrt(', 'sqrt(', 'log2(', 'log(', 'exp2(', 'exp(', 'pow('))
            or any(op in rhs_no_tmpl for op in ('<', '>', '==', '!='))
            or s_strip.startswith(('if ', 'if(', 'while ', 'while(', 'for ', 'for('))
        ):
            if s_strip.startswith(('if ', 'if(', 'while ', 'while(', 'for ', 'for(')):
                non_linear_use_vars.update(IDENT_RE.findall(code_no_tmpl))
            else:
                non_linear_use_vars.update(IDENT_RE.findall(rhs_no_tmpl))

        # Track division denominator & rsqrt inputs for Phase C cancellation safety
        if '/' in rhs_no_tmpl:
            for part in rhs_no_tmpl.split('/')[1:]:
                denom_seed_vars.update(IDENT_RE.findall(part))
        for m_rs in re.finditer(r'\brsqrt\s*\(', rhs_no_tmpl):
            end_rs = _find_matching_paren(rhs_no_tmpl, m_rs.end() - 1)
            if end_rs > m_rs.end() - 1:
                denom_seed_vars.update(IDENT_RE.findall(rhs_no_tmpl[m_rs.end() : end_rs]))

    # Definition-site deny
    for v in float_vars:
        for ln, kind, rhs in all_defs.get(v, []):
            if not rhs:
                continue
            if any(k in rhs for k in ('gl_FragCoord', 'gl_FragDepth', 'in.gl_')):
                prop_deny.add(v)
            if _is_depth_or_int_tex_expr(rhs, bad_tex_names):
                local_deny.add(v)
            if any(tv in bad_tex_vec_vars for tv in IDENT_RE.findall(rhs)):
                local_deny.add(v)
            if _has_tiny_epsilon_or_huge_const(rhs):
                local_deny.add(v)
            if 'as_type<' in rhs and not SPARSE_LOAD_RE.search(rhs):
                local_deny.add(v)

    # Transitive backward closure for prop_deny through ALL value deps (incl. float2/3/4 UV/dir constructors!)
    prop_closed: Set[str] = set(prop_deny)
    work = list(prop_closed)
    while work:
        cur = work.pop()
        for d in all_deps.get(cur, ()):
            if d not in prop_closed:
                prop_closed.add(d)
                work.append(d)
    prop_denied: Set[str] = prop_closed & float_vars

    local_denied: Set[str] = local_deny & float_vars

    # Loop-liveness helpers
    def _first_def(v: str) -> int:
        ds = [ln for ln, _, _ in all_defs.get(v, [])]
        return min(ds) if ds else body_end

    def _last_use(v: str) -> int:
        us = use_lines.get(v, [])
        ds = [ln for ln, _, _ in all_defs.get(v, [])]
        all_l = us + ds
        return max(all_l) if all_l else 0

    def _is_loop_carried(v: str) -> bool:
        ds = all_defs.get(v, [])
        if len(ds) < 2:
            return False
        for l0, l1 in loops:
            has_in = any(l0 <= ln <= l1 for ln, _, _ in ds)
            has_out = any(ln < l0 or ln > l1 for ln, _, _ in ds)
            if has_in and has_out:
                return True
        return False

    def _live_across_loop(v: str) -> bool:
        fd = _first_def(v)
        lu = _last_use(v)
        for l0, l1 in loops:
            if fd < l0 and lu > l0:
                return True
            if l0 <= fd <= l1 and lu > l1:
                return True
        return False

    def _is_loop_live(v: str) -> bool:
        return _live_across_loop(v) or _is_loop_carried(v)

    loop_live_vars = {v for v in float_vars if _is_loop_live(v)}
    st.total_floats = len(float_vars)
    st.long_live_floats = len(loop_live_vars)
    st.denied_count = len(prop_denied | local_denied)

    if len(loop_live_vars) < min_live:
        st.gated = False
        st.reason = f"loop_live={len(loop_live_vars)}<{min_live}"
        st.tex_calls_after = st.tex_calls_before
        return src, st

    st.gated = True
    st.reason = f"loop_live={len(loop_live_vars)}>={min_live}"

    # ------------------------------------------------------------------
    # Unit-vector rsqrt detection
    # ------------------------------------------------------------------
    single_defs: Dict[str, str] = {}
    for v in float_vars:
        ds = all_defs.get(v, [])
        if len(ds) == 1 and ds[0][1] == 'decl_init':
            single_defs[v] = ds[0][2]

    rsqrt_vars: Dict[str, Set[str]] = {}
    for v, rhs in single_defs.items():
        c = _parse_call(rhs, ('rsqrt', 'precise::rsqrt'))
        if c is not None and len(c[1]) == 1:
            sq = _collect_squared_vars(c[1][0], single_defs)
            if sq:
                rsqrt_vars[v] = sq

    any_rsqrt_vars: Set[str] = {
        v for v, rhs in single_defs.items()
        if _parse_call(rhs, ('rsqrt', 'precise::rsqrt')) is not None
    }

    # Propagate cube_coord_seeds backward into local_denied, stopping at ANY rsqrt
    # normalization product (`x * rsqrt(...)`) so the final shading normal `N` feeding
    # cubemap `R = reflect(V, N)` stays FP32 without poisoning upstream basis vectors!
    if cube_coord_seeds:
        c_seen: Set[str] = set(cube_coord_seeds)
        c_work = list(cube_coord_seeds)
        while c_work:
            cur = c_work.pop()
            if cur in float_vars:
                local_denied.add(cur)
                if cur in single_defs and (
                    bool(set(IDENT_RE.findall(single_defs[cur])) & any_rsqrt_vars)
                    or _is_bounded_expr(single_defs[cur]) is not None
                ):
                    continue
            for d in all_deps.get(cur, ()):
                if d not in c_seen:
                    c_seen.add(d)
                    c_work.append(d)

    # ------------------------------------------------------------------
    # Pass 3 (Phase A): Decoupled fixed-point provenance across ALL float_vars
    # ------------------------------------------------------------------
    category: Dict[str, str] = {}

    for v in float_vars:
        if v in prop_denied:
            continue
        ds = all_defs.get(v, [])
        if not ds:
            continue
        if len(ds) == 1 and ds[0][1] == 'decl_init':
            rhs = ds[0][2]
            s = _strip_outer_parens(rhs)
            if _is_zero_or_small_lit(s, 64.0):
                category[v] = 'bounded'
                continue
            tm = TEX_CHAN_VAR_RE.match(s)
            if tm and tm.group(1) in tex_vec_vars and tm.group(1) not in bad_tex_vec_vars:
                category[v] = 'tex_chan'
                continue
            if (TEX_CHAN_DIRECT_RE.search(s) or SAMPLE_OR_READ_RE.search(s) or 'dm_bs(' in s) and not _is_depth_or_int_tex_expr(s, bad_tex_names):
                category[v] = 'tex_chan'
                continue
            if _is_bounded_expr(s) is not None:
                category[v] = 'bounded'
                continue
            if _detect_unit_vec_prod(s, rsqrt_vars):
                category[v] = 'unit_vec'
                continue
        else:
            non_empty = [rhs for _, k, rhs in ds if k != 'decl_only']
            if non_empty and all(
                k in ('decl_init', 'assign') and _is_zero_or_small_lit(rhs, 64.0)
                for _, k, rhs in ds if k != 'decl_only'
            ):
                category[v] = 'bounded'
                continue

    # Track single-def pure-CB scale/bias helpers (`cb_const_vars`, NEVER narrowed on their own,
    # NEVER allowed to reference `in.m_*`, only allowed alongside >=1 proven bounded/tex/unit_vec var!)
    cb_const_vars: Set[str] = set()
    cb_changed = True
    while cb_changed:
        cb_changed = False
        for v, rhs in single_defs.items():
            if v in cb_const_vars or v in prop_denied:
                continue
            if not _is_pure_fp32_alu(rhs, allow_cb=True, allow_tex_comp=False):
                continue
            if not _all_consts_small(rhs, 64.0) or _has_tiny_epsilon_or_huge_const(rhs):
                continue
            if not CB_SCALAR_RE.search(rhs) and not (set(IDENT_RE.findall(rhs)) & cb_const_vars):
                continue
            if all(rv in cb_const_vars for rv in IDENT_RE.findall(rhs)):
                cb_const_vars.add(v)
                cb_changed = True

    def _all_inputs_safe(rhs: str) -> bool:
        s_masked = rhs
        has_proven_non_cb = False
        for m in TEX_VEC_COMP_RE.finditer(rhs):
            tv = m.group(1)
            if tv in tex_vec_vars and tv not in bad_tex_vec_vars:
                has_proven_non_cb = True
            else:
                return False
        s_masked = TEX_VEC_COMP_RE.sub(' _TEX_ ', s_masked)
        rvars = set(IDENT_RE.findall(s_masked))
        for rv in rvars:
            if rv in category:
                has_proven_non_cb = True
            elif rv in cb_const_vars:
                pass
            else:
                return False
        return has_proven_non_cb

    def _is_safe_arm(arm: str, self_var: Optional[str] = None) -> bool:
        s = _strip_outer_parens(arm)
        if self_var is not None and s == self_var:
            return True
        if _is_zero_or_small_lit(s, 64.0):
            return True
        cp = _is_simple_copy(s)
        if cp and cp in category:
            return True
        tm = TEX_CHAN_VAR_RE.match(s)
        if tm and tm.group(1) in tex_vec_vars and tm.group(1) not in bad_tex_vec_vars:
            return True
        if _is_bounded_expr(s) is not None:
            return True
        if _is_pure_fp32_alu(s) and _all_consts_small(s, 64.0) and _all_inputs_safe(s):
            return True
        return False

    def _is_safe_rhs(rhs: str, self_var: Optional[str] = None) -> Optional[str]:
        s = _strip_outer_parens(rhs)
        if _is_zero_or_small_lit(s, 64.0):
            return 'bounded'
        cp = _is_simple_copy(s)
        if cp and cp in category:
            return category[cp]
        tm = TEX_CHAN_VAR_RE.match(s)
        if tm and tm.group(1) in tex_vec_vars and tm.group(1) not in bad_tex_vec_vars:
            return 'tex_chan'
        if _is_bounded_expr(s) is not None:
            return 'bounded'
        if _detect_unit_vec_prod(s, rsqrt_vars):
            return 'unit_vec'
        tern = _split_top_ternary(s)
        if tern is not None:
            _, a, b = tern
            if _is_safe_arm(a, self_var) and _is_safe_arm(b, self_var):
                # Do not allow both arms to be self_var
                if self_var is not None and _strip_outer_parens(a) == self_var and _strip_outer_parens(b) == self_var:
                    return None
                return 'bounded'
            return None
        sel = _parse_call(s, ('select',))
        if sel is not None and len(sel[1]) == 3:
            a, b = sel[1][0], sel[1][1]
            if _is_safe_arm(a, self_var) and _is_safe_arm(b, self_var):
                if self_var is not None and _strip_outer_parens(a) == self_var and _strip_outer_parens(b) == self_var:
                    return None
                return 'bounded'
            return None
        if _is_pure_fp32_alu(s) and _all_consts_small(s, 64.0) and _all_inputs_safe(s):
            return 'alu'
        return None

    changed = True
    iters = 0
    while changed and iters < 40:
        changed = False
        iters += 1
        for v in float_vars:
            if v in prop_denied or v in category:
                continue
            ds = all_defs.get(v, [])
            if not ds:
                continue
            if len(ds) == 1 and ds[0][1] == 'decl_init':
                cat = _is_safe_rhs(ds[0][2])
                if cat is not None:
                    category[v] = cat
                    changed = True
            elif len(ds) >= 2:
                # Never allow inductive self-ternary on loop-carried vars without strict Phase B check!
                allow_self = None if _is_loop_carried(v) else v
                all_ok = True
                saw_non_self_safe = False
                for _, kind, rhs in ds:
                    if kind == 'decl_only':
                        # Uninitialized decl_only means we cannot assume initial value is bounded
                        allow_self = None
                        continue
                    if kind in ('decl_init', 'assign'):
                        if _is_zero_or_small_lit(rhs, 64.0):
                            saw_non_self_safe = True
                            continue
                        cat_strict = _is_safe_rhs(rhs, None)
                        if cat_strict is not None:
                            saw_non_self_safe = True
                            continue
                        if allow_self is not None and _is_safe_rhs(rhs, allow_self) is not None:
                            continue
                    all_ok = False
                    break
                if all_ok and saw_non_self_safe:
                    category[v] = 'accum' if _is_loop_carried(v) else 'alu'
                    changed = True

    # ------------------------------------------------------------------
    # Pass 4 (Phase B): Strict Self-Reduction Closed `half` Accumulator Web
    # ------------------------------------------------------------------
    accum_web: Set[str] = set()

    def _is_additive_reduction_on(expr: str, target_vars: Set[str]) -> bool:
        """Return True iff expr is an additive/FMA/mix reduction updating a var in target_vars."""
        if not _is_pure_fp32_alu(expr) or not _all_consts_small(expr, 64.0) or _has_tiny_epsilon_or_huge_const(expr):
            return False
        s = _strip_outer_parens(expr)
        # 1. fma(a, b, prev) where prev in target_vars
        fc = _parse_call(s, ('fma',))
        if fc is not None and len(fc[1]) == 3:
            c_arg = _is_simple_copy(fc[1][2])
            if c_arg and c_arg in target_vars:
                return True
        # 2. prev + delta / delta + prev / prev - delta
        sp = _split_top_add_sub(s)
        if sp is not None:
            lhs_a, op_a, rhs_a = sp
            cl = _is_simple_copy(lhs_a)
            cr = _is_simple_copy(rhs_a)
            if cl and cl in target_vars:
                return True
            if op_a == '+' and cr and cr in target_vars:
                return True
        # 3. mix(prev, target, t)
        mc = _parse_call(s, ('mix',))
        if mc is not None and len(mc[1]) == 3:
            c0 = _is_simple_copy(mc[1][0])
            if c0 and c0 in target_vars:
                return True
        return False

    for l0, l1 in loops:
        # Find all loop-carried float candidates for this loop (l0, l1)
        for v in float_vars:
            if v in accum_web or v in prop_denied or v in local_denied:
                continue
            if v not in live_to_sink or v not in reaches_rt:
                continue
            ds = all_defs.get(v, [])
            if len(ds) < 2:
                continue
            out_defs = [(ln, k, rhs) for ln, k, rhs in ds if ln < l0 or ln > l1]
            in_defs = [(ln, k, rhs) for ln, k, rhs in ds if l0 <= ln <= l1]
            if not out_defs or not in_defs:
                continue
            # All pre-loop defs must be decl_only or small literals <= 16.0 (no post-loop redefs of v)
            if any(ln > l1 for ln, _, _ in out_defs):
                continue
            if not all(
                k == 'decl_only' or (k in ('decl_init', 'assign') and _is_zero_or_small_lit(rhs, 16.0))
                for _, k, rhs in out_defs
            ):
                continue
            if not any(k != 'decl_only' for _, k, rhs in out_defs):
                continue

            # Collect direct loop-top copies of v (`float c = v;` inside [l0, l1])
            top_copies: Set[str] = {v}
            for u in float_vars:
                uds = all_defs.get(u, [])
                if len(uds) == 1 and l0 <= uds[0][0] <= l1 and uds[0][1] == 'decl_init':
                    if _is_simple_copy(uds[0][2]) == v:
                        top_copies.add(u)

            # Trace backward from v's in_defs through intra-loop pure copies/join-phis
            cycle_copies: Set[str] = set(top_copies)
            saw_reduction = False
            valid_cycle = True
            bwork: List[str] = []

            for _, k, rhs in in_defs:
                if k in ('compound:+=', 'compound:-='):
                    if _is_pure_fp32_alu(rhs) and _all_consts_small(rhs, 64.0) and not _has_tiny_epsilon_or_huge_const(rhs):
                        saw_reduction = True
                    else:
                        valid_cycle = False
                        break
                elif k == 'assign':
                    cp = _is_simple_copy(rhs)
                    if cp and cp in top_copies:
                        continue
                    if cp and cp in float_vars:
                        bwork.append(cp)
                    elif _is_additive_reduction_on(rhs, top_copies):
                        saw_reduction = True
                    else:
                        valid_cycle = False
                        break
                else:
                    valid_cycle = False
                    break

            visited_b: Set[str] = set()
            while valid_cycle and bwork:
                w = bwork.pop()
                if w in visited_b or w in top_copies:
                    continue
                visited_b.add(w)
                if w in prop_denied or w in local_denied:
                    valid_cycle = False
                    break
                wds = all_defs.get(w, [])
                if not wds:
                    valid_cycle = False
                    break
                # Check if w is a single-def reduction leaf (`float _4645 = fma(..., _2957)`)
                if len(wds) == 1 and l0 <= wds[0][0] <= l1 and wds[0][1] == 'decl_init':
                    wrhs = wds[0][2]
                    cp = _is_simple_copy(wrhs)
                    if cp and cp in top_copies:
                        cycle_copies.add(w)
                        continue
                    if cp and cp in float_vars:
                        cycle_copies.add(w)
                        bwork.append(cp)
                        continue
                    if _is_additive_reduction_on(wrhs, cycle_copies):
                        saw_reduction = True
                        # Note: keep leaf `_4645` itself in FP32 or cycle? Keeping copy/join phis in
                        # cycle_copies and letting `half _3019_h = half(_4645)` round once is identical!
                        continue
                    valid_cycle = False
                    break

                # Multi-def intra-loop join/latch phi (e.g. `_3019`, `_4659`)
                cycle_copies.add(w)
                for wln, wk, wrhs in wds:
                    if wk == 'decl_only':
                        continue
                    if not (l0 <= wln <= l1):
                        valid_cycle = False
                        break
                    if wk in ('decl_init', 'assign'):
                        if _is_zero_or_small_lit(wrhs, 16.0):
                            continue
                        cp = _is_simple_copy(wrhs)
                        if cp and cp in cycle_copies:
                            continue
                        if cp and cp in float_vars:
                            bwork.append(cp)
                            continue
                        if _is_additive_reduction_on(wrhs, cycle_copies):
                            saw_reduction = True
                            continue
                    valid_cycle = False
                    break

            if not valid_cycle or not saw_reduction:
                continue

            # Must have at least one post-loop exit read (`> l1`) on `cycle_copies`!
            has_exit_read = any(
                any(uln > l1 for uln in use_lines.get(cw, ()))
                for cw in cycle_copies
            )
            if not has_exit_read:
                continue

            # Collect forward copy/exit closure (`_2827.._2837`, `_4679.._4689`)
            full_web = set(cycle_copies)
            fchanged = True
            while fchanged:
                fchanged = False
                for u in float_vars:
                    if u in full_web:
                        continue
                    uds = all_defs.get(u, [])
                    if not uds:
                        continue
                    saw_ref = False
                    ok_u = True
                    for _, uk, urhs in uds:
                        if uk == 'decl_only':
                            continue
                        if uk in ('decl_init', 'assign'):
                            if _is_zero_or_small_lit(urhs, 16.0):
                                continue
                            cp = _is_simple_copy(urhs)
                            if cp and cp in full_web:
                                saw_ref = True
                                continue
                        ok_u = False
                        break
                    if ok_u and saw_ref:
                        if u in prop_denied or u in local_denied:
                            valid_cycle = False
                            break
                        full_web.add(u)
                        fchanged = True
                if not valid_cycle:
                    break

            if not valid_cycle:
                continue

            # Downstream sink safety: NO member of `full_web` may be used in `/`, `rsqrt`, `sqrt`,
            # `log*`, `exp*`, `pow`, or any comparison/branch condition!
            if full_web & non_linear_use_vars:
                continue

            accum_web.update(full_web)

    for v in accum_web:
        category[v] = 'accum'

    st.proven_floats = len(category)

    # ------------------------------------------------------------------
    # Final emit filter (Phase A + Phase B)
    # ------------------------------------------------------------------
    emit_vars: Set[str] = set()
    for v in category:
        if v in prop_denied or v in local_denied:
            continue
        if v in accum_web:
            emit_vars.add(v)
        elif _is_loop_live(v):
            if _is_loop_carried(v):
                # NEVER narrow a loop-carried variable outside strict `accum_web`!
                if v not in live_to_sink:
                    st.dead_loop_phis_skipped += 1
                continue
            emit_vars.add(v)

    # ------------------------------------------------------------------
    # Pass 5 (Phase C): Safe Post-Loop Bounded RGB/IBL Native-`half` Island
    # Gate Phase C on `len(emit_vars) >= 16` so shaders with few loop-live
    # narrows (e.g. MRT shaders with only 7 loop-live vars) never suffer
    # post-loop half-chain scheduler pressure!
    # ------------------------------------------------------------------
    # Transitive backward closure of denom_seed_vars so NO Phase C node ever
    # feeds a division denominator (`1.0 / _5015`) or `rsqrt(...)`!
    post_denied: Set[str] = set(prop_denied | local_denied | (denom_seed_vars & float_vars))
    pwork = list(denom_seed_vars & float_vars)
    while pwork:
        cur = pwork.pop()
        for d in float_deps.get(cur, ()):
            if d in float_vars and d not in post_denied:
                post_denied.add(d)
                pwork.append(d)

    outer_loop_end = max(l1 for _, l1 in loops)
    post_candidates: Set[str] = set()
    sorted_floats = sorted(float_vars)

    changed = len(emit_vars) >= 16
    iters = 0
    while changed and iters < 30:
        changed = False
        iters += 1
        for v in sorted_floats:
            if v in emit_vars or v in post_candidates or v in post_denied:
                continue
            if v not in reaches_rt or v not in live_to_sink:
                continue
            ds = all_defs.get(v, [])
            if len(ds) != 1 or ds[0][1] != 'decl_init':
                continue
            ln, _, rhs = ds[0]
            if ln <= outer_loop_end:
                continue
            if (
                not _is_native_half_alu(rhs, tex_vec_vars, bad_tex_vec_vars)
                or not _all_consts_small(rhs, 64.0)
                or _has_tiny_epsilon_or_huge_const(rhs)
            ):
                continue

            s_masked = rhs
            has_any_in = False
            ok_in = True
            for m in TEX_VEC_COMP_RE.finditer(s_masked):
                tv = m.group(1)
                if tv in tex_vec_vars and tv not in bad_tex_vec_vars:
                    has_any_in = True
                else:
                    ok_in = False
                    break
            if not ok_in:
                continue
            s_masked = TEX_VEC_COMP_RE.sub(' 1.0 ', s_masked)
            rvars = set(IDENT_RE.findall(s_masked))
            if not rvars and not has_any_in:
                continue
            for rv in rvars:
                if rv not in emit_vars and rv not in post_candidates and rv not in category:
                    ok_in = False
                    break
            if not ok_in:
                continue
            post_candidates.add(v)
            changed = True

    # Build post_deps AFTER fixed-point completes so component edges are 100% deterministic!
    post_adj: Dict[str, Set[str]] = {v: set() for v in post_candidates}
    for v in sorted(post_candidates):
        rhs_v = all_defs[v][0][2]
        for d in set(IDENT_RE.findall(rhs_v)) & post_candidates:
            post_adj[v].add(d)
            post_adj[d].add(v)

    post_half_island: Set[str] = set()
    seen_post: Set[str] = set()
    for v in post_candidates:
        if v in seen_post:
            continue
        comp: Set[str] = set()
        stack = [v]
        while stack:
            cur = stack.pop()
            if cur in comp:
                continue
            comp.add(cur)
            for nb in post_adj[cur]:
                if nb not in comp:
                    stack.append(nb)
        seen_post.update(comp)
        # Require >= 6 ops AND at least one proven/narrowed non-CB input in the component
        has_narrow_seed = any(
            bool((set(IDENT_RE.findall(all_defs[cv][0][2])) - comp) & (emit_vars | set(category.keys())))
            or any(m.group(1) in tex_vec_vars for m in TEX_VEC_COMP_RE.finditer(all_defs[cv][0][2]))
            for cv in comp
        )
        if len(comp) >= 6 and has_narrow_seed:
            post_half_island.update(comp)

    all_narrowed = emit_vars | post_half_island

    if not all_narrowed:
        st.tex_calls_after = st.tex_calls_before
        st.reason = f"gated_but_0_emit (proven={len(category)}, loop_live={len(loop_live_vars)})"
        return src, st

    for v in emit_vars:
        cat = category[v]
        if cat == 'tex_chan':
            st.narrowed_tex_chan += 1
        elif cat == 'bounded':
            st.narrowed_bounded += 1
        elif cat == 'unit_vec':
            st.narrowed_unit_vec += 1
        elif cat == 'alu':
            st.narrowed_alu += 1
        elif cat == 'accum':
            st.narrowed_accum += 1
    st.narrowed_post_island = len(post_half_island)
    st.narrowed_total = len(all_narrowed)
    st.narrowed_vars = sorted(all_narrowed)

    # ------------------------------------------------------------------
    # Pass 6: Emit rewritten MSL (inline `float(v_h)` unpacks so AGX LLVM
    # fuses f16->f32 source modifiers without inflating 32-bit float live ranges!)
    # ------------------------------------------------------------------
    use_repl: Dict[str, str] = {v: f'float({v}_h)' for v in all_narrowed}
    out_lines: List[str] = []

    for i in range(len(lines)):
        if i < body_start or i >= body_end:
            out_lines.append(lines[i])
            continue

        raw = lines[i]
        comment_idx = raw.find('//')
        code = raw if comment_idx < 0 else raw[:comment_idx]
        cmt = '' if comment_idx < 0 else raw[comment_idx:]
        if not code.strip():
            out_lines.append(raw)
            continue

        dm = FLOAT_DECL_INIT_RE.match(code)
        if dm and dm.group(2) in all_narrowed:
            ind, v, rhs = dm.group(1), dm.group(2), dm.group(3)
            if v in post_half_island:
                nh_rhs = _to_native_half_expr(rhs, all_narrowed, tex_vec_vars)
                out_lines.append(f'{ind}half {v}_h = {nh_rhs};{dm.group(4)}{cmt}')
                continue
            cp = _is_simple_copy(rhs)
            if cp and cp in all_narrowed:
                out_lines.append(f'{ind}half {v}_h = {cp}_h;{dm.group(4)}{cmt}')
                continue
            if _is_zero_or_small_lit(rhs, 64.0):
                out_lines.append(f'{ind}half {v}_h = half({rhs});{dm.group(4)}{cmt}')
                continue
            new_rhs = _replace_ident(rhs, use_repl)
            out_lines.append(f'{ind}half {v}_h = half({new_rhs});{dm.group(4)}{cmt}')
            continue

        do = FLOAT_DECL_ONLY_RE.match(code)
        if do and do.group(2) in all_narrowed:
            ind, v = do.group(1), do.group(2)
            out_lines.append(f'{ind}half {v}_h;{do.group(3)}{cmt}')
            continue

        cm = COMPOUND_ASSIGN_RE.match(code)
        if cm and cm.group(2) in all_narrowed:
            ind, v, op, rhs = cm.group(1), cm.group(2), cm.group(3), cm.group(4)
            new_rhs = _replace_ident(rhs, use_repl)
            binop = op[0]
            out_lines.append(f'{ind}{v}_h = half(float({v}_h) {binop} ({new_rhs}));{cm.group(5)}{cmt}')
            continue

        am = ASSIGN_RE.match(code)
        if am and am.group(2) in all_narrowed:
            ind, v, rhs = am.group(1), am.group(2), am.group(3)
            cp = _is_simple_copy(rhs)
            if cp and cp in all_narrowed:
                out_lines.append(f'{ind}{v}_h = {cp}_h;{am.group(4)}{cmt}')
            elif _is_zero_or_small_lit(rhs, 64.0):
                out_lines.append(f'{ind}{v}_h = half({rhs});{am.group(4)}{cmt}')
            else:
                # Special check for self-preserving ternary `v = (cond) ? (a) : v;`
                m_st = re.match(
                    rf'^\s*\((!?_\d+)\)\s*\?\s*\(([^()]+)\)\s*:\s*{re.escape(v)}\s*$',
                    rhs,
                )
                if m_st:
                    cond_s, arm_a = m_st.group(1), m_st.group(2).strip()
                    if arm_a in all_narrowed:
                        out_lines.append(f'{ind}{v}_h = ({cond_s}) ? ({arm_a}_h) : {v}_h;{am.group(4)}{cmt}')
                    else:
                        new_a = _replace_ident(arm_a, use_repl)
                        out_lines.append(f'{ind}{v}_h = ({cond_s}) ? half({new_a}) : {v}_h;{am.group(4)}{cmt}')
                else:
                    new_rhs = _replace_ident(rhs, use_repl)
                    out_lines.append(f'{ind}{v}_h = half({new_rhs});{am.group(4)}{cmt}')
            continue

        new_code = _replace_ident(code, use_repl)
        if new_code != code:
            out_lines.append(new_code + cmt)
        else:
            out_lines.append(raw)

    out_src = '\n'.join(out_lines) + ('\n' if src.endswith('\n') else '')
    st.tex_calls_after = _count_tex_calls(out_src)
    assert st.tex_calls_after == st.tex_calls_before, (
        f"tex count changed: {st.tex_calls_before} -> {st.tex_calls_after}"
    )
    return out_src, st


def main() -> int:
    ap = argparse.ArgumentParser(description='General storage-only half MSL pass (v4_carbon)')
    ap.add_argument('input', type=pathlib.Path)
    ap.add_argument('output', type=pathlib.Path)
    ap.add_argument('--min-live', type=int, default=24)
    ap.add_argument('--stats', action='store_true')
    args = ap.parse_args()

    src = args.input.read_text()
    out, st = apply_storage_half(src, min_live=args.min_live)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(out)
    if args.stats:
        print(st.to_dict())
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
