#!/usr/bin/env python3
"""Unit tests for AGX target-lowering MSL passes (dmsh_agx.py)."""
from __future__ import annotations

import pathlib
import sys
import unittest

TOOLS_DIR = pathlib.Path(__file__).resolve().parents[2] / "gfx" / "tools"
sys.path.insert(0, str(TOOLS_DIR))

import dmsh_agx  # noqa: E402


class TestScalarizeDynCB(unittest.TestCase):
    def test_dynamic_comp_rewritten(self) -> None:
        src = "float v = (*spvDescriptorSet0.fp_c3)._m0[_10][_11];\n"
        out = dmsh_agx.scalarize_dyn_cb(src)
        self.assertEqual(
            out,
            "float v = ((constant float*)(*spvDescriptorSet0.fp_c3)._m0)[((uint(_10)) << 2u) | (uint(_11) & 3u)];\n",
        )

    def test_static_comp_untouched(self) -> None:
        src = "float v = (*spvDescriptorSet0.fp_c3)._m0[_10][2u];\n"
        self.assertEqual(dmsh_agx.scalarize_dyn_cb(src), src)

    def test_cb24_in_range_cb25_untouched(self) -> None:
        src24 = "float a = (*spvDescriptorSet0.fp_c24)._m0[_1][_2];\n"
        self.assertIn("(constant float*)", dmsh_agx.scalarize_dyn_cb(src24))
        src25 = "float b = (*spvDescriptorSet0.fp_c25)._m0[_1][_2];\n"
        self.assertEqual(dmsh_agx.scalarize_dyn_cb(src25), src25)


class TestStripNanUV(unittest.TestCase):
    def test_vector_select(self) -> None:
        src = "float2 uv = select(_12, float2(0.0), isnan(_12));\n"
        self.assertEqual(dmsh_agx.strip_nan_uv(src), "float2 uv = _12;\n")

    def test_scalar_select_variants(self) -> None:
        self.assertEqual(
            dmsh_agx.strip_nan_uv("float u = select(x, 0.0, isnan(x));\n"),
            "float u = x;\n",
        )
        self.assertEqual(
            dmsh_agx.strip_nan_uv("float u = select(0.0, x, !isnan(x));\n"),
            "float u = x;\n",
        )

    def test_bool_ternary(self) -> None:
        src = "bool _1 = isnan(_0);\nfloat _2 = _1 ? 0.0 : _0;\n"
        self.assertEqual(
            dmsh_agx.strip_nan_uv(src),
            "bool _1 = isnan(_0);\nfloat _2 = _0;\n",
        )


class TestStripSafeFTZ(unittest.TestCase):
    def test_gated_off_by_default_and_nonzero(self) -> None:
        src = (
            "float _1 = abs(_0);\n"
            "bool _2 = _1 < 1.1754943508222875e-38;\n"
            "float _3 = _2 ? 0.0 : _0;\n"
        )
        self.assertEqual(dmsh_agx.strip_safe_ftz(src), src)
        self.assertEqual(dmsh_agx.strip_safe_ftz(src, f1_keep=1), src)

    def test_strips_when_f1_keep_zero(self) -> None:
        src = (
            "float _1 = abs(_0);\n"
            "bool _2 = _1 < 1.1754943508222875e-38;\n"
            "float _3 = _2 ? 0.0 : _0;\n"
        )
        self.assertEqual(dmsh_agx.strip_safe_ftz(src, f1_keep=0), "float _3 = _0;\n")

    def test_two_line_form(self) -> None:
        src = (
            "bool _2 = abs(_0) < 1.17549435e-38;\n"
            "float _3 = _2 ? 0.0 : _0;\n"
        )
        self.assertEqual(dmsh_agx.strip_safe_ftz(src, f1_keep=0), "float _3 = _0;\n")


if __name__ == "__main__":
    unittest.main()
