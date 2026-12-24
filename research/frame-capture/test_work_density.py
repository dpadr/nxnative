#!/usr/bin/env python3
"""Unit tests for work_density.py."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import work_density as wd  # noqa: E402


def _write_mst(
    d: Path,
    rows: list[tuple[int, int, str, str, str]],
    gpustate: list[tuple[float, float]] | None = None,
    frames_ms: list[float] | None = None,
) -> None:
    hdr = (
        "start\tduration\tchannel-name\tframe-number\tstart-latency\tevent-depth\t"
        "event-label\tstate\tconnection-UUID\tcolor\tprocess\tgpu\tchannel-subtitle\t"
        "iosurface-accesses\tbytes\tcmdbuffer-id\tencoder-id\tgpu-submission-id\n"
    )
    with (d / "metal-gpu-intervals.tsv").open("w") as f:
        f.write(hdr)
        for s, dur, ch, label, proc in rows:
            f.write(f"{s}\t{dur}\t{ch}\t0\t\t0\t{label}\tActive\t0\t1001\t{proc}\tM2\t\t\t0\t0\t0\t1\n")
    if gpustate is not None:
        with (d / "gpustate.tsv").open("w") as f:
            f.write("epoch_s\tmhz\tactive\n")
            for i, (mhz, act) in enumerate(gpustate):
                f.write(f"{1000.0 + i * 0.5}\t{mhz}\t{act}\n")
    if frames_ms is not None:
        with (d / "frames.tsv").open("w") as f:
            f.write("# kind: nvn-per-frame\nframe\tname\tvalue\n")
            for i, ms in enumerate(frames_ms, 1):
                f.write(f"{i}\t@frame_ms\t{ms}\n")


def _write_passdump(p: Path, lines: list[str]) -> None:
    p.write_text("\n".join(lines) + "\n", encoding="utf-8")


class WorkDensityTests(unittest.TestCase):
    def test_mst_norm_frames_driver_rows_and_idle_transitions(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            # Two complete frames of 20 ms each: t=10ms..30ms, 30ms..50ms
            # Frame 0: Vertex 10..15 (5ms, proc=''), gap 1ms (Vertex->Fragment),
            #          Fragment 16..22 (6ms, dmhost), gap 2ms (Fragment->Compute),
            #          Compute 24..27 (3ms, proc=''), gap 3ms (Compute->Vertex)
            # Frame 1: Vertex 30..36 (6ms, dmhost), Fragment 36..44 (8ms, proc=''),
            #          Compute 44..47 (3ms), gap 3ms (Compute->Vertex), then norm at 50ms
            # Plus unrelated process WindowServer that MUST be ignored.
            ms = 1_000_000
            rows = [
                (10 * ms, 100_000, "Vertex", wd.NORM_LABEL, "dmhost_test (1)"),
                (10 * ms, 5 * ms, "Vertex", "GPU Execution", ""),
                (16 * ms, 6 * ms, "Fragment", "GPU Execution", "dmhost_test (1)"),
                (24 * ms, 3 * ms, "Compute", "GPU Execution", ""),
                (25 * ms, 5 * ms, "Fragment", "GPU Execution", "WindowServer (442)"),
                (30 * ms, 100_000, "Vertex", wd.NORM_LABEL, "dmhost_test (1)"),
                (30 * ms, 6 * ms, "Vertex", "GPU Execution", "dmhost_test (1)"),
                (36 * ms, 8 * ms, "Fragment", "GPU Execution", ""),
                (44 * ms, 3 * ms, "Compute", "GPU Execution", "dmhost_test (1)"),
                (50 * ms, 100_000, "Vertex", wd.NORM_LABEL, "dmhost_test (1)"),
            ]
            _write_mst(d, rows, gpustate=[(444, 0.2), (1398, 1.0), (1338, 0.9)])
            m = wd.parse_mst(d)
            self.assertEqual(m["frame_source"], wd.NORM_LABEL)
            self.assertEqual(m["n_frames"], 2.0)
            self.assertAlmostEqual(m["frame_ms"], 20.0, places=2)
            self.assertAlmostEqual(m["vertex_ms"], 5.5, places=2)
            self.assertAlmostEqual(m["fragment_ms"], 7.0, places=2)
            self.assertAlmostEqual(m["compute_ms"], 3.0, places=2)
            self.assertAlmostEqual(m["gpu_busy_union_ms"], 15.5, places=2)
            self.assertAlmostEqual(m["gpu_idle_ms"], 4.5, places=2)
            self.assertAlmostEqual(m["max_vertex_bar_ms"], 5.5, places=2)
            self.assertAlmostEqual(m["idle_by_transition"]["Vertex->Fragment"], 0.5, places=2)
            self.assertAlmostEqual(m["idle_by_transition"]["Compute->Vertex"], 1.5, places=2)
            self.assertAlmostEqual(m["gpu_mhz"], 1368.0, places=1)

    def test_mst_fallback_to_frames_tsv(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)
            ms = 1_000_000
            rows = [
                (0, 10 * ms, "Vertex", "GPU Execution", ""),
                (10 * ms, 20 * ms, "Fragment", "GPU Execution", "dmhost (1)"),
                (30 * ms, 10 * ms, "Compute", "GPU Execution", "dmhost (1)"),
            ]
            _write_mst(d, rows, frames_ms=[20.0, 20.0, 20.0])
            m = wd.parse_mst(d)
            self.assertIn("frames.tsv", m["frame_source"])
            self.assertAlmostEqual(m["n_frames"], 2.0, places=2)
            self.assertAlmostEqual(m["frame_ms"], 20.0, places=2)
            self.assertAlmostEqual(m["vertex_ms"], 5.0, places=2)

    def test_passdump_straw_micro_draw_and_micro_dispatch(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            log = Path(td) / "game.log"
            lines = [
                "[pass] F100 P 1 c0 ser=10 fmt=92 1920x1080 ms1 lv0 sl0 clear mtl=0x1",
            ]
            # 10 consecutive identical small opaque draws (vc=120) -> consec reduction = 90%
            for _ in range(10):
                lines.append(
                    "[pass] F100 d 1 bv=0 bi=0 first=0 vs=aaa fs=bbb vc=120 inst=1 "
                    "blend=0 b0=0x1 dt=1 dw=1 df=4 cull=2 st=0"
                )
            # 160 tiny compute dispatches (<=64 TGs) + 20 large dispatches
            for _ in range(160):
                lines.append("[pass] F100 g 1 dispatch ccc 8x4x1 indirect=0")
            for _ in range(20):
                lines.append("[pass] F100 g 1 dispatch ddd 64x64x1 indirect=0")
            for _ in range(5):
                lines.append("[pass] F100 I 1 barrier bits 0x12")
            _write_passdump(log, lines)

            res = wd.analyze(passdump_path=log)
            self.assertIsNone(res["mst"])
            pv = res["passdump"]["vertex"]
            pc = res["passdump"]["compute"]
            self.assertEqual(pv["draws_per_frame"], 10.0)
            self.assertEqual(pv["p50_vtx"], 120.0)
            self.assertEqual(pv["pct_small_draws"], 100.0)
            self.assertEqual(pv["consec_same_state_reduction_pct"], 90.0)
            self.assertEqual(pc["dispatches_per_frame"], 180.0)
            self.assertGreater(pc["pct_tiny_dispatches"], 80.0)
            self.assertEqual(pc["barriers_per_frame"], 5.0)
            self.assertEqual(res["phases"]["Vertex"]["diagnosis"], "STRAW (micro-draw)")
            self.assertEqual(res["phases"]["Compute"]["diagnosis"], "STRAW (micro-dispatch)")
            self.assertIn("DRAW_COALESCE", res["recommended_passes"])
            self.assertIn("CS_BATCH / CS_FUSE", res["recommended_passes"])

            md = wd.render_markdown(res)
            self.assertIn("STRAW (micro-draw)", md)
            self.assertIn("DRAW_COALESCE", md)
            # JSON round-trip
            js = json.loads(json.dumps(res))
            self.assertEqual(js["recommended_passes"], res["recommended_passes"])

    def test_classify_seam_and_load_waste_thresholds(self) -> None:
        fake_pd = {
            "passdump_log": "fake.log",
            "n_frames": 1,
            "vertex": {
                "draws_per_frame": 100.0,
                "p50_vtx": 2000.0,
                "pct_small_draws": 10.0,
                "pso_switches_per_frame": 80.0,
                "consec_same_state_reduction_pct": 10.0,
                "opaque_sorted_reduction_pct": 20.0,
                "total_vtx_per_frame": 200000.0,
                "indirect_or_zero_vtx_draws": 0.0,
            },
            "compute": {
                "dispatches_per_frame": 50.0,
                "known_grid_dispatches": 50.0,
                "indirect_dispatches": 0.0,
                "pct_tiny_dispatches": 20.0,
                "barriers_per_frame": 10.0,
            },
            "fragment": {
                "tbdr_dag_used": True,
                "render_passes_per_frame": 80.0,
                "baseline_dram_mb": 400.0,
                "rp_hoist_mb": 75.0,
                "fs_load_dc_mb": 25.0,
                "subpass_mb": 0.0,
                "subpass_incl_read_mb": 0.0,
            },
        }
        phases, recs, _ = wd.classify_phases(None, fake_pd)
        self.assertEqual(phases["Vertex"]["diagnosis"], "ALU / SATURATED")
        self.assertEqual(phases["Compute"]["diagnosis"], "ALU / SATURATED")
        self.assertIn("SEAM / PASS-BOUNDARY", phases["Fragment"]["diagnosis"])
        self.assertIn("LOAD-WASTE", phases["Fragment"]["diagnosis"])
        self.assertIn("RP_HOIST + PASS_SPLIT=0", recs)
        self.assertIn("FS_LOAD_DC", recs)


if __name__ == "__main__":
    unittest.main()
