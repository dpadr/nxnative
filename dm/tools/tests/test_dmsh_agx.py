#!/usr/bin/env python3
"""Unit tests for AGX target-lowering MSL passes (dmsh_agx.py)."""
from __future__ import annotations

import pathlib
import sys
import unittest

TOOLS_DIR = pathlib.Path(__file__).resolve().parents[2] / "gfx" / "tools"
sys.path.insert(0, str(TOOLS_DIR))

import dmsh_agx  # noqa: E402
import dmsh_half  # noqa: E402
import dmsh_loop  # noqa: E402
import dmsh_rewrite  # noqa: E402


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


    def test_cp_cb_rewritten(self) -> None:
        src = "float v = (*spvDescriptorSet0.cp_c5)._m0[_10][_11];\n"
        out = dmsh_agx.scalarize_dyn_cb(src)
        self.assertEqual(
            out,
            "float v = ((constant float*)(*spvDescriptorSet0.cp_c5)._m0)[((uint(_10)) << 2u) | (uint(_11) & 3u)];\n",
        )

    def test_vp_cb_rewritten(self) -> None:
        src = "float v = (*spvDescriptorSet0.vp_c2)._m0[_10][_11];\n"
        out = dmsh_agx.scalarize_dyn_cb(src)
        self.assertEqual(
            out,
            "float v = ((constant float*)(*spvDescriptorSet0.vp_c2)._m0)[((uint(_10)) << 2u) | (uint(_11) & 3u)];\n",
        )


    def test_vp_ssbo_and_c25_and_high_ssbo_gate(self) -> None:
        loads = "".join(f"uint _v{i} = (*spvDescriptorSet0.vp_s0)._m0[{i}u];\n" for i in range(17))
        src = (
            "constant bool dm_sb_fits [[function_constant(223)]];\n"
            "constant bool dm_sb_fits_on = is_function_constant_defined(dm_sb_fits) ? dm_sb_fits : false;\n"
            "bool _5 = (_4 + (*spvDescriptorSet0.vp_c27)._m0[0].x) < (*spvDescriptorSet0.vp_c27)._m0[0].y;\n"
            "uint _6 = _5 ? (*spvDescriptorSet0.vp_s0)._m0[_5 ? _4 : 0] : 0u;\n"
            "bool _9 = uint(_8) < ((*spvDescriptorSet0.vp_c25)._m0[0].x >> 4u);\n"
            + loads
        )
        out = dmsh_agx.bounds_spec_ssbo_cb(src)
        self.assertIn("constant bool dm_sb_fits [[function_constant(223)]];", out)
        self.assertIn("constant bool dm_sb_fits_on = false; /* gated: high SSBO density */", out)
        # R1 scalar SSBO strip stays active while dm_sb_fits_on is gated off on >16 SSBO shaders
        self.assertNotIn("vp_c27", out)
        self.assertIn("uint _6 = (*spvDescriptorSet0.vp_s0)._m0[_4];", out)
        self.assertIn("bool _9 = true;", out)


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

    def test_r5b_non_adjacent_ftz_predicate(self) -> None:
        src = (
            "bool _2 = _1 < 1.1754943508222875e-38;\n"
            "float _9 = _8 * 2.0;\n"
            "float _3 = _2 ? 0.0 : _0;\n"
        )
        self.assertEqual(dmsh_agx.strip_safe_ftz(src, f1_keep=1), src)
        self.assertEqual(
            dmsh_agx.strip_safe_ftz(src, f1_keep=0),
            "bool _2 = false;\nfloat _9 = _8 * 2.0;\nfloat _3 = _2 ? 0.0 : _0;\n",
        )


class TestBoundsSpecSsboCb(unittest.TestCase):
    def test_select_and_ternary_ssbo_with_dead_c27(self) -> None:
        src = (
            "bool _5 = (_4 + (*spvDescriptorSet0.fp_c27)._m0[0].x) < (*spvDescriptorSet0.fp_c27)._m0[0].y;\n"
            "uint _6 = _5 ? (*spvDescriptorSet0.fp_s0)._m0[_5 ? _4 : 0] : 0u;\n"
            "uint _7 = select(0u, (*spvDescriptorSet0.fp_s0)._m0[_5 ? _4 : 0], _5);\n"
        )
        out = dmsh_agx.bounds_spec_ssbo_cb(src)
        self.assertNotIn("fp_c27", out)
        self.assertIn("uint _6 = (*spvDescriptorSet0.fp_s0)._m0[_4];", out)
        self.assertIn("uint _7 = (*spvDescriptorSet0.fp_s0)._m0[_4];", out)

    def test_sel_ssbo2_uses_c27_bool(self) -> None:
        src = (
            "bool _5 = (_4 + (*spvDescriptorSet0.fp_c27)._m0[0].x) < (*spvDescriptorSet0.fp_c27)._m0[0].y;\n"
            "uint _7 = select(0u, (*spvDescriptorSet0.fp_s0)._m0[_4], _5);\n"
        )
        out = dmsh_agx.bounds_spec_ssbo_cb(src)
        self.assertNotIn("fp_c27", out)
        self.assertIn("uint _7 = (*spvDescriptorSet0.fp_s0)._m0[_4];", out)

    def test_c25_fits(self) -> None:
        src = "bool _9 = uint(_8) < ((*spvDescriptorSet0.fp_c25)._m0[0].x >> 4u);\n"
        self.assertEqual(dmsh_agx.bounds_spec_ssbo_cb(src), "bool _9 = true;\n")

    def test_gates_fc223_on_high_ssbo_density(self) -> None:
        loads = "".join(f"uint _v{i} = (*spvDescriptorSet0.fp_s0)._m0[{i}u];\n" for i in range(17))
        fc = (
            "constant bool dm_sb_fits [[function_constant(223)]];\n"
            "constant bool dm_sb_fits_on = is_function_constant_defined(dm_sb_fits) ? dm_sb_fits : false;\n"
        )
        out = dmsh_agx.bounds_spec_ssbo_cb(fc + loads)
        self.assertIn("constant bool dm_sb_fits [[function_constant(223)]];", out)
        self.assertIn("constant bool dm_sb_fits_on = false; /* gated: high SSBO density */", out)

    def test_keeps_fc223_on_low_ssbo_density(self) -> None:
        loads = "".join(f"uint _v{i} = (*spvDescriptorSet0.fp_s0)._m0[{i}u];\n" for i in range(4))
        fc = (
            "constant bool dm_sb_fits [[function_constant(223)]];\n"
            "constant bool dm_sb_fits_on = is_function_constant_defined(dm_sb_fits) ? dm_sb_fits : false;\n"
        )
        out = dmsh_agx.bounds_spec_ssbo_cb(fc + loads)
        self.assertIn("constant bool dm_sb_fits [[function_constant(223)]];", out)
        self.assertIn("is_function_constant_defined(dm_sb_fits)", out)

    def test_cp_ssbo_and_c25_and_high_ssbo_gate(self) -> None:
        loads = "".join(f"uint _v{i} = (*spvDescriptorSet0.cp_s0)._m0[{i}u];\n" for i in range(17))
        src = (
            "constant bool dm_sb_fits [[function_constant(223)]];\n"
            "constant bool dm_sb_fits_on = is_function_constant_defined(dm_sb_fits) ? dm_sb_fits : false;\n"
            "bool _5 = (_4 + (*spvDescriptorSet0.cp_c27)._m0[0].x) < (*spvDescriptorSet0.cp_c27)._m0[0].y;\n"
            "uint _6 = _5 ? (*spvDescriptorSet0.cp_s0)._m0[_5 ? _4 : 0] : 0u;\n"
            "bool _9 = uint(_8) < ((*spvDescriptorSet0.cp_c25)._m0[0].x >> 4u);\n"
            + loads
        )
        out = dmsh_agx.bounds_spec_ssbo_cb(src)
        self.assertIn("constant bool dm_sb_fits [[function_constant(223)]];", out)
        self.assertIn("constant bool dm_sb_fits_on = false; /* gated: high SSBO density */", out)
        # R1 scalar SSBO strip stays active while dm_sb_fits_on is gated off on >16 SSBO shaders
        self.assertNotIn("cp_c27", out)
        self.assertIn("uint _6 = (*spvDescriptorSet0.cp_s0)._m0[_4];", out)
        self.assertIn("bool _9 = true;", out)

    def test_cp_ssbo_low_density_stripped(self) -> None:
        src = (
            "bool _5 = (_4 + (*spvDescriptorSet0.cp_c27)._m0[0].x) < (*spvDescriptorSet0.cp_c27)._m0[0].y;\n"
            "uint _6 = _5 ? (*spvDescriptorSet0.cp_s0)._m0[_5 ? _4 : 0] : 0u;\n"
        )
        out = dmsh_agx.bounds_spec_ssbo_cb(src)
        self.assertNotIn("cp_c27", out)
        self.assertIn("uint _6 = (*spvDescriptorSet0.cp_s0)._m0[_4];", out)


class TestNarrowLoopSurvivingHalf(unittest.TestCase):
    def test_narrows_pre_loop_bounded_ssa(self) -> None:
        src = (
            "struct spvDescriptorSetBuffer0 {\n"
            "  texture2d<float> fp_t2d0 [[id(0)]];\n"
            "  sampler fp_t2d0Smplr [[id(1)]];\n"
            "};\n"
            "fragment float4 main0(constant spvDescriptorSetBuffer0& spvDescriptorSet0 [[buffer(0)]]) {\n"
            "  float4 _10 = spvDescriptorSet0.fp_t2d0.sample(spvDescriptorSet0.fp_t2d0Smplr, float2(0.5));\n"
            "  float4 _20 = float4(0.0);\n"
            "  for (int i = 0; i < 4; i++) {\n"
            "    _20 = _20 + _10;\n"
            "  }\n"
            "  return _20;\n"
            "}\n"
        )
        out, st = dmsh_half.narrow_loop_surviving_half(src, max_fanout=6)
        self.assertTrue(st["applied"])
        self.assertEqual(st["narrowed"], 1)
        self.assertIn("half4 _10 = half4(", out)
        self.assertNotIn("precise::clamp", out)

    def test_skips_no_loop_shader(self) -> None:
        src = (
            "fragment float4 main0() {\n"
            "  float4 _10 = float4(1.0);\n"
            "  return _10;\n"
            "}\n"
        )
        out, st = dmsh_half.narrow_loop_surviving_half(src, max_fanout=6)
        self.assertFalse(st["applied"])
        self.assertEqual(st["skip_reason"], "no_loops")
        self.assertEqual(out, src)


class TestMaxThreadsAttr(unittest.TestCase):
    def test_emits_for_small_static_workgroup(self) -> None:
        src = "kernel void main0(uint3 tid [[thread_position_in_grid]]) {}\n"
        out = dmsh_rewrite.max_threads(src, [8, 8, 1])
        self.assertTrue(out.startswith("[[max_total_threads_per_threadgroup(64)]]\nkernel void main0("))

    def test_emits_for_1024_and_skips_over_limit(self) -> None:
        src = "kernel void main0() {}\n"
        self.assertIn("[[max_total_threads_per_threadgroup(1024)]]\n", dmsh_rewrite.max_threads(src, [32, 32, 1]))
        self.assertEqual(dmsh_rewrite.max_threads(src, [32, 32, 2]), src)
        self.assertEqual(dmsh_rewrite.max_threads(src, None), src)


class TestCsLoopGuardPasses(unittest.TestCase):
    CAP_DEF = (
        "static inline __attribute__((always_inline)) bool dm_lg_cap(thread uint& n, device dm_loop_state& s, uint site)\n"
        "{\n"
        "    if (++n < 262144u) return true;\n"
        "    atomic_fetch_min_explicit(&s.hit, site, memory_order_relaxed);\n"
        "    atomic_store_explicit(s.abort, 1u, memory_order_relaxed);\n"
        "    return false;\n"
        "}\n"
    )

    def test_cs1_outlines_when_two_or_more_sites(self) -> None:
        src = self.CAP_DEF + "while (dm_lg_cap(n1, s, 1u)) {}\nwhile (dm_lg_cap(n2, s, 2u)) {}\n"
        out = dmsh_agx.outline_dm_lg_trip(src)
        self.assertIn("static __attribute__((noinline)) bool dm_lg_trip(", out)
        self.assertIn("dm_lg_trip(s, site)", out)

    def test_cs1_skips_single_site(self) -> None:
        src = self.CAP_DEF + "while (dm_lg_cap(n1, s, 1u)) {}\n"
        self.assertEqual(dmsh_agx.outline_dm_lg_trip(src), src)

    def test_cs2_strips_dm_lg_go_from_cas_retry(self) -> None:
        src = (
            "while ((!atomic_compare_exchange_weak_explicit(p, &e, v, mo, mo) && e == c)"
            " && dm_lg_go(dm_lg, dm_loop, 3u) /* dm_loop_site 3 */);\n"
        )
        out = dmsh_agx.exclude_cas_retry_lg(src)
        self.assertNotIn("dm_lg_go", out)
        self.assertIn("atomic_compare_exchange_weak_explicit", out)


class TestLoopPassesR10R11(unittest.TestCase):
    def test_r10_breaks_2level_chained_guard_phantom_phi(self) -> None:
        src = (
            "fragment main0_out main0() {\n"
            "  float _10 = 1.0;\n"
            "  float _11 = 2.0;\n"
            "  bool _3009 = false;\n"
            "  bool _3101 = false;\n"
            "  do\n"
            "  {\n"
            "    float _20 = _10;\n"
            "    float _21 = _11;\n"
            "    float _30 = 0.0;\n"
            "    if (_50)\n"
            "    {\n"
            "      _3009 = true;\n"
            "      _30 = _20;\n"
            "    }\n"
            "    if (_3009)\n"
            "    {\n"
            "      _3101 = true;\n"
            "    }\n"
            "    if (!_3101)\n"
            "    {\n"
            "      _40 = _30 + 1.0;\n"
            "    }\n"
            "    _10 = _40;\n"
            "    _11 = _21 + 1.0;\n"
            "  } while (_cond);\n"
            "  return out;\n"
            "}\n"
        )
        out, st = dmsh_loop.prune_guarded_join_phis(src)
        self.assertEqual(st["r10_broken"], 1)
        self.assertIn("float _20 = 0.0; // R10 guarded-join phi broken (was _10)", out)
        self.assertIn("float _21 = _11;", out)

    def test_r11_sinks_zero_cost_post_loop_def(self) -> None:
        src = (
            "fragment main0_out main0() {\n"
            "  float4 _10 = tex.sample(s, uv);\n"
            "  float _11 = _10.x * 2.0;\n"
            "  float _acc = 0.0;\n"
            "  do\n"
            "  {\n"
            "    _acc = _acc + 1.0;\n"
            "  } while (_acc < 4.0);\n"
            "  out.c = _11 + _acc;\n"
            "  return out;\n"
            "}\n"
        )
        out, st = dmsh_loop.sink_post_loop_defs(src)
        self.assertTrue(st["r11_applied"])
        self.assertEqual(st["dup_live_tex"], 0)
        self.assertIn("out.c = _11_rm + _acc;", out)

    def test_r11_skips_when_tex_live_in_loop(self) -> None:
        src = (
            "fragment main0_out main0() {\n"
            "  float4 _10 = float4(0.0);\n"
            "  float _11 = 0.0;\n"
            "  if (_cond0) {\n"
            "    float4 _12 = tex.sample(s, uv);\n"
            "    _10 = _12;\n"
            "    _11 = _12.x * 2.0;\n"
            "  }\n"
            "  float _acc = 0.0;\n"
            "  do\n"
            "  {\n"
            "    _acc = _acc + _10.y;\n"
            "  } while (_acc < 4.0);\n"
            "  out.c = _11 + _acc;\n"
            "  return out;\n"
            "}\n"
        )
        out, st = dmsh_loop.sink_post_loop_defs(src)
        self.assertFalse(st["r11_applied"])
        self.assertEqual(out, src)

    def test_r11_skips_transitive_unpacked_loop_live_tex(self) -> None:
        src = (
            "fragment main0_out main0() {\n"
            "  float4 _10 = tex.sample(s, uv);\n"
            "  float _11 = _10.x;\n"
            "  float _12 = _10.w * 2.0;\n"
            "  float _acc = 0.0;\n"
            "  do\n"
            "  {\n"
            "    _acc = _acc + _11;\n"
            "  } while (_acc < 4.0);\n"
            "  out.c = _12 + _acc;\n"
            "  return out;\n"
            "}\n"
        )
        # `_11` (from `_10.x`) is loop_live, so `_10` is transitively needed by LOOP;
        # `_12` (from `_10.w`) must NOT duplicate `_10`'s texture sample.
        out, st = dmsh_loop.sink_post_loop_defs(src)
        self.assertEqual(st.get("dup_tex", 0), 0)
        self.assertNotIn("tex.sample", out.split("while")[1])


if __name__ == "__main__":
    unittest.main()
