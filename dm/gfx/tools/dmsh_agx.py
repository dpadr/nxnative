#!/usr/bin/env python3
"""AGX target-lowering MSL passes (T-401).

Clean, bit-exact post-SPIRV-Cross rewrites targeting Apple M-series AGX
register-pressure cliffs:
  - R6: scalarize_dyn_cb() — flatten dynamic constant-buffer vector subscripts
"""
from __future__ import annotations

import re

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
