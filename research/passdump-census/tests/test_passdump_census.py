#!/usr/bin/env python3
"""Synthetic unit tests for passdump_census.py (no real game files, no GPU)."""

from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import passdump_census as pc


def _write_log(root: Path, rel: str, lines: list[str]) -> Path:
    p = root / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return p


class TestPassdumpCensus(unittest.TestCase):
    def test_pixel_format_bytes_and_layers_ms(self):
        # 1000x1000 RGBA8 (fmt=70, 4B) ms=2 layers=2 -> 16 MB load + 16 MB store = 32 MB/f
        # Depth32Float_Stencil8 (fmt=260, 5B) 1000x1000 layers=2 -> 10 MB store (clear load = 0)
        lines = [
            "[pass] F100 P 1 c0 ser=10 fmt=70 1000x1000 ms2 lv0 sl0 load mtl=0x1",
            "[pass] F100 P 1 d ser=11 fmt=260 1000x1000 clear",
            "[pass] F100 L 1 layered pass: 2 layers",
            "[pass] F100 d 1 bv=0 bi=0 first=0 vs=a fs=b",
            "[pass] F100 E 1 pass ends in rp_flush:100",
            "[pass] F100 Z 1 c ser=10 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F100 Z 1 d ser=11 lv0 sl0 store why=6 by=- slot=0",
        ]
        with tempfile.TemporaryDirectory() as td:
            log = _write_log(Path(td), "game.log", lines)
            passes, nf = pc.parse_passdump_log(log)
            res = pc.analyze_passes(passes, nf)
            self.assertEqual(nf, 1)
            self.assertAlmostEqual(res["total_mb_f"], 42.0, places=3)

    def test_hoist_phases_hazards_and_blockers(self):
        # 1000x500 RGBA8 (fmt=70, 4B) = 2.0 MB per load/store -> 4.0 MB per split
        lines = [
            # Phase 1 clean: A1 (1) -> B (2, 1 draw) -> A2 (3)
            "[pass] F1 P 1 c0 ser=100 fmt=70 1000x500 ms1 lv0 sl0 clear mtl=0x1",
            "[pass] F1 d 1 draw",
            "[pass] F1 E 1 pass ends in rp_flush:1",
            "[pass] F1 Z 1 c ser=100 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 P 2 c0 ser=200 fmt=70 256x256 ms1 lv0 sl0 clear mtl=0x2",
            "[pass] F1 d 2 draw",
            "[pass] F1 E 2 pass ends in rp_flush:1",
            "[pass] F1 Z 2 c ser=200 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 P 3 c0 ser=100 fmt=70 1000x500 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 d 3 draw",
            "[pass] F1 E 3 pass ends in rp_flush:1",
            "[pass] F1 Z 3 c ser=100 lv0 sl0 store why=6 by=- slot=0",
            # Phase 3 (compute/copy): A2 (3) -> B (4, dispatch) -> A3 (5)
            "[pass] F1 P 4 c0 ser=201 fmt=70 256x256 ms1 lv0 sl0 clear mtl=0x3",
            "[pass] F1 d 4 draw",
            "[pass] F1 g 4 dispatch abc 1x1x1",
            "[pass] F1 E 4 pass ends in rp_flush:1",
            "[pass] F1 Z 4 c ser=201 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 P 5 c0 ser=100 fmt=70 1000x500 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 d 5 draw",
            "[pass] F1 E 5 pass ends in rp_flush:1",
            "[pass] F1 Z 5 c ser=100 lv0 sl0 store why=6 by=- slot=0",
            # Phase 4 (OP_END): A3 (5) -> B (6) + op=0 -> A4 (7)
            "[pass] F1 P 6 c0 ser=202 fmt=70 256x256 ms1 lv0 sl0 clear mtl=0x4",
            "[pass] F1 d 6 draw",
            "[pass] F1 E 6 pass ends in mtl_sub_commit:1",
            "[pass] F1 Z 6 c ser=202 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 o cmd=0x1 pass=6 op=0 size=8",
            "[pass] F1 P 7 c0 ser=100 fmt=70 1000x500 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 d 7 draw",
            "[pass] F1 E 7 pass ends in rp_flush:1",
            "[pass] F1 Z 7 c ser=100 lv0 sl0 store why=6 by=- slot=0",
            # True hazard: A4 (7) -> B (8 reads ser=100) -> A5 (9)
            "[pass] F1 P 8 c0 ser=203 fmt=70 256x256 ms1 lv0 sl0 clear mtl=0x5",
            "[pass] F1 R 8 st1 ser=100",
            "[pass] F1 d 8 draw",
            "[pass] F1 E 8 pass ends in rp_flush:1",
            "[pass] F1 Z 8 c ser=203 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 P 9 c0 ser=100 fmt=70 1000x500 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 d 9 draw",
            "[pass] F1 E 9 pass ends in rp_flush:1",
            "[pass] F1 Z 9 c ser=100 lv0 sl0 store why=6 by=- slot=0",
            # Blocker (0draw + UPDATE_UB): A5 (9) -> B (10, 0 draws, op=7) -> A6 (11)
            "[pass] F1 P 10 c0 ser=204 fmt=70 256x256 ms1 lv0 sl0 clear mtl=0x6",
            "[pass] F1 E 10 pass ends in rp_flush:1",
            "[pass] F1 Z 10 c ser=204 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 o cmd=0x2 pass=10 op=7 size=24",
            "[pass] F1 P 11 c0 ser=100 fmt=70 1000x500 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 d 11 draw",
            "[pass] F1 E 11 pass ends in rp_flush:1",
            "[pass] F1 Z 11 c ser=100 lv0 sl0 store why=6 by=- slot=0",
        ]
        with tempfile.TemporaryDirectory() as td:
            log = _write_log(Path(td), "game.log", lines)
            passes, nf = pc.parse_passdump_log(log)
            h = pc.analyze_passes(passes, nf)["hoist"]
            self.assertEqual(h["phase1_cnt"], 1.0)
            self.assertAlmostEqual(h["phase1_mb"], 4.0)
            self.assertEqual(h["phase3_cnt"], 1.0)
            self.assertAlmostEqual(h["phase3_mb"], 4.0)
            self.assertEqual(h["phase4_cnt"], 1.0)
            self.assertAlmostEqual(h["phase4_mb"], 4.0)
            self.assertEqual(h["hazard_cnt"], 1.0)
            self.assertAlmostEqual(h["hazard_mb"], 4.0)
            self.assertEqual(h["other_cnt"], 1.0)
            self.assertIn("0draw", h["blockers"])
            self.assertIn("UPDATE_UB", h["blockers"])

    def test_hoist_rast_discard_and_sbufp_rw_hazard(self):
        # A (1) -> B (2, with barrier + rasterizer discard 1 / sbufp rw) -> A (3)
        # Without rast_discard / sbufp rw, B's barrier would classify this as Hoist P3;
        # with either signal, it must be classified as Hoist Haz.
        base_a1 = [
            "[pass] F1 P 1 c0 ser=100 fmt=70 1000x500 ms1 lv0 sl0 clear mtl=0x1",
            "[pass] F1 d 1 draw",
            "[pass] F1 E 1 pass ends in rp_flush:1",
            "[pass] F1 Z 1 c ser=100 lv0 sl0 store why=6 by=- slot=0",
        ]
        base_a2 = [
            "[pass] F1 P 3 c0 ser=100 fmt=70 1000x500 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 d 3 draw",
            "[pass] F1 E 3 pass ends in rp_flush:1",
            "[pass] F1 Z 3 c ser=100 lv0 sl0 store why=6 by=- slot=0",
        ]
        case_rd = base_a1 + [
            "[pass] F1 Y rasterizer discard 1",
            "[pass] F1 P 2 c0 ser=200 fmt=70 256x256 ms1 lv0 sl0 load mtl=0x2",
            "[pass] F1 I 2 barrier bits 0x12 (render pass open)",
            "[pass] F1 d 2 draw",
            "[pass] F1 Y rasterizer discard 0",
            "[pass] F1 E 2 pass ends in rp_flush:1",
            "[pass] F1 Z 2 c ser=200 lv0 sl0 store why=6 by=- slot=0",
        ] + base_a2
        case_sbufp = base_a1 + [
            "[pass] F1 P 2 c0 ser=200 fmt=70 256x256 ms1 lv0 sl0 load mtl=0x2",
            "[pass] F1 B 2 st0 sbufp reg0 real addr=0x805b7c13d0 size=384000 rw direct=1024 sparse=0",
            "[pass] F1 I 2 barrier bits 0x12 (render pass open)",
            "[pass] F1 d 2 draw",
            "[pass] F1 E 2 pass ends in rp_flush:1",
            "[pass] F1 Z 2 c ser=200 lv0 sl0 store why=6 by=- slot=0",
        ] + base_a2
        with tempfile.TemporaryDirectory() as td:
            for name, lines in (("rd", case_rd), ("sbufp", case_sbufp)):
                log = _write_log(Path(td), f"{name}/game.log", lines)
                passes, nf = pc.parse_passdump_log(log)
                h = pc.analyze_passes(passes, nf)["hoist"]
                self.assertEqual(h["phase3_cnt"], 0.0, msg=name)
                self.assertEqual(h["phase1_cnt"], 0.0, msg=name)
                self.assertEqual(h["hazard_cnt"], 1.0, msg=name)
                self.assertAlmostEqual(h["hazard_mb"], 4.0, msg=name)

    def test_rt_texu_and_sub_depth(self):
        # 1000x1000 RGBA8 (4 MB) + D32F (4 MB)
        lines = [
            # Direct A->A blocked by buffer-texture (target=9)
            "[pass] F1 P 1 c0 ser=10 fmt=70 1000x1000 ms1 lv0 sl0 clear mtl=0x1",
            "[pass] F1 W 1 st1 reg0 tid=5 real ser=999 fmt=55 1024x1 view_sl=0 array=1 target=9 shader wants target 9",
            "[pass] F1 E 1 pass ends in rp_flush:1",
            "[pass] F1 Z 1 c ser=10 lv0 sl0 store why=6 by=- slot=0",
            # Direct A->A clean (explicit samples an attachment reason)
            "[pass] F1 P 2 c0 ser=10 fmt=70 1000x1000 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 M 2 a draw in the continued pass samples an attachment; split here",
            "[pass] F1 Z 2 c ser=10 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 P 3 c0 ser=10 fmt=70 1000x1000 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 E 3 pass ends in rp_flush:1",
            "[pass] F1 Z 3 c ser=10 lv0 sl0 store why=6 by=- slot=0",
            # [C] -> [C, D(load)] preattach clean (saves 4+4 = 8 MB on C)
            "[pass] F1 P 4 c0 ser=10 fmt=70 1000x1000 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 P 4 d ser=20 fmt=252 1000x1000 load",
            "[pass] F1 E 4 pass ends in rp_flush:1",
            "[pass] F1 Z 4 c ser=10 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 Z 4 d ser=20 lv0 sl0 store why=6 by=- slot=0",
            # [C, D] -> [C] depth-drop clean (saves 4+4 = 8 MB on C)
            "[pass] F1 P 5 c0 ser=10 fmt=70 1000x1000 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 E 5 pass ends in rp_flush:1",
            "[pass] F1 Z 5 c ser=10 lv0 sl0 store why=6 by=- slot=0",
        ]
        with tempfile.TemporaryDirectory() as td:
            log = _write_log(Path(td), "game.log", lines)
            passes, nf = pc.parse_passdump_log(log)
            res = pc.analyze_passes(passes, nf)
            self.assertEqual(res["rt_texu"]["unknown_cnt"], 1.0)
            self.assertAlmostEqual(res["rt_texu"]["unknown_mb"], 8.0)
            self.assertEqual(res["rt_texu"]["clean_cnt"], 1.0)
            self.assertAlmostEqual(res["rt_texu"]["clean_mb"], 8.0)
            self.assertEqual(res["sub_depth"]["preattach_cnt"], 1.0)
            self.assertAlmostEqual(res["sub_depth"]["preattach_mb"], 8.0)
            self.assertEqual(res["sub_depth"]["drop_cnt"], 1.0)
            self.assertAlmostEqual(res["sub_depth"]["drop_mb"], 8.0)

    def test_rt_texu_strict_filter_and_dead_load(self):
        # 1) Direct A->A with generic rp_flush (no bindless-buffer / samples an attachment / texu_unknown)
        #    must NOT be counted as RT_TEXU.
        # 2) DeadLoad: pass 1 loads unwritten c0 (4 MB, wm=0xfffffff0 -> slot 0 masked off) and
        #    unwritten d fmt=260 (4 BPP depth plane = 4 MB, dt=0 dw=0).
        #    Pass 2 loads unwritten c0 with wm=0xf (written -> NOT dead) and d with dt=1 (tested -> NOT dead).
        lines = [
            "[pass] F1 P 1 c0 ser=10 fmt=70 1000x1000 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 P 1 d ser=20 fmt=260 1000x1000 load",
            "[pass] F1 D 1 prim=4 vc=6 inst=1 blend=0 wm=0xfffffff0 dt=0 dw=0 df=4 st=1",
            "[pass] F1 d 1 bv=0 bi=0 first=0 vs=a fs=b dt=0 dw=0",
            "[pass] F1 E 1 pass ends in rp_flush:10",
            "[pass] F1 Z 1 c ser=10 lv0 sl0 dontcare why=0 by=- slot=0",
            "[pass] F1 U 1 c ser=10 lv0 sl0 runtime=unwritten reason=none state=1 load=1",
            "[pass] F1 Z 1 d ser=20 lv0 sl0 dontcare why=0 by=- slot=0",
            "[pass] F1 U 1 d ser=20 lv0 sl0 runtime=unwritten reason=none state=1 load=1",
            "[pass] F1 P 2 c0 ser=10 fmt=70 1000x1000 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 P 2 d ser=20 fmt=260 1000x1000 load",
            "[pass] F1 D 2 prim=4 vc=6 inst=1 blend=0 wm=0xf dt=1 dw=0 df=4 st=0",
            "[pass] F1 d 2 bv=0 bi=0 first=0 vs=a fs=b dt=1 dw=0",
            "[pass] F1 E 2 pass ends in rp_flush:10",
            "[pass] F1 Z 2 c ser=10 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 U 2 c ser=10 lv0 sl0 runtime=unwritten reason=none state=1 load=1",
            "[pass] F1 Z 2 d ser=20 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 U 2 d ser=20 lv0 sl0 runtime=unwritten reason=none state=1 load=1",
        ]
        with tempfile.TemporaryDirectory() as td:
            log = _write_log(Path(td), "game.log", lines)
            passes, nf = pc.parse_passdump_log(log)
            res = pc.analyze_passes(passes, nf)
            self.assertEqual(res["rt_texu"]["clean_cnt"], 0.0)
            self.assertEqual(res["rt_texu"]["unknown_cnt"], 0.0)
            self.assertEqual(res["dead_load"]["c_cnt"], 1.0)
            self.assertAlmostEqual(res["dead_load"]["c_mb"], 4.0)
            self.assertEqual(res["dead_load"]["d_cnt"], 1.0)
            self.assertAlmostEqual(res["dead_load"]["d_mb"], 4.0)

    def test_dead_stores_and_parked_and_unexplained(self):
        lines = [
            # Pass 1: Z-prepass (depth only, 12 draws), followed by color+depth with no inter-reads
            "[pass] F1 P 1 d ser=50 fmt=252 1000x1000 clear",
            *["[pass] F1 d 1 draw" for _ in range(12)],
            "[pass] F1 E 1 pass ends in custom_reason_alpha:42",
            "[pass] F1 Z 1 d ser=50 lv0 sl0 store why=6 by=- slot=0",
            # Pass 2: Main color + depth (loads ser=50, stores ser=50 -> DdEOFd since never read again;
            # color ser=60 stored then cleared in pass 3 -> DdClr)
            "[pass] F1 P 2 c0 ser=60 fmt=70 1000x1000 ms1 lv0 sl0 clear mtl=0x1",
            "[pass] F1 P 2 d ser=50 fmt=252 1000x1000 load",
            "[pass] F1 d 2 draw",
            "[pass] F1 M 2 indirect-count multi-draw masking: render pass split here",
            "[pass] F1 Z 2 c ser=60 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 Z 2 d ser=50 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 Q report type=16 cmd=0x1 dst=0x2",
            # Pass 3: Clears ser=60 (triggers DdClr on pass 2's ser=60), ends in pass_split_try
            "[pass] F1 P 3 c0 ser=60 fmt=70 1000x1000 ms1 lv0 sl0 clear mtl=0x1",
            "[pass] F1 d 3 draw",
            "[pass] F1 E 3 pass ends in pass_split_try:99",
            "[pass] F1 Z 3 c ser=60 lv0 sl0 store why=6 by=- slot=0",
            # Pass 4 -> OP_END -> Pass 5 (same RT ser=60)
            "[pass] F1 P 4 c0 ser=60 fmt=70 1000x1000 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 d 4 draw",
            "[pass] F1 E 4 pass ends in mtl_sub_commit:10",
            "[pass] F1 Z 4 c ser=60 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 o cmd=0x3 pass=4 op=0 size=8",
            "[pass] F1 P 5 c0 ser=60 fmt=70 1000x1000 ms1 lv0 sl0 load mtl=0x1",
            "[pass] F1 d 5 draw",
            "[pass] F1 E 5 pass ends in custom_reason_beta:10",
            "[pass] F1 Z 5 c ser=60 lv0 sl0 store why=6 by=- slot=0",
            # Pass 6: Z-prepass (5 draws) WITH intermediate read of depth ser=51 before color pass 7
            "[pass] F1 P 6 d ser=51 fmt=252 1000x1000 clear",
            *["[pass] F1 d 6 draw" for _ in range(5)],
            "[pass] F1 E 6 pass ends in rp_flush:1",
            "[pass] F1 Z 6 d ser=51 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 R 6 st1 ser=51",
            "[pass] F1 P 7 c0 ser=61 fmt=70 1000x1000 ms1 lv0 sl0 clear mtl=0x2",
            "[pass] F1 P 7 d ser=51 fmt=252 1000x1000 load",
            "[pass] F1 d 7 draw",
            "[pass] F1 E 7 pass ends in rp_flush:1",
            "[pass] F1 Z 7 c ser=61 lv0 sl0 store why=6 by=- slot=0",
            "[pass] F1 Z 7 d ser=51 lv0 sl0 dontcare why=0 by=- slot=0",
        ]
        with tempfile.TemporaryDirectory() as td:
            log = _write_log(Path(td), "game.log", lines)
            passes, nf = pc.parse_passdump_log(log)
            res = pc.analyze_passes(passes, nf, top_unexplained=5)
            self.assertEqual(res["dead_store"]["dd_clr_cnt"], 1.0)
            self.assertAlmostEqual(res["dead_store"]["dd_clr_mb"], 4.0)
            self.assertEqual(res["dead_store"]["dd_eofd_cnt"], 1.0)
            self.assertAlmostEqual(res["dead_store"]["dd_eofd_mb"], 4.0)
            pk = res["parked"]
            self.assertEqual(pk["op_end_direct_cnt"], 1.0)
            self.assertAlmostEqual(pk["op_end_direct_mb"], 8.0)
            self.assertEqual(pk["mdx_cnt"], 1.0)
            self.assertEqual(pk["mdx_with_report"], 1.0)
            self.assertEqual(pk["pass_split_cnt"], 1.0)
            self.assertEqual(pk["zpre_clean_cnt"], 1.0)
            self.assertEqual(pk["zpre_clean_draws"], 12.0)
            self.assertEqual(pk["zpre_read_cnt"], 1.0)
            self.assertEqual(pk["zpre_read_draws"], 5.0)
            reasons = {u["reason"] for u in res["top_unexplained"]}
            self.assertIn("E: pass ends in custom_reason_alpha", reasons)
            self.assertIn("E: pass ends in custom_reason_beta", reasons)

    def test_cli_root_discovery_and_formats(self):
        sample = [
            "[pass] F10 P 1 c0 ser=1 fmt=70 1000x1000 ms1 lv0 sl0 clear mtl=0x1",
            "[pass] F10 d 1 draw",
            "[pass] F10 E 1 pass ends in rp_flush:1",
            "[pass] F10 Z 1 c ser=1 lv0 sl0 store why=6 by=- slot=0",
        ]
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _write_log(root, "0400AAAA00000000/passdumps/scene_a/game.log", sample)
            _write_log(root, "0400BBBB00000000/passdumps/scene_b/game.log", sample)
            for fmt in ("md", "tsv", "json"):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    rc = pc.main(["--root", str(root), "--format", fmt])
                self.assertEqual(rc, 0)
                out = buf.getvalue()
                if fmt == "json":
                    data = json.loads(out)
                    self.assertIn("0400AAAA00000000/scene_a", data)
                    self.assertIn("0400BBBB00000000/scene_b", data)
                elif fmt == "tsv":
                    self.assertEqual(len(out.strip().splitlines()), 3)
                else:
                    self.assertIn("# Passdump Corpus Census", out)
                    self.assertIn("0400AAAA00000000/scene_a", out)

    def test_detect_device(self):
        with tempfile.TemporaryDirectory() as td:
            d1 = Path(td) / "from_log"
            log1 = _write_log(d1, "game.log", ["[dm] [nvn-mtl] Metal device Apple M2"])
            self.assertEqual(pc.detect_device(capture_dir=d1, log_path=log1), "Apple M2")

            d2 = Path(td) / "from_launch"
            d2.mkdir()
            (d2 / "launch.txt").write_text(
                "machdep.cpu.brand_string: Apple M4 Max\nhw.memsize: 68719476736\n",
                encoding="utf-8",
            )
            self.assertEqual(pc.detect_device(capture_dir=d2), "Apple M4 Max (64 GB)")

            d3 = Path(td) / "empty"
            d3.mkdir()
            self.assertEqual(pc.detect_device(capture_dir=d3), "unknown")


if __name__ == "__main__":
    unittest.main()
