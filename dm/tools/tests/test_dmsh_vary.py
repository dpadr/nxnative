"""Unit tests for dm/gfx/tools/dmsh_vary.py (T-407 linked varying stripping)."""
from __future__ import annotations

import pathlib
import sqlite3
import subprocess
import sys
import unittest

REPO = pathlib.Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "dm/gfx/tools"))

import dmsh_vary

W = pathlib.Path("/Users/d/Games/OOT/0400486024DEC000-work")
OOT_CAS = pathlib.Path("/Volumes/2TB/nxnative-external/OoT/0400486024DEC000_build/shader/cache/cas-4e5fb1704c52.db")


def _read_oot_cas(prefix: str) -> str:
    if not OOT_CAS.exists():
        return ""
    db = sqlite3.connect(f"file:{OOT_CAS}?immutable=1", uri=True)
    try:
        row = db.execute(
            "select name from entry where name glob ? limit 1",
            (f"*/mac/{prefix}*_b.metal",),
        ).fetchone()
        if not row:
            return ""
        data = db.execute(
            "select payload from entry join blob on blob=id where name=?",
            (row[0],),
        ).fetchone()[0]
    finally:
        db.close()
    return subprocess.check_output(["zstd", "-qd"], input=data).decode()


def _make_vs(fields: list[str], extra_body: str = "") -> str:
    return (
        "struct main0_out\n{\n"
        + "\n".join(f"    {f}" for f in fields)
        + "\n    float4 gl_Position [[position, invariant]];\n"
        + "};\n\n"
        + "vertex main0_out main0(uint vid [[vertex_id]])\n{\n"
        + "    main0_out out = {};\n"
        + extra_body
        + "    return out;\n}\n"
    )


def _make_fs(fields: list[str], body: str) -> str:
    return (
        "struct main0_in\n{\n"
        + "\n".join(f"    {f}" for f in fields)
        + "\n};\n"
        + "struct main0_out { float4 c [[color(0)]]; };\n\n"
        + "fragment main0_out main0(main0_in in [[stage_in]])\n{\n"
        + "    main0_out out = {};\n"
        + body
        + "\n    return out;\n}\n"
    )


class RealShaderPairsTest(unittest.TestCase):
    def _assert_linked_types_match(self, vs_new: str, fs_new: str) -> None:
        v_out = dmsh_vary.parse_struct_fields(vs_new, "linked_out")
        f_in = dmsh_vary.parse_struct_fields(fs_new, "main0_in")
        self.assertIsNotNone(v_out)
        self.assertIsNotNone(f_in)
        assert v_out is not None and f_in is not None
        for loc, (fty, _fn, fqual) in f_in.items():
            self.assertIn(loc, v_out, f"FS locn{loc} missing from VS linked_out")
            vty, _vn, vqual = v_out[loc]
            self.assertEqual(vty, fty, f"locn{loc} type mismatch: VS {vty} vs FS {fty}")
            # Metal puts interpolation qualifiers (flat / center_no_perspective) on FS input.
            if vqual.strip():
                self.assertEqual(vqual.strip(), fqual.strip(), f"locn{loc} qual mismatch: VS {vqual!r} vs FS {fqual!r}")

    def test_oot_f53a20e5_77442785(self) -> None:
        vs_p = W / "scratch/t401/rebased_uma_0122/OoT/f53a20e518d016e7.metal"
        if not vs_p.exists() or not OOT_CAS.exists():
            self.skipTest("OoT real shader fixture unavailable")
        vs = vs_p.read_text()
        fs = _read_oot_cas("77442785c7d3d2b9")
        if not fs:
            self.skipTest("OoT FS 77442785 not found in CAS")
        plan = dmsh_vary.compute_bipartite_plan({"vs": vs}, {"fs": fs}, {"vs": {"fs"}})
        self.assertIn("vs", plan["vs"])
        vs_new, ob, nb, dead = dmsh_vary.apply_vs_strip(vs, plan["vs"]["vs"])
        fs_new = dmsh_vary.apply_fs_strip(fs, plan["fs"]["fs"])
        self.assertLess(nb, ob)
        self.assertIn("vertex linked_out main0(", vs_new)
        self.assertIn("vertex void main0_gs(", vs_new)  # untouched
        self._assert_linked_types_match(vs_new, fs_new)

    def test_kar_5a64ad99_b3384a40_flat_and_multi_return(self) -> None:
        vs_p = W / "scratch/t401/rebased_main_vs/KAR/5a64ad99c607d0af.metal"
        fs_p = W / "scratch/t401/rebased_main_msl/KAR/b3384a40d96a50fd.metal"
        if not vs_p.exists() or not fs_p.exists():
            self.skipTest("KAR real shader fixture unavailable")
        vs = vs_p.read_text()
        fs = fs_p.read_text()
        plan = dmsh_vary.compute_bipartite_plan({"vs": vs}, {"fs": fs}, {"vs": {"fs"}})
        self.assertIn("vs", plan["vs"])
        vs_new, ob, nb, _dead = dmsh_vary.apply_vs_strip(vs, plan["vs"]["vs"])
        fs_new = dmsh_vary.apply_fs_strip(fs, plan["fs"]["fs"])
        self.assertLess(nb, ob)
        self.assertIn("flat", fs_new)
        # All returns inside primary main0 rewritten to `return result;`.
        self.assertGreaterEqual(vs_new.count("return result;"), 2)
        self.assertIn("vertex main0l_out main0_l(", vs_new)  # layer entry untouched
        self._assert_linked_types_match(vs_new, fs_new)

    def test_dkb_327992a9_e0e1ade1_center_no_perspective(self) -> None:
        vs_p = W / "scratch/t401/rebased_main_vs/DKB/327992a9765e5b2b.metal"
        fs_p = W / "scratch/t401/rebased_main_msl/DKB/e0e1ade110311b42.metal"
        if not vs_p.exists() or not fs_p.exists():
            self.skipTest("DKB real shader fixture unavailable")
        vs = vs_p.read_text()
        fs = fs_p.read_text()
        plan = dmsh_vary.compute_bipartite_plan({"vs": vs}, {"fs": fs}, {"vs": {"fs"}})
        self.assertIn("vs", plan["vs"])
        vs_new, ob, nb, _dead = dmsh_vary.apply_vs_strip(vs, plan["vs"]["vs"])
        fs_new = dmsh_vary.apply_fs_strip(fs, plan["fs"]["fs"])
        self.assertLess(nb, ob)
        self.assertIn("center_no_perspective", fs_new)
        self._assert_linked_types_match(vs_new, fs_new)


class BipartiteSafetyTest(unittest.TestCase):
    def test_connected_component_conservative_union(self) -> None:
        # VS_A <-> FS_1 <-> VS_B <-> FS_2
        # FS_1 reads locn0.x and locn1.y; FS_2 reads locn0.z only; locn2 is unused by both.
        vs_a = _make_vs([
            "float4 m_10 [[user(locn0)]];",
            "float4 m_11 [[user(locn1)]];",
            "float4 m_12 [[user(locn2)]];",
        ])
        vs_b = _make_vs([
            "float4 m_20 [[user(locn0)]];",
            "float4 m_21 [[user(locn1)]];",
            "float4 m_22 [[user(locn2)]];",
        ])
        fs_1 = _make_fs(
            ["float4 m_30 [[user(locn0)]];", "float4 m_31 [[user(locn1)]];", "float4 m_32 [[user(locn2)]];"],
            "    out.c = float4(in.m_30.x, in.m_31.y, 0.0, 1.0);",
        )
        fs_2 = _make_fs(
            ["float4 m_40 [[user(locn0)]];", "float4 m_41 [[user(locn1)]];"],
            "    out.c = float4(in.m_40.z, 0.0, 0.0, 1.0);",
        )
        pairs = {"vs_a": {"fs_1"}, "vs_b": {"fs_1", "fs_2"}}
        plan = dmsh_vary.compute_bipartite_plan(
            {"vs_a": vs_a, "vs_b": vs_b},
            {"fs_1": fs_1, "fs_2": fs_2},
            pairs,
        )
        self.assertEqual(set(plan["vs"]), {"vs_a", "vs_b"})
        self.assertEqual(set(plan["fs"]), {"fs_1", "fs_2"})
        # Conservative union across component: locn0 -> xz (float2), locn1 -> y (float), locn2 -> dropped.
        self.assertEqual(plan["vs"]["vs_a"][0], ("float2", "xz", ""))
        self.assertEqual(plan["vs"]["vs_a"][1], ("float", "y", ""))
        self.assertEqual(plan["vs"]["vs_a"][2], ("", "", ""))
        self.assertEqual(plan["vs"]["vs_a"], plan["vs"]["vs_b"])
        self.assertEqual(plan["fs"]["fs_1"], plan["fs"]["fs_2"])

        fs1_new = dmsh_vary.apply_fs_strip(fs_1, plan["fs"]["fs_1"])
        fs2_new = dmsh_vary.apply_fs_strip(fs_2, plan["fs"]["fs_2"])
        self.assertIn("in.m_30.x", fs1_new)
        self.assertIn("in.m_31,", fs1_new)
        self.assertNotIn("m_32", fs1_new)
        self.assertIn("in.m_40.y", fs2_new)  # .z remapped to .y in packed float2(.xz)

    def test_type_or_qualifier_conflict_keeps_full_width(self) -> None:
        vs_a = _make_vs(["float4 m_10 [[user(locn0)]];", "float4 m_11 [[user(locn1)]];"])
        vs_b = _make_vs(["uint4 m_20 [[user(locn0)]];", "flat float4 m_21 [[user(locn1)]];"])
        fs_1 = _make_fs(
            ["float4 m_30 [[user(locn0)]];", "float4 m_31 [[user(locn1)]];"],
            "    out.c = float4(in.m_30.x, in.m_31.x, 0.0, 1.0);",
        )
        fs_2 = _make_fs(
            ["float4 m_40 [[user(locn0)]];", "flat float4 m_41 [[user(locn1)]];"],
            "    out.c = float4(in.m_40.x, in.m_41.x, 0.0, 1.0);",
        )
        plan = dmsh_vary.compute_bipartite_plan(
            {"vs_a": vs_a, "vs_b": vs_b},
            {"fs_1": fs_1, "fs_2": fs_2},
            {"vs_a": {"fs_1"}, "vs_b": {"fs_1", "fs_2"}},
        )
        self.assertIn("vs_a", plan["vs"])
        # Both conflicting locations are omitted from comp_plan (untouched at full width).
        self.assertNotIn(0, plan["vs"]["vs_a"])
        self.assertNotIn(1, plan["vs"]["vs_a"])

    def test_missing_paired_fs_skips_entire_component(self) -> None:
        vs_a = _make_vs(["float4 m_10 [[user(locn0)]];"])
        fs_1 = _make_fs(["float4 m_30 [[user(locn0)]];"], "    out.c = float4(in.m_30.x);")
        plan = dmsh_vary.compute_bipartite_plan(
            {"vs_a": vs_a}, {"fs_1": fs_1}, {"vs_a": {"fs_1", "fs_missing"}}
        )
        self.assertEqual(plan["vs"], {})
        self.assertEqual(plan["fs"], {})
        self.assertEqual(len(plan["skipped_components"]), 1)
        self.assertIn("missing fs MSL fs_missing", plan["skipped_components"][0][2])

    def test_non_fragment_consumer_and_unsafe_in_skip(self) -> None:
        vs_tf = _make_vs(["float4 m_10 [[user(locn0)]];"]) + "vertex void main0_tf() {}\n"
        fs_1 = _make_fs(["float4 m_30 [[user(locn0)]];"], "    out.c = float4(in.m_30.x);")
        plan_tf = dmsh_vary.compute_bipartite_plan({"vs": vs_tf}, {"fs": fs_1}, {"vs": {"fs"}})
        self.assertEqual(plan_tf["vs"], {})

        vs_ok = _make_vs(["float4 m_10 [[user(locn0)]];"])
        fs_alias = _make_fs(["float4 m_30 [[user(locn0)]];"], "    auto x = in;\n    out.c = x.m_30;")
        plan_alias = dmsh_vary.compute_bipartite_plan({"vs": vs_ok}, {"fs": fs_alias}, {"vs": {"fs"}})
        self.assertEqual(plan_alias["vs"], {})
        self.assertIn("unsafe", plan_alias["skipped_components"][0][2])


if __name__ == "__main__":
    unittest.main()
