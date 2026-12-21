#!/usr/bin/env python3
"""AGX target-lowering MSL passes (T-401).

Clean, bit-exact post-SPIRV-Cross rewrites targeting Apple M-series AGX
register-pressure cliffs:
  - R1: bounds_spec_ssbo_cb() — high-SSBO-density FC 223 (`dm_sb_fits_on`) gate for VS/CS (>16 SSBO loads)
  - R4: strip_nan_uv() — remove redundant isnan UV coordinate select guards
  - R5: strip_safe_ftz() — strip software FTZ guards when f1_keep == 0
  - R6: scalarize_dyn_cb() — flatten dynamic constant-buffer vector subscripts
  - M1: inline_spv_fp() — replace [[clang::optnone]] on spvFAdd/FSub/FMul with always_inline + fp contract(off)
  - CS-1: outline_dm_lg_trip() — outline cold dm_lg_cap abort path (>=2 loop sites)
  - CS-2: exclude_cas_retry_lg() — strip dm_lg_go from CAS spurious-retry loops
"""
from __future__ import annotations

import re

# R1: High-SSBO-density FC 223 (`dm_sb_fits_on`) gate for VS/CS.
# `dmsh_rewrite.sb_fits()` already safely gates `c27` storage bounds tests behind
# `dm_sb_fits_on` (FC 223). On VS/CS shaders with >16 SSBO loads (e.g. KAR/DKB/OoT),
# specializing `dm_sb_fits_on = true` lets AGX -O1 hoist/CSE unconditional SSBO loads
# across basic blocks and explode spill (+153 KB KAR CS, +22.6 KB KAR VS). On PS,
# keeping `dm_sb_fits_on` enabled is a net win across every tested game.
_RE_SSBO_LOAD = re.compile(r'\(\*spvDescriptorSet0\.(?:fp|cp|vp)_s\d+\)\._m0\[')
_RE_DM_SB_FITS_ON = re.compile(
    r'constant\s+bool\s+dm_sb_fits_on\s*=\s*[^;]+;'
)


def is_high_ssbo_density(src: str, threshold: int = 16) -> bool:
    """True when a shader has > threshold SSBO loads (triggers AGX -O1 FC 223 spill blowup)."""
    return len(_RE_SSBO_LOAD.findall(src)) > threshold


def bounds_spec_ssbo_cb(
    src: str,
    ssbo_fc223_threshold: int = 16,
    sb_fits_ok: bool = True,
    stage: str | None = None,
) -> str:
    """R1: Gate `dm_sb_fits_on` (FC 223) off on high-SSBO-density VS/CS shaders.

    Never strips raw `c27`/`c25` bounds checks unconditionally: `dmsh_rewrite.sb_fits()`
    already wraps `c27` storage bounds checks safely behind `dm_sb_fits_on`.
    Leaves `dm_sb_fits [[function_constant(223)]]` intact for
    `is_function_constant_defined(dm_sb_fits)` and keeps `dm_sb_fits_on` active on PS.
    """
    del sb_fits_ok
    if "dm_sb_fits_on" not in src:
        return src
    if stage is None:
        if "fragment " in src or "fp_s" in src:
            stage = "ps"
    if stage == "ps":
        return src
    if not is_high_ssbo_density(src, ssbo_fc223_threshold):
        return src
    return _RE_DM_SB_FITS_ON.sub(
        "constant bool dm_sb_fits_on = false; /* gated: high SSBO density */", src
    )


# R4: Redundant isnan UV coordinate select guards
_RE_NAN_SEL_ANY = re.compile(r'select\(([^,()]+),\s*float[234]?\(0\.0\),\s*isnan\(\1\)\)')
_RE_NAN_SEL_SC = re.compile(r'select\(([^,()]+),\s*0\.0,\s*isnan\(\1\)\)')
_RE_NAN_SEL_SC2 = re.compile(r'select\(0\.0,\s*([^,()]+),\s*!isnan\(\1\)\)')
_RE_ISNAN_BOOL = re.compile(r'^\s*bool\s+(_\d+)\s*=\s*isnan\(([^)]+)\);\s*$')
_RE_ISNAN_TERN = re.compile(r'^(\s*float\s+_\d+\s*=\s*)(_\d+)\s*\?\s*0\.0\s*:\s*([^;]+);\s*$')
_RE_ANY_ASSIGN = re.compile(r'(?<![=!<>])\b([A-Za-z_]\w*)\s*(?:[+\-*/%&|^]?=)(?!=)')

# R5: Software FTZ guards (only safe when f1_keep == 0)
_RE_FTZ_1 = re.compile(r'^\s*float\s+(_\d+)\s*=\s*abs\(([^)]+)\);\s*$')
_RE_FTZ_2 = re.compile(r'^\s*bool\s+(_\d+)\s*=\s*(_\d+)\s*<\s*1\.17549435\d*e-38;\s*$')
_RE_FTZ_2B = re.compile(r'^\s*bool\s+(_\d+)\s*=\s*abs\(([^)]+)\)\s*<\s*1\.17549435\d*e-38;\s*$')
_RE_FTZ_3 = re.compile(r'^(\s*float\s+_\d+\s*=\s*)(_\d+)\s*\?\s*0\.0\s*:\s*([^;]+);\s*$')
# R5b: Non-adjacent safe FTZ predicate (exact subnormal-flush pattern only; never >=, !, or ||)
_RE_R5B_FTZ = re.compile(
    r'(\bbool\s+_\d+\s*=\s*)'
    r'(?:abs\([^();]+\)\s*<\s*1\.17549435\d*e-38f?|1\.17549435\d*e-38f?\s*>\s*abs\([^();]+\))'
    r'\s*;'
)
_RE_R5B_FTZ_VAR = re.compile(
    r'(\bbool\s+_\d+\s*=\s*)'
    r'(?:(_\d+)\s*<\s*1\.17549435\d*e-38f?|1\.17549435\d*e-38f?\s*>\s*(_\d+))'
    r'\s*;'
)


def strip_nan_uv(src: str) -> str:
    """R4: Strip redundant isnan UV coordinate select guards."""
    if "isnan(" not in src:
        return src
    s = _RE_NAN_SEL_ANY.sub(r"\1", src)
    s = _RE_NAN_SEL_SC.sub(r"\1", s)
    s = _RE_NAN_SEL_SC2.sub(r"\1", s)

    if "isnan(" in s:
        lines = s.splitlines()
        isnan_vars: dict[str, str] = {}
        changed = False
        for i, l in enumerate(lines):
            m = _RE_ISNAN_BOOL.match(l)
            if m:
                isnan_vars[m.group(1)] = m.group(2).strip()
                continue
            m2 = _RE_ISNAN_TERN.match(l)
            if m2 and m2.group(2) in isnan_vars and m2.group(3).strip() == isnan_vars[m2.group(2)]:
                lines[i] = f"{m2.group(1)}{m2.group(3)};"
                changed = True
                continue
            # Invalidate any tracked isnan(x) if x (or the bool var) is reassigned.
            for ma in _RE_ANY_ASSIGN.finditer(l):
                lhs = ma.group(1)
                isnan_vars = {bv: xv for bv, xv in isnan_vars.items() if bv != lhs and xv != lhs}
        if changed:
            s = "\n".join(lines) + ("\n" if s.endswith("\n") else "")
    return s


def strip_safe_ftz(src: str, f1_keep: int | None = None) -> str:
    """R5: Strip software FTZ guards strictly when `f1_keep == 0`."""
    if f1_keep != 0 or "1.17549435" not in src:
        return src
    lines = src.splitlines()
    out: list[str] = []
    removed_candidates: list[tuple[str, str]] = []
    i = 0
    n = len(lines)
    changed = False
    while i < n:
        if i + 2 < n:
            m1 = _RE_FTZ_1.match(lines[i])
            if m1:
                m2 = _RE_FTZ_2.match(lines[i + 1])
                m3 = _RE_FTZ_3.match(lines[i + 2])
                if (
                    m2
                    and m3
                    and m2.group(2) == m1.group(1)
                    and m3.group(2) == m2.group(1)
                    and m3.group(3).strip() == m1.group(2).strip()
                ):
                    removed_candidates.append((m1.group(1), lines[i]))
                    removed_candidates.append((m2.group(1), lines[i + 1]))
                    out.append(f"{m3.group(1)}{m3.group(3)};")
                    changed = True
                    i += 3
                    continue
        if i + 1 < n:
            m2b = _RE_FTZ_2B.match(lines[i])
            if m2b:
                m3 = _RE_FTZ_3.match(lines[i + 1])
                if m3 and m3.group(2) == m2b.group(1) and m3.group(3).strip() == m2b.group(2).strip():
                    removed_candidates.append((m2b.group(1), lines[i]))
                    out.append(f"{m3.group(1)}{m3.group(3)};")
                    changed = True
                    i += 2
                    continue
        out.append(lines[i])
        i += 1
    if changed and removed_candidates:
        # Keep any abs/bool declaration whose variable is still referenced elsewhere.
        out_txt = "\n".join(out)
        used = set(re.findall(r'\b(_\d+)\b', out_txt))
        restore = [line for var, line in removed_candidates if var in used]
        if restore:
            # Re-insert before the lines that reference them (keep simple: restore via replay of lines).
            out_re: list[str] = []
            i = 0
            while i < n:
                if i + 2 < n:
                    m1 = _RE_FTZ_1.match(lines[i])
                    if m1:
                        m2 = _RE_FTZ_2.match(lines[i + 1])
                        m3 = _RE_FTZ_3.match(lines[i + 2])
                        if (
                            m2
                            and m3
                            and m2.group(2) == m1.group(1)
                            and m3.group(2) == m2.group(1)
                            and m3.group(3).strip() == m1.group(2).strip()
                        ):
                            if m1.group(1) in used:
                                out_re.append(lines[i])
                            if m2.group(1) in used:
                                out_re.append(lines[i + 1])
                            out_re.append(f"{m3.group(1)}{m3.group(3)};")
                            i += 3
                            continue
                if i + 1 < n:
                    m2b = _RE_FTZ_2B.match(lines[i])
                    if m2b:
                        m3 = _RE_FTZ_3.match(lines[i + 1])
                        if m3 and m3.group(2) == m2b.group(1) and m3.group(3).strip() == m2b.group(2).strip():
                            if m2b.group(1) in used:
                                out_re.append(lines[i])
                            out_re.append(f"{m3.group(1)}{m3.group(3)};")
                            i += 2
                            continue
                out_re.append(lines[i])
                i += 1
            out = out_re
    res = "\n".join(out) + ("\n" if src.endswith("\n") else "") if changed else src
    if "1.17549435" in res:
        def _is_safe_r5b_use(text: str, bvar: str, def_start: int, def_end: int, x_expr: str) -> bool:
            x_norm = x_expr.strip()
            if not x_norm:
                return False
            bv = re.escape(bvar)
            # bvar must not be reassigned or declared again anywhere else.
            for ma in _RE_ANY_ASSIGN.finditer(text):
                if ma.group(1) == bvar and not (def_start <= ma.start() < def_end):
                    return False
            all_occ = [(m.start(), m.end()) for m in re.finditer(rf"\b{bv}\b", text)]
            other_occ = [sp for sp in all_occ if not (def_start <= sp[0] < def_end)]
            if not other_occ:
                return False
            x_re = re.escape(x_norm)
            safe_pat = re.compile(
                rf"(?:\(\s*)?(?P<b1>{bv})(?:\s*\))?\s*\?\s*0\.0f?\s*:\s*{x_re}\b"
                rf"|(?:\(\s*)?!\s*(?P<b2>{bv})(?:\s*\))?\s*\?\s*{x_re}\s*:\s*0\.0f?(?![0-9.])"
                rf"|\bselect\s*\(\s*{x_re}\s*,\s*0\.0f?\s*,\s*(?P<b3>{bv})\s*\)"
                rf"|\bselect\s*\(\s*0\.0f?\s*,\s*{x_re}\s*,\s*!\s*(?P<b4>{bv})\s*\)"
            )
            x_vars = set(re.findall(r"\b[A-Za-z_]\w*\b", x_norm))
            covered: set[tuple[int, int]] = set()
            for ms in safe_pat.finditer(text):
                if ms.start() < def_end:
                    return False
                # Verify no variable in x_expr is mutated between def_end and use.
                if x_vars:
                    between = text[def_end:ms.start()]
                    for ma in _RE_ANY_ASSIGN.finditer(between):
                        if ma.group(1) in x_vars:
                            return False
                for grp in ("b1", "b2", "b3", "b4"):
                    sp = ms.span(grp)
                    if sp[0] != -1:
                        covered.add(sp)
            return all(sp in covered for sp in other_occ)

        # Direct form: bool _N = abs(x) < 1.17549435e-38f?; (or reversed >)
        _re_r5b_direct = re.compile(
            r"(?P<lhs>\bbool\s+(?P<bv>_\d+)\s*=\s*)"
            r"(?:abs\((?P<x1>[^();]+)\)\s*<\s*1\.17549435\d*e-38f?|1\.17549435\d*e-38f?\s*>\s*abs\((?P<x2>[^();]+)\))"
            r"\s*;"
        )
        repl_direct: list[tuple[int, int, str]] = []
        for md in _re_r5b_direct.finditer(res):
            bv = md.group("bv")
            x_expr = md.group("x1") or md.group("x2") or ""
            if _is_safe_r5b_use(res, bv, md.start(), md.end(), x_expr):
                repl_direct.append((md.start(), md.end(), f"{md.group('lhs')}false;"))
        if repl_direct:
            for s, e, txt in reversed(repl_direct):
                res = res[:s] + txt + res[e:]
            changed = True

        # Indirect form: float _A = abs(x); ... bool _N = _A < 1.17549435e-38f?;
        if "1.17549435" in res:
            abs_exprs: dict[str, str] = {}
            for line in res.splitlines():
                m_abs = _RE_FTZ_1.match(line)
                if m_abs:
                    abs_exprs[m_abs.group(1)] = m_abs.group(2).strip()
            if abs_exprs:
                _re_r5b_var_cap = re.compile(
                    r"(?P<lhs>\bbool\s+(?P<bv>_\d+)\s*=\s*)"
                    r"(?:(?P<v1>_\d+)\s*<\s*1\.17549435\d*e-38f?|1\.17549435\d*e-38f?\s*>\s*(?P<v2>_\d+))"
                    r"\s*;"
                )
                repl_var: list[tuple[int, int, str]] = []
                for mv in _re_r5b_var_cap.finditer(res):
                    v = mv.group("v1") or mv.group("v2")
                    if v in abs_exprs and _is_safe_r5b_use(
                        res, mv.group("bv"), mv.start(), mv.end(), abs_exprs[v]
                    ):
                        repl_var.append((mv.start(), mv.end(), f"{mv.group('lhs')}false;"))
                if repl_var:
                    for s, e, txt in reversed(repl_var):
                        res = res[:s] + txt + res[e:]
                    changed = True
    return res if changed else src


def _replace_fn_body(src: str, header_prefix: str, new_def: str) -> tuple[str, int]:
    lines = src.splitlines()
    out: list[str] = []
    i = 0
    n = 0
    while i < len(lines):
        if lines[i].startswith(header_prefix):
            out.append(new_def)
            i += 1
            while i < len(lines) and lines[i] != "}":
                i += 1
            i += 1
            n += 1
            continue
        out.append(lines[i])
        i += 1
    return "\n".join(out) + ("\n" if src.endswith("\n") else ""), n


def outline_dm_lg_trip(src: str, min_sites: int = 2) -> str:
    """CS-1: Outline the cold `n == 262144u` abort path of `dm_lg_cap` into a noinline helper.

    Gated to shaders with >= `min_sites` loop-guard call sites so single-loop
    shaders avoid the AGX callee-save call-frame slot overhead.
    """
    if "bool dm_lg_cap(" not in src:
        return src
    if "dm_lg_inline" in src:
        return src
    m_main = re.search(r'\bkernel\s+void\s+main0\s*\(', src)
    if not m_main:
        return src
    sites = len(re.findall(r'\bdm_lg_(?:cap|go)\s*\(', src[m_main.start():]))
    if sites < min_sites:
        return src
    m_cap = re.search(
        r"static inline __attribute__\(\(always_inline\)\) bool dm_lg_cap\([^)]*\)\s*\{[^}]*?\b(\d+u?)\b[^}]*\}",
        src,
        re.S,
    )
    cap_lit = m_cap.group(1) if m_cap else "262144u"
    if not cap_lit.endswith("u"):
        cap_lit += "u"
    new_cap = f"""static __attribute__((noinline)) bool dm_lg_trip(device dm_loop_state& s, uint site)
{{
    atomic_fetch_min_explicit(&s.hit, site, memory_order_relaxed);
    atomic_store_explicit(s.abort, 1u, memory_order_relaxed);
    return false;
}}
static inline __attribute__((always_inline)) bool dm_lg_cap(thread uint& n, device dm_loop_state& s, uint site)
{{
    if (++n < {cap_lit}) return true;
    return (n == {cap_lit}) ? dm_lg_trip(s, site) : false;
}}"""
    res, n = _replace_fn_body(
        src,
        "static inline __attribute__((always_inline)) bool dm_lg_cap(",
        new_cap,
    )
    return res if n else src


_RE_CAS_LG_GO = re.compile(r'\s*&&\s*dm_lg_go\([^)]*\)(?:\s*/\*[^*]*\*/)?')


def exclude_cas_retry_lg(src: str) -> str:
    """CS-2: Strip `&& dm_lg_go(...)` from inner CAS spurious-retry loops."""
    if "atomic_compare_exchange_weak_explicit(" not in src or "dm_lg_go(" not in src:
        return src
    lines = src.splitlines()
    out: list[str] = []
    changed = False
    for l in lines:
        if "atomic_compare_exchange_weak_explicit(" in l and "dm_lg_go(" in l:
            nl = _RE_CAS_LG_GO.sub("", l)
            if nl != l:
                changed = True
                out.append(nl)
                continue
        out.append(l)
    if not changed:
        return src
    return "\n".join(out) + ("\n" if src.endswith("\n") else "")


# R6: Scalar Dynamic CB Load on float4 CBs (fp|cp|vp)_c0..(fp|cp|vp)_c24
_RE_DYN_CB_SCALAR = re.compile(
    r'\(\*spvDescriptorSet0\.((?:fp|cp|vp)_c(?:[0-9]|1[0-9]|2[0-4]))\)\._m0\[([^\[\]]+)\]\[([^\[\]]+)\]'
)


def scalarize_dyn_cb(src: str) -> str:
    """Flatten dynamic `(fp|cp|vp)_cN._m0[vec][comp]` subscripts to scalar float indexing.

    Only rewrites when `comp` is dynamic (not a plain `0..3` literal) so static
    vector lane accesses remain untouched.
    """
    if ("fp_c" not in src and "cp_c" not in src and "vp_c" not in src) or "._m0[" not in src:
        return src
    # Verify _m0 is declared as a float4 array on the target constant buffer struct.
    float4_cbs: set[str] = set()
    for cb_name in set(m.group(1) for m in _RE_DYN_CB_SCALAR.finditer(src)):
        m_decl = re.search(rf"\b(?:constant\s+|const\s+)?([A-Za-z_]\w*)\s*\*?\s*{re.escape(cb_name)}\b", src)
        if not m_decl:
            continue
        ty_name = m_decl.group(1)
        m_st = re.search(rf"struct\s+{re.escape(ty_name)}\s*\{{([^}}]*)\}};", src, re.S)
        if m_st and re.search(r"\bfloat4\s+_m0\s*\[", m_st.group(1)):
            float4_cbs.add(cb_name)
    if not float4_cbs:
        return src

    def _repl(m: re.Match[str]) -> str:
        cb, vec, comp = m.group(1), m.group(2).strip(), m.group(3).strip()
        if cb not in float4_cbs or re.fullmatch(r'[0-3]u?', comp):
            return m.group(0)
        return (
            f"((constant float*)(*spvDescriptorSet0.{cb})._m0)"
            f"[((uint({vec})) << 2u) | (uint({comp}) & 3u)]"
        )

    return _RE_DYN_CB_SCALAR.sub(_repl, src)


# M1: Replace [[clang::optnone]] on spvFAdd/spvFSub/spvFMul with
# #pragma clang fp contract(off) + static inline __attribute__((always_inline))
_RE_M1_SPV_FP = re.compile(
    r"(?m)^(?P<tmpl>template<[^\n]+>\s*\n)?"
    r"\[\[clang::optnone\]\]\s+"
    r"(?P<ret>[^\n]+?)\s+"
    r"(?P<name>spvF(?:Add|Sub|Mul))"
    r"(?P<sig>\([^\n]*\)\s*\n\{[^{}]*\})"
)


def inline_spv_fp(src: str) -> str:
    """M1: Inline [[clang::optnone]] spvFAdd/spvFSub/spvFMul with fp contract(off)."""
    if "optnone" not in src or (
        "spvFAdd" not in src and "spvFSub" not in src and "spvFMul" not in src
    ):
        return src

    def _repl(m: re.Match[str]) -> str:
        tmpl = m.group("tmpl") or ""
        ret = m.group("ret").strip()
        name = m.group("name")
        sig = m.group("sig")
        lb = sig.find("{")
        if lb == -1:
            return m.group(0)
        sig_hdr = sig[:lb + 1]
        sig_body = sig[lb + 1:]
        return (
            f"{tmpl}"
            f"static inline __attribute__((always_inline)) {ret} {name}{sig_hdr}\n"
            f"    #pragma clang fp contract(off){sig_body}"
        )

    return _RE_M1_SPV_FP.sub(_repl, src)
