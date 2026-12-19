#!/usr/bin/env python3
"""Bit-exact native Metal SIMD idiom passes (IB-3 const-mask SHFL, IB-5 REDUX.SYNC).

Contains only 100% bit-exact rewrites:
  - ib3_specialize_const_shfl(src) -> (out_src, stats)
      Specializes SPIRV-Cross SHFL emulation helpers (IDX, UP, BFLY) when `c`
      is a single-definition compile-time integer constant directly to native
      `simd_shuffle` / `simd_shuffle_up` / `simd_shuffle_xor` / `quad_shuffle` /
      `quad_shuffle_xor`, including provably in-bounds segmented BFLY masks
      such as `0x1C1F` (7199) for `delta in {1, 2, 3}`.
  - ib5_redux_sync_to_simd(src) -> (out_src, stats)
      Collapses unrolled 32-lane REDUX.SYNC linear shuffle chains masked by
      `dm_mwa_ballot(true, gl_SubgroupInvocationID).x` directly to native
      Metal integer SIMD reductions:
        simd_or / simd_and / simd_xor / simd_sum / simd_min / simd_max.
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Dict, List, Optional, Tuple


# ---------------------------------------------------------------------------
# Helpers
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
    """Collect variables declared with a single integer literal initializer
    that are never reassigned elsewhere in the source."""
    decl_re = re.compile(
        r"\b(?:const\s+)?(?:int|uint)\s+(_\d+)\s*=\s*(-?(?:0[xX][0-9a-fA-F]+|\d+))u?\s*;"
    )
    counts: Counter[str] = Counter()
    vals: Dict[str, int] = {}
    for m in decl_re.finditer(src):
        name, lit = m.group(1), m.group(2)
        counts[name] += 1
        vals[name] = int(lit, 0)

    assign_re = re.compile(r"(?<![=!<>])\b(_\d+)\s*(?:[+\-*/%&|^]?=)(?!=)")
    assign_counts: Counter[str] = Counter()
    for m in assign_re.finditer(src):
        assign_counts[m.group(1)] += 1

    return {
        name: val
        for name, val in vals.items()
        if counts[name] == 1 and assign_counts[name] == 1
    }


def is_bfly_always_inbounds(seg_mask: int, clamp: int, delta: int) -> bool:
    """Prove uint(lane ^ delta) <= uint((clamp & ~seg_mask) | (lane & seg_mask))
    for all lane in [0, 31]."""
    d = delta & 31
    s = seg_mask & 31
    c = clamp & 31
    if (d & s) != 0:
        return False
    return (c & (~s & 31)) == (~s & 31)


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
    """Specialize call sites of SPIRV-Cross SHFL emulation helpers (IDX, UP, BFLY)
    when `c` is a compile-time integer constant."""
    stats: Dict[str, int] = {
        "ib3_helpers": 0,
        "ib3_idx_sites": 0,
        "ib3_up_sites": 0,
        "ib3_bfly_sites": 0,
        "ib3_bfly_seg_sites": 0,
        "ib3_total_sites": 0,
    }
    if "spvSubgroupShuffle" not in src or ">> uint(8)" not in src:
        return src, stats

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
                if a1_val is not None and is_bfly_always_inbounds(seg_mask, clamp, a1_val):
                    d_lane = a1_val & 31
                    stats["ib3_bfly_sites"] += 1
                    stats["ib3_bfly_seg_sites"] += 1
                    stats["ib3_total_sites"] += 1
                    return (
                        f"{indent}{pred} = -1; /* ib3_bfly_seg mask=0x{c_val:X} d={d_lane} */\n"
                        f"{indent}{decl}{dst} = as_type<int>(simd_shuffle_xor(as_type<float>({val}), {d_lane}u));"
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
# IB-5: Unrolled 32-lane REDUX.SYNC linear shuffle chains -> native simd_*
# ---------------------------------------------------------------------------

_IB5_BALLOT_RE = re.compile(
    r"^(?P<indent>[ \t]*)uint\s+(?P<bal>_\d+)\s*=\s*dm_mwa_ballot\(\s*true\s*,\s*gl_SubgroupInvocationID\s*\)\.x\s*;\s*$"
)
_IB5_SHFL0_RE = re.compile(
    r"^[ \t]*float\s+(?P<s0>_\d+)\s*=\s*spvSubgroupShuffle\(\s*(?P<val>.+?)\s*,\s*0u\s*\)\s*;\s*$"
)
_IB5_B0_RE = re.compile(
    r"^[ \t]*int\s+(?P<b0>_\d+)\s*=\s*int\((?P<bal>_\d+)\)\s*&\s*1\s*;\s*$"
)
_IB5_P0_RE = re.compile(
    r"^[ \t]*bool\s+(?P<p0>_\d+)\s*=\s*(?P<b0>_\d+)\s*!=\s*0\s*;\s*$"
)
_IB5_A0_RE = re.compile(
    r"^[ \t]*(?P<atype>int|uint)\s+(?P<a0>_\d+)\s*=\s*"
    r"(?:uint\()?(?P<p0>_\d+)\s*\?\s*as_type<int>\((?P<s0>_\d+)\)\s*:\s*(?P<ident>-?\d+|\(-?\d+\))\)?\s*;\s*$"
)

_IB5_SHFLK_RE = re.compile(
    r"^[ \t]*float\s+(?P<sk>_\d+)\s*=\s*spvSubgroupShuffle\(\s*(?P<val>.+?)\s*,\s*(?P<k>\d+)u\s*\)\s*;\s*$"
)
_IB5_OPK_RE = re.compile(
    r"^[ \t]*(?P<ttype>int|uint)\s+(?P<tk>_\d+)\s*=\s*(?P<expr>.+?)\s*;\s*$"
)
_IB5_SHK_RE = re.compile(
    r"^[ \t]*uint\s+(?P<shk>_\d+)\s*=\s*uint\(int\(uint\(int\((?P<bal>_\d+)\)\)\s*>>\s*uint\((?P<k>\d+)\)\)\)\s*;\s*$"
)
_IB5_BK_RE = re.compile(
    r"^[ \t]*int\s+(?P<bk>_\d+)\s*=\s*int\((?P<shk>_\d+)\)\s*&\s*1\s*;\s*$"
)
_IB5_PK_RE = re.compile(
    r"^[ \t]*bool\s+(?P<pk>_\d+)\s*=\s*(?P<bk>_\d+)\s*!=\s*0\s*;\s*$"
)
_IB5_AK_RE = re.compile(
    r"^[ \t]*(?P<atype>int|uint)\s+(?P<ak>_\d+)\s*=\s*"
    r"(?:uint\()?(?P<pk>_\d+)\s*\?\s*(?:int\()?(?P<tk>_\d+)\)?\s*:\s*(?:int\()?(?P<prev>_\d+)\)?\)?\s*;\s*$"
)


def _norm_ident(s: str) -> str:
    return s.strip().strip("()")


def _classify_op(expr: str, prev: str, sk: str, ident: str) -> Optional[Tuple[str, str]]:
    """Classify the step-k binary reduction expression into (op_name, metal_simd_fn_kind)."""
    e = expr.strip()
    p = re.escape(prev)
    s = re.escape(sk)

    if re.fullmatch(rf"{p}\s*\|\s*as_type<int>\({s}\)", e) and ident == "0":
        return ("or", "uint_or")
    if re.fullmatch(rf"{p}\s*&\s*as_type<int>\({s}\)", e) and ident == "-1":
        return ("and", "uint_and")
    if re.fullmatch(rf"{p}\s*\^\s*as_type<int>\({s}\)", e) and ident == "0":
        return ("xor", "uint_xor")
    if re.fullmatch(rf"int\(uint\({p}\)\s*\+\s*uint\(as_type<int>\({s}\)\)\)", e) and ident == "0":
        return ("add", "uint_sum")
    if re.fullmatch(rf"min\({p},\s*as_type<uint>\({s}\)\)", e) and ident == "-1":
        return ("min", "uint_min")
    if re.fullmatch(rf"max\({p},\s*as_type<uint>\({s}\)\)", e) and ident == "0":
        return ("max", "uint_max")
    if re.fullmatch(rf"min\({p},\s*as_type<int>\({s}\)\)", e) and ident == "2147483647":
        return ("smin", "int_min")
    if re.fullmatch(rf"max\({p},\s*as_type<int>\({s}\)\)", e) and ident == "-2147483648":
        return ("smax", "int_max")
    return None


def _unwrap_as_float(expr: str) -> str:
    m = re.fullmatch(r"as_type<float>\((.+)\)", expr.strip())
    return m.group(1).strip() if m else expr.strip()


def _emit_simd_call(kind: str, val_expr: str, dst_type: str) -> str:
    """Emit exact Metal simd_* expression returning `dst_type` (int or uint)."""
    inner = _unwrap_as_float(val_expr)
    uval = f"as_type<uint>({inner})"
    ival = f"as_type<int>({inner})"
    if kind == "uint_or":
        core = f"simd_or({uval})"
        return core if dst_type == "uint" else f"int({core})"
    if kind == "uint_and":
        core = f"simd_and({uval})"
        return core if dst_type == "uint" else f"int({core})"
    if kind == "uint_xor":
        core = f"simd_xor({uval})"
        return core if dst_type == "uint" else f"int({core})"
    if kind == "uint_sum":
        core = f"simd_sum({uval})"
        return core if dst_type == "uint" else f"int({core})"
    if kind == "uint_min":
        core = f"simd_min({uval})"
        return core if dst_type == "uint" else f"int({core})"
    if kind == "uint_max":
        core = f"simd_max({uval})"
        return core if dst_type == "uint" else f"int({core})"
    if kind == "int_min":
        core = f"simd_min({ival})"
        return f"uint({core})" if dst_type == "uint" else core
    if kind == "int_max":
        core = f"simd_max({ival})"
        return f"uint({core})" if dst_type == "uint" else core
    raise ValueError(f"Unknown simd kind: {kind}")


def ib5_redux_sync_to_simd(src: str) -> Tuple[str, Dict[str, int]]:
    """Collapse unrolled 32-lane REDUX.SYNC linear shuffle chains masked by
    `dm_mwa_ballot(true, gl_SubgroupInvocationID).x` into a single native Metal
    integer SIMD reduction instruction."""
    stats: Dict[str, int] = {
        "ib5_chains": 0,
        "ib5_lines_cut": 0,
        "ib5_or": 0,
        "ib5_and": 0,
        "ib5_xor": 0,
        "ib5_add": 0,
        "ib5_min": 0,
        "ib5_max": 0,
        "ib5_smin": 0,
        "ib5_smax": 0,
        "ib5_skipped_var_live": 0,
        "ib5_skipped_bad_pattern": 0,
    }
    if "spvSubgroupShuffle(" not in src or "dm_mwa_ballot(" not in src:
        return src, stats

    lines = src.splitlines(keepends=True)
    n = len(lines)
    replacements: List[Tuple[int, int, str]] = []

    i = 0
    while i < n - 190:
        mb = _IB5_BALLOT_RE.match(lines[i])
        if not mb:
            i += 1
            continue
        indent = mb.group("indent")
        bal = mb.group("bal")

        ms0 = _IB5_SHFL0_RE.match(lines[i + 1])
        mb0 = _IB5_B0_RE.match(lines[i + 2])
        mp0 = _IB5_P0_RE.match(lines[i + 3])
        ma0 = _IB5_A0_RE.match(lines[i + 4])
        if not (ms0 and mb0 and mp0 and ma0):
            i += 1
            continue

        val_expr = ms0.group("val").strip()
        s0 = ms0.group("s0")
        b0 = mb0.group("b0")
        p0 = mp0.group("p0")
        a0 = ma0.group("a0")
        ident = _norm_ident(ma0.group("ident"))

        if mb0.group("bal") != bal or mp0.group("b0") != b0 or ma0.group("p0") != p0 or ma0.group("s0") != s0:
            stats["ib5_skipped_bad_pattern"] += 1
            i += 1
            continue

        intermediates = {s0, b0, p0, a0}
        prev_acc = a0
        op_name: Optional[str] = None
        simd_kind: Optional[str] = None
        dst_type = ma0.group("atype")
        ok = True
        pos = i + 5

        for k in range(1, 32):
            if pos + 5 >= n:
                ok = False
                break
            msk = _IB5_SHFLK_RE.match(lines[pos])
            mop = _IB5_OPK_RE.match(lines[pos + 1])
            msh = _IB5_SHK_RE.match(lines[pos + 2])
            mbk = _IB5_BK_RE.match(lines[pos + 3])
            mpk = _IB5_PK_RE.match(lines[pos + 4])
            mak = _IB5_AK_RE.match(lines[pos + 5])
            if not (msk and mop and msh and mbk and mpk and mak):
                ok = False
                break
            if int(msk.group("k")) != k or msk.group("val").strip() != val_expr:
                ok = False
                break
            if msh.group("bal") != bal or int(msh.group("k")) != k:
                ok = False
                break

            sk = msk.group("sk")
            tk = mop.group("tk")
            shk = msh.group("shk")
            bk = mbk.group("bk")
            pk = mpk.group("pk")
            ak = mak.group("ak")

            if mbk.group("shk") != shk or mpk.group("bk") != bk:
                ok = False
                break
            if mak.group("pk") != pk or mak.group("tk") != tk or mak.group("prev") != prev_acc:
                ok = False
                break

            cls = _classify_op(mop.group("expr"), prev_acc, sk, ident)
            if cls is None:
                ok = False
                break
            if op_name is None:
                op_name, simd_kind = cls
            elif cls != (op_name, simd_kind):
                ok = False
                break

            intermediates.update({sk, tk, shk, bk, pk})
            if k < 31:
                intermediates.add(ak)
            prev_acc = ak
            dst_type = mak.group("atype")
            pos += 6

        if not ok or op_name is None or simd_kind is None:
            stats["ib5_skipped_bad_pattern"] += 1
            i += 1
            continue

        end_idx = pos
        outside_text = "".join(lines[:i]) + "".join(lines[end_idx:])

        live_leak = any(re.search(rf"\b{re.escape(v)}\b", outside_text) for v in intermediates)
        if live_leak:
            stats["ib5_skipped_var_live"] += 1
            i += 1
            continue

        bal_used_outside = bool(re.search(rf"\b{re.escape(bal)}\b", outside_text))
        simd_expr = _emit_simd_call(simd_kind, val_expr, dst_type)
        repl_lines: List[str] = []
        if bal_used_outside:
            repl_lines.append(lines[i])
        repl_lines.append(f"{indent}{dst_type} {prev_acc} = {simd_expr}; /* ib5_redux_{op_name} */\n")

        replacements.append((i, end_idx, "".join(repl_lines)))
        stats["ib5_chains"] += 1
        stats[f"ib5_{op_name}"] += 1
        stats["ib5_lines_cut"] += (end_idx - i) - len(repl_lines)
        i = end_idx

    if not replacements:
        return src, stats

    out_parts: List[str] = []
    cursor = 0
    for start, end, repl in replacements:
        out_parts.append("".join(lines[cursor:start]))
        out_parts.append(repl)
        cursor = end
    out_parts.append("".join(lines[cursor:]))
    return "".join(out_parts), stats


def apply_idioms(src: str) -> Tuple[str, Dict[str, int]]:
    """Run all bit-exact native Metal SIMD idiom passes (IB-3 + IB-5)."""
    out, s3 = ib3_specialize_const_shfl(src)
    out, s5 = ib5_redux_sync_to_simd(out)
    stats = dict(s3)
    stats.update(s5)
    return out, stats
