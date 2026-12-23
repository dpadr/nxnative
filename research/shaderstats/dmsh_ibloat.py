#!/usr/bin/env python3
"""
T-401 Phase 5A: Composable, bit-exact MSL instruction-bloat reduction passes.

Passes (all bit-exact when allow_non_exact=False):
  - IB-1 (ib1_collapse_raw_2seg):
      2-segment raw-pointer bounds-check wrapper (_168 / _146 pattern: in0 || in1).
      Injects a bit-exact single-segment fast path when start1 >= end1 and off+N
      does not wrap, eliminating the second segment compare/select on UMA / single-
      segment descriptors while preserving full 2-segment fallback.
  - IB-2 (ib2_subword_cas_noinline):
      Sub-word (16/8-bit) SSBO store CAS loop helper (_66 / _46 pattern).
      Marks the helper __attribute__((noinline)) (removing always_inline) so Metal
      stops inlining 31x-49x copies into compute shaders, and guards the sparse
      CAS else-branch with `if (dm_sparse_live)` when `dm_sparse_live` is declared
      so FC 219=1 dead-strips the sparse loop.
  - IB-3 (ib3_specialize_const_shfl):
      Constant-mask SHFL emulation helpers (_150 IDX, _129 UP, _171 BFLY).
      Specializes call sites whose `c` control arg (and delta/mask where needed) is
      a single-assignment compile-time integer constant directly to native
      `simd_shuffle` / `simd_shuffle_up` / `simd_shuffle_xor` / `quad_shuffle` /
      `quad_shuffle_xor` without clamp/segMask/select boilerplate.
  - IB-4 (ib4_cleanup):
      Bit-exact counting/cleanup of `spvFAdd`/`spvFSub`/`spvFMul`, sparse storage
      bounds checks, and `sin`/`cos`. Non-exact `fast::sin`/`fast::cos` rewrite is
      strictly gated behind `allow_non_exact=False`.

Standalone CLI usage (CPU-only, no Metal compiles):
  python3 dmsh_ibloat.py <shader.metal> [--out <out.metal>] [--allow-non-exact]
"""

from __future__ import annotations

import argparse
import re
from collections import Counter
from pathlib import Path
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Helpers for matching balanced braces
# ---------------------------------------------------------------------------

def _find_fn_body(src: str, header_end: int) -> Optional[Tuple[int, int]]:
    """Given index at or before '{' of a function body, return (lbrace, rbrace)."""
    lb = src.find("{", header_end)
    if lb == -1:
        return None
    depth = 0
    i = lb
    n = len(src)
    while i < n:
        ch = src[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return lb, i
        i += 1
    return None


def _collect_single_def_int_consts(src: str) -> Dict[str, int]:
    """
    Collect variables declared with a single integer literal initializer
    that are never reassigned elsewhere in the file.
    """
    decl_re = re.compile(
        r"\b(?:int|uint)\s+(_\d+)\s*=\s*(-?(?:0[xX][0-9a-fA-F]+|\d+))u?\s*;"
    )
    counts: Counter[str] = Counter()
    vals: Dict[str, int] = {}
    for m in decl_re.finditer(src):
        name, lit = m.group(1), m.group(2)
        counts[name] += 1
        vals[name] = int(lit, 0)

    # Exclude any variable with multiple declarations or mutations
    assign_re = re.compile(r"(?<![=!<>])\b(_\d+)\s*(?:[+\-*/%&|^]?=)(?!=)")
    assign_counts: Counter[str] = Counter()
    for m in assign_re.finditer(src):
        assign_counts[m.group(1)] += 1

    out: Dict[str, int] = {}
    for name, val in vals.items():
        if counts[name] == 1 and assign_counts[name] == 1:
            out[name] = val
    return out


# ---------------------------------------------------------------------------
# IB-1: 2-segment raw-pointer bounds-check wrapper single-segment fast path
# ---------------------------------------------------------------------------

_IB1_HEADER_RE = re.compile(
    r"(?m)^(?:static\s+inline\s+(?:__attribute__\(\(always_inline\)\)\s+)?)?"
    r"int\s+(_\d+)\s*\("
    r"thread\s+const\s+int&\s+(_\d+),\s*"
    r"thread\s+const\s+int&\s+(_\d+),\s*"
    r"thread\s+const\s+int&\s+(_\d+),\s*"
    r"thread\s+const\s+int&\s+(_\d+),\s*"
    r"thread\s+const\s+int&\s+(_\d+),\s*"
    r"thread\s+const\s+int&\s+(_\d+),\s*"
    r"thread\s+const\s+int&\s+(_\d+),\s*"
    r"thread\s+const\s+int&\s+(_\d+)"
    r"(?:,\s*thread\s+spvUnsafeArray<uint,\s*(\d+)>&\s+(_\d+))?"
    r"\)\s*\n?\{"
)

_IB1_BODY_ADD_RE = re.compile(
    r"int\s+(_\d+)\s*=\s*int\(uint\((_\d+)\)\s*\+\s*uint\((\d+)\)\);"
)

_IB1_LOAD_STMT_RE = re.compile(
    r"(\*\(reinterpret_cast<[^>]+>\(as_type<ulong>\(uint2\(uint\((_\d+)\),\s*uint\((_\d+)\)\)\)\s*\+\s*ulong\(uint\((_\d+)\)\)\)\))"
)


def ib1_collapse_raw_2seg(src: str) -> Tuple[str, Dict[str, int]]:
    """
    Add a bit-exact single-segment fast path to 2-segment raw-pointer bounds-check
    helpers (_168 scalar / _146 vector pattern).
    """
    stats: Dict[str, int] = {
        "ib1_helpers": 0,
        "ib1_call_sites": 0,
        "ib1_uma_present": 1 if "dm_uma_mode_val" in src else 0,
    }

    edits: List[Tuple[int, int, str]] = []
    matched_fns: List[str] = []

    for m in _IB1_HEADER_RE.finditer(src):
        fn_name = m.group(1)
        b0_lo, b0_hi, len0 = m.group(2), m.group(3), m.group(4)
        start1, end1, off = m.group(7), m.group(8), m.group(9)
        arr_len, arr_name = m.group(10), m.group(11)

        span = _find_fn_body(src, m.end() - 1)
        if span is None:
            continue
        lb, rb = span
        body = src[lb + 1 : rb]

        # Verify exact 2-segment bounds-check pattern (in0 || in1)
        if "||" not in body or "&&" not in body:
            continue
        if f"uint({len0})" not in body or f"uint({start1})" not in body or f"uint({end1})" not in body:
            continue
        # Skip if already patched
        if "/* ib1_single_seg_fast */" in body:
            continue

        m_add = _IB1_BODY_ADD_RE.search(body)
        if not m_add or m_add.group(2) != off:
            continue
        end_var = m_add.group(1)

        # Find the pointer load line inside the `if (in0 || in1)` block
        if_pos = body.find("if (")
        if if_pos == -1:
            continue
        if_span = _find_fn_body(body, if_pos)
        if if_span is None:
            continue
        if_lb, if_rb = if_span
        if_inner = body[if_lb + 1 : if_rb]

        # Replace the ternary-selected base lo/hi with direct base0 lo/hi for fast path
        fast_lines: List[str] = []
        sel_re = re.compile(
            r"^\s*int\s+(_\d+)\s*=\s*_\d+\s*\?\s*"
            + re.escape(b0_lo)
            + r"\s*:\s*_\d+\s*;\s*$"
        )
        sel_hi_re = re.compile(
            r"^\s*int\s+(_\d+)\s*=\s*_\d+\s*\?\s*"
            + re.escape(b0_hi)
            + r"\s*:\s*_\d+\s*;\s*$"
        )
        b0_lo_alias = b0_lo
        b0_hi_alias = b0_hi
        for ln in if_inner.splitlines():
            s = ln.strip()
            if not s:
                continue
            ms = sel_re.match(ln)
            if ms:
                b0_lo_alias = ms.group(1)
                fast_lines.append(f"            int {b0_lo_alias} = {b0_lo};")
                continue
            mh = sel_hi_re.match(ln)
            if mh:
                b0_hi_alias = mh.group(1)
                fast_lines.append(f"            int {b0_hi_alias} = {b0_hi};")
                continue
            fast_lines.append("            " + s)

        if not fast_lines:
            continue

        zero_out = ""
        if arr_name and arr_len:
            zero_out = "\n".join(
                f"        {arr_name}[{k}] = 0u;" for k in range(int(arr_len))
            ) + "\n"

        # Bit-exact guard: if segment 1 is empty (start1 >= end1) and off+N cannot
        # wrap around uint32, the 2-segment predicate reduces strictly to seg0.
        fast_block = (
            f"\n    /* ib1_single_seg_fast */"
            f"\n    int {end_var} = int(uint({off}) + uint({m_add.group(3)}));"
            f"\n    if ((uint({start1}) >= uint({end1})) && (uint({end_var}) >= uint({off})))"
            f"\n    {{"
            f"\n        if (uint({end_var}) <= uint({len0}))"
            f"\n        {{"
            f"\n" + "\n".join(fast_lines) +
            f"\n        }}"
            f"\n{zero_out}        return 0;"
            f"\n    }}"
        )

        # Avoid duplicate declaration of `end_var` in the fallback path
        new_body = re.sub(
            r"\bint\s+" + re.escape(end_var) + r"\s*=\s*int\(uint\(" + re.escape(off) + r"\)\s*\+\s*uint\(" + re.escape(m_add.group(3)) + r"\)\);",
            f"// {end_var} computed above",
            body,
            count=1,
        )
        edits.append((lb + 1, rb, fast_block + new_body))
        matched_fns.append(fn_name)
        stats["ib1_helpers"] += 1

    if edits:
        out_parts: List[str] = []
        cursor = 0
        for start, end, repl in edits:
            out_parts.append(src[cursor:start])
            out_parts.append(repl)
            cursor = end
        out_parts.append(src[cursor:])
        src = "".join(out_parts)

    for fn in matched_fns:
        # Subtract 1 for the function definition itself
        total = len(re.findall(r"\b" + re.escape(fn) + r"\s*\(", src))
        stats["ib1_call_sites"] += max(0, total - 1)

    return src, stats


# ---------------------------------------------------------------------------
# IB-2: Sub-word (16/8-bit) SSBO CAS store helper noinline + dead-sparse guard
# ---------------------------------------------------------------------------

_IB2_FN_SIG_RE = re.compile(
    r"(?m)^(?:(static\s+inline\s+__attribute__\(\(always_inline\)\)\s*\n)|)"
    r"(void\s+(_\d+)\s*\([^\n]*\)\s*\n?\{)"
)


def ib2_subword_cas_noinline(src: str) -> Tuple[str, Dict[str, int]]:
    """
    Prevent Metal from inlining sub-word (16/8-bit) SSBO CAS store helpers
    (_66 / _46 pattern) and guard the sparse CAS else-branch with
    `if (dm_sparse_live)` when `dm_sparse_live` is declared.
    """
    stats: Dict[str, int] = {
        "ib2_helpers": 0,
        "ib2_call_sites": 0,
        "ib2_sparse_guarded": 0,
    }
    has_sparse_live = bool(re.search(r"\bconstant\s+bool\s+dm_sparse_live\b|\bdm_sparse_live\s*\[\[function_constant", src))

    edits: List[Tuple[int, int, str]] = []
    matched_fns: List[str] = []

    for m in _IB2_FN_SIG_RE.finditer(src):
        prefix_always = m.group(1) or ""
        sig = m.group(2)
        fn_name = m.group(3)
        span = _find_fn_body(src, m.end() - 1)
        if span is None:
            continue
        lb, rb = span
        body = src[lb + 1 : rb]

        if "atomic_compare_exchange_weak_explicit" not in body:
            continue
        if not re.search(r"\binsert_bits\s*\([^;]+,\s*(?:16|8)u\s*\)", body):
            continue
        if "/* ib2_noinline */" in src[max(0, m.start() - 32) : m.start()]:
            continue

        new_body = body
        if has_sparse_live and "/* ib2_sparse_guard */" not in body:
            # Wrap `ulong _x = dmsh_sparse_storage_address(...); ...` inside the else branch
            sparse_pat = re.compile(
                r"(\n(\s*)else\s*\n\2\{\s*\n)"
                r"((?:\2    [^\n]*\n|\s*\n)*?"
                r"\2    ulong\s+(_\d+)\s*=\s*dmsh_sparse_storage_address\([^;]+;\s*\n"
                r"(?:(?:\2    [^\n]*|\s*)\n)*?)"
                r"(\2    (_\d+)\s*=\s*_\d+;\s*\n\2\})"
            )

            def _guard_sparse(sm: re.Match) -> str:
                head, indent, middle, _addr, tail, res_var = (
                    sm.group(1),
                    sm.group(2),
                    sm.group(3),
                    sm.group(4),
                    sm.group(5),
                    sm.group(6),
                )
                # Indent inner block under `if (dm_sparse_live)`
                stats["ib2_sparse_guarded"] += 1
                indented_mid = "\n".join(
                    (indent + "    " + ln.strip() if ln.strip() else "")
                    for ln in middle.splitlines()
                )
                return (
                    f"{head}"
                    f"{indent}    /* ib2_sparse_guard */\n"
                    f"{indent}    if (dm_sparse_live)\n"
                    f"{indent}    {{\n"
                    f"{indented_mid}\n"
                    f"{tail.splitlines()[0]}\n"
                    f"{indent}    }}\n"
                    f"{indent}    else\n"
                    f"{indent}    {{\n"
                    f"{indent}        {res_var} = 0u;\n"
                    f"{indent}    }}\n"
                    f"{indent}}}"
                )

            new_body = sparse_pat.sub(_guard_sparse, new_body, count=1)

        # Replace always_inline with noinline
        new_prefix = "/* ib2_noinline */\nstatic __attribute__((noinline))\n"
        full_repl = new_prefix + sig + new_body + "}"
        edits.append((m.start(), rb + 1, full_repl))
        matched_fns.append(fn_name)
        stats["ib2_helpers"] += 1

    if edits:
        # Filter overlapping spans just in case
        out_parts: List[str] = []
        cursor = 0
        for start, end, repl in edits:
            if start < cursor:
                continue
            out_parts.append(src[cursor:start])
            out_parts.append(repl)
            cursor = end
        out_parts.append(src[cursor:])
        src = "".join(out_parts)

    for fn in matched_fns:
        total = len(re.findall(r"\b" + re.escape(fn) + r"\s*\(", src))
        stats["ib2_call_sites"] += max(0, total - 1)

    return src, stats


# ---------------------------------------------------------------------------
# IB-3: Constant-mask SHFL emulation helper specialization
# ---------------------------------------------------------------------------

_IB3_FN_RE = re.compile(
    r"(?m)^(?:static\s+inline\s+(?:__attribute__\(\(always_inline\)\)\s+)?)?"
    r"int\s+(_\d+)\s*\("
    r"thread\s+const\s+int&\s+(_\d+),\s*"
    r"thread\s+const\s+int&\s+(_\d+),\s*"
    r"thread\s+const\s+int&\s+(_\d+),\s*"
    r"thread\s+int&\s+(_\d+),\s*"
    r"thread\s+uint&\s+gl_SubgroupInvocationID"
    r"\)\s*\n?\{"
)


def _classify_shfl_helper(body: str) -> Optional[str]:
    if "spvSubgroupShuffle" not in body or ">> uint(8)" not in body or "& 31" not in body:
        return None
    if re.search(r"as_type<int>\([^)]+\)\s*\^\s*_\d+", body):
        return "bfly"
    if re.search(r"uint\(as_type<int>\([^)]+\)\)\s*-\s*uint\(_\d+\)", body):
        return "up"
    if re.search(r"&\s*_\d+[\s\S]*\|\s*_\d+[\s\S]*<=", body):
        return "idx"
    return None


def ib3_specialize_const_shfl(src: str) -> Tuple[str, Dict[str, int]]:
    """
    Specialize call sites of SPIRV-Cross SHFL emulation helpers (_150 IDX,
    _129 UP, _171 BFLY) when `c` is a compile-time integer constant.
    """
    stats: Dict[str, int] = {
        "ib3_helpers": 0,
        "ib3_idx_sites": 0,
        "ib3_up_sites": 0,
        "ib3_bfly_sites": 0,
        "ib3_total_sites": 0,
    }
    helpers: Dict[str, str] = {}
    for m in _IB3_FN_RE.finditer(src):
        fn_name = m.group(1)
        span = _find_fn_body(src, m.end() - 1)
        if span is None:
            continue
        lb, rb = span
        kind = _classify_shfl_helper(src[lb + 1 : rb])
        if kind:
            helpers[fn_name] = kind

    if not helpers:
        return src, stats

    stats["ib3_helpers"] = len(helpers)
    consts = _collect_single_def_int_consts(src)

    for fn_name, kind in helpers.items():
        call_re = re.compile(
            r"^(?P<indent>[ \t]*)(?P<decl>(?:int|uint)\s+)?(?P<dst>\w+)\s*=\s*"
            + re.escape(fn_name)
            + r"\(\s*(?P<val>\w+)\s*,\s*(?P<arg1>\w+)\s*,\s*(?P<c>\w+)\s*,\s*(?P<pred>\w+)\s*,\s*gl_SubgroupInvocationID\s*\)\s*;",
            re.MULTILINE,
        )

        def _repl_call(cm: re.Match) -> str:
            indent = cm.group("indent")
            decl = cm.group("decl") or ""
            dst = cm.group("dst")
            val = cm.group("val")
            arg1 = cm.group("arg1")
            c_var = cm.group("c")
            pred = cm.group("pred")

            if c_var not in consts:
                return cm.group(0)
            c_val = consts[c_var]
            clamp = c_val & 31
            seg_mask = (c_val >> 8) & 31
            a1_val = consts.get(arg1)

            if kind == "bfly":
                if seg_mask == 0x1C and clamp == 3 and a1_val is not None and 0 <= (a1_val & 31) <= 3:
                    lane_mask = a1_val & 31
                    stats["ib3_bfly_sites"] += 1
                    stats["ib3_total_sites"] += 1
                    return (
                        f"{indent}{pred} = -1; /* ib3_bfly_quad */\n"
                        f"{indent}{decl}{dst} = as_type<int>(quad_shuffle_xor(as_type<float>({val}), {lane_mask}u));"
                    )
                if seg_mask == 0 and clamp == 31:
                    stats["ib3_bfly_sites"] += 1
                    stats["ib3_total_sites"] += 1
                    mask_expr = f"{a1_val & 31}u" if a1_val is not None else f"uint({arg1} & 31)"
                    return (
                        f"{indent}{pred} = -1; /* ib3_bfly_simd */\n"
                        f"{indent}{decl}{dst} = as_type<int>(simd_shuffle_xor(as_type<float>({val}), {mask_expr}));"
                    )

            elif kind == "idx":
                if seg_mask == 0 and clamp == 31:
                    stats["ib3_idx_sites"] += 1
                    stats["ib3_total_sites"] += 1
                    idx_expr = f"{a1_val & 31}u" if a1_val is not None else f"uint({arg1} & 31)"
                    return (
                        f"{indent}{pred} = -1; /* ib3_idx_simd */\n"
                        f"{indent}{decl}{dst} = as_type<int>(simd_shuffle(as_type<float>({val}), {idx_expr}));"
                    )
                if seg_mask == 0x1C and clamp == 3 and a1_val is not None and 0 <= (a1_val & 31) <= 3:
                    stats["ib3_idx_sites"] += 1
                    stats["ib3_total_sites"] += 1
                    return (
                        f"{indent}{pred} = -1; /* ib3_idx_quad */\n"
                        f"{indent}{decl}{dst} = as_type<int>(quad_shuffle(as_type<float>({val}), {a1_val & 3}u));"
                    )

            elif kind == "up":
                if seg_mask == 0 and a1_val is not None and 0 <= (a1_val & 31) <= 31:
                    delta = a1_val & 31
                    stats["ib3_up_sites"] += 1
                    stats["ib3_total_sites"] += 1
                    if delta == 0:
                        return (
                            f"{indent}{pred} = -1; /* ib3_up_zero */\n"
                            f"{indent}{decl}{dst} = {val};"
                        )
                    return (
                        f"{indent}bool _ib3_ok_{dst} = int(gl_SubgroupInvocationID) >= {delta}; /* ib3_up_simd */\n"
                        f"{indent}{pred} = _ib3_ok_{dst} ? (-1) : 0;\n"
                        f"{indent}{decl}{dst} = _ib3_ok_{dst} ? as_type<int>(simd_shuffle_up(as_type<float>({val}), {delta}u)) : {val};"
                    )

            return cm.group(0)

        src = call_re.sub(_repl_call, src)

    return src, stats


# ---------------------------------------------------------------------------
# IB-4: Redundant FP wrapper / sparse bounds accounting (+ optional non-exact)
# ---------------------------------------------------------------------------

_IB4_SINCOS_RE = re.compile(r"(?<![:\w])(sin|cos)\s*\(")


def ib4_cleanup(src: str, allow_non_exact: bool = False) -> Tuple[str, Dict[str, int]]:
    """
    IB-4: Report `spvFAdd`/`spvFSub`/`spvFMul`, dense SSBO bounds checks, and
    `sin`/`cos` counts. Only rewrites `sin`/`cos` -> `fast::sin`/`fast::cos`
    when `allow_non_exact=True` (strictly disabled by default).
    """
    stats: Dict[str, int] = {
        "ib4_spv_fadd": len(re.findall(r"\bspvFAdd\s*\(", src)),
        "ib4_spv_fsub": len(re.findall(r"\bspvFSub\s*\(", src)),
        "ib4_spv_fmul": len(re.findall(r"\bspvFMul\s*\(", src)),
        "ib4_sparse_ld": len(re.findall(r"\bdmsh_sparse_storage_load\s*\(", src)),
        "ib4_sparse_st": len(re.findall(r"\bdmsh_sparse_storage_store\s*\(", src)),
        "ib4_sincos_sites": len(_IB4_SINCOS_RE.findall(src)),
        "ib4_sincos_fast": 0,
    }
    if allow_non_exact and stats["ib4_sincos_sites"] > 0:
        src, n = _IB4_SINCOS_RE.subn(r"fast::\1(", src)
        stats["ib4_sincos_fast"] = n
    return src, stats


# ---------------------------------------------------------------------------
# Combined pipeline
# ---------------------------------------------------------------------------

def apply_ibloat(
    src: str,
    enable_ib1: bool = True,
    enable_ib2: bool = True,
    enable_ib3: bool = True,
    enable_ib4: bool = True,
    allow_non_exact: bool = False,
) -> Tuple[str, Dict[str, int]]:
    """Apply all enabled Phase 5A instruction-bloat reduction passes."""
    out = src
    all_stats: Dict[str, int] = {}
    if enable_ib1:
        out, s1 = ib1_collapse_raw_2seg(out)
        all_stats.update(s1)
    if enable_ib2:
        out, s2 = ib2_subword_cas_noinline(out)
        all_stats.update(s2)
    if enable_ib3:
        out, s3 = ib3_specialize_const_shfl(out)
        all_stats.update(s3)
    if enable_ib4:
        out, s4 = ib4_cleanup(out, allow_non_exact=allow_non_exact)
        all_stats.update(s4)
    return out, all_stats


def main() -> int:
    ap = argparse.ArgumentParser(description="T-401 Phase 5A MSL instruction-bloat reducer")
    ap.add_argument("metal", type=Path)
    ap.add_argument("--out", type=Path, default=None)
    ap.add_argument("--allow-non-exact", action="store_true")
    args = ap.parse_args()

    src = args.metal.read_text()
    out, stats = apply_ibloat(src, allow_non_exact=args.allow_non_exact)
    print(f"{args.metal.name}: {stats}")
    if args.out:
        args.out.write_text(out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
