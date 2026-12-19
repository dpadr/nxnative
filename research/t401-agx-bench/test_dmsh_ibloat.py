#!/usr/bin/env python3
"""Unit tests for T-401 Phase 5A dmsh_ibloat.py (CPU-only, zero Metal compiles)."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

T401 = Path("/Users/d/Games/OOT/0400486024DEC000-work/scratch/t401")
WORK = Path("/Users/d/Games/OOT/0400486024DEC000-work")
sys.path.insert(0, str(T401))

import dmsh_ibloat  # type: ignore


class TestDmshIbloatSynthetic(unittest.TestCase):
    def test_ib1_scalar_2seg_fast_path(self) -> None:
        src = """
static inline __attribute__((always_inline))
int _168(thread const int& _1, thread const int& _2, thread const int& _3, thread const int& _4, thread const int& _5, thread const int& _6, thread const int& _7, thread const int& _8)
{
    int _9 = int(uint(_8) + uint(4));
    bool _10 = uint(_9) <= uint(_3);
    bool _11 = uint(_8) >= uint(_6);
    bool _12 = uint(_9) <= uint(_7);
    bool _13 = _11 && _12;
    bool _14 = _10 || _13;
    if (_14)
    {
        int _15 = _10 ? _1 : _4;
        int _16 = _10 ? _2 : _5;
        uint _17 = *(reinterpret_cast<device uint*>(as_type<ulong>(uint2(uint(_15), uint(_16))) + ulong(uint(_8))));
        return as_type<int>(as_type<float>(_17));
    }
    return 0;
}
void main0() { int x = _168(a,b,c,d,e,f,g,h); }
"""
        out, st = dmsh_ibloat.ib1_collapse_raw_2seg(src)
        self.assertEqual(st["ib1_helpers"], 1)
        self.assertEqual(st["ib1_call_sites"], 1)
        self.assertIn("/* ib1_single_seg_fast */", out)
        self.assertIn("(uint(_6) >= uint(_7)) && (uint(_9) >= uint(_8))", out)
        # Idempotent
        out2, st2 = dmsh_ibloat.ib1_collapse_raw_2seg(out)
        self.assertEqual(st2["ib1_helpers"], 0)
        self.assertEqual(out2, out)

    def test_ib2_subword_cas_noinline_and_sparse_guard(self) -> None:
        src = """
constant bool dm_sparse_live [[function_constant(219)]];
static inline __attribute__((always_inline))
void _66(thread const int& _1, thread const int& _2, constant B& cp_c27, device S& cp_s1, device dm_loop_state& dm_loop)
{
    do {
        int _3 = int(insert_bits(0u, uint(_2), 0u, 16u));
        uint _6;
        if (true)
        {
            atomic_compare_exchange_weak_explicit((device atomic_uint*)&cp_s1._m0[0], &_6, uint(_3), memory_order_relaxed, memory_order_relaxed);
        }
        else
        {
            ulong _4 = dmsh_sparse_storage_address(0u, cp_c27._m0[17]);
            uint _5 = 0u;
            _6 = _5;
        }
    } while (false);
}
void main0() { _66(a,b,c,s,l); _66(a,b,c,s,l); }
"""
        out, st = dmsh_ibloat.ib2_subword_cas_noinline(src)
        self.assertEqual(st["ib2_helpers"], 1)
        self.assertEqual(st["ib2_call_sites"], 2)
        self.assertEqual(st["ib2_sparse_guarded"], 1)
        self.assertIn("__attribute__((noinline))", out)
        self.assertNotIn("always_inline", out)
        self.assertIn("if (dm_sparse_live)", out)

    def test_ib3_bfly_quad_and_idx_simd_and_up_simd(self) -> None:
        src = """
static inline __attribute__((always_inline))
int _171(thread const int& _1, thread const int& _2, thread const int& _3, thread int& _4, thread uint& gl_SubgroupInvocationID)
{
    int _5 = _2 & 31;
    int _6 = _3 & 31;
    int _7 = int(uint(int(uint(_3) >> uint(8)))) & 31;
    float _10 = as_type<float>(gl_SubgroupInvocationID);
    int _8 = as_type<int>(_10);
    int _9 = as_type<int>(_10) ^ _5;
    bool _100 = uint(_9) <= uint((_6 & ~_7) | (_8 & _7));
    _4 = _100 ? (-1) : 0;
    return as_type<int>(spvSubgroupShuffle(as_type<float>(_1), uint(_9)));
}
static inline __attribute__((always_inline))
int _150(thread const int& _1, thread const int& _2, thread const int& _3, thread int& _4, thread uint& gl_SubgroupInvocationID)
{
    int _5 = _2 & 31;
    int _6 = _3 & 31;
    int _7 = int(uint(int(uint(_3) >> uint(8)))) & 31;
    float _10 = as_type<float>(gl_SubgroupInvocationID);
    int _8 = as_type<int>(_10) & _7;
    int _9 = (_5 & ~_7) | _8;
    bool _100 = uint(_9) <= uint((_6 & ~_7) | _8);
    _4 = _100 ? (-1) : 0;
    return as_type<int>(spvSubgroupShuffle(as_type<float>(_1), uint(_9)));
}
static inline __attribute__((always_inline))
int _129(thread const int& _1, thread const int& _2, thread const int& _3, thread int& _4, thread uint& gl_SubgroupInvocationID)
{
    int _5 = _2 & 31;
    int _7 = int(uint(int(uint(_3) >> uint(8)))) & 31;
    float _10 = as_type<float>(gl_SubgroupInvocationID);
    int _8 = as_type<int>(_10) & _7;
    int _9 = int(uint(as_type<int>(_10)) - uint(_5));
    bool _100 = _9 >= _8;
    _4 = _100 ? (-1) : 0;
    return as_type<int>(spvSubgroupShuffle(as_type<float>(_1), uint(_9)));
}
void main0()
{
    int _110 = 1;
    int _111 = 7171;
    int _112 = 0;
    int _113 = _171(_v, _110, _111, _112, gl_SubgroupInvocationID);
    int _120 = 3;
    int _121 = 31;
    int _122 = 0;
    int _123 = _150(_v, _120, _121, _122, gl_SubgroupInvocationID);
    int _130 = 4;
    int _131 = 0;
    int _132 = 0;
    int _133 = _129(_v, _130, _131, _132, gl_SubgroupInvocationID);
}
"""
        out, st = dmsh_ibloat.ib3_specialize_const_shfl(src)
        self.assertEqual(st["ib3_helpers"], 3)
        self.assertEqual(st["ib3_bfly_sites"], 1)
        self.assertEqual(st["ib3_idx_sites"], 1)
        self.assertEqual(st["ib3_up_sites"], 1)
        self.assertIn("quad_shuffle_xor(as_type<float>(_v), 1u)", out)
        self.assertIn("simd_shuffle(as_type<float>(_v), 3u)", out)
        self.assertIn("simd_shuffle_up(as_type<float>(_v), 4u)", out)

    def test_ib4_exact_default_vs_non_exact_opt_in(self) -> None:
        src = "float a = sin(x); float b = cos(y);"
        out_exact, st_exact = dmsh_ibloat.ib4_cleanup(src, allow_non_exact=False)
        self.assertEqual(out_exact, src)
        self.assertEqual(st_exact["ib4_sincos_sites"], 2)
        self.assertEqual(st_exact["ib4_sincos_fast"], 0)

        out_fast, st_fast = dmsh_ibloat.ib4_cleanup(src, allow_non_exact=True)
        self.assertEqual(st_fast["ib4_sincos_fast"], 2)
        self.assertIn("fast::sin(x)", out_fast)
        self.assertIn("fast::cos(y)", out_fast)


class TestDmshIbloatRealCorpus(unittest.TestCase):
    def test_pragmata_ps_a970_ib1(self) -> None:
        p = T401 / "rebased_uma_0122/PRAGMATA/a97066b9b7a8942a.metal"
        out, st = dmsh_ibloat.apply_ibloat(p.read_text())
        self.assertGreaterEqual(st["ib1_helpers"], 1)
        self.assertGreaterEqual(st["ib1_call_sites"], 500)
        self.assertEqual(st["ib1_uma_present"], 1)
        self.assertIn("/* ib1_single_seg_fast */", out)

    def test_cp2077_cs_add6_ib1_vec4(self) -> None:
        p = T401 / "rebased_main_cs/CP2077/add642f4c73bb030.metal"
        out, st = dmsh_ibloat.apply_ibloat(p.read_text())
        self.assertGreaterEqual(st["ib1_helpers"], 1)
        self.assertGreaterEqual(st["ib1_call_sites"], 50)
        self.assertIn("/* ib1_single_seg_fast */", out)

    def test_kar_cs_c5f2_and_eebd_ib2(self) -> None:
        for rel, min_sites in [
            ("rebased_main_cs/KAR/c5f232b0e168024e.metal", 40),
            ("rebased_main_cs/KAR/eebdcc53e1ff1bc3.metal", 25),
        ]:
            p = T401 / rel
            out, st = dmsh_ibloat.apply_ibloat(p.read_text())
            self.assertGreaterEqual(st["ib2_helpers"], 1)
            self.assertGreaterEqual(st["ib2_call_sites"], min_sites)
            self.assertIn("__attribute__((noinline))", out)

    def test_oot_cs_58f4_and_prag_cs_2514_ib3(self) -> None:
        p_oot = T401 / "rebased_uma_0122/OoT/58f47abfa0a84773.metal"
        out_oot, st_oot = dmsh_ibloat.apply_ibloat(p_oot.read_text())
        self.assertGreaterEqual(st_oot["ib3_idx_sites"], 100)
        self.assertIn("simd_shuffle(", out_oot)

        p_prag = T401 / "rebased_uma_0122/PRAGMATA/251426e9d44fd558.metal"
        out_prag, st_prag = dmsh_ibloat.apply_ibloat(p_prag.read_text())
        self.assertGreaterEqual(st_prag["ib3_up_sites"], 50)
        self.assertIn("simd_shuffle_up(", out_prag)

    def test_oot_fsbench_2a71_ib3_quad_xor(self) -> None:
        sj = WORK / "t279/bench/full/dodongo/2a712d1a/scene.json"
        mp = Path(json.loads(sj.read_text())["msl"])
        out, st = dmsh_ibloat.apply_ibloat(mp.read_text())
        self.assertEqual(st["ib3_bfly_sites"], 6)
        self.assertIn("quad_shuffle_xor(", out)


if __name__ == "__main__":
    unittest.main()
