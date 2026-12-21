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

    assign_re = re.compile(r"(?<![=!<>])\b(_\d+)\s*(?:(?:<<|>>|[+\-*/%&|^])?=)(?!=)")
    assign_counts: Counter[str] = Counter()
    for m in assign_re.finditer(src):
        assign_counts[m.group(1)] += 1

    # Exclude variables mutated via ++/-- or passed by address (&v).
    mut_re = re.compile(r"(?:\+\+|--)\s*(_\d+)\b|\b(_\d+)\s*(?:\+\+|--)|(?<![&A-Za-z0-9_])&\s*(_\d+)\b")
    mutated: set[str] = set()
    for m in mut_re.finditer(src):
        mutated.add(m.group(1) or m.group(2) or m.group(3))

    return {
        name: val
        for name, val in vals.items()
        if counts[name] == 1 and assign_counts[name] == 1 and name not in mutated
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
    is_vertex = re.search(r"(?m)^vertex\s+", src) is not None
    ib3_seq = 0

    for fn_name, kind in helpers.items():
        call_re = re.compile(
            r"^(?P<indent>[ \t]*)(?P<decl>(?:int|uint)\s+)?(?P<dst>\w+)\s*=\s*"
            + re.escape(fn_name)
            + r"\(\s*(?P<val>\w+)\s*,\s*(?P<arg1>\w+)\s*,\s*(?P<c>\w+)\s*,\s*(?P<pred>\w+)\s*,\s*gl_SubgroupInvocationID\s*\)\s*;",
            re.MULTILINE,
        )

        def _repl_call(cm: re.Match) -> str:
            nonlocal ib3_seq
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
                    if is_vertex:
                        return (
                            f"{indent}{decl}{dst} = as_type<int>(simd_shuffle_xor(as_type<float>({val}), {lane_mask}u)); /* ib3_bfly_simd_vs */\n"
                            f"{indent}{pred} = -1;"
                        )
                    return (
                        f"{indent}{decl}{dst} = as_type<int>(quad_shuffle_xor(as_type<float>({val}), {lane_mask}u)); /* ib3_bfly_quad */\n"
                        f"{indent}{pred} = -1;"
                    )
                if seg_mask == 0 and clamp == 31:
                    stats["ib3_bfly_sites"] += 1
                    stats["ib3_total_sites"] += 1
                    mask_expr = f"{a1_val & 31}u" if a1_val is not None else f"uint({arg1} & 31)"
                    return (
                        f"{indent}{decl}{dst} = as_type<int>(simd_shuffle_xor(as_type<float>({val}), {mask_expr})); /* ib3_bfly_simd */\n"
                        f"{indent}{pred} = -1;"
                    )
                if a1_val is not None and is_bfly_always_inbounds(seg_mask, clamp, a1_val):
                    d_lane = a1_val & 31
                    stats["ib3_bfly_sites"] += 1
                    stats["ib3_bfly_seg_sites"] += 1
                    stats["ib3_total_sites"] += 1
                    return (
                        f"{indent}{decl}{dst} = as_type<int>(simd_shuffle_xor(as_type<float>({val}), {d_lane}u)); /* ib3_bfly_seg mask=0x{c_val:X} d={d_lane} */\n"
                        f"{indent}{pred} = -1;"
                    )

            elif kind == "idx":
                if seg_mask == 0 and clamp == 31:
                    stats["ib3_idx_sites"] += 1
                    stats["ib3_total_sites"] += 1
                    idx_expr = f"{a1_val & 31}u" if a1_val is not None else f"uint({arg1} & 31)"
                    return (
                        f"{indent}{decl}{dst} = as_type<int>(simd_shuffle(as_type<float>({val}), {idx_expr})); /* ib3_idx_simd */\n"
                        f"{indent}{pred} = -1;"
                    )
                if seg_mask == 0x1C and clamp == 3 and a1_val is not None and 0 <= (a1_val & 31) <= 3:
                    if is_vertex:
                        return cm.group(0)
                    stats["ib3_idx_sites"] += 1
                    stats["ib3_total_sites"] += 1
                    return (
                        f"{indent}{decl}{dst} = as_type<int>(quad_shuffle(as_type<float>({val}), {a1_val & 3}u)); /* ib3_idx_quad */\n"
                        f"{indent}{pred} = -1;"
                    )

            elif kind == "up":
                if seg_mask == 0 and a1_val is not None and 0 <= (a1_val & 31) <= 31:
                    delta = a1_val & 31
                    thresh = delta + clamp
                    stats["ib3_up_sites"] += 1
                    stats["ib3_total_sites"] += 1
                    if delta == 0 and clamp == 0:
                        return (
                            f"{indent}{decl}{dst} = {val}; /* ib3_up_zero */\n"
                            f"{indent}{pred} = -1;"
                        )
                    ok_var = f"_ib3_ok_{ib3_seq}"
                    if delta == 0:
                        ib3_seq += 1
                        return (
                            f"{indent}bool {ok_var} = int(gl_SubgroupInvocationID) >= {thresh}; /* ib3_up_clamp */\n"
                            f"{indent}{decl}{dst} = {val};\n"
                            f"{indent}{pred} = {ok_var} ? (-1) : 0;"
                        )
                    up_var = f"_ib3_up_{ib3_seq}"
                    ib3_seq += 1
                    return (
                        f"{indent}bool {ok_var} = int(gl_SubgroupInvocationID) >= {thresh}; /* ib3_up_simd */\n"
                        f"{indent}int {up_var} = as_type<int>(simd_shuffle_up(as_type<float>({val}), {delta}u));\n"
                        f"{indent}{decl}{dst} = {ok_var} ? {up_var} : {val};\n"
                        f"{indent}{pred} = {ok_var} ? (-1) : 0;"
                    )

            return cm.group(0)

        src = call_re.sub(_repl_call, src)

    return src, stats


# ---------------------------------------------------------------------------
# IB-5: Unrolled 32-lane REDUX.SYNC linear shuffle chains -> native simd_*
# ---------------------------------------------------------------------------

_IB5_BALLOT_RE = re.compile(
    r"^(?P<indent>[ \t]*)uint\s+(?P<bal>_\d+)\s*=\s*(?:dm_mwa_ballot\(\s*true\s*,\s*gl_SubgroupInvocationID\s*\)|spvSubgroupBallot\(\s*true\s*\))\.x\s*;\s*$"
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
    s = expr.strip()
    prefix = "as_type<float>("
    if not (s.startswith(prefix) and s.endswith(")")):
        return s
    depth = 0
    for idx, ch in enumerate(s):
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                if idx == len(s) - 1:
                    return s[len(prefix) : -1].strip()
                return s
    return s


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
    if "spvSubgroupShuffle(" not in src or ("dm_mwa_ballot(" not in src and "spvSubgroupBallot(" not in src):
        return src, stats

    lines = src.splitlines(keepends=True)
    n = len(lines)
    total_counts: Counter[str] = Counter(re.findall(r"\b_\d+\b", src))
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
        chain_counts: Counter[str] = Counter(re.findall(r"\b_\d+\b", "".join(lines[i:end_idx])))

        live_leak = any(total_counts[v] > chain_counts[v] for v in intermediates)
        if live_leak:
            stats["ib5_skipped_var_live"] += 1
            i += 1
            continue

        bal_used_outside = total_counts[bal] > chain_counts[bal]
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


# ---------------------------------------------------------------------------
# Zero-shift funnel fold: uint(0) >> <pure expr> -> 0u, int(...) -> 0
# ---------------------------------------------------------------------------

_ZS_I_TOK = "__DM_ZS_ZERO_I__"
_ZS_U_TOK = "__DM_ZS_ZERO_U__"
_ZS_PURE_CAST_RE = re.compile(r"^(?:u?int|as_type<u?int>)$")
_ZS_CALL_RE = re.compile(r"([A-Za-z_]\w*(?:<[^>]*>)?)\s*\(")
_ZS_IDENT_RE = re.compile(r"\b[A-Za-z_]\w*\b")


def _zs_is_pure_expr(expr: str) -> bool:
    """Return True iff expr is provably side-effect-free for shift-of-zero folding."""
    e = expr.strip()
    if not e:
        return False
    if any(ch in e for ch in ("=", "[", "]", ";", ",", "{", "}", "?", ":")):
        return False
    if "++" in e or "--" in e:
        return False
    for cm in _ZS_CALL_RE.finditer(e):
        if not _ZS_PURE_CAST_RE.match(cm.group(1)):
            return False
    return True


def _zs_scan_rhs(line: str, start: int) -> Optional[int]:
    """Scan a pure right-shift operand starting at start; return end index or None."""
    n = len(line)
    i = start
    while i < n and line[i] in " \t":
        i += 1
    if i >= n:
        return None
    depth = 0
    rhs_start = i
    while i < n:
        ch = line[i]
        if ch == "(":
            depth += 1
        elif ch == ")":
            if depth == 0:
                break
            depth -= 1
        elif depth == 0 and (ch in ";,|&^?:]}<>" or line[i : i + 2] in ("==", "!=")):
            break
        i += 1
    if depth != 0:
        return None
    end = i
    while end > rhs_start and line[end - 1] in " \t":
        end -= 1
    if end <= rhs_start or not _zs_is_pure_expr(line[rhs_start:end]):
        return None
    return end


_ZS_START_RE = re.compile(r"(?:\buint\s*\(\s*0u?\s*\)|\b0u)\s*>>\s*")


def _zs_fold_line(line: str, stats: Dict[str, int]) -> str:
    """Fold zero-shifts on a single line and simplify `x | 0` / `0 | x` for folded zeros."""
    if ">>" not in line or ("0u" not in line and "uint(0" not in line):
        return line
    out: List[str] = []
    pos = 0
    folded = 0
    for m in _ZS_START_RE.finditer(line):
        if m.start() < pos:
            continue
        # Left precedence: only match after a low-precedence boundary or start-of-line.
        left_ws = line[: m.start()].rstrip()
        if left_ws and left_ws[-1] not in "=(,?:|^&;":
            continue
        rhs_end = _zs_scan_rhs(line, m.end())
        if rhs_end is None:
            continue
        prefix = line[pos : m.start()]
        tail = line[rhs_end:]
        # Check if wrapped in `int(...)` with optional surrounding whitespace.
        int_wrap = re.search(r"\bint\s*\(\s*$", prefix)
        if int_wrap and tail.lstrip().startswith(")"):
            out.append(prefix[: int_wrap.start()])
            out.append(_ZS_I_TOK)
            close_off = tail.index(")") + 1
            pos = rhs_end + close_off
        else:
            out.append(prefix)
            out.append(_ZS_U_TOK)
            pos = rhs_end
        folded += 1
    if not folded:
        return line
    out.append(line[pos:])
    cur = "".join(out)
    stats["zshift_folded"] += folded

    # Simplify `x | <folded zero>` and `<folded zero> | x` (never touch `||`).
    # `int` zero (from `int(0u >> ...)` or `int(<folded 0u>)`) is always safe to drop.
    z_i_atom = r"(?:int\(\s*" + _ZS_U_TOK + r"\s*\)|\(\s*" + _ZS_I_TOK + r"\s*\)|" + _ZS_I_TOK + r")"
    z_u_atom = r"(?:\(\s*" + _ZS_U_TOK + r"\s*\)|" + _ZS_U_TOK + r")"
    or_i_r = re.compile(r"\s*(?<!\|)\|(?!\|)\s*" + z_i_atom)
    or_i_l = re.compile(z_i_atom + r"\s*(?<!\|)\|(?!\|)\s*")
    cur, n_ir = or_i_r.subn("", cur)
    cur, n_il = or_i_l.subn("", cur)
    # `uint` zero (`0u`) may only be dropped when the other operand is explicitly `uint(...)` or a `\d+u` literal,
    # never from `int | 0u` or `bool | 0u`.
    def _drop_u_right(m: re.Match) -> str:
        lhs = cur_tmp[: m.start()].rstrip()
        if re.search(r"\b\d+u$", lhs) or re.search(r"\buint\s*\([^()]*\)$", lhs):
            return ""
        return m.group(0)

    def _drop_u_left(m: re.Match) -> str:
        rhs = cur_tmp[m.end() :].lstrip()
        if re.match(r"^(?:\d+u\b|uint\s*\()", rhs):
            return ""
        return m.group(0)

    n_ur = n_ul = 0
    if _ZS_U_TOK in cur:
        cur_tmp = cur
        or_u_r = re.compile(r"\s*(?<!\|)\|(?!\|)\s*" + z_u_atom)
        or_u_l = re.compile(z_u_atom + r"\s*(?<!\|)\|(?!\|)\s*")
        new_cur = or_u_r.sub(_drop_u_right, cur_tmp)
        n_ur = len(or_u_r.findall(cur_tmp)) - len(or_u_r.findall(new_cur))
        cur_tmp = new_cur
        new_cur = or_u_l.sub(_drop_u_left, cur_tmp)
        n_ul = len(or_u_l.findall(cur_tmp)) - len(or_u_l.findall(new_cur))
        cur = new_cur
    stats["zshift_or_simplified"] += n_ir + n_il + n_ur + n_ul
    cur = cur.replace(_ZS_I_TOK, "0").replace(_ZS_U_TOK, "0u")
    return cur


def fold_zero_shift(src: str) -> Tuple[str, Dict[str, int]]:
    """Fold `uint(0) >> <pure expr>` / `0u >> <pure expr>` -> `0u` (or `0` under `int(...)`)
    and drop `| 0` / `0 |` where the zero came from that folded shift."""
    stats: Dict[str, int] = {"zshift_folded": 0, "zshift_or_simplified": 0}
    if ">>" not in src or ("0u" not in src and "uint(0" not in src):
        return src, stats
    lines = src.splitlines(keepends=True)
    out = [_zs_fold_line(ln, stats) for ln in lines]
    if stats["zshift_folded"] == 0:
        return src, stats
    return "".join(out), stats


def apply_idioms(src: str) -> Tuple[str, Dict[str, int]]:
    """Run all bit-exact native Metal SIMD idiom passes (IB-3 + IB-5 + zero-shift fold)."""
    out, s3 = ib3_specialize_const_shfl(src)
    out, s5 = ib5_redux_sync_to_simd(out)
    out, sz = fold_zero_shift(out)
    stats = dict(s3)
    stats.update(s5)
    stats.update(sz)
    return out, stats
