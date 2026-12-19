#!/usr/bin/env python3
"""AGX target-lowering MSL passes (T-401).

Clean, bit-exact post-SPIRV-Cross rewrites targeting Apple M-series AGX
register-pressure cliffs:
  - R1/R2: bounds_spec_ssbo_cb() — SSBO select/ternary bounds-spec, c25_fits, and high-SSBO FC 223 gate
  - R4: strip_nan_uv() — remove redundant isnan UV coordinate select guards
  - R5: strip_safe_ftz() — strip software FTZ guards when f1_keep == 0
  - R6: scalarize_dyn_cb() — flatten dynamic constant-buffer vector subscripts
  - M1: inline_spv_fp() — replace [[clang::optnone]] on spvFAdd/FSub/FMul with always_inline + fp contract(off)
  - CS-1: outline_dm_lg_trip() — outline cold dm_lg_cap abort path (>=2 loop sites)
  - CS-2: exclude_cas_retry_lg() — strip dm_lg_go from CAS spurious-retry loops
"""
from __future__ import annotations

import re

# R1: Both constant and const device _dmw wide loads + select(0u, (fp|cp|vp)_sN._m0[...], _B) + ternary SSBO
_RE_DMW_WIDE_BOTH = re.compile(
    r'^(\s*packed_uint[234]\s+_dmw\d+\s*=\s*)_dmw\d+_in\s*\?\s*'
    r'(\*\((?:constant|const\s+device)\s+packed_uint[234]\*\)&\(\*spvDescriptorSet0\.(?:fp|cp|vp)_s\d+\)\._m0\[[^\]]+\])\s*:\s*'
    r'packed_uint[234]\(.*\);$'
)
_RE_DMW_IN = re.compile(r'^\s*bool\s+_dmw\d+_in\s*=.*(?:fp|cp|vp)_c27.*;$')
_RE_SCALAR_SSBO_TERN = re.compile(
    r'(_\d+)\s*\?\s*(\(\*spvDescriptorSet0\.(?:fp|cp|vp)_s\d+\)\._m0\[)\1\s*\?\s*([^\]:]+?)\s*:\s*0(\])\s*:\s*0u'
)
_RE_SCALAR_SSBO_SEL = re.compile(
    r'select\(\s*0u\s*,\s*(\(\*spvDescriptorSet0\.(?:fp|cp|vp)_s\d+\)\._m0\[)(_\d+)\s*\?\s*([^\]:]+?)\s*:\s*0(\])\s*,\s*\2\s*\)'
)
_RE_SCALAR_SSBO_SEL2 = re.compile(
    r'select\(\s*0u\s*,\s*(\(\*spvDescriptorSet0\.(?:fp|cp|vp)_s\d+\)\._m0\[[^\]]+\])\s*,\s*(_\d+)\s*\)'
)
_RE_C27_BOOL = re.compile(
    r'^\s*bool\s+(_\d+)\s*=\s*\(.*(?:fp|cp|vp)_c27.*\)\s*<\s*\(\*spvDescriptorSet0\.(?:fp|cp|vp)_c27\).*;$'
)
# R2: Dynamic CB bounds-spec ((fp|cp|vp)_c25)
_RE_C25_FITS = re.compile(
    r'^(\s*bool\s+_\d+\s*=\s*)uint\([^)]+\)\s*<\s*\(\(\*spvDescriptorSet0\.(?:fp|cp|vp)_c25\)\._m0\[\d+\]\.[xyzw]\s*>>\s*4u\);$'
)
_RE_SSBO_LOAD = re.compile(r'\(\*spvDescriptorSet0\.(?:fp|cp|vp)_s\d+\)\._m0\[')
_RE_DM_SB_FITS_ON = re.compile(
    r'constant\s+bool\s+dm_sb_fits_on\s*=\s*[^;]+;'
)


def is_high_ssbo_density(src: str, threshold: int = 16) -> bool:
    """True when a shader has > threshold SSBO loads (triggers AGX -O1 FC 223 spill blowup)."""
    return len(_RE_SSBO_LOAD.findall(src)) > threshold


def bounds_spec_ssbo_cb(src: str, ssbo_fc223_threshold: int = 16) -> str:
    """R1/R2: Simplify SSBO select/ternary bounds checks and (fp|cp|vp)_c25 dynamic CB bounds checks.

    On high-SSBO-density shaders (> `ssbo_fc223_threshold` SSBO loads), gates off
    `dm_sb_fits_on` (FC 223) while keeping R1 scalar SSBO stripping active
    (matching Phase 3.8A `exact_plus_R5b` which killed +45.5% real PS spill).
    """
    if (
        "fp_s" not in src
        and "cp_s" not in src
        and "vp_s" not in src
        and "fp_c25" not in src
        and "cp_c25" not in src
        and "vp_c25" not in src
        and "fp_c27" not in src
        and "cp_c27" not in src
        and "vp_c27" not in src
        and "dm_sb_fits" not in src
    ):
        return src
    gate_high_ssbo = is_high_ssbo_density(src, ssbo_fc223_threshold)
    lines = src.splitlines()
    out: list[str] = []
    dmw_wide = 0
    tern_ssbo = 0
    sel_ssbo = 0
    c25_fits = 0
    removed_dmw_in = False

    c27_bools: set[str] = set()
    for l in lines:
        mc = _RE_C27_BOOL.match(l)
        if mc:
            c27_bools.add(mc.group(1))

    for l in lines:
        if _RE_DMW_IN.match(l):
            removed_dmw_in = True
            continue
        m = _RE_DMW_WIDE_BOTH.match(l)
        if m:
            dmw_wide += 1
            out.append(f"{m.group(1)}{m.group(2)};")
            continue
        if "fp_s" in l or "cp_s" in l or "vp_s" in l:
            if ": 0u" in l:
                nl, n = _RE_SCALAR_SSBO_TERN.subn(r"\2\3\4", l)
                if n:
                    tern_ssbo += n
                    l = nl
            if "select(0u," in l:
                nl, n = _RE_SCALAR_SSBO_SEL.subn(r"\1\3\4", l)
                if n:
                    sel_ssbo += n
                    l = nl
                if "select(0u," in l and c27_bools:
                    def _repl_s2(m2: re.Match[str]) -> str:
                        nonlocal sel_ssbo
                        if m2.group(2) in c27_bools:
                            sel_ssbo += 1
                            return m2.group(1)
                        return m2.group(0)
                    l = _RE_SCALAR_SSBO_SEL2.sub(_repl_s2, l)
        if "fp_c25" in l or "cp_c25" in l or "vp_c25" in l:
            mc = _RE_C25_FITS.match(l)
            if mc:
                c25_fits += 1
                out.append(f"{mc.group(1)}true;")
                continue
        out.append(l)

    if dmw_wide or tern_ssbo or sel_ssbo:
        txt = "\n".join(out)
        used: dict[str, int] = {}
        for v in re.findall(r'\b(_\d+)\b', txt):
            used[v] = used.get(v, 0) + 1
        out2: list[str] = []
        for l in out:
            m = _RE_C27_BOOL.match(l)
            if m and used.get(m.group(1), 0) == 1:
                continue
            out2.append(l)
        out = out2

    res = "\n".join(out) + ("\n" if src.endswith("\n") else "")
    if not (dmw_wide or tern_ssbo or sel_ssbo or c25_fits or removed_dmw_in):
        res = src

    # Gate dm_sb_fits_on off on high-SSBO-density pipelines while leaving the
    # dm_sb_fits [[function_constant(223)]] declaration intact for
    # is_function_constant_defined(dm_sb_fits).
    if "dm_sb_fits_on" in res and gate_high_ssbo:
        res = _RE_DM_SB_FITS_ON.sub(
            "constant bool dm_sb_fits_on = false; /* gated: high SSBO density */", res
        )
    return res


# R4: Redundant isnan UV coordinate select guards
_RE_NAN_SEL_VEC = re.compile(r'select\((_\d+),\s*float[234]\(0\.0\),\s*isnan\(\1\)\)')
_RE_NAN_SEL_ANY = re.compile(r'select\(([^,()]+),\s*float[234]?\(0\.0\),\s*isnan\(\1\)\)')
_RE_NAN_SEL_SC = re.compile(r'select\(([^,()]+),\s*0\.0,\s*isnan\(\1\)\)')
_RE_NAN_SEL_SC2 = re.compile(r'select\(0\.0,\s*([^,()]+),\s*!isnan\(\1\)\)')
_RE_ISNAN_BOOL = re.compile(r'^\s*bool\s+(_\d+)\s*=\s*isnan\(([^)]+)\);\s*$')
_RE_ISNAN_TERN = re.compile(r'^(\s*float\s+_\d+\s*=\s*)(_\d+)\s*\?\s*0\.0\s*:\s*([^;]+);\s*$')

# R5: Software FTZ guards (only safe when f1_keep == 0)
_RE_FTZ_1 = re.compile(r'^\s*float\s+(_\d+)\s*=\s*abs\(([^)]+)\);\s*$')
_RE_FTZ_2 = re.compile(r'^\s*bool\s+(_\d+)\s*=\s*(_\d+)\s*<\s*1\.17549435\d*e-38;\s*$')
_RE_FTZ_2B = re.compile(r'^\s*bool\s+(_\d+)\s*=\s*abs\(([^)]+)\)\s*<\s*1\.17549435\d*e-38;\s*$')
_RE_FTZ_3 = re.compile(r'^(\s*float\s+_\d+\s*=\s*)(_\d+)\s*\?\s*0\.0\s*:\s*([^;]+);\s*$')
# R5b: Non-adjacent safe FTZ predicate (sets bool FTZ check to false when f1_keep == 0)
_RE_R5B_FTZ = re.compile(r'(\bbool\s+_\d+\s*=\s*)[^;]*1\.17549435\d*e-38[^;]*;')


def strip_nan_uv(src: str) -> str:
    """R4: Strip redundant isnan UV coordinate select guards."""
    if "isnan(" not in src:
        return src
    s = _RE_NAN_SEL_VEC.sub(r"\1", src)
    s = _RE_NAN_SEL_ANY.sub(r"\1", s)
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
        if changed:
            s = "\n".join(lines) + ("\n" if s.endswith("\n") else "")
    return s


def strip_safe_ftz(src: str, f1_keep: int | None = None) -> str:
    """R5: Strip software FTZ guards strictly when `f1_keep == 0`."""
    if f1_keep != 0 or "1.17549435" not in src:
        return src
    lines = src.splitlines()
    out: list[str] = []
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
                    out.append(f"{m3.group(1)}{m3.group(3)};")
                    changed = True
                    i += 3
                    continue
        if i + 1 < n:
            m2b = _RE_FTZ_2B.match(lines[i])
            if m2b:
                m3 = _RE_FTZ_3.match(lines[i + 1])
                if m3 and m3.group(2) == m2b.group(1) and m3.group(3).strip() == m2b.group(2).strip():
                    out.append(f"{m3.group(1)}{m3.group(3)};")
                    changed = True
                    i += 2
                    continue
        out.append(lines[i])
        i += 1
    res = "\n".join(out) + ("\n" if src.endswith("\n") else "") if changed else src
    if "1.17549435" in res:
        res_r5b, n_r5b = _RE_R5B_FTZ.subn(r"\1false;", res)
        if n_r5b:
            res = res_r5b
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
    sites = len(re.findall(r'\bdm_lg_(?:cap|go)\s*\(', src))
    # Subtract the function definitions themselves (at most 1 each of cap/go)
    defs = len(re.findall(r'\bbool\s+dm_lg_(?:cap|go)\s*\(', src))
    if (sites - defs) < min_sites:
        return src
    new_cap = """static __attribute__((noinline)) bool dm_lg_trip(device dm_loop_state& s, uint site)
{
    atomic_fetch_min_explicit(&s.hit, site, memory_order_relaxed);
    atomic_store_explicit(s.abort, 1u, memory_order_relaxed);
    return false;
}
static inline __attribute__((always_inline)) bool dm_lg_cap(thread uint& n, device dm_loop_state& s, uint site)
{
    if (++n < 262144u) return true;
    return (n == 262144u) ? dm_lg_trip(s, site) : false;
}"""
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

    def _repl(m: re.Match[str]) -> str:
        cb, vec, comp = m.group(1), m.group(2).strip(), m.group(3).strip()
        if re.fullmatch(r'[0-3]u?', comp):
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
        return (
            "#pragma clang fp contract(off)\n"
            f"{tmpl}"
            f"static inline __attribute__((always_inline)) {ret} {name}{sig}\n"
            "#pragma clang fp contract(on)"
        )

    return _RE_M1_SPV_FP.sub(_repl, src)
