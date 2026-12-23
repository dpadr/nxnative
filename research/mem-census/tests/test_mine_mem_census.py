#!/usr/bin/env python3
"""Unit tests for research/mem-census/mine_mem_census.py (synthetic inputs only)."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mine_mem_census as mc


SYNTHETIC_LOG = """\
[dm] [mem] heap 6.20 GB (heap region 8.00 GB)
[dm] [mem] alias region mapped 2.50 GB (application pool 9.00 GB)
[dm] [nvn-mtl] system memory at frame 420: free 2048 MB, wired 6100 MB, compressed 512 MB, residency set 3400 MB
[dm] [nvn-mtl] memory up to frame 420: resident 3600 MB, GPU allocated 3750 MB, deferred-release queue 4, residency set 1200, serial objects 900, memory pools 350
[dm] [nvn-mtl] packaged textures: first uploads 1200, re-uploads on pool content change 15, writes beside a texture only (not re-uploaded) 400
[dm] [nvn-mtl] DM_CTL restop: the residency set holds 1234 objects, 3456 MB (Metal's recommended working set 10922 MB, GPU allocated 3750 MB): textures 800, 2100 MB; heaps 12, 600 MB; shared buffers 400, 700 MB; private buffers 22, 56 MB; the largest:
[dm] [nvn-mtl]   texture 1920x1080x1 format 115 levels 1: 64 MB
[dm] [nvn-mtl]   heap: 256 MB
[dm] [nvn-mtl]   buffer 0x12340000+0x8000000 (shared): 128 MB
[dm] [nvn-mtl]   texture 2048x2048x6 format 152 levels 11 (sparse): 48 MB
[dm] [nvn-mtl]   texture 1920x1080x1 format 260 levels 1: 16 MB
[dm] [nvn-mtl]   buffer 0x0+0x1000000 (private): 16 MB
[dm] [nvn-mtl] DM_CTL restop census: textures named by serials, sharing or live descriptors' views 750, 2000 MB; only by retired descriptors' views 30, 60 MB; only in the deferred-release queue 10, 20 MB; named by nothing 10, 20 MB; buffers 422, 756 MB; descriptors 1500 (120 retired); storage addresses with several Metal textures 19 (42 extra textures, 185 MB)
[dm] [nvn-mtl] DM_CTL restop census: textures by Metal format: 152: 310, 920 MB; 70: 200, 410 MB; 115: 45, 380 MB; 260: 8, 96 MB
[dm] [nvn-mtl] DM_CTL restop census: residency objects of 64 KB or less: buffers shared 90 (1800 KB), private 5 (120 KB); textures shared 2 (32 KB), private 110 (2400 KB)
[dm] [nvn-mtl] DM_CTL restop census: resident memory pools: direct 40 (620 MB); gmem_map-only 12 (80 MB); other 0 (0 MB); non-resident 100 (1400 MB)
[dm] [nvn-mtl] DM_CTL restop census: gmem_map-only pools: virtual 3 (30 MB), ordinary 9 (50 MB); by reason: vbuf 5 (40 MB), vtouch 2 (10 MB), partial-vtex 3 (20 MB), no-vtex 2 (10 MB); flags: CPU_NO_ACCESS 4 (25 MB), COMPRESSIBLE 1 (5 MB)
[dm] [nvn-mtl] DM_CTL restop census: double-held textures (guest + Metal): CPU_NO_ACCESS 100 (Metal 400.0 MB, guest 390.0 MB, wired 10.0 MB; init-fill 5, 10.0 MB); CPU-visible 20 (Metal 50.0 MB, guest 50.0 MB, wired 50.0 MB; init-fill 0, 0.0 MB); virtual/sparse whole 0 (Metal 0.0 MB, guest 0.0 MB); total 120 (Metal 450.5 MB, guest 440.0 MB, wired 60.0 MB)
"""


class TestMineMemCensus(unittest.TestCase):
    def test_pixel_format_decoding(self) -> None:
        self.assertEqual(mc.decode_mtl_format(70), "RGBA8Unorm")
        self.assertEqual(mc.decode_mtl_format(115), "RGBA16Float")
        self.assertEqual(mc.decode_mtl_format(152), "BC7_RGBAUnorm")
        self.assertEqual(mc.decode_mtl_format(204), "ASTC_4x4_LDR")
        self.assertEqual(mc.decode_mtl_format(260), "Depth32Float_Stencil8")
        self.assertEqual(mc.decode_mtl_format(9999), "fmt_9999")

    def test_parse_restop_full(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "game.log"
            p.write_text(SYNTHETIC_LOG)
            d = mc.parse_game_log(p)

        self.assertEqual(d["restop_total_objs"], 1234)
        self.assertEqual(d["restop_total_mb"], 3456)
        self.assertEqual(d["rec_working_set_mb"], 10922)
        self.assertEqual(d["tex_cnt_mb"], [800, 2100])
        self.assertEqual(d["heap_cnt_mb"], [12, 600])
        self.assertEqual(d["sbuf_cnt_mb"], [400, 700])
        self.assertEqual(d["pbuf_cnt_mb"], [22, 56])
        self.assertEqual(len(d["restop_top_objects"]), 5)
        self.assertEqual(d["restop_top_objects"][0]["format"], "RGBA16Float")
        self.assertEqual(d["restop_top_objects"][3]["format"], "BC7_RGBAUnorm")

        self.assertEqual(len(d["restop_formats"]), 4)
        self.assertEqual(d["restop_formats"][0]["format"], "BC7_RGBAUnorm")
        self.assertEqual(d["restop_formats"][0]["mb"], 920)
        self.assertEqual(d["restop_multi_tex_addrs"], 19)
        self.assertEqual(d["restop_multi_tex_extra"], 42)
        self.assertEqual(d["restop_multi_tex_mb"], 185)

        self.assertEqual(d["restop_small_objs"]["total_cnt"], 207)
        self.assertEqual(d["restop_small_objs"]["total_kb"], 4352)

        self.assertEqual(d["restop_pool_residency"]["direct"], [40, 620])
        self.assertEqual(d["restop_pool_residency"]["gmem_map_only"], [12, 80])
        self.assertEqual(d["restop_pool_residency"]["non_resident"], [100, 1400])
        self.assertEqual(d["restop_gmem_only_detail"]["vbuf"], [5, 40])
        self.assertEqual(d["restop_gmem_only_detail"]["partial_vtex"], [3, 20])
        self.assertEqual(d["restop_double_held_total"], [120, 450.5, 440.0, 60.0])

        summary = mc.format_single_log_report(d)
        self.assertIn("BC7_RGBAUnorm=920MB", summary)
        self.assertIn("19 storage addrs", summary)
        self.assertIn("gmem_map-only=12 (80M)", summary)

    def test_detect_device(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            p = d / "game.log"
            p.write_text("[dm] [nvn-mtl] Metal device Apple M2\n", encoding="utf-8")
            self.assertEqual(mc.detect_device(capture_dir=d, log_path=p), "Apple M2")
            (d / "launch.txt").write_text("device=Apple M3 Pro (18 GB)\n", encoding="utf-8")
            self.assertEqual(mc.detect_device(capture_dir=d, log_path=p), "Apple M3 Pro (18 GB)")


if __name__ == "__main__":
    unittest.main()
