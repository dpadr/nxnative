#!/usr/bin/env python3
"""AGX target-lowering MSL passes (T-401).

Clean, bit-exact post-SPIRV-Cross rewrites targeting Apple M-series AGX
register-pressure cliffs:
  - R6: scalarize_dyn_cb() — flatten dynamic constant-buffer vector subscripts
  - R4: strip_nan_uv() — remove redundant isnan UV coordinate select guards
  - R5: strip_safe_ftz() — strip software FTZ guards when f1_keep == 0
"""
from __future__ import annotations

import re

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
    if not changed:
        return src
    return "\n".join(out) + ("\n" if src.endswith("\n") else "")


# R6: Scalar Dynamic CB Load on float4 CBs fp_c0..fp_c24
_RE_DYN_CB_SCALAR = re.compile(
    r'\(\*spvDescriptorSet0\.(fp_c(?:[0-9]|1[0-9]|2[0-4]))\)\._m0\[([^\[\]]+)\]\[([^\[\]]+)\]'
)


def scalarize_dyn_cb(src: str) -> str:
    """Flatten dynamic `fp_cN._m0[vec][comp]` subscripts to scalar float indexing.

    Only rewrites when `comp` is dynamic (not a plain `0..3` literal) so static
    vector lane accesses remain untouched.
    """
    if "fp_c" not in src or "._m0[" not in src:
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
