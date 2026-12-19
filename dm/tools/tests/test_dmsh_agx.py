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


if __name__ == "__main__":
    unittest.main()
