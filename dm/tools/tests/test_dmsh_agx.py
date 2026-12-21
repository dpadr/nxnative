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
        src = "struct cb3 { float4 _m0[16]; };\ncb3 fp_c3;\nfloat v = (*spvDescriptorSet0.fp_c3)._m0[_10][_11];\n"
        out = dmsh_agx.scalarize_dyn_cb(src)
        self.assertIn(
            "float v = ((constant float*)(*spvDescriptorSet0.fp_c3)._m0)[((uint(_10)) << 2u) | (uint(_11) & 3u)];\n",
            out,
        )

    def test_static_comp_untouched(self) -> None:
        src = "struct cb3 { float4 _m0[16]; };\ncb3 fp_c3;\nfloat v = (*spvDescriptorSet0.fp_c3)._m0[_10][2u];\n"
        self.assertEqual(dmsh_agx.scalarize_dyn_cb(src), src)

    def test_cb24_in_range_cb25_untouched(self) -> None:
        src24 = "struct cb24 { float4 _m0[4]; };\ncb24 fp_c24;\nfloat a = (*spvDescriptorSet0.fp_c24)._m0[_1][_2];\n"
        self.assertIn("(constant float*)", dmsh_agx.scalarize_dyn_cb(src24))
        src25 = "struct cb25 { float4 _m0[4]; };\ncb25 fp_c25;\nfloat b = (*spvDescriptorSet0.fp_c25)._m0[_1][_2];\n"
        self.assertEqual(dmsh_agx.scalarize_dyn_cb(src25), src25)

    def test_cp_cb_rewritten(self) -> None:
        src = "struct cb5 { float4 _m0[16]; };\ncb5 cp_c5;\nfloat v = (*spvDescriptorSet0.cp_c5)._m0[_10][_11];\n"
        out = dmsh_agx.scalarize_dyn_cb(src)
        self.assertIn(
            "float v = ((constant float*)(*spvDescriptorSet0.cp_c5)._m0)[((uint(_10)) << 2u) | (uint(_11) & 3u)];\n",
            out,
        )

    def test_vp_cb_rewritten(self) -> None:
        src = "struct cb2 { float4 _m0[16]; };\ncb2 vp_c2;\nfloat v = (*spvDescriptorSet0.vp_c2)._m0[_10][_11];\n"
        out = dmsh_agx.scalarize_dyn_cb(src)
        self.assertIn(
            "float v = ((constant float*)(*spvDescriptorSet0.vp_c2)._m0)[((uint(_10)) << 2u) | (uint(_11) & 3u)];\n",
            out,
        )

    def test_non_float4_cb_untouched(self) -> None:
        src = "struct cb3 { uint4 _m0[16]; };\ncb3 fp_c3;\nuint v = (*spvDescriptorSet0.fp_c3)._m0[_10][_11];\n"
        self.assertEqual(dmsh_agx.scalarize_dyn_cb(src), src)


    def test_vp_high_ssbo_gates_fc223_without_stripping_raw_bounds(self) -> None:
        loads = "".join(f"uint _v{i} = (*spvDescriptorSet0.vp_s0)._m0[{i}u];\n" for i in range(17))
        src = (
            "constant bool dm_sb_fits [[function_constant(223)]];\n"
            "constant bool dm_sb_fits_on = is_function_constant_defined(dm_sb_fits) ? dm_sb_fits : false;\n"
            "bool _5 = (_4 + (*spvDescriptorSet0.vp_c27)._m0[0].x) < (*spvDescriptorSet0.vp_c27)._m0[0].y;\n"
            "uint _6 = _5 ? (*spvDescriptorSet0.vp_s0)._m0[_5 ? _4 : 0] : 0u;\n"
            "bool _9 = uint(_8) < ((*spvDescriptorSet0.vp_c25)._m0[0].x >> 4u);\n"
            + loads
        )
        out = dmsh_agx.bounds_spec_ssbo_cb(src, stage="vs")
        self.assertIn("constant bool dm_sb_fits [[function_constant(223)]];", out)
        self.assertIn("constant bool dm_sb_fits_on = false; /* gated: high SSBO density */", out)
        # Never unconditionally strips raw c27/c25 bounds checks.
        self.assertIn("vp_c27", out)
        self.assertIn("vp_c25", out)
        self.assertIn("_5 ? (*spvDescriptorSet0.vp_s0)._m0[_5 ? _4 : 0] : 0u", out)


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
            "bool _2 = abs(_0) < 1.1754943508222875e-38;\n"
            "float _9 = _8 * 2.0;\n"
            "float _3 = _2 ? 0.0 : _0;\n"
        )
        self.assertEqual(dmsh_agx.strip_safe_ftz(src, f1_keep=1), src)
        self.assertEqual(
            dmsh_agx.strip_safe_ftz(src, f1_keep=0),
            "bool _2 = false;\nfloat _9 = _8 * 2.0;\nfloat _3 = _2 ? 0.0 : _0;\n",
        )

    def test_r5b_rejects_negated_or_ge_or_or(self) -> None:
        for bad in (
            "bool _2 = abs(_0) >= 1.1754943508222875e-38;\n",
            "bool _2 = !(abs(_0) < 1.1754943508222875e-38);\n",
            "bool _2 = _flag || abs(_0) < 1.1754943508222875e-38;\n",
        ):
            self.assertEqual(dmsh_agx.strip_safe_ftz(bad, f1_keep=0), bad)


class TestBoundsSpecSsboCb(unittest.TestCase):
    def test_never_strips_raw_c27_or_c25_unconditionally(self) -> None:
        src = (
            "bool _5 = (_4 + (*spvDescriptorSet0.fp_c27)._m0[0].x) < (*spvDescriptorSet0.fp_c27)._m0[0].y;\n"
            "uint _6 = _5 ? (*spvDescriptorSet0.fp_s0)._m0[_5 ? _4 : 0] : 0u;\n"
            "uint _7 = select(0u, (*spvDescriptorSet0.fp_s0)._m0[_5 ? _4 : 0], _5);\n"
            "bool _9 = uint(_8) < ((*spvDescriptorSet0.fp_c25)._m0[0].x >> 4u);\n"
        )
        self.assertEqual(dmsh_agx.bounds_spec_ssbo_cb(src), src)

    def test_keeps_fc223_on_ps_even_at_high_ssbo_density(self) -> None:
        loads = "".join(f"uint _v{i} = (*spvDescriptorSet0.fp_s0)._m0[{i}u];\n" for i in range(17))
        fc = (
            "constant bool dm_sb_fits [[function_constant(223)]];\n"
            "constant bool dm_sb_fits_on = is_function_constant_defined(dm_sb_fits) ? dm_sb_fits : false;\n"
        )
        out = dmsh_agx.bounds_spec_ssbo_cb(fc + loads, stage="ps")
        self.assertEqual(out, fc + loads)
        # Auto-detected PS via fp_s also stays enabled
        self.assertEqual(dmsh_agx.bounds_spec_ssbo_cb(fc + loads), fc + loads)

    def test_gates_fc223_on_high_ssbo_cs_and_vs(self) -> None:
        for pref, stg in (("cp_s0", "cs"), ("vp_s0", "vs")):
            loads = "".join(f"uint _v{i} = (*spvDescriptorSet0.{pref})._m0[{i}u];\n" for i in range(17))
            fc = (
                "constant bool dm_sb_fits [[function_constant(223)]];\n"
                "constant bool dm_sb_fits_on = is_function_constant_defined(dm_sb_fits) ? dm_sb_fits : false;\n"
            )
            out = dmsh_agx.bounds_spec_ssbo_cb(fc + loads, stage=stg)
            self.assertIn("constant bool dm_sb_fits [[function_constant(223)]];", out)
            self.assertIn("constant bool dm_sb_fits_on = false; /* gated: high SSBO density */", out)

    def test_keeps_fc223_on_low_ssbo_cs(self) -> None:
        loads = "".join(f"uint _v{i} = (*spvDescriptorSet0.cp_s0)._m0[{i}u];\n" for i in range(4))
        fc = (
            "constant bool dm_sb_fits [[function_constant(223)]];\n"
            "constant bool dm_sb_fits_on = is_function_constant_defined(dm_sb_fits) ? dm_sb_fits : false;\n"
        )
        self.assertEqual(dmsh_agx.bounds_spec_ssbo_cb(fc + loads, stage="cs"), fc + loads)

    def test_r11_multiline_do_while_does_not_split_while(self) -> None:
        src = (
            "kernel void main0()\n"
            "{\n"
            "    float _10 = 1.0;\n"
            "    float _11 = _10 + 2.0;\n"
            "    int _i = 0;\n"
            "    do\n"
            "    {\n"
            "        _i += 1;\n"
            "    }\n"
            "    while (_i < 4);\n"
            "    float _12 = _11 * 3.0;\n"
            "}\n"
        )
        out, st = dmsh_loop.sink_post_loop_defs(src)
        self.assertTrue(st["r11_applied"])
        # `while (_i < 4);` must remain immediately after `}` (before any R11 comment/remat)
        self.assertIn("    }\n    while (_i < 4);\n    // === R11:", out)

    def test_r11_brace_wrapped_dm_lg_do_loop(self) -> None:
        src = (
            "kernel void main0()\n"
            "{\n"
            "    float _10 = 1.0;\n"
            "    float _11 = _10 + 2.0;\n"
            "    int _i = 0;\n"
            "    { uint dm_lg_b1 = 0u; do\n"
            "    {\n"
            "        _i += 1;\n"
            "    } while (_i < 4); }\n"
            "    float _12 = _11 * 3.0;\n"
            "}\n"
        )
        out, st = dmsh_loop.sink_post_loop_defs(src)
        self.assertTrue(st["r11_applied"])
        self.assertIn("    } while (_i < 4); }\n    // === R11:", out)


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
        src = self.CAP_DEF + "kernel void main0() {\nwhile (dm_lg_cap(n1, s, 1u)) {}\nwhile (dm_lg_cap(n2, s, 2u)) {}\n}\n"
        out = dmsh_agx.outline_dm_lg_trip(src)
        self.assertIn("static __attribute__((noinline)) bool dm_lg_trip(", out)
        self.assertIn("dm_lg_trip(s, site)", out)

    def test_cs1_skips_single_site(self) -> None:
        src = self.CAP_DEF + "kernel void main0() {\nwhile (dm_lg_cap(n1, s, 1u)) {}\n}\n"
        self.assertEqual(dmsh_agx.outline_dm_lg_trip(src), src)

    def test_cs2_strips_dm_lg_go_from_cas_retry(self) -> None:
        src = (
            "while ((!atomic_compare_exchange_weak_explicit(p, &e, v, mo, mo) && e == c)"
            " && dm_lg_go(dm_lg, dm_loop, 3u) /* dm_loop_site 3 */);\n"
        )
        out = dmsh_agx.exclude_cas_retry_lg(src)
        self.assertNotIn("dm_lg_go", out)
        self.assertIn("atomic_compare_exchange_weak_explicit", out)


class TestLoopPassR11(unittest.TestCase):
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
        self.assertEqual(out.count("#pragma clang fp contract(on)"), 0)
        self.assertEqual(out.count("{\n    #pragma clang fp contract(off)"), 3)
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


class TestAuditorFixes(unittest.TestCase):
    def test_bounds_spec_respects_sb_fits_ok_false(self) -> None:
        src = (
            "bool _5 = (_4 + (*spvDescriptorSet0.fp_c27)._m0[0].x) < (*spvDescriptorSet0.fp_c27)._m0[0].y;\n"
            "uint _6 = _5 ? (*spvDescriptorSet0.fp_s0)._m0[_5 ? _4 : 0] : 0u;\n"
            "bool _8 = uint(_9) < ((*spvDescriptorSet0.fp_c25)._m0[0].x >> 4u);\n"
        )
        self.assertEqual(dmsh_agx.bounds_spec_ssbo_cb(src, sb_fits_ok=False), src)

    def test_bounds_spec_requires_c27_bool_for_tern_and_sel(self) -> None:
        src = (
            "uint _6 = _99 ? (*spvDescriptorSet0.fp_s0)._m0[_99 ? _4 : 0] : 0u;\n"
            "uint _7 = select(0u, (*spvDescriptorSet0.fp_s0)._m0[_99 ? _4 : 0], _99);\n"
        )
        self.assertEqual(dmsh_agx.bounds_spec_ssbo_cb(src), src)

    def test_strip_nan_uv_invalidates_on_reassign(self) -> None:
        src = (
            "bool _2 = isnan(_1);\n"
            "_1 = _1 + 1.0;\n"
            "float _3 = _2 ? 0.0 : _1;\n"
        )
        self.assertEqual(dmsh_agx.strip_nan_uv(src), src)

    def test_outline_dm_lg_trip_preserves_custom_cap(self) -> None:
        src = (
            "static inline __attribute__((always_inline)) bool dm_lg_cap(thread uint& n, device dm_loop_state& s, uint site)\n"
            "{\n"
            "    if (++n < 65536u) return true;\n"
            "    return false;\n"
            "}\n"
            "kernel void main0() {\n"
            "    dm_lg_cap(n, s, 0u);\n"
            "    dm_lg_cap(n, s, 1u);\n"
            "}\n"
        )
        out = dmsh_agx.outline_dm_lg_trip(src)
        self.assertIn("65536u", out)
        self.assertNotIn("262144u", out)

    def test_outline_dm_lg_trip_gates_on_inline_and_main0_count(self) -> None:
        src_inline = (
            "constant bool dm_lg_inline [[function_constant(237)]];\n"
            "static inline __attribute__((always_inline)) bool dm_lg_cap(thread uint& n, device dm_loop_state& s, uint site)\n"
            "{\n    if (++n < 262144u) return true;\n    return false;\n}\n"
            "kernel void main0() {\n    dm_lg_cap(n, s, 0u);\n    dm_lg_cap(n, s, 1u);\n}\n"
        )
        self.assertEqual(dmsh_agx.outline_dm_lg_trip(src_inline), src_inline)
        src_1loop = (
            "static inline __attribute__((always_inline)) bool dm_lg_cap(thread uint& n, device dm_loop_state& s, uint site)\n"
            "{\n    if (++n < 262144u) return true;\n    return false;\n}\n"
            "static inline bool dm_lg_go(thread uint& n, device dm_loop_state& s, uint site) { return dm_lg_cap(n, s, site); }\n"
            "kernel void main0() {\n    dm_lg_go(n, s, 0u);\n}\n"
        )
        self.assertEqual(dmsh_agx.outline_dm_lg_trip(src_1loop), src_1loop)

    def test_scalarize_dyn_cb_pointer_decl(self) -> None:
        src = (
            "struct _16 { float4 _m0[16]; };\n"
            "struct ds { constant _16* vp_c6 [[id(0)]]; };\n"
            "float v = (*spvDescriptorSet0.vp_c6)._m0[_10][_11];\n"
        )
        self.assertIn("(constant float*)", dmsh_agx.scalarize_dyn_cb(src))

    def test_r5b_matches_non_adjacent_abs_var(self) -> None:
        src = (
            "float _143 = abs(_140);\n"
            "float _99 = _8 * 2.0;\n"
            "bool _147 = _143 < 1.1754943508222875e-38;\n"
            "float _148 = _147 ? 0.0 : _140;\n"
        )
        out = dmsh_agx.strip_safe_ftz(src, f1_keep=0)
        self.assertIn("bool _147 = false;", out)
        # Non-abs variable must stay untouched.
        bad = "float _143 = _140 + 1.0;\nbool _147 = _143 < 1.1754943508222875e-38;\n"
        self.assertEqual(dmsh_agx.strip_safe_ftz(bad, f1_keep=0), bad)

    def test_ib3_excludes_increment_and_out_param(self) -> None:
        import dmsh_idioms
        src = "int _1 = 31;\nint _2 = _1++;\nint _3 = 7;\nfoo(&_3);\n"
        consts = dmsh_idioms._collect_single_def_int_consts(src)
        self.assertNotIn("_1", consts)
        self.assertNotIn("_3", consts)

    def test_ib5_unwrap_balanced_parens(self) -> None:
        import dmsh_idioms
        expr = "as_type<float>(_1) + as_type<float>(_2)"
        self.assertEqual(dmsh_idioms._unwrap_as_float(expr), expr)
        self.assertEqual(dmsh_idioms._unwrap_as_float("as_type<float>(_1 + _2)"), "_1 + _2")

    def test_r11_blocks_ssbo_store_and_partial_mut(self) -> None:
        import dmsh_loop
        src = (
            "fragment main0_out main0() {\n"
            "  float4 _10 = (*spvDescriptorSet0.fp_s0)._m0[0];\n"
            "  float _11 = _10.x;\n"
            "  do {\n"
            "    (*spvDescriptorSet0.fp_s0)._m0[0] = 1.0;\n"
            "    _11 += 1.0;\n"
            "  } while (_cond);\n"
            "  out.c = _11;\n"
            "  return out;\n"
            "}\n"
        )
        _, st = dmsh_loop.sink_post_loop_defs(src)
        self.assertFalse(st["r11_applied"])


class TestV5Extensions(unittest.TestCase):
    def test_zero_shift_funnel_fold_and_or_simplify(self) -> None:
        src = (
            "uint _a = uint(0) >> uint(_x);\n"
            "int _b = _y | int(uint(0) >> uint(_z & 31));\n"
            "int _c = int(0u >> _w) | _y;\n"
            "uint _d = _y | (0u >> uint(_z));\n"
            "bool _e = _p || (uint(0) >> uint(_q)) != 0u;\n"
            "int _f = uint(0) >> foo(_x);\n"
            "int _g = _y | 0;\n"
        )
        out, st = dmsh_idioms.fold_zero_shift(src)
        self.assertEqual(st["zshift_folded"], 5)
        self.assertEqual(st["zshift_or_simplified"], 2)
        self.assertIn("uint _a = 0u;", out)
        self.assertIn("int _b = _y;", out)
        self.assertIn("int _c = _y;", out)
        self.assertIn("uint _d = _y | (0u);", out)
        self.assertIn("bool _e = _p || (0u) != 0u;", out)
        # Side-effecting call and unrelated `| 0` stay untouched.
        self.assertIn("int _f = uint(0) >> foo(_x);", out)
        self.assertIn("int _g = _y | 0;", out)

    def test_r10_and_r11_cs_kernel_and_barrier_safety(self) -> None:
        cs_r11 = (
            "kernel void main0(uint tid [[thread_position_in_grid]]) {\n"
            "  float _10 = float(tid) * 2.0;\n"
            "  float _11 = _10 + 3.0;\n"
            "  float _acc = 0.0;\n"
            "  do {\n"
            "    _acc = _acc + 1.0;\n"
            "  } while (_acc < 4.0);\n"
            "  float _out = _11 + _acc;\n"
            "}\n"
        )
        out, st = dmsh_loop.sink_post_loop_defs(cs_r11)
        self.assertTrue(st["r11_applied"])
        self.assertEqual(st["dup_live_tex"], 0)
        self.assertIn("_11_rm", out)

        cs_bar = cs_r11.replace("_acc = _acc + 1.0;", "threadgroup_barrier(mem_flags::mem_threadgroup);\n    _acc = _acc + 1.0;")
        _, st_bar = dmsh_loop.sink_post_loop_defs(cs_bar)
        self.assertFalse(st_bar["r11_applied"])

        cs_sbar = cs_r11.replace("_acc = _acc + 1.0;", "simdgroup_barrier(mem_flags::mem_none);\n    _acc = _acc + 1.0;")
        _, st_sbar = dmsh_loop.sink_post_loop_defs(cs_sbar)
        self.assertFalse(st_sbar["r11_applied"])

        cs_tg = (
            "threadgroup float _tg[32];\n"
            "kernel void main0(uint tid [[thread_position_in_grid]]) {\n"
            "  float _10 = _tg[tid];\n"
            "  float _11 = _10 + 1.0;\n"
            "  do {\n"
            "    _tg[tid] = float(tid);\n"
            "  } while (false);\n"
            "  float _out = _11;\n"
            "}\n"
        )
        _, st_tg = dmsh_loop.sink_post_loop_defs(cs_tg)
        self.assertFalse(st_tg["r11_applied"])

    def test_r11_nested_do_loop_sink_and_sidefx_skip(self) -> None:
        nested = (
            "fragment main0_out main0(main0_in in [[stage_in]]) {\n"
            "  main0_out out = {};\n"
            "  float _1 = in.v;\n"
            "  if (_1 > 0.0) {\n"
            "    float _20 = _1 * 3.0;\n"
            "    float _21 = _20 + 5.0;\n"
            "    float _acc = 0.0;\n"
            "    do {\n"
            "      _acc = _acc + 1.0;\n"
            "    } while (_acc < 4.0);\n"
            "    out.c = _21 + _acc;\n"
            "  }\n"
            "  return out;\n"
            "}\n"
        )
        out, st = dmsh_loop.sink_post_loop_defs(nested)
        self.assertTrue(st["r11_applied"])
        self.assertEqual(st.get("r11_nested", 0), 1)
        self.assertEqual(st["dup_live_tex"], 0)
        self.assertIn("_21_rm", out)

        nested_bad = nested.replace("_acc = _acc + 1.0;", "discard_fragment();\n      _acc = _acc + 1.0;")
        _, st_bad = dmsh_loop.sink_post_loop_defs(nested_bad)
        self.assertFalse(st_bad["r11_applied"])


class TestV5AuditSoundnessFixes(unittest.TestCase):
    def test_fold_zero_shift_precedence_and_signedness(self) -> None:
        # Left precedence: never fold after ~, !, +, *
        for bad in (
            "uint _a = ~0u >> 2u;\n",
            "bool _b = !0u >> 1u;\n",
            "uint _c = _x + 0u >> 2u;\n",
            "uint _d = _x * 0u >> 2u;\n",
        ):
            out, st = dmsh_idioms.fold_zero_shift(bad)
            self.assertEqual(out, bad)
            self.assertEqual(st["zshift_folded"], 0)

        # Right precedence: stop before comparison ops
        cmp_src = "bool _cmp = 0u >> _k == 0u;\n"
        cmp_out, cmp_st = dmsh_idioms.fold_zero_shift(cmp_src)
        self.assertEqual(cmp_st["zshift_folded"], 1)
        self.assertIn("0u == 0u", cmp_out)

        # Signedness: do not drop `0u` from `int | 0u` or `bool | 0u`, DO drop from `uint(...) | 0u` or `int(0u >> x)`
        int_or_u = "auto _v = _i | (0u >> _k);\n"
        out_iu, st_iu = dmsh_idioms.fold_zero_shift(int_or_u)
        self.assertEqual(st_iu["zshift_folded"], 1)
        self.assertEqual(st_iu["zshift_or_simplified"], 0)
        self.assertIn("0u", out_iu)

        uint_or_u = "uint _v = uint(_i) | (0u >> _k);\n"
        out_uu, st_uu = dmsh_idioms.fold_zero_shift(uint_or_u)
        self.assertEqual(st_uu["zshift_folded"], 1)
        self.assertEqual(st_uu["zshift_or_simplified"], 1)
        self.assertNotIn("0u", out_uu)

        int_wrap = "int _v = _i | int(0u >> _k);\n"
        out_iw, st_iw = dmsh_idioms.fold_zero_shift(int_wrap)
        self.assertEqual(st_iw["zshift_folded"], 1)
        self.assertEqual(st_iw["zshift_or_simplified"], 1)
        self.assertEqual(out_iw, "int _v = _i;\n")

    def test_r11_cs_fences_tg_ptr_ssbo_component_and_rm_suffix(self) -> None:
        base = (
            "kernel void main0(uint tid [[thread_position_in_grid]]) {\n"
            "  float _10 = float(tid) * 2.0;\n"
            "  float _11 = _10 + 1.0;\n"
            "  float _acc = 0.0;\n"
            "  do {\n"
            "    BODY\n"
            "  } while (_acc < 4.0);\n"
            "  float _out = _11 + _acc;\n"
            "}\n"
        )
        for stmt in (
            "dmsh_tg_fence();\n    _acc = _acc + 1.0;",
            "atomic_thread_fence(mem_flags::mem_device, memory_order_relaxed);\n    _acc = _acc + 1.0;",
        ):
            _, st = dmsh_loop.sink_post_loop_defs(base.replace("BODY", stmt))
            self.assertFalse(st["r11_applied"])

        # threadgroup pointer parameter write in loop + read before loop must NOT sink
        tg_ptr = (
            "kernel void main0(threadgroup float* _tgp, uint tid [[thread_position_in_grid]]) {\n"
            "  float _10 = _tgp[tid];\n"
            "  float _11 = _10 + 1.0;\n"
            "  do {\n"
            "    _tgp[tid] = float(tid);\n"
            "  } while (false);\n"
            "  float _out = _11;\n"
            "}\n"
        )
        _, st_ptr = dmsh_loop.sink_post_loop_defs(tg_ptr)
        self.assertFalse(st_ptr["r11_applied"])

        # Nested multi-round _rm suffix produces unique _rm0 / _rm1 names
        two_nested = (
            "fragment main0_out main0(main0_in in [[stage_in]]) {\n"
            "  main0_out out = {};\n"
            "  float _1 = in.v;\n"
            "  if (_1 > 0.0) {\n"
            "    float _20 = _1 * 3.0;\n"
            "    float _21 = _20 + 5.0;\n"
            "    float _acc = 0.0;\n"
            "    do {\n"
            "      _acc = _acc + 1.0;\n"
            "    } while (_acc < 4.0);\n"
            "    out.c = _21 + _acc;\n"
            "  }\n"
            "  if (_1 < 0.0) {\n"
            "    float _30 = _1 * 2.0;\n"
            "    float _31 = _30 + 7.0;\n"
            "    float _acc2 = 0.0;\n"
            "    do {\n"
            "      _acc2 = _acc2 + 1.0;\n"
            "    } while (_acc2 < 4.0);\n"
            "    out.d = _31 + _acc2;\n"
            "  }\n"
            "  return out;\n"
            "}\n"
        )
        out_n, st_n = dmsh_loop.sink_post_loop_defs(two_nested)
        self.assertTrue(st_n["r11_applied"])
        self.assertEqual(st_n.get("r11_nested", 0), 2)
        self.assertIn("_rm0", out_n)
        self.assertIn("_rm1", out_n)

    def test_r5b_ftz_preserves_div_guard_and_rewrites_zero_flush(self) -> None:
        # Must NOT rewrite when bool guards a division / non-zero-flush expression.
        div_guard = (
            "float _10 = abs(len);\n"
            "bool _11 = _10 < 1.17549435e-38;\n"
            "float _12 = _11 ? 0.0 : (a / len);\n"
        )
        self.assertEqual(dmsh_agx.strip_safe_ftz(div_guard, f1_keep=0), div_guard)
        div_direct = (
            "bool _11 = abs(len) < 1.17549435e-38;\n"
            "float _12 = _11 ? 1.0 : (a / len);\n"
        )
        self.assertEqual(dmsh_agx.strip_safe_ftz(div_direct, f1_keep=0), div_direct)
        # MUST rewrite when every remaining use is a zero-flush ternary/select on the same x.
        safe_direct = (
            "bool _11 = abs(x) < 1.17549435e-38;\n"
            "float _12 = _11 ? 0.0 : x;\n"
            "float _13 = select(x, 0.0, _11);\n"
        )
        out_safe = dmsh_agx.strip_safe_ftz(safe_direct, f1_keep=0)
        self.assertIn("bool _11 = false;", out_safe)
        self.assertNotIn("1.17549435", out_safe)
        # Non-adjacent safe use with indirect abs var.
        safe_ind = (
            "float _10 = abs(x);\n"
            "float _99 = x + 1.0;\n"
            "bool _11 = _10 < 1.17549435e-38;\n"
            "float _12 = (!_11) ? x : 0.0;\n"
        )
        out_ind = dmsh_agx.strip_safe_ftz(safe_ind, f1_keep=0)
        self.assertIn("bool _11 = false;", out_ind)
        # Must NOT rewrite if x is mutated between def and use.
        mut_src = (
            "bool _11 = abs(x) < 1.17549435e-38;\n"
            "x = 2.0;\n"
            "float _12 = _11 ? 0.0 : x;\n"
        )
        self.assertEqual(dmsh_agx.strip_safe_ftz(mut_src, f1_keep=0), mut_src)

    def test_ib3_monotonic_hoisted_up_and_vertex_gate(self) -> None:
        up_helper = (
            "static inline int _50(thread const int& _1, thread const int& _2, "
            "thread const int& _3, thread int& _4, thread uint& gl_SubgroupInvocationID)\n{\n"
            "    uint _6 = uint(as_type<int>(gl_SubgroupInvocationID)) - uint(_2);\n"
            "    int _7 = (_3 >> uint(8)) & 31;\n"
            "    return spvSubgroupShuffle(_1, _6);\n}\n"
        )
        bfly_helper = (
            "static inline int _60(thread const int& _1, thread const int& _2, "
            "thread const int& _3, thread int& _4, thread uint& gl_SubgroupInvocationID)\n{\n"
            "    int _7 = (_3 >> uint(8)) & 31;\n"
            "    int _8 = as_type<int>(gl_SubgroupInvocationID) ^ _2;\n"
            "    return spvSubgroupShuffle(_1, uint(_8));\n}\n"
        )
        idx_helper = (
            "static inline int _70(thread const int& _1, thread const int& _2, "
            "thread const int& _3, thread int& _4, thread uint& gl_SubgroupInvocationID)\n{\n"
            "    int _7 = (_3 >> uint(8)) & 31;\n"
            "    int _8 = (int(gl_SubgroupInvocationID) & _7) | _2;\n"
            "    return _8 <= 31 ? spvSubgroupShuffle(_1, uint(_8)) : _1;\n}\n"
        )
        src = (
            up_helper
            + bfly_helper
            + idx_helper
            + "vertex main0_out main0(uint gl_SubgroupInvocationID [[thread_index_in_simdgroup]])\n{\n"
            + "    int _10 = 1;\n"
            + "    int _11 = 0;\n"
            + "    int _12 = 7171;\n"
            + "    int _13 = 0;\n"
            + "    int _20 = 0;\n"
            + "    _20 = _50(_20, _10, _11, _13, gl_SubgroupInvocationID);\n"
            + "    _20 = _50(_20, _10, _11, _13, gl_SubgroupInvocationID);\n"
            + "    int _21 = _60(_20, _10, _12, _13, gl_SubgroupInvocationID);\n"
            + "    int _22 = _70(_20, _10, _12, _13, gl_SubgroupInvocationID);\n"
            + "    return {};\n}\n"
        )
        out, st = dmsh_idioms.ib3_specialize_const_shfl(src)
        # Monotonic counter: _ib3_ok_0 and _ib3_ok_1, never duplicate _ib3_ok__20.
        self.assertIn("bool _ib3_ok_0 =", out)
        self.assertIn("bool _ib3_ok_1 =", out)
        self.assertNotIn("_ib3_ok__20", out)
        # simd_shuffle_up hoisted before the ternary.
        self.assertIn("int _ib3_up_0 = as_type<int>(simd_shuffle_up(", out)
        self.assertIn("_20 = _ib3_ok_0 ? _ib3_up_0 : _20;", out)
        # Vertex shader: bfly falls back to simd_shuffle_xor; idx quad_shuffle is skipped.
        self.assertNotIn("quad_shuffle_xor", out)
        self.assertNotIn("quad_shuffle(", out)
        self.assertIn("ib3_bfly_simd_vs", out)
        self.assertIn("int _22 = _70(", out)
        # Shift-assign mutation excluded from single-def consts.
        shift_src = "int _1 = 4;\n_1 <<= 1;\n"
        self.assertNotIn("_1", dmsh_idioms._collect_single_def_int_consts(shift_src))

    def test_r11_pre_partial_mut_and_spv_subgroup_early_exit(self) -> None:
        # Pre-loop `_10.x = a;` must record `_10` in var_to_units so `_10` is not cloned uninitialized.
        pm_src = (
            "fragment main0_out main0()\n{\n"
            "    float4 _10;\n"
            "    _10.x = in.a;\n"
            "    float _11 = _10.x + 1.0;\n"
            "    float _12 = _11 + 2.0;\n"
            "    float _13 = _12 + 3.0;\n"
            "    float _14 = _13 + 4.0;\n"
            "    for (int _i = 0; _i < 4; _i++)\n    {\n"
            "        out.c.y += float(_i);\n"
            "    }\n"
            "    out.c.x = _11 + _12 + _13 + _14;\n"
            "    return out;\n}\n"
        )
        out_pm, _st_pm = dmsh_loop.sink_post_loop_defs(pm_src, min_only_after=2)
        self.assertIn("float4 _10_rm;", out_pm)
        self.assertIn("_10_rm.x = in.a;", out_pm)
        # Early exit inside loop must block hoisting spvSubgroup / spvQuad ops.
        sg_src = (
            "fragment main0_out main0()\n{\n"
            "    float _11 = spvSubgroupBroadcast(in.a, 0u);\n"
            "    float _12 = _11 + 1.0;\n"
            "    float _13 = _12 + 2.0;\n"
            "    float _14 = _13 + 3.0;\n"
            "    for (int _i = 0; _i < 4; _i++)\n    {\n"
            "        if (_i == 2) { discard_fragment(); }\n"
            "        out.c.y += float(_i);\n"
            "    }\n"
            "    out.c.x = _11 + _12 + _13 + _14;\n"
            "    return out;\n}\n"
        )
        out_sg, st_sg = dmsh_loop.sink_post_loop_defs(sg_src, min_only_after=2)
        self.assertEqual(out_sg, sg_src)
        self.assertFalse(st_sg.get("r11_applied"))


if __name__ == "__main__":
    unittest.main()
