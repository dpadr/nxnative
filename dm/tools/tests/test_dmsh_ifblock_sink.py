"""Unit tests for dmsh_ifblock_sink.py (R11-ifblock pure read-only if-block sinking)."""
from pathlib import Path
import sys
import unittest

TOOLS = Path(__file__).resolve().parents[2] / 'gfx' / 'tools'
sys.path.insert(0, str(TOOLS))

import dmsh_ifblock_sink as ifb  # noqa: E402


class TestIfblockSink(unittest.TestCase):
    def test_no_qualifying_cluster_is_unchanged(self):
        src = (
            "vertex float4 main0(uint vid [[vertex_id]]) {\n"
            "    float a = float(vid);\n"
            "    if (a > 0.0) {\n"
            "        a = a + 1.0;\n"
            "    }\n"
            "    return float4(a, a, a, 1.0);\n"
            "}\n"
        )
        out, plans = ifb.sink_msl(src)
        self.assertEqual(out, src)
        self.assertEqual(plans, [])

    def test_build_wiring_and_chain_membership(self):
        build_src = (TOOLS / 'dmsh_build.py').read_text()
        self.assertIn("dmsh_ifblock_sink", build_src)
        self.assertIn("DMSH_IFBLOCK_SINK", build_src)
        self.assertIn("dmsh_ifblock_sink.sink_msl(src)", build_src)
        chain_src = (TOOLS / 'dmsh_chain.py').read_text()
        self.assertIn("'tools/dmsh_ifblock_sink.py'", chain_src)


if __name__ == '__main__':
    unittest.main()
