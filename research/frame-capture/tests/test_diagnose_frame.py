#!/usr/bin/env python3
"""Unit and end-to-end tests for diagnose_frame.py and supporting helpers."""
import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import counters_join
import diagnose_frame
import pass_census
import summarize_draw_deltas
import summarize_draws


def _write_tsv(path, header, rows):
    lines = ["\t".join(header)]
    for r in rows:
        lines.append("\t".join(str(x) for x in r))
    Path(path).write_text("\n".join(lines) + "\n")


def _write_patch0020_cmdlog(path):
    """Write a synthetic patch-0020 cmdlog.tsv with non-OoT pass labels and 10-bit delta masks."""
    # Columns: ts, tid, seq, frame, op, q, a, text, fence, arg
    # gpu_enc arg: (eid << 8) | ord('R')
    def enc_arg(eid):
        return (eid << 8) | ord("R")

    def draw_fence(inst, delta_mask):
        return (delta_mask << 32) | (inst & 0xFFFFFFFF)

    rows = [
        "# DM_NVN_CMDLOG frames 100-101",
    ]
    for frame_idx, fr in enumerate((100, 101)):
        eid = 10 + frame_idx * 10
        base_ts = 1_000_000 + frame_idx * 16_000_000
        rows.append(
            f"{base_ts}\t1\t1\t{fr}\tgpu_enc\t0\t0\tp1 gbuf 1280x720\t0\t{enc_arg(eid)}"
        )
        # First draw: inst=3, delta=0 (no same_pso)
        rows.append(
            f"{base_ts + 10}\t1\t2\t{fr}\tdraw\t1\t120\tv11111111/f22222222\t{draw_fence(3, 0)}\t{enc_arg(eid)}"
        )
        # Second draw: same_pso + ib_off + vb_off (offset_only), inst=4
        d_off = summarize_draw_deltas.BIT_SAME_PSO | summarize_draw_deltas.BIT_DIFF_IB_OFF | summarize_draw_deltas.BIT_DIFF_VB_OFF
        rows.append(
            f"{base_ts + 20}\t1\t3\t{fr}\tdraw\t1\t240\tv11111111/f22222222\t{draw_fence(4, d_off)}\t{enc_arg(eid)}"
        )
        # Third draw: same_pso + vs_ubo + vb_off (offset_plus_vs_ubo), inst=2
        d_vs = summarize_draw_deltas.BIT_SAME_PSO | summarize_draw_deltas.BIT_DIFF_VB_OFF | summarize_draw_deltas.BIT_DIFF_VS_UBO
        rows.append(
            f"{base_ts + 30}\t1\t4\t{fr}\tdraw\t1\t360\tv11111111/f22222222\t{draw_fence(2, d_vs)}\t{enc_arg(eid)}"
        )
        # Fourth draw: same_pso + tex_changed, inst=1, indirect=1
        d_tex = summarize_draw_deltas.BIT_SAME_PSO | summarize_draw_deltas.BIT_DIFF_TEX
        rows.append(
            f"{base_ts + 40}\t1\t5\t{fr}\tdraw\t3\t0\tv11111111/f22222222\t{draw_fence(1, d_tex)}\t{enc_arg(eid)}"
        )
        # Fifth draw: different PSO, inst=5, non-indexed
        rows.append(
            f"{base_ts + 50}\t1\t6\t{fr}\tdraw\t0\t60\tv33333333/f44444444\t{draw_fence(5, 0)}\t{enc_arg(eid)}"
        )
    Path(path).write_text("\n".join(rows) + "\n")


def _make_catalog(path, title_id="0100AABBCCDD0000"):
    con = sqlite3.connect(str(path))
    con.execute(
        "CREATE TABLE sm86 (title_id TEXT, key TEXT, sm86_regs INT, lmem_ops INT, sph_lmem INT, fp16_pct REAL)"
    )
    con.execute(
        "CREATE TABLE results (title_id TEXT, key TEXT, regs INT, spill INT, instrs INT, at TEXT)"
    )
    con.executemany(
        "INSERT INTO sm86 VALUES (?, ?, ?, ?, ?, ?)",
        [
            (title_id, "aaaa1111bbbb2222", 216, 4, 1, 12.5),
            (title_id, "cccc3333dddd4444", 96, 0, 0, 48.0),
        ],
    )
    con.executemany(
        "INSERT INTO results VALUES (?, ?, ?, ?, ?, ?)",
        [
            (title_id, "aaaa1111bbbb2222", 128, 32, 1200, "2026-12-20T00:00:00Z"),
            (title_id, "cccc3333dddd4444", 112, 0, 600, "2026-12-20T00:00:00Z"),
        ],
    )
    con.commit()
    con.close()


def _populate_capture_dir(root, busy_scale=1.0, window_ms=20.0):
    d = Path(root)
    d.mkdir(parents=True, exist_ok=True)
    # frames.tsv
    _write_tsv(
        d / "frames.tsv",
        ["frame", "frame_ms", "gpu_ms", "sync_wait_ms"],
        [
            [99, 19.5, 14.0, 1.0],
            [100, window_ms, 15.0 * busy_scale, 1.2],
            [101, window_ms, 15.2 * busy_scale, 1.1],
            [102, 19.8, 14.2, 1.0],
        ],
    )
    # frames_attr.tsv
    _write_tsv(
        d / "frames_attr.tsv",
        ["frame", "window_ms", "a_vertex_ms", "b_fragment_ms", "c_compute_ms",
         "d_host_ms", "e_barrier_ms", "f_loadstore_ms", "g_idle_ms",
         "g_gate_ms", "g_wait_ms", "g_cpu_encode_ms", "g_commit_ms",
         "g_present_ms", "g_cb_seam_ms", "g_in_buffer_ms", "g_other_ms",
         "overlap_ms", "err_ms"],
        [
            [100, window_ms, 3.0 * busy_scale, 8.0 * busy_scale, 2.5 * busy_scale,
             0.5, 0.4, 1.6, 4.0, 0.5, 0.2, 2.0, 0.5, 0.2, 0.3, 0.2, 0.1, 0.0, 0.01],
            [101, window_ms, 3.1 * busy_scale, 8.1 * busy_scale, 2.4 * busy_scale,
             0.5, 0.4, 1.6, 3.9, 0.5, 0.2, 1.9, 0.5, 0.2, 0.3, 0.2, 0.1, 0.0, 0.01],
        ],
    )
    # passes.tsv
    _write_tsv(
        d / "passes.tsv",
        ["frame", "eid", "kind", "label", "loadstore", "split", "same_att",
         "idle_class", "role", "alias", "vertex_ms", "frag_ms", "comp_ms",
         "ls_ms", "gpu_b", "gpu_e", "mb_load", "mb_store", "draws", "dispatches"],
        [
            [100, 1, "R", "p1 gbuf 1280x720", "LD/ST", "no", "no", "none", "main", "no",
             3.0 * busy_scale, 8.0 * busy_scale, 0.0, 1.6, 1000, 12601000, 4.0, 6.0, 120, 0],
            [100, 2, "C", "c1 lighting", "-", "no", "no", "none", "compute", "no",
             0.0, 0.0, 2.5 * busy_scale, 0.0, 12602000, 15102000, 0.0, 0.0, 0, 8],
            [100, 3, "H", "H:clear_tex 64x64", "-", "no", "no", "none", "host", "no",
             0.0, 0.0, 0.5, 0.0, 15103000, 15603000, 0.0, 0.0, 0, 0],
            [101, 1, "R", "p1 gbuf 1280x720", "LD/ST", "no", "no", "none", "main", "no",
             3.1 * busy_scale, 8.1 * busy_scale, 0.0, 1.6, 20001000, 32801000, 4.0, 6.0, 122, 0],
            [101, 2, "C", "c1 lighting", "-", "no", "no", "none", "compute", "no",
             0.0, 0.0, 2.4 * busy_scale, 0.0, 32802000, 35202000, 0.0, 0.0, 0, 8],
        ],
    )
    # progs.tsv
    _write_tsv(
        d / "progs.tsv",
        ["frame", "eid", "program", "count"],
        [
            [100, 1, "vaaaa1111bbbb2222 fcccc3333dddd4444", 120],
            [101, 1, "vaaaa1111bbbb2222 fcccc3333dddd4444", 122],
        ],
    )
    # dispatches.tsv
    _write_tsv(
        d / "dispatches.tsv",
        ["frame", "eid", "key", "gx", "gy", "gz"],
        [
            [100, 2, "eeee5555ffff6666", 16, 16, 1],
            [101, 2, "eeee5555ffff6666", 16, 16, 1],
        ],
    )
    # reads.tsv & edges.tsv
    _write_tsv(d / "reads.tsv", ["frame", "consumer", "writer", "tex"], [[100, 2, 1, "t1"]])
    _write_tsv(d / "edges.tsv", ["frame", "consumer", "producer", "hazard"], [[100, 2, 1, "RAW"]])
    # loadstore_main.tsv
    _write_tsv(
        d / "loadstore_main.tsv",
        ["label", "load", "store", "mb_load", "mb_store"],
        [["p1 gbuf 1280x720", "LD", "ST", 4.0, 6.0]],
    )
    # dd_pairs.tsv & buf_edges.tsv
    _write_tsv(
        d / "dd_pairs.tsv",
        ["pair", "class"],
        [["c1->c2", "free"], ["c2->c3", "serial"], ["c3->c4", "free"]],
    )
    _write_tsv(
        d / "buf_edges.tsv",
        ["hazard", "kind", "type"],
        [["RAW", "C->R", "buf"], ["WAW", "C->C", "buf"]],
    )
    # gpustate.tsv & thermlog.tsv
    _write_tsv(
        d / "gpustate.tsv",
        ["ts", "mhz", "active", "pwrctrl"],
        [["2026-12-20T00:00:00Z", 1200, 85, 0], ["2026-12-20T00:00:01Z", 1250, 90, 0]],
    )
    _write_tsv(
        d / "thermlog.tsv",
        ["ts", "gpu_w", "tdie_max"],
        [["2026-12-20T00:00:00Z", 6.5, 62.0], ["2026-12-20T00:00:01Z", 7.0, 64.0]],
    )
    # cnt/ (non-overlapping with cmdlog so standalone_summary triggers)
    cnt = d / "cnt"
    cnt.mkdir(exist_ok=True)
    _write_tsv(
        cnt / "gpu-counter-info.tsv",
        ["counter-id", "name"],
        [
            [1, "ALU Limiter"],
            [2, "Texture Sample Limiter"],
            [3, "Buffer Read Bandwidth"],
            [4, "Total Occupancy"],
        ],
    )
    _write_tsv(
        cnt / "gpu-counter-value.tsv",
        ["timestamp", "counter-id", "value"],
        [
            [1000, 1, 60.0],
            [1000, 2, 20.0],
            [1000, 3, 25.0],
            [1000, 4, 42.0],
            [2000, 1, 50.0],
            [2000, 2, 30.0],
            [2000, 3, 35.0],
            [2000, 4, 38.0],
        ],
    )
    _write_tsv(
        cnt / "metal-gpu-intervals.tsv",
        ["start", "duration", "label"],
        [
            [500, 1000, "other_encoder_1"],
            [1800, 500, "other_encoder_2"],
        ],
    )
    return d


class TestDiagnoseFrame(unittest.TestCase):
    def test_summarize_draws_patch0020_mask(self):
        with tempfile.TemporaryDirectory() as t:
            cmdlog = Path(t) / "cmdlog.tsv"
            _write_patch0020_cmdlog(cmdlog)
            res = summarize_draws.summarize(str(cmdlog))
            self.assertTrue(res["has_deltas"])
            self.assertEqual(res["total_draws"], 10)
            self.assertEqual(res["primary_pass"], "gbuf 1280x720")
            # Per frame non-indirect vertices * inst:
            # 120*3 + 240*4 + 360*2 + 60*5 = 360 + 960 + 720 + 300 = 2340
            # If inst weren't masked to 32 bits, this would be astronomically huge.
            self.assertEqual(res["total_vtx"], 2340 * 2)
            self.assertEqual(res["draw_stats"]["draws_per_frame"], 5.0)
            self.assertAlmostEqual(res["draw_stats"]["indexed_pct"], 0.8)
            self.assertAlmostEqual(res["draw_stats"]["indirect_pct"], 0.2)

    def test_summarize_draw_deltas_non_oot_pass(self):
        with tempfile.TemporaryDirectory() as t:
            cmdlog = Path(t) / "cmdlog.tsv"
            _write_patch0020_cmdlog(cmdlog)
            res = summarize_draw_deltas.summarize(str(cmdlog), quiet=True)
            self.assertEqual(res["pass_label"], "gbuf 1280x720")
            self.assertEqual(res["total_draws"], 10)
            # 3 of 5 draws per frame have BIT_SAME_PSO
            self.assertAlmostEqual(res["same_pso_pct"], 0.6)
            self.assertIn("tier1_offset_only", res["tiers"])
            self.assertIn("tier2_vs_ubo", res["tiers"])
            self.assertIn("bit_rates", res)
            self.assertEqual(res["tiers"]["tier1_offset_only"]["eliminated_per_frame"], 1.0)
            self.assertEqual(res["tiers"]["tier2_vs_ubo"]["eliminated_per_frame"], 2.0)

    def test_pass_census_gpu_b_zero_guard(self):
        with tempfile.TemporaryDirectory() as t:
            _write_tsv(
                Path(t) / "passes.tsv",
                ["frame", "eid", "kind", "label", "loadstore", "split", "same_att",
                 "idle_class", "role", "alias", "gpu_b", "gpu_e"],
                [
                    [1, 1, "R", "p1 zero", "LD/ST", "no", "no", "none", "main", "no", 0, 5000000],
                    [1, 2, "R", "p2 tiny", "LD/ST", "no", "no", "none", "main", "no", 1000, 11000],
                    [1, 3, "R", "p3 big", "LD/ST", "no", "no", "none", "main", "no", 20000, 520000],
                ],
            )
            _write_tsv(Path(t) / "edges.tsv", ["frame", "consumer", "producer", "hazard"], [])
            _write_tsv(Path(t) / "reads.tsv", ["frame", "consumer", "writer", "tex"], [])

            summary = pass_census.census_summary(t)
            # p1 has gpu_b=0 -> whole_ms must be 0.0 (not 5.0 ms!)
            # p2 is 10 us (<20), p3 is 500 us (>200)
            self.assertAlmostEqual(summary["buckets"]["<20"]["whole_ms_per_frame"], 0.01, places=5)
            self.assertAlmostEqual(summary["buckets"][">200"]["whole_ms_per_frame"], 0.5, places=5)
            tiny = pass_census.census_tiny(t, limit_us=20.0, top=10)
            self.assertEqual(len(tiny["groups"]), 2)
            labels = {g["key"][0] for g in tiny["groups"]}
            self.assertIn("zero", labels)
            self.assertIn("tiny", labels)

    def test_counters_join_standalone_summary(self):
        with tempfile.TemporaryDirectory() as t:
            cnt = Path(t) / "cnt"
            cnt.mkdir()
            _write_tsv(
                cnt / "gpu-counter-info.tsv",
                ["counter-id", "name"],
                [
                    [1, "ALU Limiter"],
                    [2, "Texture Sample Limiter"],
                    [3, "Buffer Read Bandwidth"],
                    [4, "Total Occupancy"],
                ],
            )
            _write_tsv(
                cnt / "gpu-counter-value.tsv",
                ["timestamp", "counter-id", "value"],
                [
                    [1000, 1, 70.0],
                    [1000, 2, 10.0],
                    [1000, 3, 20.0],
                    [1000, 4, 45.0],
                    [2000, 1, 30.0],
                    [2000, 2, 40.0],
                    [2000, 3, 10.0],
                    [2000, 4, 35.0],
                ],
            )
            _write_tsv(
                cnt / "metal-gpu-intervals.tsv",
                ["start", "duration", "label"],
                [[500, 1000, "enc_a"], [1500, 800, "enc_b"]],
            )
            res = counters_join.standalone_summary(str(cnt))
            self.assertEqual(res["mode"], "standalone")
            self.assertAlmostEqual(res["metrics"]["ALU Limiter"], 50.0)
            self.assertAlmostEqual(res["occupancy_pct"], 40.0)
            self.assertAlmostEqual(res["alu_pct"], 50.0)
            self.assertAlmostEqual(res["tex_pct"], 25.0)

    def test_diagnose_frame_end_to_end_and_compare(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            cand = _populate_capture_dir(root / "0100AABBCCDD0000_cand", busy_scale=1.0, window_ms=20.0)
            base = _populate_capture_dir(root / "0100AABBCCDD0000_base", busy_scale=0.8, window_ms=17.0)
            cat = root / "catalog.db"
            _make_catalog(cat, title_id="0100AABBCCDD0000")

            rc = diagnose_frame.main([
                str(cand),
                "--catalog", str(cat),
                "--compare", str(base),
                "--quiet",
            ])
            self.assertEqual(rc, 0)

            md_path = cand / "frame_diagnosis.md"
            json_path = cand / "frame_diagnosis.json"
            hot_path = cand / "hot_shaders.tsv"
            self.assertTrue(md_path.exists())
            self.assertTrue(json_path.exists())
            self.assertTrue(hot_path.exists())

            data = json.loads(json_path.read_text())
            self.assertEqual(data["counters"]["mode"], "standalone")
            self.assertIsNotNone(data["catalog"])
            self.assertGreaterEqual(data["catalog"]["matched"], 1)
            self.assertTrue(data["flags"])
            self.assertIn("comparison", data)
            self.assertAlmostEqual(data["comparison"]["window_ms"]["delta"], 3.0, places=3)

            # Verify cliff flags from catalog enrichment
            cliff_flags = {s["cliff_flag"] for s in data["hot_shaders"] if s.get("cliff_flag")}
            self.assertTrue(any(">128r spill" in f or ">=200r monster" in f for f in cliff_flags))

            md = md_path.read_text()
            for heading in (
                "## 5. Hot Shaders",
                "## 6. GPU Hardware Counters",
                "## 7. Hazards, Barriers & Draw-Call Diagnostics",
                "## 8. Auto-Flags & Prioritized Recommendations",
                "## Comparison:",
            ):
                self.assertIn(heading, md)

            hot_lines = hot_path.read_text().splitlines()
            self.assertGreaterEqual(len(hot_lines), 2)

    def test_diagnose_frame_no_write_creates_no_files(self):
        with tempfile.TemporaryDirectory() as t:
            run = Path(t) / "fresh_run"
            run.mkdir()
            _write_patch0020_cmdlog(run / "cmdlog.tsv")
            before = {p.name for p in run.iterdir()}

            rc = diagnose_frame.main([str(run), "--no-write", "--quiet"])
            self.assertEqual(rc, 0)
            after = {p.name for p in run.iterdir()}
            self.assertEqual(before, after, f"--no-write created files: {after - before}")

    def test_pipeline_ms_stage_prefix_and_ms_per_frame(self):
        with tempfile.TemporaryDirectory() as t:
            run = _populate_capture_dir(Path(t) / "pms_run")
            _write_tsv(
                run / "pipeline_ms.tsv",
                ["key", "stage", "ms_per_frame", "id_conf"],
                [
                    ["vAAAA1111", "Vertex", 1.25, 0.85],
                    ["fcccc3333", "Fragment", 3.5, 0.42],
                ],
            )
            diag = diagnose_frame.diagnose_run(run, no_write=True, quiet=True)
            by_key = {s["key"][:8]: s for s in diag["hot_shaders"]}
            self.assertAlmostEqual(by_key["aaaa1111"]["prof_ms_frame"], 1.25, places=3)
            self.assertAlmostEqual(by_key["cccc3333"]["prof_ms_frame"], 3.5, places=3)
            self.assertAlmostEqual(by_key["cccc3333"]["id_conf"], 0.42, places=2)

    def test_dd_pairs_verdict_column(self):
        with tempfile.TemporaryDirectory() as t:
            run = Path(t) / "dd_run"
            run.mkdir()
            _write_tsv(
                run / "dd_pairs.tsv",
                ["frame", "a", "b", "verdict", "what", "intra"],
                [
                    [100, "1.1", "1.2", "free", "-", 1],
                    [100, "1.2", "1.3", "serial", "buf", 1],
                    [100, "1.3", "1.4", "free", "-", 1],
                ],
            )
            hz = diagnose_frame._parse_hazards(run)
            self.assertEqual(hz["dd_pairs"]["total"], 3)
            self.assertEqual(hz["dd_pairs"]["free"], 2)
            self.assertEqual(hz["dd_pairs"]["serial"], 1)

    def test_catalog_parent_dir_title_id_fallback(self):
        with tempfile.TemporaryDirectory() as t:
            # Parent dir carries OoT-like ID, but catalog has DK-like ID matching the shaders
            parent = Path(t) / "0400486024DEC000-work" / "runs" / "dk_run"
            run = _populate_capture_dir(parent)
            cat = Path(t) / "catalog.db"
            _make_catalog(cat, title_id="040074A01BF12000")
            diag = diagnose_frame.diagnose_run(run, catalog=str(cat), no_write=True, quiet=True)
            self.assertEqual(diag["catalog"]["title_id"], "040074A01BF12000")
            self.assertGreaterEqual(diag["catalog"]["matched"], 1)

    def test_no_write_honors_external_out_json_and_section9(self):
        with tempfile.TemporaryDirectory() as t:
            run = _populate_capture_dir(Path(t) / "nw_run")
            ext_json = Path(t) / "external_out.json"
            ext_md = Path(t) / "external_out.md"
            before = {p.name for p in run.iterdir()}

            rc = diagnose_frame.main([
                str(run), "--no-write", "--quiet",
                "--out-json", str(ext_json),
                "--out-md", str(ext_md),
            ])
            self.assertEqual(rc, 0)
            after = {p.name for p in run.iterdir()}
            self.assertEqual(before, after, f"--no-write wrote inside run_dir: {after - before}")
            self.assertTrue(ext_json.exists())
            self.assertTrue(ext_md.exists())

            data = json.loads(ext_json.read_text())
            self.assertIn("metal_native_distance", data)
            mnd = data["metal_native_distance"]
            self.assertAlmostEqual(
                mnd["derived_structural_target_ms"],
                mnd["current_frame_ms"] - mnd["structural_reducible_ms"],
                places=3,
            )
            self.assertIn("classifier_evidence", data["architecture"])
            self.assertIn("## 9. Metal-Native Target & Distance Estimate", ext_md.read_text())

    def test_pair_keys_and_vs_fvnull_caveat(self):
        with tempfile.TemporaryDirectory() as t:
            run = _populate_capture_dir(Path(t) / "0100AABBCCDD0000_pair")
            # Add vs_fs_pairs.tsv with an extra partner not in progs.tsv
            _write_tsv(
                run / "vs_fs_pairs.tsv",
                ["vs", "fs", "draws"],
                [
                    ["vaaaa1111bbbb2222", "fcccc3333dddd4444", 242],
                    ["vaaaa1111bbbb2222", "f9999888877776666", 50],
                ],
            )
            cat = Path(t) / "catalog.db"
            _make_catalog(cat, title_id="0100AABBCCDD0000")

            rc = diagnose_frame.main([str(run), "--catalog", str(cat), "--quiet"])
            self.assertEqual(rc, 0)
            data = json.loads((run / "frame_diagnosis.json").read_text())
            by_key = {s["key"][:8]: s for s in data["hot_shaders"]}
            self.assertEqual(by_key["aaaa1111"]["pair_keys"], "fs:cccc3333,fs:99998888")
            self.assertEqual(by_key["cccc3333"]["pair_keys"], "vs:aaaa1111")
            self.assertEqual(by_key["aaaa1111"]["agx_note"], "standalone vstats (fvnull)")
            self.assertEqual(by_key["aaaa1111"]["agx_source"], "catalog")
            self.assertNotEqual(by_key["cccc3333"].get("agx_note"), "standalone vstats (fvnull)")

            hot_tsv = (run / "hot_shaders.tsv").read_text().splitlines()
            hdr = hot_tsv[0].split("\t")
            self.assertIn("pair_keys", hdr)
            md = (run / "frame_diagnosis.md").read_text()
            self.assertIn("fvnull()", md)
            self.assertIn("vpair_stats", md)

    def test_stats_override_tsv_and_json(self):
        with tempfile.TemporaryDirectory() as t:
            run = _populate_capture_dir(Path(t) / "0100AABBCCDD0000_ov")
            cat = Path(t) / "catalog.db"
            _make_catalog(cat, title_id="0100AABBCCDD0000")

            # TSV override: VS bumped to 112r/0sp (cliff) clearing fvnull caveat, FS reduced to 96r/0sp (no cliff)
            stats_tsv = Path(t) / "vpair_stats.tsv"
            _write_tsv(
                stats_tsv,
                ["key", "stage", "regs", "spill", "instrs", "note"],
                [
                    ["vaaaa1111", "vs", 112, 0, 2100, "vpair_stats"],
                    ["fcccc3333", "fs", 96, 0, 480, "measured"],
                ],
            )
            diag_tsv = diagnose_frame.diagnose_run(
                run, catalog=str(cat), stats=str(stats_tsv), no_write=True, quiet=True
            )
            by_key = {s["key"][:8]: s for s in diag_tsv["hot_shaders"]}
            self.assertEqual(by_key["aaaa1111"]["agx_regs"], 112)
            self.assertEqual(by_key["aaaa1111"]["agx_spill"], 0)
            self.assertEqual(by_key["aaaa1111"]["agx_instrs"], 2100)
            self.assertEqual(by_key["aaaa1111"]["agx_source"], "stats_override")
            self.assertEqual(by_key["aaaa1111"]["agx_note"], "vpair_stats")
            self.assertIn(">104r cliff", by_key["aaaa1111"]["cliff_flag"])
            self.assertNotIn(">128r spill", by_key["aaaa1111"]["cliff_flag"])
            self.assertEqual(by_key["cccc3333"]["agx_regs"], 96)
            self.assertEqual(by_key["cccc3333"]["cliff_flag"], "")

            # JSON dict override: standalone without --catalog
            stats_json = Path(t) / "vpair_stats.json"
            stats_json.write_text(json.dumps({
                "aaaa1111bbbb2222": {"agx_regs": 140, "agx_spill": 16, "insts": 3000},
            }))
            diag_json = diagnose_frame.diagnose_run(
                run, stats=str(stats_json), no_write=True, quiet=True
            )
            by_key_j = {s["key"][:8]: s for s in diag_json["hot_shaders"]}
            self.assertEqual(by_key_j["aaaa1111"]["agx_regs"], 140)
            self.assertEqual(by_key_j["aaaa1111"]["agx_spill"], 16)
            self.assertEqual(by_key_j["aaaa1111"]["agx_instrs"], 3000)
            self.assertEqual(by_key_j["aaaa1111"]["agx_source"], "stats_override")
            self.assertEqual(by_key_j["aaaa1111"]["cliff_flag"], ">128r spill")
            md_j = diagnose_frame._render_md(diag_json)
            self.assertNotIn("fvnull()", md_j)


class TestCountersJoinLabelResolution(unittest.TestCase):
    def _make_base_run(self, root: Path):
        (root / "cnt").mkdir(parents=True, exist_ok=True)
        (root / "progs.tsv").write_text(
            "frame\teid\tprogram\tcount\n"
            "10\t1\tv11111111/f22222222\t5\n"
        )
        (root / "timeline.tsv").write_text(
            "t0\tt1\tframe\teid\tstage\n"
            "1000\t5000\t10\t1\tb\n"
        )
        tl = [(1000, 5000, "10", "1", "b")]
        t0s = [1000]
        return tl, t0s

    def test_direct_pipeline_label(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tl, t0s = self._make_base_run(root)
            (root / "cnt" / "metal-shader-profiler-intervals.tsv").write_text(
                "process\tstart\tduration\tname\tshader-type\tlabel\tpso-label\n"
                "dmhost\t1500\t1000\tmain0 (101)\tFragment\t\tv:aaaaaaaa f:bbbbbbbb\n"
                "dmhost\t2500\t500\tmain0 (102)\tCompute\tc:dddddddd\t\n"
            )
            lines = counters_join.programs(str(root), str(root / "cnt"), 0, tl, t0s, {}, {}, [])
            ls = next(l for l in lines if l.startswith("LABEL_SOURCES "))
            self.assertIn("direct=100.0%", ls)
            self.assertIn("vote=0.0%", ls)
            progs_txt = (root / "programs.tsv").read_text()
            self.assertIn("fbbbbbbbb", progs_txt)
            self.assertIn("cdddddddd", progs_txt)

    def test_metal_object_label_join(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tl, t0s = self._make_base_run(root)
            (root / "cnt" / "metal-object-label.tsv").write_text(
                "object-id\tlabel\n"
                "0x40a\tv:aaaaaaaa f:bbbbbbbb\n"
            )
            (root / "cnt" / "metal-shader-profiler-intervals.tsv").write_text(
                "process\tstart\tduration\tname\tshader-type\tlabel\tpso-label\n"
                "dmhost\t1500\t1000\tmain0 (1034)\tFragment\tmain0 (1034)\t\n"
                "dmhost\t2500\t1000\tmain0 (1034)\tVertex\tmain0 (1034)\t\n"
            )
            lines = counters_join.programs(str(root), str(root / "cnt"), 0, tl, t0s, {}, {}, [])
            ls = next(l for l in lines if l.startswith("LABEL_SOURCES "))
            self.assertIn("objlabel=100.0%", ls)
            self.assertIn("metal-object-label: 1 rows, 1 keyed", ls)
            progs_txt = (root / "programs.tsv").read_text()
            self.assertIn("fbbbbbbbb", progs_txt)
            self.assertIn("vaaaaaaaa", progs_txt)

    def test_keyed_entry_point_name(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tl, t0s = self._make_base_run(root)
            (root / "cnt" / "metal-shader-profiler-intervals.tsv").write_text(
                "process\tstart\tduration\tname\tshader-type\tlabel\tpso-label\n"
                "dmhost\t1500\t1000\tmain0_fcccccccc (2048)\tFragment\t\t\n"
            )
            lines = counters_join.programs(str(root), str(root / "cnt"), 0, tl, t0s, {}, {}, [])
            ls = next(l for l in lines if l.startswith("LABEL_SOURCES "))
            self.assertIn("entry=100.0%", ls)
            progs_txt = (root / "programs.tsv").read_text()
            self.assertIn("fcccccccc", progs_txt)

    def test_diagnose_parses_label_sources_and_flags_vote_only(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cnt_summary.txt"
            p.write_text(
                "RESOLVED_WEIGHT_PCT 95.0 % of dmhost shader-profiler weight in busy slices on a named v/f/c key (90.0 % with id_conf >= 0.5; gate >= 80 %)\n"
                "LABEL_SOURCES direct=0.0% objlabel=0.0% entry=0.0% vote=100.0%\n"
            )
            parsed = diagnose_frame._parse_cnt_summary(p)
            self.assertEqual(parsed["label_sources"]["vote"], 100.0)
            diag = {
                "health": {"clock": {}, "trust": {"label_sources": parsed["label_sources"]}},
                "counters": {},
                "hot_shaders": [],
                "architecture": {"loadstore": {}, "census": {}},
                "budget": {},
                "hazards": {},
            }
            flags = diagnose_frame._build_flags(diag)
            self.assertTrue(any(f["id"] == "SHADER_LABELS_VOTE_ONLY" and f["severity"] == "low" for f in flags))


if __name__ == "__main__":
    unittest.main()
