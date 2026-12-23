#!/usr/bin/env python3
"""Batch offline SASS decoder for Switch 2 NVN2 (SM86 Ampere) and Switch 1 NVN1 (SM53 Maxwell).

Walks a game's shader_map.tsv and guest BTCDBTCD package files, auto-detects NVN2 (SM86)
vs NVN1 (SM53) per record, decodes instructions using Ryujinx's opcode tables, and emits
the canonical 52-column SASS census TSV.

Optionally delegates single-shader disassembly to dm/tools/nvdisasm_shader.py via
--nvdisasm-key. No game runs, no GPU, pure Python 3.9+ stdlib.
"""
from __future__ import annotations

import argparse
import collections
import glob
import mmap
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import time

MARKER = b"BTCDBTCD"
CTL_MAGIC = bytes.fromhex("34127698")
NVN1_GFX_MAGIC = bytes.fromhex("78563412")
NVN1_CS_MAGIC = bytes.fromhex("79563412")

METRIC_COLS = [
    "file_bytes", "inst_len", "c1_bytes", "sm86_regs", "max_r", "max_ur", "tg",
    "sph_type", "sph_ver", "shader_type", "sph_lmem", "crs_size",
    "insts", "predicated", "pred_pct", "cbuf_inline",
    "ldl", "stl", "lmem_ops", "ldg", "stg", "atomg", "atoms", "suatom", "atom_total",
    "lds", "sts", "smem_total", "bra", "bar", "shfl", "vote", "warp", "bar_warp",
    "fp16_alu", "fp16_cvt", "fp16", "fp16_pct", "tex", "ald", "ast", "ipa", "unknown",
    "cats", "top_ops",
]

HEADER_COLS = ["key", "package", "index", "stage", "source", "status", "error"] + METRIC_COLS

_AMPERE_NOP_NAMES = {
    0x918: "NOP",
    0x91A: "DEPBAR",
    0x945: "BSSY",
    0x941: "BSYNC",
    0x942: "BREAK",
    0x948: "WARPSYNC",
    0x9AB: "ERRBAR",
    0xF55: "BMOV_R2B",
    0xF56: "BMOV_B2R",
}


def load_ampere_tables(ryujinx_dir: Path) -> tuple[dict, dict]:
    """Load Ampere (SM86) 12-bit exact and 9-bit ALU opcode tables from Ryujinx."""
    inst_dir = ryujinx_dir / "src/Ryujinx.Graphics.Shader/Instructions"
    if not inst_dir.is_dir():
        raise FileNotFoundError(f"Ryujinx Instructions dir not found: {inst_dir}")
    exact: dict[int, tuple[str, str, bool]] = {}
    alu: dict[int, tuple[str, str, bool]] = {}
    consts: dict[str, int] = {}
    files = sorted(glob.glob(str(inst_dir / "*Ampere*.cs")))
    for path in files:
        txt = Path(path).read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"public\s+const\s+int\s+(\w+)\s*=\s*(0x[0-9a-fA-F]+|\d+);", txt):
            consts[f"AmpereOpcodes.{m.group(1)}"] = int(m.group(2), 0)
    for op, nm in _AMPERE_NOP_NAMES.items():
        exact[op] = (nm, "ANop", False)
    for path in files:
        txt = Path(path).read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(
            r"\b(X|x|Alu|alu)\s*\(\s*([^,]+?)\s*,\s*InstName\.(\w+)\s*,\s*(?:InstEmit\.)?(\w+)([^)]*)\);",
            txt,
        ):
            kind, raw_op, inst_name, emitter, rest = m.groups()
            raw_op = raw_op.strip()
            if raw_op in consts:
                op = consts[raw_op]
            else:
                try:
                    op = int(raw_op, 0)
                except ValueError:
                    continue
            uniform = "uniform: true" in rest or "true" in rest.split(",")[0:2]
            entry = (f"{inst_name}:{emitter}", emitter, uniform)
            if kind.lower() == "x":
                exact[op] = entry
            else:
                alu[op] = entry
    return exact, alu


def load_maxwell_table(ryujinx_dir: Path) -> list[list[tuple[int, int, str, str, str]]]:
    """Parse Ryujinx Maxwell (SM53) InstTable.cs into a 14-bit top-prefix lookup table."""
    inst_table = ryujinx_dir / "src/Ryujinx.Graphics.Shader/Decoders/InstTable.cs"
    if not inst_table.is_file():
        raise FileNotFoundError(f"Ryujinx Maxwell InstTable.cs not found: {inst_table}")
    pat_re = re.compile(r'Add\("([01x]{64})",\s*InstName\.(\w+),\s*InstEmit\.(\w+),\s*([^)]+)\)')
    entries = []
    with inst_table.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            m = pat_re.search(line)
            if not m:
                continue
            bits, name, emit, props = m.group(1), m.group(2), m.group(3), m.group(4)
            mask = val = xcount = 0
            for ch in bits:
                mask <<= 1
                val <<= 1
                if ch == "1":
                    mask |= 1
                    val |= 1
                elif ch == "0":
                    mask |= 1
                else:
                    xcount += 1
            entries.append((xcount, mask, val, name, emit, props))
    entries.sort(key=lambda e: e[0])
    lut: list[list[tuple[int, int, str, str, str]]] = [[] for _ in range(1 << 14)]
    for _, mask, val, name, emit, props in entries:
        top_mask = (mask >> 50) & 0x3FFF
        top_val = (val >> 50) & 0x3FFF
        free_bits = [b for b in range(14) if not ((top_mask >> b) & 1)]
        for comb in range(1 << len(free_bits)):
            idx = top_val
            for bi, b in enumerate(free_bits):
                if (comb >> bi) & 1:
                    idx |= 1 << b
            lut[idx].append((mask, val, name, emit, props))
    return lut


def parse_sph_v4(sph: bytes) -> dict[str, int]:
    """Parse key fields from an NVIDIA Shader Program Header (SPH)."""
    w = struct.unpack_from("<4I", sph, 0)
    return {
        "sph_type": w[0] & 0x1F,
        "sph_ver": (w[0] >> 5) & 0x1F,
        "shader_type": (w[0] >> 10) & 0xF,
        "lmem_lo": w[1] & 0xFFFFFF,
        "lmem_hi": w[2] & 0xFFFFFF,
        "crs_size": w[3] & 0xFFFFFF,
    }


def categorize_ampere(label: str, emitter: str) -> str:
    """Map an Ampere (SM86) opcode label/emitter to a coarse instruction category."""
    e = emitter
    if label in ("NOP", "DEPBAR", "WARPSYNC", "ERRBAR", "BMOV_R2B", "BMOV_B2R"):
        return "NOP/SCHED"
    if label in ("BSSY", "BSYNC", "BREAK"):
        return "CF_CONV"
    if any(k in e for k in ("ABra", "ABrx", "ACall", "ARet", "AExit", "AKill")):
        return "CF_BRANCH"
    if any(k in e for k in ("ABar", "AMembar", "AVote", "AShfl", "AMatch", "ARedux")):
        return "SYNC/WARP"
    if any(k in e for k in ("ALdl", "AStl")):
        return "LOCAL_MEM"
    if any(k in e for k in ("ALdg", "AStg", "AAtomg", "ALd(", "ASt(")) or e in ("ALd", "ASt", "AAtom"):
        return "GLOBAL_RAW_MEM"
    if any(k in e for k in ("ALds", "ASts", "AAtoms")):
        return "SHARED_MEM"
    if any(k in e for k in ("ALdc", "AUldc")):
        return "CBUF_LOAD"
    if any(k in e for k in ("ATex", "ATld", "ATxq", "ASuld", "ASust", "ASuatom", "ATmml")):
        return "TEX/SURF"
    if any(k in e for k in ("AIpa", "AAld", "AAst")):
        return "ATTR/IPA"
    if any(k in e for k in ("AHfma2", "AHadd2", "AHmul2", "AHset", "AHmnmx", "AHfma", "AHadd", "AHmul", "AF2f", "AF2h", "AH2f")):
        return "FP16"
    if any(k in e for k in ("AFfma", "AFadd", "AFmul", "AFmnmx", "AFset", "AMufu", "AFswz", "AFchk", "AF2i", "AI2f")):
        return "FP32"
    if e.startswith("AU"):
        return "UNIFORM_ALU"
    if any(k in e for k in ("AIadd", "AImad", "AIscadd", "ALop3", "AShf", "APrmt", "ASel", "AIset", "APlop3", "AMov", "AS2r", "ACs2r", "APop", "AFlo", "ABrev", "ALea", "ABfe", "AImnmx", "ASgxt", "AP2r", "AR2p")):
        return "INT/MOV/PRED"
    return f"OTHER({e})"


def detect_arch(rec: bytes) -> str:
    """Return 'SM53' for NVN1 Maxwell records or 'SM86' for NVN2 Ampere records."""
    ci = rec.find(CTL_MAGIC)
    if ci <= 0x38:
        raise ValueError(f"NVN control magic not found (ci={ci})")
    code_raw = rec[0x38:ci]
    if len(code_raw) >= 4 and code_raw[:4] in (NVN1_GFX_MAGIC, NVN1_CS_MAGIC):
        return "SM53"
    # NVN1 control sections have length >= 0x708 and lack NVN2's inst_len/reg layout when code starts with Maxwell header
    ctl = rec[ci:]
    if len(ctl) >= 0x710:
        # NVN2 control sections carry version/header markers; NVN1 has code_len at +0x704 and ctl_regs at +0x70C
        # Check if NVN1 magic appears anywhere before ci (e.g. padded header)
        h1 = rec.find(NVN1_GFX_MAGIC, 0x38, ci)
        if h1 < 0:
            h1 = rec.find(NVN1_CS_MAGIC, 0x38, ci)
        if h1 >= 0:
            return "SM53"
    return "SM86"


def decode_sm86_record(rec: bytes, stage: str, exact: dict, alu: dict) -> dict:
    """Decode an NVN2 (SM86 Ampere) BTCDBTCD record into structured metrics."""
    st = stage.lower()
    is_compute = st in ("cs", "compute")
    ci = rec.find(CTL_MAGIC)
    if ci <= 0x38:
        raise ValueError(f"NVN2 ctl magic not found (ci={ci})")
    ctl = rec[ci:]
    code_raw = rec[0x38:ci]
    if len(ctl) < 0x50:
        raise ValueError(f"NVN2 ctl section too short ({len(ctl)} B)")
    inst_len = struct.unpack_from("<I", ctl, 0x38)[0]
    c1_a, c1_e = struct.unpack_from("<II", ctl, 0x40)
    reg_count = struct.unpack_from("<I", ctl, 0x4C)[0]
    tg = struct.unpack_from("<III", ctl, 0x58) if is_compute and len(ctl) >= 0x64 else None

    if is_compute:
        sph = None
        sph_lmem = 0
        inst_bytes = code_raw[:inst_len]
    else:
        if len(code_raw) < 0x80:
            raise ValueError(f"NVN2 graphics code too short for SPH ({len(code_raw)} B)")
        sph = parse_sph_v4(code_raw[:0x80])
        sph_lmem = sph["lmem_lo"] + sph["lmem_hi"]
        inst_bytes = code_raw[0x80:inst_len]

    n_inst = len(inst_bytes) // 16
    cat_counts: collections.Counter = collections.Counter()
    op_counts: collections.Counter = collections.Counter()
    unknown = cbuf_inline = predicated = 0
    max_r = max_ur = -1

    ldl = stl = ldg = stg = atomg = atoms = suatom = 0
    lds = sts = bra = bar = shfl = vote = warp_other = 0
    fp16_alu = fp16_cvt = tex = ald = ast = ipa = 0

    for i in range(n_inst):
        lo, hi = struct.unpack_from("<QQ", inst_bytes, i * 16)
        op12 = lo & 0xFFF
        op9 = lo & 0x1FF
        form = (lo >> 9) & 0x7
        pred = (lo >> 12) & 0x7
        pred_inv = (lo >> 15) & 1
        rd = (lo >> 16) & 0xFF
        ra = (lo >> 24) & 0xFF

        if pred != 7 or pred_inv:
            predicated += 1

        if op12 in exact:
            label, emitter, uniform = exact[op12]
        elif op9 in alu:
            label, emitter, uniform = alu[op9]
            if not uniform and form in (3, 5):
                cbuf_inline += 1
        else:
            label = emitter = f"UNK_0x{op12:03x}"
            uniform = False
            unknown += 1

        cat = categorize_ampere(label, emitter)
        # T-322: HADD2.F32 Rd, -RZ, Rb.H0_H0/.H1_H1 (Ra=255, bit 78=.F32) is half->float unpack.
        is_hadd2_unpack = ("AHadd2" in emitter) and ra == 255 and (((hi >> 14) & 1) == 1)
        if is_hadd2_unpack:
            cat = "FP16_UNPACK"
        cat_counts[cat] += 1
        op_counts[label] += 1

        e = emitter
        if "ALdl" in e:
            ldl += 1
        elif "AStl" in e:
            stl += 1
        elif "ALdg" in e or e == "ALd":
            ldg += 1
        elif "AStg" in e or e == "ASt":
            stg += 1
        elif "AAtomg" in e or e == "AAtom":
            atomg += 1
        elif "AAtoms" in e:
            atoms += 1
        elif "ASuatom" in e:
            suatom += 1
        elif "ALds" in e:
            lds += 1
        elif "ASts" in e:
            sts += 1
        elif "AAld" in e:
            ald += 1
        elif "AAst" in e:
            ast += 1
        elif "AIpa" in e:
            ipa += 1

        if "ABra" in e or "ABrx" in e:
            bra += 1
        if "ABar" in e or "AMembar" in e:
            bar += 1
        if "AShfl" in e:
            shfl += 1
        elif "AVote" in e:
            vote += 1
        elif any(k in e for k in ("AMatch", "ARedux")) or label == "WARPSYNC":
            warp_other += 1

        if is_hadd2_unpack:
            fp16_cvt += 1
        elif any(k in e for k in ("AHfma2", "AHadd2", "AHmul2", "AHset", "AHmnmx", "AHfma", "AHadd", "AHmul")):
            fp16_alu += 1
        elif any(k in e for k in ("AF2f", "AF2h", "AH2f")):
            fp16_cvt += 1
        if cat == "TEX/SURF":
            tex += 1

        if not uniform:
            if rd < 255 and rd > max_r:
                max_r = rd
            if ra < 255 and ra > max_r and cat not in ("CF_BRANCH", "NOP/SCHED", "CF_CONV"):
                max_r = ra
        else:
            if rd < 63 and rd > max_ur:
                max_ur = rd

    warp = shfl + vote + warp_other
    atom_total = atomg + atoms + suatom
    smem_total = lds + sts
    return {
        "file_bytes": len(rec),
        "inst_len": inst_len,
        "c1_bytes": max(0, c1_e - c1_a),
        "sm86_regs": reg_count,
        "max_r": max_r,
        "max_ur": max_ur,
        "tg": "x".join(map(str, tg)) if tg else "",
        "sph_type": "" if sph is None else sph["sph_type"],
        "sph_ver": "" if sph is None else sph["sph_ver"],
        "shader_type": "" if sph is None else sph["shader_type"],
        "sph_lmem": sph_lmem,
        "crs_size": "" if sph is None else sph["crs_size"],
        "insts": n_inst,
        "predicated": predicated,
        "pred_pct": round(100.0 * predicated / n_inst, 1) if n_inst else 0.0,
        "cbuf_inline": cbuf_inline,
        "ldl": ldl, "stl": stl, "lmem_ops": ldl + stl,
        "ldg": ldg, "stg": stg,
        "atomg": atomg, "atoms": atoms, "suatom": suatom, "atom_total": atom_total,
        "lds": lds, "sts": sts, "smem_total": smem_total,
        "bra": bra, "bar": bar, "shfl": shfl, "vote": vote, "warp": warp, "bar_warp": bar + warp,
        "fp16_alu": fp16_alu, "fp16_cvt": fp16_cvt, "fp16": fp16_alu + fp16_cvt,
        "fp16_pct": round(100.0 * fp16_alu / n_inst, 1) if n_inst else 0.0,
        "tex": tex, "ald": ald, "ast": ast, "ipa": ipa, "unknown": unknown,
        "cats": ",".join(f"{k}={n}" for k, n in sorted(cat_counts.items(), key=lambda kv: -kv[1])),
        "top_ops": ",".join(f"{k}={n}" for k, n in op_counts.most_common(8)),
    }


def decode_sm53_record(rec: bytes, stage: str, lut: list) -> dict:
    """Decode an NVN1 (SM53 Maxwell) BTCDBTCD record into the same 52-column schema."""
    h1 = rec.find(NVN1_GFX_MAGIC)
    if h1 < 0:
        h1 = rec.find(NVN1_CS_MAGIC)
    ci = rec.find(CTL_MAGIC)
    if h1 < 0 or ci < 0 or ci <= h1:
        raise ValueError(f"NVN1 magic not found (h1={h1}, ci={ci})")
    if len(rec) < ci + 0x710:
        raise ValueError(f"NVN1 ctl section too short ({len(rec) - ci} B)")
    code_len = struct.unpack_from("<I", rec, ci + 0x704)[0]
    ctl_regs = struct.unpack_from("<I", rec, ci + 0x70C)[0]
    is_compute = stage.lower() in ("cs", "compute")
    sph_off = h1 + 0x30
    if not is_compute:
        sph = parse_sph_v4(rec[sph_off : sph_off + 0x10])
        sph_type = sph["sph_type"]
        sph_ver = sph["sph_ver"]
        shader_type = sph["shader_type"]
        sph_lmem = sph["lmem_lo"] + sph["lmem_hi"]
        crs_size = sph["crs_size"]
        code_start = h1 + 0x80
    else:
        sph_type = sph_ver = shader_type = sph_lmem = crs_size = 0
        code_start = h1 + 0x30
    code_end = min(ci, h1 + code_len) if code_len > 0 else ci
    inst_len = max(0, code_end - code_start)

    insts = predicated = cbuf_inline = 0
    ldl = stl = ldg = stg = atomg = atoms = suatom = lds = sts = 0
    bra = bar = shfl = vote = warp = 0
    fp16_alu = fp16_cvt = tex = ald = ast = ipa = unknown = 0
    max_r = 0
    op_counts: collections.Counter = collections.Counter()

    off = code_start
    while off + 8 <= code_end:
        rel = (off - code_start) & 31
        word = struct.unpack_from("<Q", rec, off)[0]
        off += 8
        if rel == 0 or word == 0:
            continue
        insts += 1
        pred = (word >> 16) & 0x7
        if pred != 7:
            predicated += 1
        top14 = (word >> 50) & 0x3FFF
        matched = None
        for mask, val, name, emit, props in lut[top14]:
            if (word & mask) == val:
                matched = (name, emit, props)
                break
        if matched is None:
            unknown += 1
            op_counts["UNK"] += 1
            continue
        name, emit, props = matched
        op_counts[f"{name}:{emit}"] += 1
        if "Rd" in props:
            r = word & 0xFF
            if r < 255 and r > max_r:
                max_r = r
        if "Ra" in props:
            r = (word >> 8) & 0xFF
            if r < 255 and r > max_r:
                max_r = r

        nl = name.lower()
        el = emit.lower()
        if nl == "ldl":
            ldl += 1
        elif nl == "stl":
            stl += 1
        elif nl in ("ldg", "ld"):
            ldg += 1
        elif nl in ("stg", "st"):
            stg += 1
        elif nl in ("atom", "atomg", "red"):
            atomg += 1
        elif nl == "atoms":
            atoms += 1
        elif nl == "suatom":
            suatom += 1
        elif nl == "lds":
            lds += 1
        elif nl == "sts":
            sts += 1
        elif nl in ("bra", "brx"):
            bra += 1
        elif nl in ("bar", "membar", "depbar"):
            bar += 1
        elif nl == "shfl":
            shfl += 1
        elif nl == "vote":
            vote += 1
        elif nl.startswith(("hadd2", "hfma2", "hmul2", "hset2", "hsetp2", "hmnmx2")):
            fp16_alu += 1
        elif nl in ("f2f", "i2f", "f2i") and "16" in el:
            fp16_cvt += 1
        elif nl in ("tex", "texs", "tld", "tlds", "tld4", "tld4s", "txq", "txd", "tmms", "tmm", "suld", "sust", "suq"):
            tex += 1
        elif nl == "ald":
            ald += 1
        elif nl == "ast":
            ast += 1
        elif nl == "ipa":
            ipa += 1

    regs = ctl_regs if 1 <= ctl_regs <= 255 else (max_r + 1 if max_r > 0 else 0)
    fp16 = fp16_alu + fp16_cvt
    return {
        "file_bytes": len(rec),
        "inst_len": inst_len,
        "c1_bytes": 0,
        "sm86_regs": regs,
        "max_r": max_r,
        "max_ur": 0,
        "tg": "",
        "sph_type": sph_type,
        "sph_ver": sph_ver,
        "shader_type": shader_type,
        "sph_lmem": sph_lmem,
        "crs_size": crs_size,
        "insts": insts,
        "predicated": predicated,
        "pred_pct": round(100.0 * predicated / insts, 1) if insts else 0.0,
        "cbuf_inline": cbuf_inline,
        "ldl": ldl, "stl": stl, "lmem_ops": ldl + stl,
        "ldg": ldg, "stg": stg,
        "atomg": atomg, "atoms": atoms, "suatom": suatom, "atom_total": atomg + atoms + suatom,
        "lds": lds, "sts": sts, "smem_total": lds + sts,
        "bra": bra, "bar": bar, "shfl": shfl, "vote": vote, "warp": warp,
        "bar_warp": bar + shfl + vote + warp,
        "fp16_alu": fp16_alu, "fp16_cvt": fp16_cvt, "fp16": fp16,
        "fp16_pct": round(100.0 * fp16 / insts, 1) if insts else 0.0,
        "tex": tex, "ald": ald, "ast": ast, "ipa": ipa, "unknown": unknown,
        "cats": "MAXWELL_SM53",
        "top_ops": ",".join(f"{k}={v}" for k, v in op_counts.most_common(8)),
    }


def record_offsets(path: Path) -> list[int]:
    """Return byte offsets of every BTCDBTCD record in a package file, plus EOF."""
    fd = os.open(path, os.O_RDONLY)
    try:
        n = os.fstat(fd).st_size
        if not n:
            return []
        with mmap.mmap(fd, n, access=mmap.ACCESS_READ) as m:
            return [x.start() for x in re.finditer(MARKER, m)] + [n]
    finally:
        os.close(fd)


def read_shader_map(path: Path) -> list[tuple[str, int, str, str, str]]:
    """Read (package, index, stage, key, source) rows from shader_map.tsv."""
    rows = []
    with path.open(encoding="utf-8", errors="replace") as f:
        for line in f:
            if line.startswith("#") or not line.strip() or line.startswith("package\t"):
                continue
            p = line.rstrip("\n").split("\t")
            if len(p) >= 4:
                rows.append((p[0], int(p[1]), p[2], p[3], p[4] if len(p) > 4 else ""))
    return rows


def run_nvdisasm_wrapper(pkg_dir: Path, key: str, lima: str | None) -> int:
    """Delegate a single shader key to dm/tools/nvdisasm_shader.py for full disassembly."""
    repo_root = Path(__file__).resolve().parents[2]
    tool = repo_root / "dm/tools/nvdisasm_shader.py"
    if not tool.is_file():
        sys.exit(f"nvdisasm_shader.py not found at {tool}")
    cmd = [sys.executable, str(tool), str(pkg_dir), key]
    if lima:
        cmd += ["--lima", lima]
    return subprocess.call(cmd)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--shaders", type=Path, help="Testpack shaders dir containing pkg/ and tables/shader_map.tsv")
    ap.add_argument("--pkg-dir", type=Path, help="Override pkg/ directory (defaults to --shaders/pkg)")
    ap.add_argument("--shader-map", type=Path, help="Override shader_map.tsv (defaults to --shaders/tables/shader_map.tsv)")
    ap.add_argument("--ryujinx", type=Path, default=Path(os.environ["RYUJINX_DIR"]) if "RYUJINX_DIR" in os.environ else None,
                    help="Path to dm/third_party/ryujinx (or set RYUJINX_DIR)")
    ap.add_argument("--arch", choices=("auto", "sm86", "sm53"), default="auto",
                    help="Instruction architecture (default: auto-detect per record)")
    ap.add_argument("--keys", type=Path, help="Optional file of shader keys (one per line) to decode")
    ap.add_argument("--limit", type=int, default=0, help="Decode at most N rows (smoke test)")
    ap.add_argument("--out", type=Path, help="Output TSV path")
    ap.add_argument("--nvdisasm-key", help="Disassemble one key via dm/tools/nvdisasm_shader.py and exit")
    ap.add_argument("--lima", default=os.environ.get("NVDISASM_LIMA"), help="Lima VM name for --nvdisasm-key")
    a = ap.parse_args(argv)

    pkg_dir = a.pkg_dir or (a.shaders / "pkg" if a.shaders else None)
    if a.nvdisasm_key:
        if not pkg_dir:
            ap.error("--nvdisasm-key requires --shaders or --pkg-dir")
        return run_nvdisasm_wrapper(pkg_dir, a.nvdisasm_key, a.lima)

    shader_map = a.shader_map or (a.shaders / "tables/shader_map.tsv" if a.shaders else None)
    if not pkg_dir or not shader_map or not a.out:
        ap.error("--out and (--shaders or both --pkg-dir and --shader-map) are required")
    if not a.ryujinx:
        ap.error("--ryujinx (or RYUJINX_DIR) is required")

    rows = read_shader_map(shader_map)
    if a.keys:
        want = {line.strip().lower() for line in a.keys.open(encoding="utf-8") if line.strip() and not line.startswith("#")}
        rows = [r for r in rows if r[3].lower() in want]
    if a.limit:
        rows = rows[: a.limit]

    exact = alu = lut = None
    offs_cache: dict[str, list[int]] = {}
    fh_cache: dict[str, object] = {}
    n_ok = n_err = 0
    t0 = time.time()
    a.out.parent.mkdir(parents=True, exist_ok=True)
    tmp = a.out.with_suffix(a.out.suffix + ".part")
    try:
        with tmp.open("w", encoding="utf-8") as out:
            out.write("\t".join(HEADER_COLS) + "\n")
            for pkg, idx, stage, key, source in rows:
                status, err, r = "ok", "", {}
                try:
                    pp = pkg_dir / pkg
                    if pkg not in offs_cache:
                        offs_cache[pkg] = record_offsets(pp)
                        fh_cache[pkg] = pp.open("rb")
                    offs = offs_cache[pkg]
                    if idx + 1 >= len(offs):
                        raise IndexError(f"index {idx} >= {len(offs) - 1} records")
                    fh = fh_cache[pkg]
                    fh.seek(offs[idx])
                    rec = fh.read(offs[idx + 1] - offs[idx])
                    arch = a.arch.upper() if a.arch != "auto" else detect_arch(rec)
                    if arch == "SM86":
                        if exact is None:
                            exact, alu = load_ampere_tables(a.ryujinx)
                        r = decode_sm86_record(rec, stage, exact, alu)
                    else:
                        if lut is None:
                            lut = load_maxwell_table(a.ryujinx)
                        r = decode_sm53_record(rec, stage, lut)
                    if r.get("unknown"):
                        status = "unknown_ops"
                    n_ok += 1
                except Exception as e:
                    status = "error"
                    err = f"{type(e).__name__}: {e}"[:200].replace("\t", " ")
                    n_err += 1
                out.write(
                    "\t".join([key, pkg, str(idx), stage, source, status, err]
                              + [str(r.get(c, "")) if r else "" for c in METRIC_COLS])
                    + "\n"
                )
    finally:
        for fh in fh_cache.values():
            fh.close()
    os.replace(tmp, a.out)
    dt = time.time() - t0
    rate = len(rows) / dt if dt > 0 else 0.0
    print(f"decode_sass: {len(rows)} rows, ok={n_ok}, err={n_err}, {dt:.1f}s ({rate:.0f}/s) -> {a.out}")
    return 0 if n_ok else 1


if __name__ == "__main__":
    sys.exit(main())
