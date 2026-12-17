#!/usr/bin/env python3
"""Unit tests for research/hotset-5way (synthetic inputs, no GPU or game files)."""
from __future__ import annotations

import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

TOOL_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(TOOL_DIR))

import decode_maxwell  # noqa: E402
import gen_ustack_ab9  # noqa: E402


class TestGenUstackAb9(unittest.TestCase):
    def test_u6a_pool_clamp_strip(self):
        src = "auto t = spvDescriptorSet0.t0[dm_pool_mark(spvDescriptorSet0.t0, min(idx, spvDescriptorSet0.t0->n))];\n"
        out, info = gen_ustack_ab9.rewrite_u6a_clamp(src)
        self.assertEqual(info["u6a_tex_clamps"], 1)
        self.assertIn("spvDescriptorSet0.t0[idx]", out)
        self.assertNotIn("dm_pool_mark", out)

    def test_u6b_c25_select_strip(self):
        src = (
            "    bool _10 = uint(_11) < ((*spvDescriptorSet0.u_c25)._m0[0].x >> 4u);\n"
            "    float4 _12 = select(float4(0.0), (*spvDescriptorSet0.u_c25)._m0[_10 ? _11 : 0][0], _10);\n"
        )
        out, info = gen_ustack_ab9.rewrite_u6b_unguard(src)
        self.assertEqual(info["u6b_selects"], 1)
        self.assertEqual(info["u6b_guards_dropped"], 1)
        self.assertIn("(*spvDescriptorSet0.u_c25)._m0[_11][0]", out)
        self.assertNotIn("bool _10", out)

    def test_ab9_dm_body_main0(self):
        src = (
            "struct main0_out\n{\n    float4 out_var_SV_Target0 [[color(0)]];\n};\n\n"
            "static inline __attribute__((always_inline))\n"
            "main0_out dm_body_main0(float x)\n"
            "{\n"
            "    main0_out out = {};\n"
            "    if (x < 0.0)\n    {\n        discard_fragment();\n    }\n"
            "    out.out_var_SV_Target0 = float4(x);\n"
            "    return out;\n"
            "}\n\n"
            "fragment main0_out main0(float x [[user(locn0)]])\n"
            "{\n"
            "    main0_out out = dm_body_main0(x);\n"
            "    return out;\n"
            "}\n"
        )
        res = gen_ustack_ab9.apply_ab9("deadbeef", src)
        self.assertIsNotNone(res)
        new_src, info = res
        self.assertEqual(info["ab9_mode"], "dm_body_main0")
        self.assertEqual(info["ab9_discards_rewritten"], 1)
        self.assertIn("thread bool& dm_killed", new_src)
        self.assertIn(gen_ustack_ab9.HOISTED_GUARD_LINE, new_src)

    def test_ab9_void_main0_injects_fragcoord_and_skips_stub(self):
        stub = "fragment void main0()\n{\n    discard_fragment();\n}\n"
        self.assertIsNone(gen_ustack_ab9.apply_ab9("stub0", stub))

        src = (
            "fragment void main0(float a [[user(locn0)]])\n"
            "{\n"
            "    if (a > 0.5)\n"
            "    {\n"
            "        return;\n"
            "    }\n"
            "    discard_fragment();\n"
            "}\n"
        )
        res = gen_ustack_ab9.apply_ab9("void1", src)
        self.assertIsNotNone(res)
        new_src, info = res
        self.assertEqual(info["ab9_mode"], "void_main0")
        self.assertIn("float4 gl_FragCoord [[position]]", new_src)
        self.assertIn(gen_ustack_ab9.HOISTED_GUARD_LINE, new_src)


class TestCompare5Way(unittest.TestCase):
    def test_synthetic_hotset_compare(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            (d / "keys_by_stage.tsv").write_text(
                "key\tstage\tms_f_sum\tcount_f_sum\n"
                "kps1\tPS\t1.5\t10\n"
                "kvs1\tVS\t0.8\t10\n"
            )
            (d / "pairs.tsv").write_text(
                "vs_key\tps_key\tms_f\tcount_f\tpasses\n"
                "kvs1\tkps1\t0.8\t10\t1\n"
            )
            (d / "sm53.tsv").write_text(
                "key\tsm86_regs\tsph_lmem\tinsts\tldl\tstl\n"
                "kps1\t48\t0\t120\t0\t0\n"
                "kvs1\t32\t0\t80\t0\t0\n"
            )
            for arm, ps_r, ps_sp, vs_r in [("base", 128, 64, 112), ("phi", 120, 32, 108), ("ustack", 96, 0, 88), ("ab9", 80, 0, 88)]:
                ad = d / "arms" / arm
                ad.mkdir(parents=True, exist_ok=True)
                (ad / "stats_ps_cs.tsv").write_text(
                    "key\tstage\tok\tregs\tspill\tinstr\talu\tld\twait\tureg\tfc\n"
                    f"kps1\tPS\t1\t{ps_r}\t{ps_sp}\t300\t200\t20\t10\t16\t216=1,218=1,219=1\n"
                )
                (ad / "vpair_stats.tsv").write_text(
                    "vs_key\tps_key\tok\tfmt\tvs_regs\tvs_spill\tvs_instr\tps_regs\tps_spill\tps_instr\tfc\n"
                    f"kvs1\tkps1\t1\tbgra8\t{vs_r}\t0\t150\t{ps_r}\t{ps_sp}\t300\t216=1,218=1,219=1\n"
                )
            (d / "manifest.json").write_text(json.dumps({"keys": {"kps1": {"u1_raw_find": True, "ab9": True}}}))

            proc = subprocess.run(
                [
                    sys.executable,
                    str(TOOL_DIR / "compare_5way.py"),
                    "--dir", str(d),
                    "--sm86", str(d / "sm53.tsv"),
                    "--title", "Synthetic Game",
                    "--guest-label", "SM53",
                ],
                capture_output=True,
                text=True,
                check=True,
            )
            self.assertIn("compare_summary.md", proc.stdout)
            md = (d / "compare_summary.md").read_text()
            self.assertIn("Synthetic Game (2-Key Hotset) — 5-Way AGX M2 vs SM53 Comparison", md)
            self.assertIn("0 residual spillers after +AB-9", md)
            self.assertTrue((d / "compare_all.tsv").is_file())
            self.assertTrue((d / "pairs_compare.tsv").is_file())


class TestDecodeMaxwell(unittest.TestCase):
    def test_load_and_decode_nvn1(self):
        with tempfile.TemporaryDirectory() as td:
            it = Path(td) / "InstTable.cs"
            # Minimal 64-bit pattern matching top14 = 0x1555 (01010101010101...)
            bits = "01010101010101" + "x" * 50
            it.write_text(f'Add("{bits}", InstName.Fadd, InstEmit.Fadd, InstProps.Rd | InstProps.Ra);\n')
            lut = decode_maxwell.load_maxwell_table(it)

            # Build minimal NVN1 fragment record: h1 at 0, SPH at 0x30..0x80, 1 bundle (32B) at 0x80, ci at 0xA0
            rec = bytearray(0xA0 + 0x720)
            struct.pack_into("<I", rec, 0, 0x12345678)
            struct.pack_into("<I", rec, 0x34, 16)  # sph_lmem
            # Bundle at 0x80: sched=0, inst0 matches top14=0x1555 with pred=7 (PT), Ra=5, Rd=9
            inst0 = (0x1555 << 50) | (7 << 16) | (5 << 8) | 9
            struct.pack_into("<Q", rec, 0x88, inst0)
            ci = 0xA0
            struct.pack_into("<I", rec, ci, 0x98761234)
            struct.pack_into("<I", rec, ci + 0x704, 0xA0)  # code_len
            struct.pack_into("<I", rec, ci + 0x70C, 24)    # ctl_regs

            m = decode_maxwell.decode_nvn1_record(bytes(rec), "fragment", lut)
            self.assertEqual(m["sm86_regs"], 24)
            self.assertEqual(m["max_r"], 9)
            self.assertEqual(m["insts"], 1)
            self.assertEqual(m["sph_lmem"], 16)
            self.assertEqual(m["unknown"], 0)


if __name__ == "__main__":
    unittest.main()
