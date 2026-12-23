#!/usr/bin/env python3
"""Synthetic unit tests for research/sm86 tools (decode_sass, join_agx, summarize)."""
from __future__ import annotations

import csv
from pathlib import Path
import struct
import sys
import tempfile
import unittest

SM86_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SM86_DIR))

import decode_sass  # noqa: E402
import join_agx  # noqa: E402
import summarize  # noqa: E402


def _make_fake_ryujinx(root: Path) -> Path:
    """Create minimal Ryujinx Ampere + Maxwell opcode table files for unit testing."""
    inst_dir = root / "src/Ryujinx.Graphics.Shader/Instructions"
    dec_dir = root / "src/Ryujinx.Graphics.Shader/Decoders"
    inst_dir.mkdir(parents=True)
    dec_dir.mkdir(parents=True)
    (inst_dir / "InstTableAmpere.cs").write_text(
        """
        public const int Ffma = 0x023;
        public const int Hadd2 = 0x030;
        public const int Ldg = 0x381;
        public const int Bar = 0xB1D;
        Alu(AmpereOpcodes.Ffma, InstName.Ffma, InstEmit.AFfma);
        Alu(AmpereOpcodes.Hadd2, InstName.Hadd2, InstEmit.AHadd2);
        X(AmpereOpcodes.Ldg, InstName.Ldg, InstEmit.ALdg);
        X(AmpereOpcodes.Bar, InstName.Bar, InstEmit.ABar);
        """,
        encoding="utf-8",
    )
    # Minimal 64-bit Maxwell patterns:
    # top14 = 0x1000 -> FfmaR (bits 63..50 = 01000000000000)
    # top14 = 0x2000 -> Ldg (bits 63..50 = 10000000000000)
    (dec_dir / "InstTable.cs").write_text(
        'Add("01000000000000" + "x" * 50)\n'
        'Add("01000000000000xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx", InstName.Ffma, InstEmit.FfmaR, Rd | Ra);\n'
        'Add("10000000000000xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx", InstName.Ldg, InstEmit.Ldg, Rd);\n',
        encoding="utf-8",
    )
    return root


def _build_sm86_record(insts: list[tuple[int, int]], is_compute: bool = False, regs: int = 42, lmem: int = 64) -> bytes:
    """Build a synthetic BTCDBTCD NVN2 (SM86) record."""
    hdr = bytearray(0x38)
    hdr[:8] = b"BTCDBTCD"
    code = bytearray()
    if not is_compute:
        sph = bytearray(0x80)
        struct.pack_into("<4I", sph, 0, (4 << 5) | (5 << 10) | 3, lmem, 0, 16)
        code.extend(sph)
    for lo, hi in insts:
        code.extend(struct.pack("<QQ", lo, hi))
    inst_len = len(code)
    ctl = bytearray(0x80)
    ctl[:4] = decode_sass.CTL_MAGIC
    struct.pack_into("<I", ctl, 0x38, inst_len)
    struct.pack_into("<II", ctl, 0x40, 0, 128)
    struct.pack_into("<I", ctl, 0x4C, regs)
    if is_compute:
        struct.pack_into("<III", ctl, 0x58, 8, 8, 1)
    return bytes(hdr + code + ctl)


def _build_sm53_record(words: list[int], regs: int = 24, lmem: int = 0) -> bytes:
    """Build a synthetic BTCDBTCD NVN1 (SM53 Maxwell) graphics record."""
    hdr = bytearray(0x38)
    hdr[:8] = b"BTCDBTCD"
    code = bytearray(0x80)
    code[:4] = decode_sass.NVN1_GFX_MAGIC
    struct.pack_into("<4I", code, 0x30, (3 << 5) | (5 << 10) | 1, lmem, 0, 0)
    # 32-byte bundle: [sched=1, w0, w1, w2]
    bundle = [1] + (words + [0, 0, 0])[:3]
    for w in bundle:
        code.extend(struct.pack("<Q", w))
    ctl = bytearray(0x720)
    ctl[:4] = decode_sass.CTL_MAGIC
    struct.pack_into("<I", ctl, 0x704, len(code))
    struct.pack_into("<I", ctl, 0x70C, regs)
    return bytes(hdr + code + ctl)


class TestDecodeSass(unittest.TestCase):
    def test_sm86_decode_and_hadd2_unpack(self):
        with tempfile.TemporaryDirectory() as td:
            ryu = _make_fake_ryujinx(Path(td) / "ryu")
            exact, alu = decode_sass.load_ampere_tables(ryu)
            # 1) FFMA with cbuf inline form=3, pred=7 (unpredicated), rd=10, ra=5
            ffma_lo = 0x023 | (3 << 9) | (7 << 12) | (10 << 16) | (5 << 24)
            # 2) HADD2.F32 unpack idiom: op9=0x030, pred=7, rd=12, ra=255 (RZ), hi bit 14 = 1
            unpack_lo = 0x030 | (7 << 12) | (12 << 16) | (255 << 24)
            unpack_hi = 1 << 14
            # 3) Real packed HADD2: op9=0x030, pred=1 (predicated), rd=14, ra=6, hi=0
            hadd2_lo = 0x030 | (1 << 12) | (14 << 16) | (6 << 24)
            # 4) LDG: exact 0x381, pred=7, rd=20, ra=4
            ldg_lo = 0x381 | (7 << 12) | (20 << 16) | (4 << 24)
            # 5) BAR: exact 0xB1D, pred=7
            bar_lo = 0xB1D | (7 << 12)

            rec = _build_sm86_record(
                [(ffma_lo, 0), (unpack_lo, unpack_hi), (hadd2_lo, 0), (ldg_lo, 0), (bar_lo, 0)],
                is_compute=False,
                regs=42,
                lmem=64,
            )
            self.assertEqual(decode_sass.detect_arch(rec), "SM86")
            m = decode_sass.decode_sm86_record(rec, "pixel", exact, alu)
            self.assertEqual(m["insts"], 5)
            self.assertEqual(m["sm86_regs"], 42)
            self.assertEqual(m["sph_lmem"], 64)
            self.assertEqual(m["cbuf_inline"], 1)
            self.assertEqual(m["predicated"], 1)
            self.assertEqual(m["ldg"], 1)
            self.assertEqual(m["bar"], 1)
            self.assertEqual(m["fp16_alu"], 1)
            self.assertEqual(m["fp16_cvt"], 1)
            self.assertIn("FP16_UNPACK=1", m["cats"])
            self.assertEqual(m["unknown"], 0)

    def test_sm53_decode_and_cli_auto(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            ryu = _make_fake_ryujinx(root / "ryu")
            # FfmaR (top14=0x1000, pred=7, rd=15, ra=8) + Ldg (top14=0x2000, pred=2, rd=18)
            w0 = (0x1000 << 50) | (7 << 16) | (8 << 8) | 15
            w1 = (0x2000 << 50) | (2 << 16) | 18
            rec = _build_sm53_record([w0, w1], regs=24)
            self.assertEqual(decode_sass.detect_arch(rec), "SM53")

            shaders = root / "shaders"
            (shaders / "pkg").mkdir(parents=True)
            (shaders / "tables").mkdir(parents=True)
            (shaders / "pkg/ps_main.bin").write_bytes(rec)
            (shaders / "tables/shader_map.tsv").write_text(
                "package\tindex\tstage\tkey\tsource\n"
                "ps_main.bin\t0\tpixel\taabbccdd00112233\tsrc0\n",
                encoding="utf-8",
            )
            out_tsv = root / "out.tsv"
            rc = decode_sass.main(["--shaders", str(shaders), "--ryujinx", str(ryu), "--out", str(out_tsv)])
            self.assertEqual(rc, 0)
            with out_tsv.open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f, delimiter="\t"))
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0]["status"], "ok")
            self.assertEqual(rows[0]["cats"], "MAXWELL_SM53")
            self.assertEqual(rows[0]["insts"], "2")
            self.assertEqual(rows[0]["ldg"], "1")
            self.assertEqual(rows[0]["sm86_regs"], "24")


class TestJoinAndSummarize(unittest.TestCase):
    def _sample_sm86_tsv(self, path: Path, arch: str = "SM86") -> None:
        cats = "FP32=80,GLOBAL_RAW_MEM=10,CF_BRANCH=10" if arch == "SM86" else "MAXWELL_SM53"
        rows = [
            {
                "key": "0000000000000001", "package": "ps.bin", "index": "0", "stage": "pixel",
                "source": "s1", "status": "ok", "error": "",
                "file_bytes": "2000", "inst_len": "1600", "c1_bytes": "0",
                "sm86_regs": "80", "max_r": "77", "max_ur": "8", "tg": "",
                "sph_type": "3", "sph_ver": "4", "shader_type": "5", "sph_lmem": "0", "crs_size": "0",
                "insts": "100", "predicated": "10", "pred_pct": "10.0", "cbuf_inline": "20",
                "ldl": "0", "stl": "0", "lmem_ops": "0", "ldg": "10", "stg": "0",
                "atomg": "0", "atoms": "0", "suatom": "0", "atom_total": "0",
                "lds": "0", "sts": "0", "smem_total": "0", "bra": "10", "bar": "0",
                "shfl": "0", "vote": "0", "warp": "0", "bar_warp": "0",
                "fp16_alu": "0", "fp16_cvt": "0", "fp16": "0", "fp16_pct": "0.0",
                "tex": "4", "ald": "0", "ast": "0", "ipa": "2", "unknown": "0",
                "cats": cats, "top_ops": "Ffma:AFfma=50",
            },
            {
                "key": "0000000000000002", "package": "cs.bin", "index": "0", "stage": "compute",
                "source": "s2", "status": "ok", "error": "",
                "file_bytes": "4000", "inst_len": "3200", "c1_bytes": "0",
                "sm86_regs": "40", "max_r": "38", "max_ur": "4", "tg": "8x8x1",
                "sph_type": "", "sph_ver": "", "shader_type": "", "sph_lmem": "0", "crs_size": "",
                "insts": "200", "predicated": "20", "pred_pct": "10.0", "cbuf_inline": "10",
                "ldl": "0", "stl": "0", "lmem_ops": "0", "ldg": "55", "stg": "5",
                "atomg": "1", "atoms": "0", "suatom": "0", "atom_total": "1",
                "lds": "4", "sts": "4", "smem_total": "8", "bra": "35", "bar": "2",
                "shfl": "2", "vote": "1", "warp": "3", "bar_warp": "5",
                "fp16_alu": "30", "fp16_cvt": "0", "fp16": "30", "fp16_pct": "15.0",
                "tex": "0", "ald": "0", "ast": "0", "ipa": "0", "unknown": "0",
                "cats": cats, "top_ops": "Ldg:ALdg=55",
            },
        ]
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, decode_sass.HEADER_COLS, delimiter="\t")
            w.writeheader()
            w.writerows(rows)

    def test_join_agx(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            sm_tsv = root / "sm.tsv"
            agx_tsv = root / "agx.tsv"
            out_tsv = root / "joined.tsv"
            out_md = root / "report.md"
            self._sample_sm86_tsv(sm_tsv)
            agx_tsv.write_text(
                "key\tok\tregs\tspill\tinstr\talu\tf16\tf32\ttex\tld\tatom\tbr\twait\ttgmem\n"
                "0000000000000001\t1\t128\t128\t250\t150\t0\t100\t4\t20\t0\t21\t4\t0\n"
                "0000000000000002\t1\t64\t0\t400\t200\t30\t100\t0\t60\t1\t71\t8\t1024\n",
                encoding="utf-8",
            )
            rc = join_agx.main(["--sm86", str(sm_tsv), "--agx", str(agx_tsv), "--out", str(out_tsv), "--report", str(out_md)])
            self.assertEqual(rc, 0)
            with out_tsv.open(encoding="utf-8") as f:
                rows = list(csv.DictReader(f, delimiter="\t"))
            self.assertEqual(len(rows), 2)
            self.assertEqual(rows[0]["r_instr"], "2.500")
            self.assertEqual(rows[1]["r_instr"], "2.000")
            self.assertIn("smem", rows[1]["feats"])
            self.assertIn("fp16", rows[1]["feats"])
            self.assertIn("ldg50+", rows[1]["feats"])
            md = out_md.read_text(encoding="utf-8")
            self.assertIn("AGX vs SASS Join Summary", md)

    def test_summarize_with_library_gaps(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            tp = root / "testpacks"
            self._sample_sm86_tsv(tp / "0400000000000001/sm86/0400000000000001.tsv", arch="SM86")
            self._sample_sm86_tsv(tp / "0100000000000002/sm86/sm86_gameb.tsv", arch="SM53")
            lib_md = root / "LIBRARY.md"
            lib_md.write_text(
                "| Game | Title ID | Sw | Engine | Graphics |\n"
                "|---|---|---|---|---|\n"
                "| Game A | `0400000000000001` | 2 | EPD | NVN2 |\n"
                "| Game B | `0100000000000002` | 1 | UE4 | NVN |\n"
                "| Game C | `0100000000000003` | 1 | Custom | NVN |\n"
                "| Game GL | `0100000000000004` | 1 | GM | GL (no NVN package) |\n",
                encoding="utf-8",
            )
            out_md = root / "summary.md"
            out_tsv = root / "summary.tsv"
            rc = summarize.main([
                "--testpacks-dir", str(tp),
                "--library", str(lib_md),
                "--out-md", str(out_md),
                "--out-tsv", str(out_tsv),
            ])
            self.assertEqual(rc, 0)
            md = out_md.read_text(encoding="utf-8")
            self.assertIn("Game A", md)
            self.assertIn("covered (full, SM86)", md)
            self.assertIn("covered (hotset, SM53)", md)
            self.assertIn("| Game C | `0100000000000003` | Switch 1 | missing |", md)
            self.assertIn("n/a (GL / no NVN)", md)
            with out_tsv.open(encoding="utf-8") as f:
                tsv_rows = list(csv.DictReader(f, delimiter="\t"))
            self.assertTrue(any(r["game"] == "Game A" and r["stage"] == "all" for r in tsv_rows))


if __name__ == "__main__":
    unittest.main()
