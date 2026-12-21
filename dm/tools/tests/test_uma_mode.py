"""Unit tests for Production Phase 1 GPU UMA (T-349) translator rewrites:
- Call-free DMSH_UMA_MODE_FC (0=stock, 1=single hot pool, 2=4 MiB direct cell table) returning zero_bank on miss
- 948 B dmsh_raw_base spans without <= 64 B cap + 16 KiB zero_bank
- 2-span grouped load collapse with overflow-safe bounds (with/without const depending on raw writes/atomics)
- Raw writes/atomics left untouched on stock dmsh_raw_find"""
from pathlib import Path
import sys
import unittest

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / 'dm/gfx/tools'))
import dmsh_abi as abi   # noqa: E402
import dmsh_rewrite   # noqa: E402


STOCK_RAW_BASE_PS = """#include <metal_stdlib>
using namespace metal;

struct _44 { uint _m0[1]; };
struct main0_out {
    float4 _m0 [[color(0)]];
};

static __attribute__((noinline))
int dmsh_raw_find(uint lo, uint hi, const device _44& tbl)
{
    return 0;
}

static inline __attribute__((always_inline))
int dmsh_raw_base(thread const int& _10, thread const int& _11, thread const int& _12, const device _44& fp_s1, thread uint& _55, thread uint& _57, thread uint& _59, thread uint& _61, thread uint& _63, thread uint& _65, thread uint& _67, thread uint& _69, thread uint& _71, thread uint& _73, thread uint& _75, thread uint& _77, thread uint& _79, thread uint& _81, thread uint& _83, thread uint& _85)
{
    int idx = dmsh_raw_find(uint(_10), uint(_11), fp_s1);
    return idx;
}

static inline __attribute__((always_inline))
int _146(thread const int& _13058, thread const int& _13059, thread const int& _13060, thread const int& _13061, thread const int& _13062, thread const int& _13063, thread const int& _13064, thread const int& _13065, thread spvUnsafeArray<uint, 3>& _90)
{
    int _13068 = _13065 + 16;
    bool _13070 = uint(_13068) <= uint(_13060);
    bool _13072 = uint(_13065) >= uint(_13063);
    bool _13074 = uint(_13068) <= uint(_13064);
    bool _13076 = _13072 && _13074;
    bool _13078 = _13070 || _13076;
    if (_13078)
    {
        int _13080 = _13070 ? _13058 : _13061;
        int _13082 = _13070 ? _13059 : _13062;
        uint4 _13132 = *(reinterpret_cast<const device uint4*>(as_type<ulong>(uint2(uint(_13080), uint(_13082))) + ulong(uint(_13065))));
        _90[0] = _13132.y;
        _90[1] = _13132.z;
        _90[2] = _13132.w;
        float _13084 = as_type<float>(_13132.x);
        return as_type<int>(_13084);
    }
    _90[0] = 0u;
    _90[1] = 0u;
    _90[2] = 0u;
    return 0;
}

static inline __attribute__((always_inline))
int _147(thread const int& _13147, thread const int& _13148, thread const int& _13149, thread const int& _13150, thread const int& _13151, thread const int& _13152, thread const int& _13153, thread const int& _13154)
{
    int _13157 = _13154 + 4;
    bool _13159 = uint(_13157) <= uint(_13149);
    bool _13161 = uint(_13154) >= uint(_13152);
    bool _13163 = uint(_13157) <= uint(_13153);
    bool _13165 = _13161 && _13163;
    bool _13167 = _13159 || _13165;
    if (_13167)
    {
        int _13169 = _13159 ? _13147 : _13150;
        int _13171 = _13159 ? _13148 : _13151;
        uint _13219 = *(reinterpret_cast<const device uint*>(as_type<ulong>(uint2(uint(_13169), uint(_13171))) + ulong(uint(_13154))));
        float _13173 = as_type<float>(_13219);
        return as_type<int>(_13173);
    }
    return 0;
}

fragment main0_out main0(const device _44& fp_s1 [[buffer(0)]])
{
    main0_out out = {};
    uint c0=0,c1=0,c2=0,c3=0,c4=0,c5=0,c6=0,c7=0,c8=0,c9=0,o0=0,o1=0,o2=0,o3=0,o4=0,o5=0;
    int cap = dmsh_raw_base(0, 0, 948, fp_s1, c0,c1,c2,c3,c4,c5,c6,c7,c8,c9,o0,o1,o2,o3,o4,o5);
    out._m0 = float4(float(cap));
    return out;
}
"""


class UmaModeRewriteTests(unittest.TestCase):
    def test_fc_decl_and_call_free_modes(self):
        out = dmsh_rewrite.uma_mode_rewrite(STOCK_RAW_BASE_PS)
        self.assertIn(f'constant uint dm_uma_mode [[function_constant({abi.UMA_MODE_FC})]];', out)
        self.assertIn('dm_uma_mode_val = is_function_constant_defined(dm_uma_mode) ? dm_uma_mode : 0u;', out)
        # Mode 1 + Mode 2 (2-level 4 KiB page table) underflow-safe bounds checks returning hdr[3] (zero_bank) on miss
        self.assertIn('(hi > lo) && (guest >= lo) && (hi >= span) && (guest <= hi - span)', out)
        self.assertIn('ulong rel = guest - hdr[4];', out)
        self.assertIn('if (rel < hdr[6])', out)
        self.assertIn('uint l2_blk = reinterpret_cast<const device uint*>(hdr[5])[uint(rel >> 20)];', out)
        self.assertIn('ulong2 leaf = reinterpret_cast<const device ulong2*>(hdr[7])[(ulong(l2_blk) << 8) | ((rel >> 12) & 255ul)];', out)
        self.assertIn('ulong dm_uma_resolve(ulong guest, ulong span, const device ulong* hdr)', out)
        self.assertNotIn('dm_uma_resolve_rw', out)
        self.assertNotIn('thread bool& in_bounds', out)
        self.assertIn('ulong hi = leaf.y & 0x0000fffffffffffful;', out)
        res_start = out.index('ulong dm_uma_resolve(')
        res_body = out[res_start:out.index('\n}\n', res_start)]
        self.assertIn('if (rel < hdr[6])', res_body)
        self.assertIn('bool ok = (guest < hi) && (span <= hi - guest);', res_body)
        self.assertIn('return select(hdr[3], guest + leaf.x, ok);', res_body)
        self.assertNotIn('if (guest < hi && span <= hi - guest)', res_body)
        self.assertIn('return hdr[3];', res_body)
        # Call-free dmsh_raw_base fast path resolves span 0 and cross-segment span 1 inline via dm_uma_lookup (no 3rd 4096-step miss-probe, no noinline call frame)
        self.assertIn('ulong2 dm_uma_lookup(ulong guest, const device ulong* hdr)', out)
        self.assertNotIn('dm_uma_lookup_span1', out)
        self.assertIn('int idx = dmsh_raw_find(uint(_10), uint(_11), fp_s1);', out)
        rb_start = out.index('int dmsh_raw_base(')
        rb_body = out[rb_start:out.index('\n}\n', rb_start)]
        self.assertIn('ulong2 _dm_s0 = dm_uma_lookup(_dm_g, _dm_hdr);', rb_body)
        self.assertIn('if (_dm_rem0 >= ulong(uint(_12)))', rb_body)
        self.assertIn('ulong _dm_g2 = _dm_g + _dm_rem0;', rb_body)
        self.assertIn('ulong2 _dm_s1 = dm_uma_lookup(_dm_g2, _dm_hdr);', rb_body)
        self.assertIn('ulong _dm_p1 = _dm_g + _dm_s1.x;', rb_body)
        self.assertIn('return int(_dm_rem0);', rb_body)
        self.assertIn('ulong _dm_z = _dm_hdr[3];', rb_body)
        self.assertNotIn('4096ul', rb_body)
        self.assertNotIn('if (_dm_ok)', rb_body)

    def test_raw_find_stays_noinline_except_mesh(self):
        inlined_src = STOCK_RAW_BASE_PS.replace(
            'static __attribute__((noinline))\nint dmsh_raw_find(',
            'static inline __attribute__((always_inline))\nint dmsh_raw_find(',
        )
        for stage in ('ps', 'vs', 'cs', 'ts', 'rt', ''):
            out = dmsh_rewrite.raw_noinline(inlined_src, stage=stage)
            self.assertIn('static __attribute__((noinline))\nint dmsh_raw_find(', out)
        out_ms = dmsh_rewrite.raw_noinline(STOCK_RAW_BASE_PS, stage='ms')
        self.assertIn('static inline __attribute__((always_inline))\nint dmsh_raw_find(', out_ms)

    def test_2span_collapse_mode1_only_overflow_safe_bounds(self):
        out = dmsh_rewrite.uma_mode_rewrite(STOCK_RAW_BASE_PS)
        # 2-span grouped load collapse is restricted to Mode 1 (`== 1u`) so Mode 2 preserves cross-segment span-1 reads
        f146_start = out.index('int _146(')
        f146_body = out[f146_start:out.index('\n}\n', f146_start)]
        self.assertIn('if (dm_uma_mode_val == 1u)', f146_body)
        self.assertNotIn('if (dm_uma_mode_val != 0u)', f146_body)
        f147_start = out.index('int _147(')
        f147_body = out[f147_start:out.index('\n}\n', f147_start)]
        self.assertIn('if (dm_uma_mode_val == 1u)', f147_body)
        self.assertNotIn('if (dm_uma_mode_val != 0u)', f147_body)
        # 2-span grouped load always emits overflow-safe bounds check (no 32-bit wrap, no redundant term)
        self.assertIn('if (uint(_13060) >= 16u && uint(_13065) <= uint(_13060) - 16u)', out)
        self.assertIn('if (uint(_13149) >= 4u && uint(_13154) <= uint(_13149) - 4u)', out)
        self.assertIn('uint4 _dm_v = *(reinterpret_cast<const device uint4*>(as_type<ulong>(uint2(uint(_13058), uint(_13059))) + ulong(uint(_13065))));', out)
        self.assertIn('uint _dm_v = *(reinterpret_cast<const device uint*>(as_type<ulong>(uint2(uint(_13147), uint(_13148))) + ulong(uint(_13154))));', out)

    def test_2span_mode2_preserves_span1_branch(self):
        out = dmsh_rewrite.uma_mode_rewrite(STOCK_RAW_BASE_PS)
        # Mode 1 early return in dmsh_raw_base skips 2nd lookup and zeroes c/d/e/f
        rb_start = out.index('int dmsh_raw_base(')
        rb_body = out[rb_start:out.index('\n}\n', rb_start)]
        self.assertIn('if (dm_uma_mode_val == 1u)', rb_body)
        self.assertIn('else if (dm_uma_mode_val != 0u)', rb_body)
        m1_rb = rb_body[rb_body.index('if (dm_uma_mode_val == 1u)'):rb_body.index('else if (dm_uma_mode_val != 0u)')]
        self.assertEqual(m1_rb.count('dm_uma_lookup('), 1)
        self.assertIn('_79 = 0u; _81 = 0u; _83 = 0u; _85 = 0u;', m1_rb)

        # Under Mode 2 (dm_uma_mode_val == 2u), span-1 reads are preserved while start1 (_13063) is replaced by cap0 (_13060)
        f146_start = out.index('int _146(')
        f146_body = out[f146_start:out.index('\n}\n', f146_start)]
        m2_start = f146_body.index('    else if (dm_uma_mode_val == 2u)\n')
        m2_end = f146_body.index('    }\n', m2_start) + len('    }\n')
        m2_block = f146_body[m2_start:m2_end]
        self.assertIn('uint(_13065) >= uint(_13060)', m2_block)
        self.assertIn('uint(_13065) <= uint(_13064) - 16u', m2_block)
        self.assertIn('_dm_in0 ? uint(_13058) : uint(_13061)', m2_block)
        self.assertIn('_dm_in0 ? uint(_13059) : uint(_13062)', m2_block)
        self.assertNotIn('_13063', m2_block)
        # Mode 0 still falls through to original 2-span check
        after_guard = f146_body[m2_end:]
        self.assertIn('bool _13072 = uint(_13065) >= uint(_13063);', after_guard)
        self.assertIn('bool _13074 = uint(_13068) <= uint(_13064);', after_guard)
        self.assertIn('int _13080 = _13070 ? _13058 : _13061;', after_guard)
        self.assertIn('int _13082 = _13070 ? _13059 : _13062;', after_guard)
        # Helper still keeps always_inline
        self.assertIn('static inline __attribute__((always_inline))\nint _146(', out)

    def test_raw_read_call_free_zero_bank(self):
        with_read = STOCK_RAW_BASE_PS.replace(
            'fragment main0_out main0(',
            """static inline __attribute__((always_inline))
int load_raw4(thread const int& _20, thread const int& _21, const device _44& fp_s1)
{
    int idx = dmsh_raw_find(uint(_20), uint(_21), fp_s1);
    return int(*(reinterpret_cast<const device uint*>(ulong(idx))));
}

fragment main0_out main0(""",
        )
        out = dmsh_rewrite.uma_mode_rewrite(with_read)
        # Call-free fast path loads directly from _dm_p (zero_bank on miss) and returns without falling through to dmsh_raw_find
        start = out.index('int load_raw4(')
        fn_body = out[start:out.index('\n}\n', start)]
        self.assertNotIn('if (_dm_ok)', fn_body)
        self.assertIn('uint _dm_v = *(reinterpret_cast<const device uint*>(_dm_p));', fn_body)
        self.assertIn('return as_type<int>(_dm_v);', fn_body)
        self.assertIn('int idx = dmsh_raw_find(uint(_20), uint(_21), fp_s1);', fn_body)

    def test_raw_writes_and_atomics_untouched_and_drop_const(self):
        with_writes = STOCK_RAW_BASE_PS.replace(
            'fragment main0_out main0(',
            """static inline __attribute__((always_inline))
void store_raw(thread const int& _20, thread const int& _21, thread const int& _22, device _44& fp_s1, device _44& fp_s2, thread uint& _c0)
{
    int idx = dmsh_raw_find(uint(_20), uint(_21), fp_s1);
    *(reinterpret_cast<device uint*>(ulong(idx))) = uint(_22);
    fp_s2._m0[0] = 1u;
}

static inline __attribute__((always_inline))
int atomic_raw(thread const int& _30, thread const int& _31, thread const int& _32, device _44& fp_s1, device _44& fp_s2)
{
    int idx = dmsh_raw_find(uint(_30), uint(_31), fp_s1);
    fp_s2._m0[0] = 1u;
    return int(atomic_fetch_add_explicit(reinterpret_cast<device atomic_uint*>(ulong(idx)), uint(_32), memory_order_relaxed));
}

fragment main0_out main0(""",
        )
        out = dmsh_rewrite.uma_mode_rewrite(with_writes)
        # Grouped load omits `const` when shader has raw writes/atomics
        self.assertIn('reinterpret_cast<device uint4*>(', out)
        self.assertNotIn('reinterpret_cast<const device uint4*>(as_type<ulong>(uint2(uint(_13058)', out)
        # Raw store and raw atomic helpers stay 100% on stock dmsh_raw_find
        s_start = out.index('void store_raw(')
        s_body = out[s_start:out.index('\n}\n', s_start)]
        self.assertNotIn('dm_uma_mode_val', s_body)
        self.assertNotIn('dm_uma_resolve', s_body)
        self.assertIn('fp_s2._m0[0] = 1u;', s_body)
        a_start = out.index('int atomic_raw(')
        a_body = out[a_start:out.index('\n}\n', a_start)]
        self.assertNotIn('dm_uma_mode_val', a_body)
        self.assertNotIn('dm_uma_resolve', a_body)
        self.assertIn('atomic_fetch_add_explicit(', a_body)

    def _make_subword_ps(self, post_ops, ret_expr='_26062'):
        return STOCK_RAW_BASE_PS.replace(
            'fragment main0_out main0(',
            f"""static inline __attribute__((always_inline))
int _142(thread const int& _25960, thread const int& _25961, device _44& cp_s6, thread uint& p_75)
{{
    uint _75 = p_75;
    int _26008 = dmsh_raw_find(_25960, _25961, cp_s6);
    if (_26008 != 0)
    {{
        int _26042 = _25960 & (-4);
        uint _26236 = *(reinterpret_cast<device uint*>(as_type<ulong>(uint2(uint(_26042), uint(_25961)))));
        float _26054 = as_type<float>(_26236);
        int _26056 = _25960 & 3;
        int _26058 = _26056 << 3;
        uint _26060 = uint(int(uint(as_type<int>(_26054)) >> uint(_26058)));
{post_ops}
        p_75 = _75;
        return {ret_expr};
    }}
    p_75 = _75;
    return 0;
}}

fragment main0_out main0(""",
        )

    def test_subword_u16_pragmata_shape(self):
        # Exact PRAGMATA 12a52b683eec95c1_b.metal:_142 U16 raw-load helper shape
        msl = self._make_subword_ps('        int _26062 = int(_26060) & 65535;')
        out = dmsh_rewrite.uma_mode_rewrite(msl)
        start = out.index('int _142(')
        fn_body = out[start:out.index('\n}\n', start)]
        self.assertIn('ulong _dm_ga = _dm_g & ~3ul;', fn_body)
        self.assertIn('uint _dm_sh = uint(_dm_g & 3ul) << 3u;', fn_body)
        self.assertIn('ulong _dm_p = dm_uma_resolve(_dm_ga, 4ul, _dm_hdr);', fn_body)
        self.assertIn('return int((_dm_v >> _dm_sh) & 0xffffu);', fn_body)

    def test_subword_u8_s16_s8_shapes(self):
        cases = [
            ('        int _26062 = int(_26060) & 255;', 'return int((_dm_v >> _dm_sh) & 0xffu);'),
            ('        int _26061 = int(_26060) << 16;\n        int _26062 = _26061 >> 16;', 'return int(short(_dm_v >> _dm_sh));'),
            ('        int _26061 = int(_26060) << 24;\n        int _26062 = _26061 >> 24;', 'return int(char(_dm_v >> _dm_sh));'),
        ]
        for post_ops, expected_ret in cases:
            out = dmsh_rewrite.uma_mode_rewrite(self._make_subword_ps(post_ops))
            start = out.index('int _142(')
            fn_body = out[start:out.index('\n}\n', start)]
            self.assertIn('ulong _dm_ga = _dm_g & ~3ul;', fn_body)
            self.assertIn('uint _dm_sh = uint(_dm_g & 3ul) << 3u;', fn_body)
            self.assertIn(expected_ret, fn_body)

    def test_unknown_post_load_bitop_skipped_safely(self):
        # Unknown post-load bit-op must leave helper untouched on stock dmsh_raw_find
        msl = self._make_subword_ps('        int _26062 = (int(_26060) & 4095) ^ 1;')
        out = dmsh_rewrite.uma_mode_rewrite(msl)
        start = out.index('int _142(')
        fn_body = out[start:out.index('\n}\n', start)]
        self.assertNotIn('dm_uma_resolve', fn_body)
        self.assertNotIn('dm_uma_mode_val', fn_body)

        # Also a plain uint load with an unrecognized post-load shift/mask must be skipped
        plain_weird = STOCK_RAW_BASE_PS.replace(
            'fragment main0_out main0(',
            """static inline __attribute__((always_inline))
int load_weird(thread const int& _20, thread const int& _21, const device _44& fp_s1)
{
    int idx = dmsh_raw_find(uint(_20), uint(_21), fp_s1);
    uint _v = *(reinterpret_cast<const device uint*>(ulong(idx)));
    int _r = int(_v) & 255;
    return _r;
}

fragment main0_out main0(""",
        )
        out2 = dmsh_rewrite.uma_mode_rewrite(plain_weird)
        s2 = out2.index('int load_weird(')
        b2 = out2[s2:out2.index('\n}\n', s2)]
        self.assertNotIn('dm_uma_resolve', b2)
        self.assertNotIn('dm_uma_mode_val', b2)

    def test_grouped_load_consumer_always_inline_upgrade(self):
        # Plain static helper consuming dmsh_raw_base pointers (reinterpret_cast<) gets upgraded to always_inline
        with_plain = STOCK_RAW_BASE_PS.replace(
            'fragment main0_out main0(',
            """static
int raw_consumer(thread const int& _10, thread const int& _11, thread const int& _12)
{
    uint _v = *(reinterpret_cast<const device uint*>(as_type<ulong>(uint2(uint(_10), uint(_11))) + ulong(uint(_12))));
    return as_type<int>(_v);
}

fragment main0_out main0(""",
        )
        out = dmsh_rewrite.uma_mode_rewrite(with_plain)
        self.assertIn('static inline __attribute__((always_inline))\nint raw_consumer(', out)
        # dmsh_raw_find remains noinline
        self.assertIn('static __attribute__((noinline))\nint dmsh_raw_find(', out)

    def test_raw_stores_4b_8b_16b_with_glog_and_oob_guard(self):
        msl = STOCK_RAW_BASE_PS.replace(
            'const device _44& fp_s1', 'device _44& fp_s1',
        ).replace(
            'fragment main0_out main0(',
            """static inline __attribute__((always_inline))
void store_raw4(thread const int& _10, thread const int& _11, thread const int& _12, device _44& cp_s3, device _44& cp_s8, thread uint& p_51)
{
    uint _51 = p_51;
    int _idx = dmsh_raw_find(_10, _11, cp_s3);
    if (_idx != 0)
    {
        uint _w = uint(_idx) >> 5u;
        uint _b = 1u << (uint(_idx) & 31u);
        if ((cp_s8._m0[_w] & _b) == 0u)
        {
            uint _old = atomic_fetch_or_explicit((device atomic_uint*)&cp_s8._m0[_w], _b, memory_order_relaxed);
        }
        *(reinterpret_cast<device uint*>(as_type<ulong>(uint2(uint(_10), uint(_11))))) = uint(_12);
        p_51 = _51;
        return;
    }
    p_51 = _51;
}

static inline __attribute__((always_inline))
void store_raw8(thread const int& _10, thread const int& _11, thread const int& _12, thread const int& _13, device _44& cp_s3, device _44& cp_s8)
{
    int _idx = dmsh_raw_find(_10, _11, cp_s3);
    if (_idx != 0)
    {
        uint _old = atomic_fetch_or_explicit((device atomic_uint*)&cp_s8._m0[0], 1u, memory_order_relaxed);
        *(reinterpret_cast<device uint2*>(as_type<ulong>(uint2(uint(_10), uint(_11))))) = uint2(uint(_12), uint(_13));
    }
}

static inline __attribute__((always_inline))
void store_raw16_noglog(thread const int& _10, thread const int& _11, thread const int& _12, thread const int& _13, thread const int& _14, thread const int& _15, device _44& cp_s3)
{
    int _idx = dmsh_raw_find(_10, _11, cp_s3);
    if (_idx != 0)
    {
        *(reinterpret_cast<device uint4*>(as_type<ulong>(uint2(uint(_10), uint(_11))))) = uint4(uint(_12), uint(_13), uint(_14), uint(_15));
    }
}

fragment main0_out main0(""",
        )
        out = dmsh_rewrite.uma_mode_rewrite(msl)
        # RW helper decl emitted with 0ul OOB return (never zero_bank hdr[3]) and packed k
        self.assertIn('ulong dm_uma_resolve_rw(ulong guest, ulong span, const device ulong* hdr, thread uint& out_k)', out)
        rw_decl = out[out.index('ulong dm_uma_resolve_rw('):out.index('\n}\n', out.index('ulong dm_uma_resolve_rw('))]
        self.assertIn('out_k = uint(hdr[7]);', rw_decl)
        self.assertIn('out_k = uint(leaf.y >> 48);', rw_decl)
        self.assertIn('return 0ul;', rw_decl)
        self.assertNotIn('hdr[3]', rw_decl)

        # 4B store with gmem_log
        s4 = out[out.index('void store_raw4('):out.index('\n}\n', out.index('void store_raw4('))]
        self.assertIn('ulong _dm_gpu = dm_uma_resolve_rw(_dm_g, 4ul, _dm_hdr, _dm_k);', s4)
        self.assertIn('if (_dm_gpu != 0ul)', s4)
        self.assertIn('*(reinterpret_cast<device uint*>(_dm_gpu)) = uint(_12);', s4)
        self.assertIn('uint _dm_w = _dm_k >> 5u;', s4)
        self.assertIn('atomic_fetch_or_explicit((device atomic_uint*)&cp_s8._m0[_dm_w], _dm_b, memory_order_relaxed);', s4)
        self.assertIn('    else\n    {\n', s4)
        self.assertIn('int _idx = dmsh_raw_find(_10, _11, cp_s3);', s4)

        # 8B store with gmem_log
        s8 = out[out.index('void store_raw8('):out.index('\n}\n', out.index('void store_raw8('))]
        self.assertIn('ulong _dm_gpu = dm_uma_resolve_rw(_dm_g, 8ul, _dm_hdr, _dm_k);', s8)
        self.assertIn('*(reinterpret_cast<device uint2*>(_dm_gpu)) = uint2(uint(_12), uint(_13));', s8)
        self.assertIn('&cp_s8._m0[_dm_w]', s8)

        # 16B store without gmem_log
        s16 = out[out.index('void store_raw16_noglog('):out.index('\n}\n', out.index('void store_raw16_noglog('))]
        self.assertIn('ulong _dm_gpu = dm_uma_resolve_rw(_dm_g, 16ul, _dm_hdr, _dm_k);', s16)
        self.assertIn('*(reinterpret_cast<device uint4*>(_dm_gpu)) = uint4(uint(_12), uint(_13), uint(_14), uint(_15));', s16)
        self.assertNotIn('_dm_w', s16)

        # dmsh_raw_base on non-const device _44& fp_s1 works cleanly
        rb = out[out.index('int dmsh_raw_base('):out.index('\n}\n', out.index('int dmsh_raw_base('))]
        self.assertIn('const device ulong* _dm_hdr = reinterpret_cast<const device ulong*>(&fp_s1)', rb)
        self.assertIn('reinterpret_cast<device uint4*>(', out)

    def test_raw_atomics_and_safe_skips(self):
        msl = STOCK_RAW_BASE_PS.replace(
            'fragment main0_out main0(',
            """static inline __attribute__((always_inline))
int atomic_add_raw(thread const int& _10, thread const int& _11, thread const int& _12, device _44& cp_s3, device _44& cp_s8, thread uint& p_51)
{
    uint _51 = p_51;
    int _idx = dmsh_raw_find(_10, _11, cp_s3);
    if (_idx != 0)
    {
        uint _w = uint(_idx) >> 5u;
        uint _b = 1u << (uint(_idx) & 31u);
        if ((cp_s8._m0[_w] & _b) == 0u)
        {
            uint _old = atomic_fetch_or_explicit((device atomic_uint*)&cp_s8._m0[_w], _b, memory_order_relaxed);
        }
        uint _res = atomic_fetch_add_explicit(reinterpret_cast<device atomic_uint*>(as_type<ulong>(uint2(uint(_10), uint(_11)))), uint(_12), memory_order_relaxed);
        p_51 = _51;
        return int(_res);
    }
    p_51 = _51;
    return 0;
}

static inline __attribute__((always_inline))
int atomic_max_raw(thread const int& _10, thread const int& _11, thread const int& _12, device _44& cp_s3)
{
    int _idx = dmsh_raw_find(_10, _11, cp_s3);
    if (_idx != 0)
    {
        return int(atomic_fetch_max_explicit((device atomic_uint*)(as_type<ulong>(uint2(uint(_10), uint(_11)))), uint(_12), memory_order_relaxed));
    }
    return 0;
}

static inline __attribute__((always_inline))
int atomic_cas_skip(thread const int& _10, thread const int& _11, thread const int& _12, thread const int& _13, device _44& cp_s3)
{
    int _idx = dmsh_raw_find(_10, _11, cp_s3);
    uint _exp = uint(_12);
    atomic_compare_exchange_weak_explicit(reinterpret_cast<device atomic_uint*>(as_type<ulong>(uint2(uint(_10), uint(_11)))), &_exp, uint(_13), memory_order_relaxed, memory_order_relaxed);
    return int(_exp);
}

static inline __attribute__((always_inline))
void store_subword_skip(thread const int& _10, thread const int& _11, thread const int& _12, device _44& cp_s3)
{
    int _idx = dmsh_raw_find(_10, _11, cp_s3);
    int _a = _10 & (-4);
    *(reinterpret_cast<device uint*>(as_type<ulong>(uint2(uint(_a), uint(_11))))) = uint(_12);
}

fragment main0_out main0(""",
        )
        out = dmsh_rewrite.uma_mode_rewrite(msl)
        # atomic_add_raw rewritten with glog + OOB return 0 + Mode 0 else
        a1 = out[out.index('int atomic_add_raw('):out.index('\n}\n', out.index('int atomic_add_raw('))]
        self.assertIn('ulong _dm_gpu = dm_uma_resolve_rw(_dm_g, 4ul, _dm_hdr, _dm_k);', a1)
        self.assertIn('&cp_s8._m0[_dm_w]', a1)
        self.assertIn('return int(atomic_fetch_add_explicit(reinterpret_cast<device atomic_uint*>(_dm_gpu), uint(_12), memory_order_relaxed));', a1)
        self.assertIn('return 0;', a1)
        self.assertIn('    else\n    {\n', a1)

        # atomic_max_raw rewritten without glog
        a2 = out[out.index('int atomic_max_raw('):out.index('\n}\n', out.index('int atomic_max_raw('))]
        self.assertIn('return int(atomic_fetch_max_explicit(reinterpret_cast<device atomic_uint*>(_dm_gpu), uint(_12), memory_order_relaxed));', a2)
        self.assertNotIn('_dm_w', a2)

        # CAS atomic and sub-word store strictly skipped onto stock dmsh_raw_find
        cas = out[out.index('int atomic_cas_skip('):out.index('\n}\n', out.index('int atomic_cas_skip('))]
        self.assertNotIn('dm_uma_mode_val', cas)
        self.assertNotIn('dm_uma_resolve_rw', cas)
        sw = out[out.index('void store_subword_skip('):out.index('\n}\n', out.index('void store_subword_skip('))]
        self.assertNotIn('dm_uma_mode_val', sw)
        self.assertNotIn('dm_uma_resolve_rw', sw)

    def test_raw_store_and_atomic_mismatched_find_args_skipped(self):
        msl = STOCK_RAW_BASE_PS.replace(
            'fragment main0_out main0(',
            """static inline __attribute__((always_inline))
void store_mismatch(thread const int& _10, thread const int& _11, thread const int& _12, device _44& cp_s3)
{
    int _idx = dmsh_raw_find(_11, _10, cp_s3);
    if (_idx != 0)
    {
        *(reinterpret_cast<device uint*>(as_type<ulong>(uint2(uint(_11), uint(_10))))) = uint(_12);
    }
}

static inline __attribute__((always_inline))
int atomic_mismatch(thread const int& _10, thread const int& _11, thread const int& _12, device _44& cp_s3)
{
    int _idx = dmsh_raw_find(_11, _10, cp_s3);
    if (_idx != 0)
    {
        return int(atomic_fetch_add_explicit(reinterpret_cast<device atomic_uint*>(as_type<ulong>(uint2(uint(_11), uint(_10)))), uint(_12), memory_order_relaxed));
    }
    return 0;
}

fragment main0_out main0(""",
        )
        out = dmsh_rewrite.uma_mode_rewrite(msl)
        sm = out[out.index('void store_mismatch('):out.index('\n}\n', out.index('void store_mismatch('))]
        self.assertNotIn('dm_uma_mode_val', sm)
        self.assertNotIn('dm_uma_resolve_rw', sm)
        am = out[out.index('int atomic_mismatch('):out.index('\n}\n', out.index('int atomic_mismatch('))]
        self.assertNotIn('dm_uma_mode_val', am)
        self.assertNotIn('dm_uma_resolve_rw', am)

    def test_local_alias_raw_store_and_reassigned_alias_rejected(self):
        msl = STOCK_RAW_BASE_PS.replace(
            'fragment main0_out main0(',
            """static inline __attribute__((always_inline))
void store_alias_ok(thread const int& _10, thread const int& _11, thread const int& _12, device _44& cp_s1, device _44& cp_s4)
{
    int _lo = _10;
    int _hi = _11;
    int _idx = dmsh_raw_find(_lo, _hi, cp_s1);
    if (_idx != 0)
    {
        uint _old = atomic_fetch_or_explicit((device atomic_uint*)&cp_s4._m0[0], 1u, memory_order_relaxed);
        *(reinterpret_cast<device uint*>(as_type<ulong>(uint2(uint(_10), uint(_11))))) = uint(_12);
    }
}

static inline __attribute__((always_inline))
void store_alias_reassigned(thread const int& _10, thread const int& _11, thread const int& _12, device _44& cp_s1)
{
    int _lo = _10;
    _lo = _12;
    int _idx = dmsh_raw_find(_lo, _11, cp_s1);
    if (_idx != 0)
    {
        *(reinterpret_cast<device uint*>(as_type<ulong>(uint2(uint(_lo), uint(_11))))) = uint(_12);
    }
}

fragment main0_out main0(""",
        )
        out = dmsh_rewrite.uma_mode_rewrite(msl)
        ok = out[out.index('void store_alias_ok('):out.index('\n}\n', out.index('void store_alias_ok('))]
        self.assertIn('dm_uma_resolve_rw(_dm_g, 4ul, _dm_hdr, _dm_k)', ok)
        self.assertIn('&cp_s4._m0[_dm_w]', ok)
        bad = out[out.index('void store_alias_reassigned('):out.index('\n}\n', out.index('void store_alias_reassigned('))]
        self.assertNotIn('dm_uma_resolve_rw', bad)

    def test_wrap_safe_subword_loads(self):
        msl = self._make_subword_ps('        int _26062 = int(_26060) & 65535;').replace(
            'int _26058 = _26056 << 3;',
            'int _26058 = int(uint(_26056) << uint(3));',
        )
        out = dmsh_rewrite.uma_mode_rewrite(msl)
        fn_body = out[out.index('int _142('):out.index('\n}\n', out.index('int _142('))]
        self.assertIn('ulong _dm_ga = _dm_g & ~3ul;', fn_body)
        self.assertIn('return int((_dm_v >> _dm_sh) & 0xffffu);', fn_body)

        msl_s16 = self._make_subword_ps(
            '        int _26061 = int(uint(_26060) << uint(16));\n'
            '        int _26062 = int(_26061 >> 16);'
        ).replace('int _26058 = _26056 << 3;', 'int _26058 = int(uint(_26056) << uint(3));')
        out_s16 = dmsh_rewrite.uma_mode_rewrite(msl_s16)
        fn_s16 = out_s16[out_s16.index('int _142('):out_s16.index('\n}\n', out_s16.index('int _142('))]
        self.assertIn('return int(short(_dm_v >> _dm_sh));', fn_s16)

    def test_nested_cast_raw_atomic_with_local_alias(self):
        msl = STOCK_RAW_BASE_PS.replace(
            'fragment main0_out main0(',
            """static inline __attribute__((always_inline))
int atomic_nested_cast(thread const int& _10, thread const int& _11, thread const int& _12, device _44& cp_s2, device _44& cp_s5)
{
    int _lo = _10;
    int _hi = _11;
    int _idx = dmsh_raw_find(_lo, _hi, cp_s2);
    if (_idx != 0)
    {
        uint _old = atomic_fetch_or_explicit((device atomic_uint*)&cp_s5._m0[0], 1u, memory_order_relaxed);
        uint _res = atomic_fetch_add_explicit((device atomic_uint*)(reinterpret_cast<device uint*>(as_type<ulong>(uint2(uint(_10), uint(_11))))), uint(_12), memory_order_relaxed);
        return int(_res);
    }
    return 0;
}

fragment main0_out main0(""",
        )
        out = dmsh_rewrite.uma_mode_rewrite(msl)
        ab = out[out.index('int atomic_nested_cast('):out.index('\n}\n', out.index('int atomic_nested_cast('))]
        self.assertIn('dm_uma_resolve_rw(_dm_g, 4ul, _dm_hdr, _dm_k)', ab)
        self.assertIn('&cp_s5._m0[_dm_w]', ab)
        self.assertIn('return int(atomic_fetch_add_explicit(reinterpret_cast<device atomic_uint*>(_dm_gpu), uint(_12), memory_order_relaxed));', ab)

    def test_wrap_safe_2span_and_subword_2span(self):
        msl = STOCK_RAW_BASE_PS.replace(
            'int _13068 = _13065 + 16;',
            'int _13068 = int(uint(_13065) + uint(16));',
        ).replace(
            'fragment main0_out main0(',
            """static inline __attribute__((always_inline))
int _148(thread const int& _14938, thread const int& _14939, thread const int& _14940, thread const int& _14941, thread const int& _14942, thread const int& _14943, thread const int& _14944, thread const int& _14945)
{
    int _14948 = int(uint(_14945) + uint(2));
    bool _14950 = uint(_14948) <= uint(_14940);
    bool _14952 = uint(_14945) >= uint(_14943);
    bool _14954 = uint(_14948) <= uint(_14944);
    bool _14956 = _14952 && _14954;
    bool _14958 = _14950 || _14956;
    if (_14958)
    {
        int _14960 = _14950 ? _14938 : _14941;
        int _14962 = _14950 ? _14939 : _14942;
        uint _15021 = *(reinterpret_cast<const device uint*>((as_type<ulong>(uint2(uint(_14960), uint(_14962))) + ulong(uint(_14945))) & 18446744073709551612ul));
        float _14964 = as_type<float>(_15021);
        int _14966 = int(uint(_14960) + uint(_14945));
        int _14968 = _14966 & 3;
        int _14970 = int(uint(_14968) << uint(3));
        uint _14972 = uint(int(uint(as_type<int>(_14964)) >> uint(_14970)));
        int _14974 = int(_14972) & 65535;
        return _14974;
    }
    return 0;
}

fragment main0_out main0(""",
        )
        out = dmsh_rewrite.uma_mode_rewrite(msl)
        f146 = out[out.index('int _146('):out.index('\n}\n', out.index('int _146('))]
        self.assertIn('if (dm_uma_mode_val == 1u)', f146)
        self.assertIn('else if (dm_uma_mode_val == 2u)', f146)
        f148 = out[out.index('int _148('):out.index('\n}\n', out.index('int _148('))]
        self.assertIn('if (dm_uma_mode_val == 1u)', f148)
        self.assertIn('else if (dm_uma_mode_val == 2u)', f148)
        m2_148 = f148[f148.index('else if (dm_uma_mode_val == 2u)'):f148.index('    }\n', f148.index('else if (dm_uma_mode_val == 2u)'))]
        self.assertIn('uint(_14945) >= uint(_14940)', m2_148)
        self.assertIn('return int((_dm_v >> _dm_sh) & 0xffffu);', m2_148)
        self.assertNotIn('_14943', m2_148)

    def test_subword_ssa_name_and_logical_shr_not_misclassified(self):
        # (a) SSA name _16012 must not be misclassified as s16 in 2-span subword load or raw load
        msl_ssa = STOCK_RAW_BASE_PS.replace(
            'fragment main0_out main0(',
            """static inline __attribute__((always_inline))
int _149(thread const int& _14938, thread const int& _14939, thread const int& _14940, thread const int& _14941, thread const int& _14942, thread const int& _14943, thread const int& _14944, thread const int& _14945)
{
    int _14948 = int(uint(_14945) + uint(2));
    bool _14950 = uint(_14948) <= uint(_14940);
    bool _14952 = uint(_14945) >= uint(_14943);
    bool _14954 = uint(_14948) <= uint(_14944);
    bool _14956 = _14952 && _14954;
    bool _14958 = _14950 || _14956;
    if (_14958)
    {
        int _14960 = _14950 ? _14938 : _14941;
        int _14962 = _14950 ? _14939 : _14942;
        uint _15021 = *(reinterpret_cast<const device uint*>((as_type<ulong>(uint2(uint(_14960), uint(_14962))) + ulong(uint(_14945))) & 18446744073709551612ul));
        int _14968 = _14960 & 3;
        int _14970 = _14968 << 3;
        uint _14972 = _15021 >> uint(_14970);
        int _16012 = int(_14972) + 1;
        int _14974 = _16012 >> 8;
        return _14974;
    }
    return 0;
}

fragment main0_out main0(""",
        )
        out_ssa = dmsh_rewrite.uma_mode_rewrite(msl_ssa)
        f149 = out_ssa[out_ssa.index('int _149('):out_ssa.index('\n}\n', out_ssa.index('int _149('))]
        self.assertNotIn('short(_dm_v', f149)
        self.assertNotIn('dm_uma_mode_val', f149)

        # (b) uint logical right shift >> 16 must not be misclassified as s16 (2-stmt and 1-stmt)
        for bad_post in (
            '        uint _26061 = uint(_26060) << uint(16);\n        int _26062 = int(_26061 >> 16);',
            '        uint _26061 = _26060 << 16;\n        int _26062 = _26061 >> 16;',
            '        int _26062 = int((_26060 << 16) >> 16);',
            '        int _26062 = (_26060 << 16) >> 16;',
        ):
            out_log = dmsh_rewrite.uma_mode_rewrite(self._make_subword_ps(bad_post))
            fn_log = out_log[out_log.index('int _142('):out_log.index('\n}\n', out_log.index('int _142('))]
            self.assertNotIn('dm_uma_resolve', fn_log)
            self.assertNotIn('short(_dm_v', fn_log)

        # Signed cast on LHS of >> after uint shift IS valid s16
        ok_post = '        uint _26061 = uint(_26060) << uint(16);\n        int _26062 = int(_26061) >> 16;'
        out_ok = dmsh_rewrite.uma_mode_rewrite(self._make_subword_ps(ok_post))
        fn_ok = out_ok[out_ok.index('int _142('):out_ok.index('\n}\n', out_ok.index('int _142('))]
        self.assertIn('return int(short(_dm_v >> _dm_sh));', fn_ok)

    def test_compound_assigned_and_scoped_alias_rejected(self):
        self.assertTrue(dmsh_rewrite._uma_arg_matches_param('_lo', '_10', '    int _lo = _10;\n'))
        self.assertFalse(dmsh_rewrite._uma_arg_matches_param('_lo', '_10', '    int _lo = _10;\n    _lo += 1;\n'))
        self.assertFalse(dmsh_rewrite._uma_arg_matches_param('_lo', '_10', '    int _lo = _10;\n    _lo <<= 2;\n'))
        self.assertFalse(dmsh_rewrite._uma_arg_matches_param('_lo', '_10', '    int _lo = _10;\n    ++_lo;\n'))
        self.assertFalse(dmsh_rewrite._uma_arg_matches_param('_lo', '_10', '    int _lo = _10;\n    _lo--;\n'))
        self.assertFalse(dmsh_rewrite._uma_arg_matches_param('_lo', '_10', '    if (cond) {\n        int _lo = _10;\n    }\n'))
        self.assertTrue(dmsh_rewrite._uma_arg_matches_param('_lo', '_10', '    if (cond) {\n        int _lo = _10;\n'))


SPARSE_HELPERS_MSL = """#include <metal_stdlib>
using namespace metal;

struct _44 { uint _m0[1]; };

static inline __attribute__((always_inline))
ulong dmsh_sparse_storage_address(thread const uint& _10, const device _44& _11)
{
    return ulong(_11._m0[_10]);
}

static inline __attribute__((always_inline))
uint dmsh_sparse_storage_load(thread const bool& _20, thread const uint& _21, const device _44& _22, thread const uint& _23)
{
    if (_20)
    {
        return _23;
    }
    return _22._m0[_21];
}

static inline __attribute__((always_inline))
void dmsh_sparse_storage_store(thread const bool& _30, thread const uint& _31, device _44& _32, thread const uint& _33)
{
    if (!_30)
    {
        _32._m0[_31] = _33;
    }
}

fragment void main0() {}
"""


class SparseStorageInlineTests(unittest.TestCase):
    def test_ps_and_cs_emit_always_inline_wrapper_and_outlined_slow(self):
        for stage in ('ps', 'cs'):
            out = dmsh_rewrite.sparse_storage_inline(SPARSE_HELPERS_MSL, stage=stage)
            self.assertIn(f'constant bool dm_sparse_off [[function_constant({abi.SPARSE_OFF_FC})]];', out)
            self.assertIn('constant bool dm_sparse_live = !is_function_constant_defined(dm_sparse_off) || !dm_sparse_off;', out)

            # Outlined plain static *_slow helpers hold the original body (no always_inline on *_slow)
            self.assertIn('\nstatic\nulong dmsh_sparse_storage_address_slow(', out)
            self.assertIn('\nstatic\nuint dmsh_sparse_storage_load_slow(', out)
            self.assertIn('\nstatic\nvoid dmsh_sparse_storage_store_slow(', out)
            self.assertNotIn('always_inline))\nulong dmsh_sparse_storage_address_slow(', out)
            self.assertNotIn('always_inline))\nuint dmsh_sparse_storage_load_slow(', out)
            self.assertNotIn('always_inline))\nvoid dmsh_sparse_storage_store_slow(', out)

            # Tiny always_inline wrappers guard with !dm_sparse_live and tail-call *_slow
            self.assertIn(
                'static inline __attribute__((always_inline))\n'
                'ulong dmsh_sparse_storage_address(thread const uint& _10, const device _44& _11)\n'
                '{\n'
                '    if (!dm_sparse_live) return 0ul;\n'
                '    return dmsh_sparse_storage_address_slow(_10, _11);\n'
                '}',
                out,
            )
            self.assertIn(
                'static inline __attribute__((always_inline))\n'
                'uint dmsh_sparse_storage_load(thread const bool& _20, thread const uint& _21, const device _44& _22, thread const uint& _23)\n'
                '{\n'
                '    if (!dm_sparse_live) return _23;\n'
                '    return dmsh_sparse_storage_load_slow(_20, _21, _22, _23);\n'
                '}',
                out,
            )
            self.assertIn(
                'static inline __attribute__((always_inline))\n'
                'void dmsh_sparse_storage_store(thread const bool& _30, thread const uint& _31, device _44& _32, thread const uint& _33)\n'
                '{\n'
                '    if (!dm_sparse_live) return;\n'
                '    dmsh_sparse_storage_store_slow(_30, _31, _32, _33);\n'
                '}',
                out,
            )

            # Idempotent on repeated application
            self.assertEqual(dmsh_rewrite.sparse_storage_inline(out, stage=stage), out)

    def test_vs_unchanged_plain_static_no_wrapper(self):
        out = dmsh_rewrite.sparse_storage_inline(SPARSE_HELPERS_MSL, stage='vs')
        self.assertNotIn('_slow', out)
        self.assertNotIn('always_inline', out)
        self.assertIn('\nstatic\nulong dmsh_sparse_storage_address(', out)
        self.assertIn('\nstatic\nuint dmsh_sparse_storage_load(', out)
        self.assertIn('\nstatic\nvoid dmsh_sparse_storage_store(', out)
        self.assertIn('    if (!dm_sparse_live) return 0ul;\n', out)
        self.assertIn('    if (!dm_sparse_live) return _23;\n', out)
        self.assertIn('    if (!dm_sparse_live) return;\n', out)
        self.assertEqual(dmsh_rewrite.sparse_storage_inline(out, stage='vs'), out)

    def test_ms_unchanged_always_inline_no_wrapper(self):
        out = dmsh_rewrite.sparse_storage_inline(SPARSE_HELPERS_MSL, stage='ms')
        self.assertNotIn('_slow', out)
        self.assertIn('\nstatic inline __attribute__((always_inline))\nulong dmsh_sparse_storage_address(', out)
        self.assertIn('\nstatic inline __attribute__((always_inline))\nuint dmsh_sparse_storage_load(', out)
        self.assertIn('\nstatic inline __attribute__((always_inline))\nvoid dmsh_sparse_storage_store(', out)
        self.assertIn('    if (!dm_sparse_live) return 0ul;\n', out)
        self.assertIn('    if (!dm_sparse_live) return _23;\n', out)
        self.assertIn('    if (!dm_sparse_live) return;\n', out)
        self.assertEqual(dmsh_rewrite.sparse_storage_inline(out, stage='ms'), out)


LOOP_GUARD_MSL = """#include <metal_stdlib>
using namespace metal;

kernel void main0(device uint* out [[buffer(0)]], uint gid [[thread_position_in_grid]])
{
    uint acc = 0u;
    for (uint i = 0u; i < 64u; ++i)
    {
        acc += out[i];
    }
    out[gid] = acc;
}
"""


class LoopGuardInlineTests(unittest.TestCase):
    def test_loop_guard_emits_fc237_and_keeps_noinline_helper(self):
        out, sites = dmsh_rewrite.compute_loops(LOOP_GUARD_MSL)
        self.assertEqual(len(sites), 1)
        self.assertEqual(abi.LG_INLINE_FC, 237)
        self.assertIn(f'constant bool dm_lg_inline [[function_constant({abi.LG_INLINE_FC})]];', out)
        self.assertIn('static __attribute__((noinline)) uint dm_lg_read_abort(device atomic_uint* abort)', out)
        self.assertIn('if ((n & 1023u) != 0u) return true;', out)
        self.assertIn(
            'return (is_function_constant_defined(dm_lg_inline) && dm_lg_inline)\n'
            '        ? (atomic_load_explicit(s.abort, memory_order_relaxed) == 0u)\n'
            '        : (dm_lg_read_abort(s.abort) == 0u);',
            out,
        )


def _make_ab9_ps(n_raw_calls, extra_body='', with_uma=True, with_pool_mark=True, with_loop_discard=False, with_rw_uma=False):
    uma_hdr = (
        f'constant uint dm_uma_mode [[function_constant({abi.UMA_MODE_FC})]];\n'
        'constant uint dm_uma_mode_val = is_function_constant_defined(dm_uma_mode) ? dm_uma_mode : 0u;\n'
    ) if with_uma else ''
    rw_decl = 'static inline ulong dm_uma_resolve_rw(ulong g) { return g; }\n' if with_rw_uma else ''
    pool_mark = (
        'template<typename P> static inline __attribute__((always_inline)) uint dm_pool_mark(constant P* p, uint i)\n'
        '{\n'
        '    device uint* w = reinterpret_cast<device uint*>(p->seen) + (i >> 5);\n'
        '    atomic_fetch_or_explicit(reinterpret_cast<device atomic_uint*>(w), 1u, memory_order_relaxed);\n'
        '    return i;\n'
        '}\n'
    ) if with_pool_mark else ''
    calls = '\n'.join(f'    acc += _147(0, 0, cap, 0, 0, 0, 0, {i * 4});' for i in range(n_raw_calls))
    disc = (
        '    for (int i = 0; i < 4; ++i) { if (acc == i) discard_fragment(); }\n'
        if with_loop_discard else
        '    if (acc == 0) { gl_HelperInvocation = true, discard_fragment(); }\n'
        '    if (acc < 0) { discard_fragment(); }\n'
    )
    return (
        '#include <metal_stdlib>\nusing namespace metal;\n'
        + uma_hdr + rw_decl + pool_mark +
        'struct _44 { uint _m0[1]; };\n'
        'struct main0_out {\n    float4 _m0 [[color(0)]];\n};\n'
        'static inline __attribute__((always_inline))\n'
        'int _147(int a, int b, int c, int d, int e, int f, int g, int off)\n'
        '{\n'
        '    uint v = *(reinterpret_cast<const device uint*>(ulong(off)));\n'
        '    return int(v);\n'
        '}\n'
        'fragment main0_out main0(const device _44& fp_s1 [[buffer(0)]])\n'
        '{\n'
        '    main0_out out = {};\n'
        '    bool gl_HelperInvocation = false;\n'
        '    int cap = 948;\n'
        '    int acc = 0;\n'
        + calls + '\n'
        + extra_body
        + disc +
        '    out._m0 = float4(float(acc));\n'
        '    return out;\n'
        '}\n'
    )


class UmaDeferDiscardTests(unittest.TestCase):
    def test_enabled_by_default_with_kill_switch(self):
        import os
        old = os.environ.pop('DMSH_UMA_AB9', None)
        try:
            self.assertTrue(dmsh_rewrite.uma_defer_discard_enabled())
            os.environ['DMSH_UMA_AB9'] = '0'
            self.assertFalse(dmsh_rewrite.uma_defer_discard_enabled())
            os.environ['DMSH_UMA_AB9'] = '1'
            self.assertTrue(dmsh_rewrite.uma_defer_discard_enabled())
        finally:
            if old is None:
                os.environ.pop('DMSH_UMA_AB9', None)
            else:
                os.environ['DMSH_UMA_AB9'] = old

    def test_wide_raw_va_ps_rewritten_and_mode0_untouched(self):
        src = _make_ab9_ps(n_raw_calls=dmsh_rewrite.UMA_AB9_MIN_RAW_SITES, with_pool_mark=True)
        out, n = dmsh_rewrite.uma_defer_discard(src)
        self.assertEqual(n, 2)
        self.assertIn('bool dm_killed = false;', out)
        self.assertIn('{ gl_HelperInvocation = true; if (dm_uma_mode_val != 0u) { dm_killed = true; } else { discard_fragment(); } }', out)
        self.assertIn('{ if (dm_uma_mode_val != 0u) { dm_killed = true; } else { discard_fragment(); } }', out)
        self.assertIn('if (dm_uma_mode_val != 0u && dm_killed) { uint _dm_u = as_type<uint>(out._m0.x); if ((_dm_u * _dm_u) != 0xFFFFFFFFu) { discard_fragment(); } }', out)
        self.assertIn('\n    return out;\n', out)

    def test_multi_return_funnels_to_single_exit(self):
        src = _make_ab9_ps(
            n_raw_calls=dmsh_rewrite.UMA_AB9_MIN_RAW_SITES,
            extra_body='    if (acc == 42)\n    {\n        return out;\n    }\n',
        )
        out, n = dmsh_rewrite.uma_defer_discard(src)
        self.assertEqual(n, 2)
        self.assertIn('do {', out)
        self.assertIn('} while (false);', out)
        # Only ONE unhoistable discard guard and ONE `return out;` at the single exit
        self.assertEqual(out.count('(_dm_u * _dm_u) != 0xFFFFFFFFu'), 1)
        self.assertEqual(out.count('return out;'), 1)
        # Early return inside a loop is rejected so `break;` never alters loop control flow
        src_loop_ret = _make_ab9_ps(
            n_raw_calls=dmsh_rewrite.UMA_AB9_MIN_RAW_SITES,
            extra_body='    for (int i = 0; i < 2; ++i) { if (acc == i) { return out; } }\n',
        )
        self.assertEqual(dmsh_rewrite.uma_defer_discard(src_loop_ret), (src_loop_ret, 0))

    def test_narrow_raw_va_ps_excluded(self):
        # Like CP2077 44-48r PS (21-24 raw load sites < 48)
        src = _make_ab9_ps(n_raw_calls=24)
        out, n = dmsh_rewrite.uma_defer_discard(src)
        self.assertEqual(n, 0)
        self.assertEqual(out, src)
        # Boundary check: min_raw_sites - 1 excluded
        src_edge = _make_ab9_ps(n_raw_calls=dmsh_rewrite.UMA_AB9_MIN_RAW_SITES - 1)
        out_edge, n_edge = dmsh_rewrite.uma_defer_discard(src_edge)
        self.assertEqual(n_edge, 0)
        self.assertEqual(out_edge, src_edge)

    def test_non_raw_ps_excluded(self):
        # Like KAR (no dm_uma_mode_val)
        src = _make_ab9_ps(n_raw_calls=74, with_uma=False)
        out, n = dmsh_rewrite.uma_defer_discard(src)
        self.assertEqual(n, 0)
        self.assertEqual(out, src)

    def test_side_effects_and_loop_discard_excluded(self):
        # Atomic in main0 body
        src_atom = _make_ab9_ps(n_raw_calls=74, extra_body='    atomic_fetch_add_explicit((device atomic_uint*)0, 1u, memory_order_relaxed);\n')
        self.assertEqual(dmsh_rewrite.uma_defer_discard(src_atom), (src_atom, 0))
        # Image write in main0 body
        src_img = _make_ab9_ps(n_raw_calls=74, extra_body='    tex.write(float4(0.0), uint2(0));\n')
        self.assertEqual(dmsh_rewrite.uma_defer_discard(src_img), (src_img, 0))
        # U2 RW UMA (raw store/atomic helper rewritten)
        src_rw = _make_ab9_ps(n_raw_calls=74, with_rw_uma=True)
        self.assertEqual(dmsh_rewrite.uma_defer_discard(src_rw), (src_rw, 0))
        # Loop discard
        src_loop = _make_ab9_ps(n_raw_calls=74, with_loop_discard=True)
        self.assertEqual(dmsh_rewrite.uma_defer_discard(src_loop), (src_loop, 0))


if __name__ == '__main__':
    unittest.main()
