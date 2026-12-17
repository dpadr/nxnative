#!/usr/bin/env python3
"""Decode Switch 1 NVN (Maxwell SM53) shaders from guest packages to a TSV.

Produces the same TSV schema as the SM86 decoder (compatible with compare_5way.py)
using Ryujinx's Maxwell InstTable.cs (64-bit SASS in 32-byte bundles: 1 sched word + 3 insts).
Column `sm86_regs` holds the NVN1 control-section register count (Maxwell SM53).
"""
from __future__ import annotations

import argparse
import collections
import mmap
from pathlib import Path
import re
import struct

COLS = [
    "key", "package", "index", "stage", "source", "status", "error",
    "file_bytes", "inst_len", "c1_bytes", "sm86_regs", "max_r", "max_ur", "tg",
    "sph_type", "sph_ver", "shader_type", "sph_lmem", "crs_size",
    "insts", "predicated", "pred_pct", "cbuf_inline",
    "ldl", "stl", "lmem_ops", "ldg", "stg", "atomg", "atoms", "suatom", "atom_total",
    "lds", "sts", "smem_total", "bra", "bar", "shfl", "vote", "warp", "bar_warp",
    "fp16_alu", "fp16_cvt", "fp16", "fp16_pct", "tex", "ald", "ast", "ipa", "unknown",
    "cats", "top_ops",
]


def load_maxwell_table(inst_table_path: Path):
    """Parse Ryujinx Maxwell InstTable.cs into a 14-bit top-prefix lookup table."""
    pat_re = re.compile(r'Add\("([01x]{64})",\s*InstName\.(\w+),\s*InstEmit\.(\w+),\s*([^)]+)\)')
    entries = []
    with inst_table_path.open() as f:
        for line in f:
            m = pat_re.search(line)
            if not m:
                continue
            bits, name, emit, props = m.group(1), m.group(2), m.group(3), m.group(4)
            mask = 0
            val = 0
            xcount = 0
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
    lut = [[] for _ in range(1 << 14)]
    for xcount, mask, val, name, emit, props in entries:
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


def decode_nvn1_record(rec: bytes, stage: str, lut) -> dict:
    h1 = rec.find(struct.pack("<I", 0x12345678))
    if h1 < 0:
        h1 = rec.find(struct.pack("<I", 0x12345679))
    ci = rec.find(struct.pack("<I", 0x98761234))
    if h1 < 0 or ci < 0 or ci <= h1:
        raise ValueError(f"NVN1 magic not found (h1={h1}, ci={ci})")
    code_len = struct.unpack_from("<I", rec, ci + 0x704)[0]
    ctl_regs = struct.unpack_from("<I", rec, ci + 0x70C)[0]
    is_compute = stage == "compute"
    sph_off = h1 + 0x30
    if not is_compute:
        sw = struct.unpack_from("<20I", rec, sph_off)
        sph_type = sw[0] & 0x1F
        sph_ver = (sw[0] >> 5) & 0x1F
        shader_type = (sw[0] >> 10) & 0xF
        sph_lmem = (sw[1] & 0xFFFFFF) + (sw[2] & 0xFFFFFF)
        crs_size = sw[3] & 0xFFFFFF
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

    # Maxwell SASS: 32-byte bundles = [sched u64, inst0 u64, inst1 u64, inst2 u64]
    off = code_start
    while off + 8 <= code_end:
        rel = (off - code_start) & 31
        word = struct.unpack_from("<Q", rec, off)[0]
        off += 8
        if rel == 0:
            continue
        if word == 0:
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
    lmem_ops = ldl + stl
    atom_total = atomg + atoms + suatom
    smem_total = lds + sts
    bar_warp = bar + shfl + vote + warp
    fp16 = fp16_alu + fp16_cvt
    pred_pct = round(100.0 * predicated / insts, 1) if insts else 0.0
    fp16_pct = round(100.0 * fp16 / insts, 1) if insts else 0.0
    top_ops = ",".join(f"{k}={v}" for k, v in op_counts.most_common(8))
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
        "pred_pct": pred_pct,
        "cbuf_inline": cbuf_inline,
        "ldl": ldl, "stl": stl, "lmem_ops": lmem_ops,
        "ldg": ldg, "stg": stg,
        "atomg": atomg, "atoms": atoms, "suatom": suatom, "atom_total": atom_total,
        "lds": lds, "sts": sts, "smem_total": smem_total,
        "bra": bra, "bar": bar, "shfl": shfl, "vote": vote, "warp": warp, "bar_warp": bar_warp,
        "fp16_alu": fp16_alu, "fp16_cvt": fp16_cvt, "fp16": fp16, "fp16_pct": fp16_pct,
        "tex": tex, "ald": ald, "ast": ast, "ipa": ipa, "unknown": unknown,
        "cats": "MAXWELL_SM53",
        "top_ops": top_ops,
    }


def main() -> None:
    ap = argparse.ArgumentParser(description="Offline Switch 1 NVN1 (Maxwell SM53) shader decoder -> SM86-compatible TSV")
    ap.add_argument("--keys", type=Path, required=True, help="File with one shader key per line")
    ap.add_argument("--shader-map", type=Path, required=True, help="Game profile shader_map.tsv")
    ap.add_argument("--pkg-dir", type=Path, required=True, help="Directory containing guest shader package files")
    ap.add_argument("--inst-table", type=Path, required=True, help="Path to Ryujinx Decoders/InstTable.cs")
    ap.add_argument("--out", type=Path, required=True, help="Output TSV path")
    args = ap.parse_args()

    lut = load_maxwell_table(args.inst_table)
    want = {line.strip().lower() for line in args.keys.open() if line.strip()}
    by_pkg: dict[str, list[tuple[int, str, str, str]]] = collections.defaultdict(list)
    with args.shader_map.open() as f:
        for line in f:
            if line.startswith("#") or not line.strip():
                continue
            p = line.rstrip("\n").split("\t")
            if len(p) < 4 or p[0] == "package":
                continue
            k = p[3].lower()
            if k in want:
                by_pkg[p[0]].append((int(p[1]), k, p[2], p[4] if len(p) > 4 else ""))

    rows = []
    ok = err = 0
    for pkg, items in sorted(by_pkg.items()):
        items.sort(key=lambda x: x[0])
        need_idx = {idx: (k, stage, src) for idx, k, stage, src in items}
        max_idx = max(need_idx)
        pkg_path = args.pkg_dir / pkg
        with pkg_path.open("rb") as f:
            mm = mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ)
            pos = mm.find(b"BTCDBTCD", 0)
            idx = 0
            while pos >= 0 and idx <= max_idx:
                nxt = mm.find(b"BTCDBTCD", pos + 8)
                end = nxt if nxt >= 0 else len(mm)
                if idx in need_idx:
                    k, stage, src = need_idx[idx]
                    rec = mm[pos:end]
                    try:
                        m = decode_nvn1_record(rec, stage, lut)
                        m.update({
                            "key": k, "package": pkg, "index": idx, "stage": stage, "source": src,
                            "status": "ok" if m["unknown"] == 0 else "unknown_ops", "error": "",
                        })
                        rows.append(m)
                        ok += 1
                    except Exception as e:
                        rows.append({
                            "key": k, "package": pkg, "index": idx, "stage": stage, "source": src,
                            "status": "error", "error": str(e),
                        })
                        err += 1
                pos = nxt
                idx += 1
            mm.close()

    rows.sort(key=lambda r: r["key"])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("w") as f:
        f.write("\t".join(COLS) + "\n")
        for r in rows:
            f.write("\t".join(str(r.get(c, "")) for c in COLS) + "\n")

    print(f"Wrote {args.out}: {len(rows)}/{len(want)} keys (ok={ok}, err={err})")
    for r in rows[:5]:
        print(
            f"  {r['key']} {r['stage']} regs={r.get('sm86_regs')} max_r={r.get('max_r')} "
            f"insts={r.get('insts')} lmem={r.get('sph_lmem')} unk={r.get('unknown')} "
            f"top={r.get('top_ops', '')[:60]}"
        )


if __name__ == "__main__":
    main()
