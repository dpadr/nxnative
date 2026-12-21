"""Unit tests for dmsh_half_storage.py (storage-only half register compression)."""
from pathlib import Path
import sys
import unittest

TOOLS = Path(__file__).resolve().parents[2] / 'gfx' / 'tools'
sys.path.insert(0, str(TOOLS))

import dmsh_half_storage as hs  # noqa: E402


class TestHalfStorage(unittest.TestCase):
    def test_zero_loop_shader_is_bit_identical(self):
        src = (
            "fragment float4 main0(float4 pos [[position]]) {\n"
            "    float a = pos.x * 2.0;\n"
            "    float b = precise::clamp(a, 0.0, 1.0);\n"
            "    float c = a + b;\n"
            "    return float4(c, c, c, 1.0);\n"
            "}\n"
        )
        out, st = hs.apply_storage_half(src)
        self.assertEqual(out, src)
        self.assertEqual(st.loops, 0)
        self.assertEqual(st.reason, "no_loops")
        self.assertEqual(st.narrowed_total, 0)

    def test_scientific_notation_literal_extraction(self):
        lits = hs._extract_float_literals("x + 1.0e-6 + 2.5e+3 - 1e-07")
        self.assertAlmostEqual(lits[0], 1.0e-6)
        self.assertAlmostEqual(lits[1], 2.5e+3)
        self.assertAlmostEqual(lits[2], 1e-07)
        self.assertTrue(hs._has_tiny_epsilon_or_huge_const("a + 1.0e-6"))
        self.assertTrue(hs._has_tiny_epsilon_or_huge_const("a + 1e-07"))
        self.assertFalse(hs._has_tiny_epsilon_or_huge_const("a + 0.5"))

    def test_phase_d_clamp01_to_saturate(self):
        src = "    float x = precise::clamp(a + b, 0.0, 1.0);\n"
        out, n = hs._fold_clamp01_to_saturate(src)
        self.assertEqual(n, 1)
        self.assertIn("saturate(a + b)", out)

    def test_build_wiring_and_chain_membership(self):
        build_src = (TOOLS / 'dmsh_build.py').read_text()
        self.assertIn("import c1_guard, dmsh_alpha, dmsh_logic, dmsh_geometry, dmsh_tess, dmsh_atomic, dmsh_wide, dmsh_agx, dmsh_idioms, dmsh_loop, dmsh_half_storage,", build_src)
        self.assertIn("DMSH_HALF_STORAGE", build_src)
        self.assertIn("dmsh_half_storage.apply_storage_half(src)", build_src)
        chain_src = (TOOLS / 'dmsh_chain.py').read_text()
        self.assertIn("'tools/dmsh_half_storage.py'", chain_src)


if __name__ == '__main__':
    unittest.main()
