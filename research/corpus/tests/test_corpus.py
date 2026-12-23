#!/usr/bin/env python3
"""Synthetic unit tests for research/corpus/corpus.py."""
from __future__ import annotations

import io
import json
import sqlite3
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import corpus  # noqa: E402


def _make_synthetic_research(root: Path) -> Tuple[Path, Path]:
    # 1. shader_msl
    (root / "census/corpus").mkdir(parents=True)
    (root / "census/corpus/summary.tsv").write_text(
        "game\ttitle_id\tname\tchain\tstage\tmetric\tshaders\thits\n"
        "0400486024DEC000\t0400486024DEC000\tOoT\t4e5fb1704c52\tfragment\ttotal\t100\t\n"
        "0400486024DEC000\t0400486024DEC000\tOoT\t4e5fb1704c52\tall\ttotal\t150\t\n",
        encoding="utf-8",
    )
    # 2. shader_sm86
    (root / "sm86/corpus").mkdir(parents=True)
    (root / "sm86/corpus/summary.tsv").write_text(
        "title_id\tgame\tarch\tscope\tstage\tshaders\tok\tunknown_ops\terrors\tinsts_total\tinsts_med\tinsts_p90\tinsts_p99\t"
        "regs_med\tregs_p90\tregs_gt64_pct\tregs_gt128_pct\tpred_pct\tcbuf_inline_pct\traw_mem_pct\tldg_ops\tstg_ops\t"
        "lmem_pct\tsmem_pct\tbar_pct\twarp_pct\tatom_pct\tfp16_any_pct\tfp16_ge10_pct\ttex_pct\ttop_cats\n"
        "0400486024DEC000\tOoT\tSM86\tfull\tall\t150\t140\t10\t0\t30000\t200\t800\t2000\t40\t88\t20.0\t2.0\t5.0\t10.0\t75.0\t500\t10\t0.0\t1.0\t5.0\t15.0\t1.0\t30.0\t5.0\t60.0\tFP32=50%\n",
        encoding="utf-8",
    )
    # 3. passdumps
    (root / "passdump-census/corpus").mkdir(parents=True)
    (root / "passdump-census/corpus/summary.tsv").write_text(
        "passdump\topmode\tdevice\tframes\tpasses\ttotal_mb_f\thoist_p1_cnt\thoist_p1_mb\thoist_p3_cnt\thoist_p3_mb\thoist_p4_cnt\thoist_p4_mb\t"
        "hoist_haz_cnt\thoist_haz_mb\trt_texu_unk_cnt\trt_texu_unk_mb\trt_texu_cln_cnt\trt_texu_cln_mb\tsub_depth_pre_cnt\tsub_depth_pre_mb\t"
        "sub_depth_drp_cnt\tsub_depth_drp_mb\tdd_clr_cnt\tdd_clr_mb\tdd_eofd_cnt\tdd_eofd_mb\tdead_load_c_cnt\tdead_load_c_mb\t"
        "dead_load_d_cnt\tdead_load_d_mb\top_end_direct_cnt\top_end_direct_mb\tmdx_cnt\tmdx_mb\tpass_split_cnt\tpass_split_mb\t"
        "zpre_clean_draws\tzpre_read_draws\n"
        "0400486024DEC000/kokiri\thandheld\tApple M2\t1\t95.0\t410.5\t2.0\t12.0\t0\t0\t0\t0\t5.0\t22.0\t0\t0\t0\t0\t0\t0\t0\t0\t1.0\t4.0\t2.0\t8.0\t0\t0\t0\t0\t0\t0\t0\t0\t0\t0\t10\t20\n",
        encoding="utf-8",
    )
    # 4. memory
    (root / "mem-census/reports").mkdir(parents=True)
    (root / "mem-census/reports/memory_census_pass1.json").write_text(
        json.dumps([
            {
                "tid": "0400486024DEC000",
                "name": "OoT",
                "sw": 2,
                "opmode": "handheld",
                "device": "Apple M2",
                "tsv_src": "repo",
                "ready": True,
                "log": {
                    "mtime": "12-23 03:15",
                    "heap_gb": 6.2,
                    "alias_mapped_gb": 2.5,
                    "app_pool_gb": 9.0,
                    "peak_resident_mb": 4200.0,
                    "peak_gpu_alloc_mb": 3100.0,
                    "peak_wired_mb": 5900.0,
                    "min_free_mb": 180.0,
                    "restop_total_mb": 2900.0,
                    "restop_total_objs": 1200,
                    "rec_working_set_mb": 2500.0,
                    "mem_pressure_lines": 0,
                },
            }
        ]),
        encoding="utf-8",
    )
    # 5. cpu
    (root / "corpus/reports").mkdir(parents=True)
    (root / "corpus/reports/cpu_census.json").write_text(
        json.dumps({
            "generated_at": "2026-12-22T20:00:00",
            "selected": [
                {
                    "game": "OoT",
                    "title_id": "0400486024DEC000",
                    "date": "2026-12-21 21:58",
                    "binary": "dmhost",
                    "host_git_sha": "deadbeef",
                    "dmsh_chain": "4e5fb1704c52",
                    "enc_thread": True,
                    "opmode": "handheld",
                    "device": "Apple M2",
                    "replay_mode": "nq_worker",
                    "settings_summary": "1440x810, 60fps",
                    "staleness_flags": [],
                    "frames": {"n_frames": 300, "frame_ms": 18.5, "gpu_ms": 16.1, "sub_cpu_ms": 4.2, "draws": 950},
                    "nq_total": 1000,
                    "nq_idle": 200,
                    "nq_active": 800,
                    "bucket_incl_pct": {"encode_args": 32.5, "geo_draw": 12.0},
                    "dm_encode_active_pct": 14.0,
                    "dm_ub_copy_active_pct": None,
                }
            ],
        }),
        encoding="utf-8",
    )
    # 6. frame-eff
    (root / "frame-eff/reports").mkdir(parents=True)
    (root / "frame-eff/reports/phase0_census.md").write_text(
        "# Frame Execution Efficiency (Phase 0) Summary\n\n"
        "| Game/Run | Frames | CB/f | RP/f | CS/f | Blit/f | Non-RT RP% | Non-RT MB/f | Res ms/f | Res max us | StageAll>=5/f | Phase 1 Gate |\n"
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|\n"
        "| oot-kk | 300 | 8.10 | 118.0 | 3.9 | 25.1 | 99.2% | 470.2 | 0.100 | 1085 | 5 | TRIGGER |\n",
        encoding="utf-8",
    )
    # 7. upstream profile smoke route (dm/games/<tid>/smoke.tsv)
    smoke_dir = root.parent / "dm/games/0400486024DEC000"
    smoke_dir.mkdir(parents=True)
    (smoke_dir / "README.md").write_text("# OoT\n", encoding="utf-8")
    (smoke_dir / "smoke.tsv").write_text("0\tA\n", encoding="utf-8")

    # 8. Synthetic LIBRARY.md with a second game to test gap detection
    lib = root / "LIBRARY.md"
    lib.write_text(
        "# Library\n\n"
        "| Game | Title ID | Switch | Engine | Graphics | Tags | Census | Testpack | Passdumps | Regress | fsbench | Run prep | Boots | Shader analysis |\n"
        "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|\n"
        "| OoT | `0400486024DEC000` | 2 | EPD | NVN2 | KEEP, play | 150 | L1 | 1 | testpack | 1 | ok | yes | ok |\n"
        "| Star Fox | `0400E88025B1A000` | 2 | vrender | NVN2 | shader | none | none | none | no route | none | no | unknown | none |\n",
        encoding="utf-8",
    )
    return root, lib


class TestCorpusCLI(unittest.TestCase):
    def test_build_query_gaps_sql_render(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "research"
            root, lib = _make_synthetic_research(root)
            db = root / "corpus/corpus.db"

            # Build
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = corpus.main(["--db", str(db), "--research-dir", str(root), "build", "--library", str(lib)])
            self.assertEqual(rc, 0)
            self.assertTrue(db.is_file())

            # game
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = corpus.main(["--db", str(db), "--research-dir", str(root), "game", "OoT", "--library", str(lib)])
            self.assertEqual(rc, 0)
            out = buf.getvalue()
            self.assertIn("0400486024DEC000", out)
            self.assertIn("MSL Census", out)
            self.assertIn("Guest SASS (SM86", out)
            self.assertIn("Passdump (`kokiri`, handheld, Apple M2)", out)
            self.assertIn("Frame-Eff (`oot-kk`, unknown, unknown)", out)
            self.assertIn("CPU Census (2026-12-21 21:58, handheld, Apple M2)", out)
            self.assertIn("Memory Census (handheld, Apple M2)", out)
            self.assertIn("Gaps:** none", out)

            # corpus --device filter (match & non-match)
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = corpus.main(["--db", str(db), "--research-dir", str(root), "corpus", "--device", "m2", "--library", str(lib)])
            self.assertEqual(rc, 0)
            out_m2 = buf.getvalue()
            self.assertIn("OoT", out_m2)
            self.assertIn("Apple M2", out_m2)
            self.assertNotIn("Star Fox", out_m2)

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = corpus.main(["--db", str(db), "--research-dir", str(root), "corpus", "--device", "M4", "--library", str(lib)])
            self.assertEqual(rc, 0)
            self.assertIn("Games in corpus (device~='M4'): 0", buf.getvalue())

            # gaps
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = corpus.main(["--db", str(db), "--research-dir", str(root), "gaps", "--library", str(lib)])
            self.assertEqual(rc, 0)
            self.assertIn("Star Fox", buf.getvalue())

            # sql + ATTACH catalog.db
            cat = Path(td) / "catalog.db"
            c = sqlite3.connect(str(cat))
            c.execute("CREATE TABLE cat_test (title_id TEXT, cnt INT)")
            c.execute("INSERT INTO cat_test VALUES ('0400486024DEC000', 42)")
            c.commit()
            c.close()

            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = corpus.main([
                    "--db", str(db), "--research-dir", str(root),
                    "sql", "SELECT g.name, c.cnt FROM games g JOIN catalog.cat_test c ON g.title_id=c.title_id",
                    "--catalog", str(cat), "--library", str(lib),
                ])
            self.assertEqual(rc, 0)
            self.assertIn("OoT\t42", buf.getvalue())

            # render
            readme = root / "corpus/README.md"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = corpus.main([
                    "--db", str(db), "--research-dir", str(root),
                    "render", "--library", str(lib), "--out", str(readme),
                ])
            self.assertEqual(rc, 0)
            txt = readme.read_text(encoding="utf-8")
            self.assertIn("Games × Census Coverage Matrix", txt)
            self.assertIn("Apple M2", txt)
            self.assertIn("`0400486024DEC000`", txt)
            self.assertIn("`0400E88025B1A000`", txt)

    def test_dm_games_readme_fallback_without_library(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td) / "research"
            root, _ = _make_synthetic_research(root)
            dm_readme = root.parent / "dm/games/README.md"
            dm_readme.write_text(
                "# Games\n\n"
                "| Game | Title ID | Build | SDK | Engine | Graphics | Frame rate patch |\n"
                "|---|---|---|---|---|---|---|\n"
                "| [Ocarina of Time](0400486024DEC000/README.md) | `0400486024DEC000` | 1.0 | 20.5 | EPD | NVN2 | — |\n",
                encoding="utf-8",
            )
            db = root / "corpus/corpus.db"
            rc = corpus.main(["--db", str(db), "--research-dir", str(root), "build"])
            self.assertEqual(rc, 0)
            con = sqlite3.connect(str(db))
            row = con.execute("SELECT name, sw_gen, engine, gfx_api FROM games WHERE title_id='0400486024DEC000'").fetchone()
            con.close()
            self.assertEqual(row, ("OoT", 2, "EPD", "NVN2"))


if __name__ == "__main__":
    unittest.main()
