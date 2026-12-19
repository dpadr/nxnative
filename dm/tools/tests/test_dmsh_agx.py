#!/usr/bin/env python3
"""Unit tests for AGX target-lowering MSL passes (dmsh_agx.py)."""
from __future__ import annotations

import pathlib
import sys
import unittest

TOOLS_DIR = pathlib.Path(__file__).resolve().parents[2] / "gfx" / "tools"
sys.path.insert(0, str(TOOLS_DIR))

import dmsh_agx  # noqa: E402
import dmsh_idioms  # noqa: E402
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


def _make_redux_chain(op: str, ident: str, atype: str = "int", val: str = "_v", bal_used: bool = False) -> str:
    """Build a synthetic 32-lane REDUX.SYNC linear shuffle chain."""
    lines = [
        "    uint _100 = dm_mwa_ballot(true, gl_SubgroupInvocationID).x;",
        f"    float _200 = spvSubgroupShuffle({val}, 0u);",
        "    int _300 = int(_100) & 1;",
        "    bool _400 = _300 != 0;",
        f"    {atype} _500 = {'uint(' if atype == 'uint' else ''}_400 ? as_type<int>(_200) : {ident}{')' if atype == 'uint' else ''};",
    ]
    prev = "_500"
    for k in range(1, 32):
        sk, tk, shk, bk, pk, ak = (
            f"_{200 + k}", f"_{600 + k}", f"_{700 + k}",
            f"_{300 + k}", f"_{400 + k}", f"_{500 + k}",
        )
        if op == "or":
            expr, ttype = f"{prev} | as_type<int>({sk})", "int"
        elif op == "and":
            expr, ttype = f"{prev} & as_type<int>({sk})", "int"
        elif op == "xor":
            expr, ttype = f"{prev} ^ as_type<int>({sk})", "int"
        elif op == "add":
            expr, ttype = f"int(uint({prev}) + uint(as_type<int>({sk})))", "int"
        elif op == "min":
            expr, ttype = f"min({prev}, as_type<uint>({sk}))", "uint"
        elif op == "max":
            expr, ttype = f"max({prev}, as_type<uint>({sk}))", "uint"
        else:
            raise ValueError(op)
        lines.extend([
            f"    float {sk} = spvSubgroupShuffle({val}, {k}u);",
            f"    {ttype} {tk} = {expr};",
            f"    uint {shk} = uint(int(uint(int(_100)) >> uint({k})));",
            f"    int {bk} = int({shk}) & 1;",
            f"    bool {pk} = {bk} != 0;",
        ])
        if atype == "uint" and k < 31:
            lines.append(f"    uint {ak} = uint({pk} ? int({tk}) : int({prev}));")
        elif atype == "uint" and k == 31:
            lines.append(f"    int {ak} = {pk} ? int({tk}) : int({prev});")
        else:
            lines.append(f"    int {ak} = {pk} ? {tk} : {prev};")
        prev = ak
    if bal_used:
        lines.append("    int _use_bal = popcount(int(_100));")
    lines.append(f"    int _out = {prev};")
    return "\n".join(lines) + "\n"


class TestIB3ConstShfl(unittest.TestCase):
    def test_bfly_quad_idx_simd_and_up_simd(self) -> None:
        src = (
            "static inline __attribute__((always_inline))\n"
            "int _171(thread const int& _1, thread const int& _2, thread const int& _3, thread int& _4, thread uint& gl_SubgroupInvocationID)\n"
            "{\n"
            "    int _5 = _2 & 31;\n"
            "    int _6 = _3 & 31;\n"
            "    int _7 = int(uint(int(uint(_3) >> uint(8)))) & 31;\n"
            "    float _10 = as_type<float>(gl_SubgroupInvocationID);\n"
            "    int _8 = as_type<int>(_10);\n"
            "    int _9 = as_type<int>(_10) ^ _5;\n"
            "    bool _100 = uint(_9) <= uint((_6 & ~_7) | (_8 & _7));\n"
            "    _4 = _100 ? (-1) : 0;\n"
            "    return as_type<int>(spvSubgroupShuffle(as_type<float>(_1), uint(_9)));\n"
            "}\n"
            "static inline __attribute__((always_inline))\n"
            "int _150(thread const int& _1, thread const int& _2, thread const int& _3, thread int& _4, thread uint& gl_SubgroupInvocationID)\n"
            "{\n"
            "    int _5 = _2 & 31;\n"
            "    int _6 = _3 & 31;\n"
            "    int _7 = int(uint(int(uint(_3) >> uint(8)))) & 31;\n"
            "    float _10 = as_type<float>(gl_SubgroupInvocationID);\n"
            "    int _8 = as_type<int>(_10) & _7;\n"
            "    int _9 = (_5 & ~_7) | _8;\n"
            "    bool _100 = uint(_9) <= uint((_6 & ~_7) | _8);\n"
            "    _4 = _100 ? (-1) : 0;\n"
            "    return as_type<int>(spvSubgroupShuffle(as_type<float>(_1), uint(_9)));\n"
            "}\n"
            "static inline __attribute__((always_inline))\n"
            "int _129(thread const int& _1, thread const int& _2, thread const int& _3, thread int& _4, thread uint& gl_SubgroupInvocationID)\n"
            "{\n"
            "    int _5 = _2 & 31;\n"
            "    int _7 = int(uint(int(uint(_3) >> uint(8)))) & 31;\n"
            "    float _10 = as_type<float>(gl_SubgroupInvocationID);\n"
            "    int _8 = as_type<int>(_10) & _7;\n"
            "    int _9 = int(uint(as_type<int>(_10)) - uint(_5));\n"
            "    bool _100 = _9 >= _8;\n"
            "    _4 = _100 ? (-1) : 0;\n"
            "    return as_type<int>(spvSubgroupShuffle(as_type<float>(_1), uint(_9)));\n"
            "}\n"
            "void main0()\n"
            "{\n"
            "    int _110 = 1; int _111 = 7171; int _112 = 0;\n"
            "    int _113 = _171(_v, _110, _111, _112, gl_SubgroupInvocationID);\n"
            "    int _120 = 3; int _121 = 31; int _122 = 0;\n"
            "    int _123 = _150(_v, _120, _121, _122, gl_SubgroupInvocationID);\n"
            "    int _130 = 4; int _131 = 0; int _132 = 0;\n"
            "    int _133 = _129(_v, _130, _131, _132, gl_SubgroupInvocationID);\n"
            "}\n"
        )
        out, st = dmsh_idioms.ib3_specialize_const_shfl(src)
        self.assertEqual(st["ib3_helpers"], 3)
        self.assertEqual(st["ib3_bfly_sites"], 1)
        self.assertEqual(st["ib3_idx_sites"], 1)
        self.assertEqual(st["ib3_up_sites"], 1)
        self.assertIn("quad_shuffle_xor(as_type<float>(_v), 1u)", out)
        self.assertIn("simd_shuffle(as_type<float>(_v), 3u)", out)
        self.assertIn("simd_shuffle_up(as_type<float>(_v), 4u)", out)

    def test_bfly_segmented_0x1c1f(self) -> None:
        for d in (1, 2, 3):
            self.assertTrue(dmsh_idioms.is_bfly_always_inbounds(0x1C, 0x1F, d))
        self.assertFalse(dmsh_idioms.is_bfly_always_inbounds(0x1C, 0x1F, 4))
        self.assertFalse(dmsh_idioms.is_bfly_always_inbounds(0, 30, 1))
        src = (
            "static inline __attribute__((always_inline))\n"
            "int _57(thread const int& _1, thread const int& _2, thread const int& _3, thread int& _4, thread uint& gl_SubgroupInvocationID)\n"
            "{\n"
            "    int _5 = _2 & 31;\n"
            "    int _6 = _3 & 31;\n"
            "    int _7 = int(uint(int(uint(_3) >> uint(8)))) & 31;\n"
            "    float _10 = as_type<float>(gl_SubgroupInvocationID);\n"
            "    int _8 = as_type<int>(_10) & _7;\n"
            "    int _9 = as_type<int>(_10) ^ _5;\n"
            "    bool _100 = uint(_9) <= uint((_6 & ~_7) | _8);\n"
            "    _4 = _100 ? (-1) : 0;\n"
            "    return as_type<int>(spvSubgroupShuffle(as_type<float>(_1), uint(_9)));\n"
            "}\n"
            "kernel void main0(uint gl_SubgroupInvocationID [[thread_index_in_simdgroup]])\n"
            "{\n"
            "    int _639 = 10;\n"
            "    int _641 = 2;\n"
            "    int _643 = 7199;\n"
            "    int _645;\n"
            "    int _2614 = _57(_639, _641, _643, _645, gl_SubgroupInvocationID);\n"
            "    int _647 = 4;\n"
            "    int _649;\n"
            "    int _2615 = _57(_639, _647, _643, _649, gl_SubgroupInvocationID);\n"
            "}\n"
        )
        out, st = dmsh_idioms.ib3_specialize_const_shfl(src)
        self.assertEqual(st["ib3_bfly_sites"], 1)
        self.assertEqual(st["ib3_bfly_seg_sites"], 1)
        self.assertIn("simd_shuffle_xor(as_type<float>(_639), 2u)", out)
        self.assertIn("_57(_639, _647, _643, _649, gl_SubgroupInvocationID)", out)


class TestIB5ReduxSync(unittest.TestCase):
    def test_all_ops_rewrite_and_idempotent(self) -> None:
        cases = [
            ("or", "0", "int", "simd_or(as_type<uint>(_v))"),
            ("and", "(-1)", "int", "simd_and(as_type<uint>(_v))"),
            ("xor", "0", "int", "simd_xor(as_type<uint>(_v))"),
            ("add", "0", "int", "simd_sum(as_type<uint>(_v))"),
            ("min", "(-1)", "uint", "simd_min(as_type<uint>(_v))"),
            ("max", "0", "uint", "simd_max(as_type<uint>(_v))"),
        ]
        for op, ident, atype, expected in cases:
            with self.subTest(op=op):
                src = _make_redux_chain(op, ident, atype=atype)
                out, st = dmsh_idioms.ib5_redux_sync_to_simd(src)
                self.assertEqual(st["ib5_chains"], 1)
                self.assertEqual(st[f"ib5_{op}"], 1)
                self.assertIn(expected, out)
                self.assertNotIn("spvSubgroupShuffle", out)
                out2, st2 = dmsh_idioms.ib5_redux_sync_to_simd(out)
                self.assertEqual(st2["ib5_chains"], 0)
                self.assertEqual(out2, out)

    def test_keeps_ballot_if_used_outside(self) -> None:
        src = _make_redux_chain("or", "0", bal_used=True)
        out, st = dmsh_idioms.ib5_redux_sync_to_simd(src)
        self.assertEqual(st["ib5_chains"], 1)
        self.assertIn("dm_mwa_ballot(true, gl_SubgroupInvocationID).x", out)
        self.assertIn("simd_or(as_type<uint>(_v))", out)

    def test_rejects_live_intermediate_and_predicated_ballot(self) -> None:
        src_live = _make_redux_chain("or", "0") + "    int _leak = _510;\n"
        out, st = dmsh_idioms.ib5_redux_sync_to_simd(src_live)
        self.assertEqual(st["ib5_chains"], 0)
        self.assertEqual(st["ib5_skipped_var_live"], 1)
        self.assertEqual(out, src_live)

        src_pred = _make_redux_chain("or", "0").replace("dm_mwa_ballot(true,", "dm_mwa_ballot(_pred,")
        out2, st2 = dmsh_idioms.ib5_redux_sync_to_simd(src_pred)
        self.assertEqual(st2["ib5_chains"], 0)
        self.assertEqual(out2, src_pred)


class TestInlineSpvFp(unittest.TestCase):
    def test_rewrites_templated_and_plain_defs(self) -> None:
        src = (
            "template<typename T>\n"
            "[[clang::optnone]] T spvFAdd(T l, T r)\n"
            "{\n"
            "    return l + r;\n"
            "}\n"
            "[[clang::optnone]] float spvFSub(float l, float r)\n"
            "{\n"
            "    return l - r;\n"
            "}\n"
            "template<typename T>\n"
            "[[clang::optnone]] T spvFMul(T l, T r)\n"
            "{\n"
            "    return l * r;\n"
            "}\n"
        )
        out = dmsh_agx.inline_spv_fp(src)
        self.assertNotIn("[[clang::optnone]]", out)
        self.assertEqual(out.count("#pragma clang fp contract(off)"), 3)
        self.assertEqual(out.count("#pragma clang fp contract(on)"), 3)
        self.assertIn("template<typename T>\nstatic inline __attribute__((always_inline)) T spvFAdd(T l, T r)", out)
        self.assertIn("static inline __attribute__((always_inline)) float spvFSub(float l, float r)", out)
        self.assertIn("template<typename T>\nstatic inline __attribute__((always_inline)) T spvFMul(T l, T r)", out)
        # Idempotent
        self.assertEqual(dmsh_agx.inline_spv_fp(out), out)

    def test_leaves_other_optnone_and_non_optnone_untouched(self) -> None:
        src = (
            "template<typename T>\n"
            "[[clang::optnone]] T spvFDiv(T l, T r)\n"
            "{\n"
            "    return l / r;\n"
            "}\n"
            "static inline float spvFAdd(float l, float r)\n"
            "{\n"
            "    return l + r;\n"
            "}\n"
        )
        self.assertEqual(dmsh_agx.inline_spv_fp(src), src)


if __name__ == "__main__":
    unittest.main()
