#!/usr/bin/env python3
"""Cross-game texture format & render-target format census from fsbench scene.json captures and DM_NVN_PASSDUMP logs."""
import argparse
import collections
import glob
import json
import os
import re

MTL_FMT = {
    1: "A8Unorm",
    10: "R8Unorm",
    11: "R8Unorm_sRGB",
    12: "R8Snorm",
    13: "R8Uint",
    14: "R8Sint",
    20: "R16Unorm",
    22: "R16Snorm",
    23: "R16Uint",
    24: "R16Sint",
    25: "R16Float",
    30: "RG8Unorm",
    31: "RG8Unorm_sRGB",
    32: "RG8Snorm",
    33: "RG8Uint",
    34: "RG8Sint",
    40: "B5G6R5Unorm",
    41: "A1BGR5Unorm",
    42: "ABGR4Unorm",
    43: "BGR5A1Unorm",
    53: "R32Uint",
    54: "R32Sint",
    55: "R32Float",
    60: "RG16Unorm",
    62: "RG16Snorm",
    63: "RG16Uint",
    64: "RG16Sint",
    65: "RG16Float",
    70: "RGBA8Unorm",
    71: "RGBA8Unorm_sRGB",
    72: "RGBA8Snorm",
    73: "RGBA8Uint",
    74: "RGBA8Sint",
    80: "BGRA8Unorm",
    81: "BGRA8Unorm_sRGB",
    90: "RGB10A2Unorm",
    91: "RGB10A2Uint",
    92: "RG11B10Float",
    93: "RGB9E5Float",
    103: "RG32Uint",
    104: "RG32Sint",
    105: "RG32Float",
    110: "RGBA16Unorm",
    112: "RGBA16Snorm",
    113: "RGBA16Uint",
    114: "RGBA16Sint",
    115: "RGBA16Float",
    123: "RGBA32Uint",
    124: "RGBA32Sint",
    125: "RGBA32Float",
    130: "BC1_RGBA",
    131: "BC1_RGBA_sRGB",
    132: "BC2_RGBA",
    133: "BC2_RGBA_sRGB",
    134: "BC3_RGBA",
    135: "BC3_RGBA_sRGB",
    140: "BC4_RUnorm",
    141: "BC4_RSnorm",
    142: "BC5_RGUnorm",
    143: "BC5_RGSnorm",
    150: "BC6H_RGBFloat",
    151: "BC6H_RGBUfloat",
    152: "BC7_RGBAUnorm",
    153: "BC7_RGBAUnorm_sRGB",
    186: "ASTC_4x4_sRGB",
    187: "ASTC_5x4_sRGB",
    188: "ASTC_5x5_sRGB",
    189: "ASTC_6x5_sRGB",
    190: "ASTC_6x6_sRGB",
    192: "ASTC_8x5_sRGB",
    193: "ASTC_8x6_sRGB",
    194: "ASTC_8x8_sRGB",
    204: "ASTC_4x4_LDR",
    205: "ASTC_5x4_LDR",
    206: "ASTC_5x5_LDR",
    207: "ASTC_6x5_LDR",
    208: "ASTC_6x6_LDR",
    210: "ASTC_8x5_LDR",
    211: "ASTC_8x6_LDR",
    212: "ASTC_8x8_LDR",
    250: "Depth16Unorm",
    252: "Depth32Float",
    253: "Stencil8",
    260: "Depth32Float_Stencil8",
}

def fmt_name(fid):
    return MTL_FMT.get(fid, f"MTLPixelFormat({fid})")

def category(fid):
    if fid in (55, 105, 125):
        return "32-bit float (R32F/RG32F/RGBA32F)"
    if fid in (252, 260):
        return "Depth32F"
    if fid in (186, 187, 188, 189, 190, 192, 193, 194, 204, 205, 206, 207, 208, 210, 211, 212):
        return "ASTC"
    if fid in (130, 131, 132, 133, 134, 135, 140, 141, 142, 143, 150, 151, 152, 153):
        return "BC*"
    if fid in (90, 91, 92, 93):
        return "10/11-bit (RGB10A2/RG11B10F/RGB9E5)"
    if fid in (20, 22, 25, 60, 62, 65, 110, 112, 115):
        return "16-bit (R16/RG16/RGBA16)"
    if fid in (1, 10, 11, 12, 30, 31, 32, 70, 71, 72, 80, 81):
        return "8-bit (R8/RG8/RGBA8/BGRA8)"
    if fid in (13, 14, 23, 24, 33, 34, 53, 54, 63, 64, 73, 74, 103, 104, 113, 114, 123, 124):
        return "Integer (Uint/Sint)"
    return "Other"

def analyze_scene_groups(groups, combine_prefix=None):
    comb_seen_keys = set()
    comb_tex_fmt = collections.Counter()
    comb_tex_cat = collections.Counter()
    comb_rt_fmt = collections.Counter()
    comb_f32_examples = []

    if groups:
        print("=== Per-Directory Summary ===")
    for label, pattern in groups:
        files = sorted(glob.glob(pattern))
        seen_keys = set()
        tex_fmt = collections.Counter()
        tex_cat = collections.Counter()
        rt_fmt = collections.Counter()
        f32_ex = []
        n_frag = 0
        for fp in files:
            try:
                with open(fp) as fh:
                    d = json.load(fh)
            except Exception:
                continue
            key = d.get("key") or os.path.basename(os.path.dirname(fp))
            if key in seen_keys:
                continue
            seen_keys.add(key)
            is_frag = d.get("kind") not in ("compute", "vertex")
            if is_frag:
                n_frag += 1
            colors = d.get("color") or []
            for cf in colors:
                if isinstance(cf, int):
                    rt_fmt[cf] += 1
                    if combine_prefix and label.startswith(combine_prefix) and key not in comb_seen_keys:
                        comb_rt_fmt[cf] += 1
            for a in d.get("args") or []:
                if a.get("kind") in ("tex", "texture") and isinstance(a.get("fmt"), int):
                    fid = a["fmt"]
                    tex_fmt[fid] += 1
                    tex_cat[category(fid)] += 1
                    if fid in (55, 105, 125, 252, 260) and len(f32_ex) < 5:
                        f32_ex.append(f"{fmt_name(fid)} {a.get('w')}x{a.get('h')}x{a.get('d')} {a.get('type')} mips={a.get('mips')} ({key[:10]})")
                    if combine_prefix and label.startswith(combine_prefix) and key not in comb_seen_keys:
                        comb_tex_fmt[fid] += 1
                        comb_tex_cat[category(fid)] += 1
                        if fid in (55, 105, 125, 252, 260) and len(comb_f32_examples) < 25:
                            comb_f32_examples.append(f"{fmt_name(fid)} {a.get('w')}x{a.get('h')}x{a.get('d')} {a.get('type')} mips={a.get('mips')} ({key[:10]})")
            if combine_prefix and label.startswith(combine_prefix):
                comb_seen_keys.add(key)
        tot = sum(tex_fmt.values())
        if not files:
            continue
        print(f"\n[{label}] files={len(files)} uniq_keys={len(seen_keys)} frag={n_frag} sampled_tex={tot}")
        if tot:
            for cat, cnt in tex_cat.most_common():
                print(f"  cat {cat:36s}: {cnt:4d} ({100.0*cnt/tot:5.1f}%)")
        if rt_fmt:
            rtot = sum(rt_fmt.values())
            top_rt = ", ".join(f"{fmt_name(k)}:{v} ({100.0*v/rtot:.1f}%)" for k, v in rt_fmt.most_common(6))
            print(f"  RTs ({rtot}): {top_rt}")
        if f32_ex:
            print(f"  32F/D32F ex: {f32_ex[:3]}")

    if combine_prefix and comb_seen_keys:
        print(f"\n=== {combine_prefix} Combined (deduplicated by shader key) ===")
        tot = sum(comb_tex_fmt.values())
        print(f"Unique shaders: {len(comb_seen_keys)}, Total sampled textures: {tot}")
        if tot:
            for cat, cnt in comb_tex_cat.most_common():
                print(f"  {cat:36s}: {cnt:4d} ({100.0*cnt/tot:5.1f}%)")
            print("\nTop 15 sampled texture formats:")
            for fid, cnt in comb_tex_fmt.most_common(15):
                print(f"  {fmt_name(fid):24s} ({fid:3d}): {cnt:4d} ({100.0*cnt/tot:5.1f}%)")
        rtot = sum(comb_rt_fmt.values())
        if rtot:
            print(f"\nColor render-target formats ({rtot} attachments):")
            for fid, cnt in comb_rt_fmt.most_common(15):
                print(f"  {fmt_name(fid):24s} ({fid:3d}): {cnt:4d} ({100.0*cnt/rtot:5.1f}%)")
        if comb_f32_examples:
            print("\nSample 32-bit float / D32F textures:")
            for ex in comb_f32_examples[:15]:
                print(" ", ex)


# --- Live DM_NVN_PASSDUMP log parser ---
TARGET_NAME = {1: "1d", 2: "2d", 3: "2da", 5: "cube", 6: "cubea", 7: "3d", 9: "tbuf"}

RE_PASS_C = re.compile(r"^\[pass\] F(\d+) P (\d+) c(\d+) .*fmt=(\d+) (\d+)x(\d+)")
RE_KEY = re.compile(r"^\[pass\] F(\d+) K (\d+) st([15]) key=([0-9a-f]+)")
RE_TEX = re.compile(
    r"^\[pass\] F(\d+) B (\d+) st([15]) tex reg(\d+) .*fmt=(\d+) (\d+)x(\d+)x(\d+) "
    r"view_lv=(\d+)\+(\d+) .*array=(\d+) target=(\d+)"
)
RE_DRAW = re.compile(r"^\[pass\] F(\d+) d (\d+) .*fs=([0-9a-f]+)")
RE_DISP = re.compile(r"^\[pass\] F(\d+) [Xg] (\d+) dispatch ([0-9a-f]+)")


def analyze_passdump(label, log_path, frame):
    if not os.path.exists(log_path):
        print(f"\n[{label}] MISSING {log_path}")
        return
    prefix = f"[pass] F{frame} "
    # pass_id -> dict(c_idx -> fmt)
    pass_rts = collections.defaultdict(dict)
    # (pass_id, stage) -> current key, current reg->tex tuple
    cur_key = {}
    cur_tex = collections.defaultdict(dict)

    # Deduplicated by (stage, key): first draw/dispatch snapshot
    seen_shaders = set()
    uniq_tex_fmt = collections.Counter()
    uniq_tex_cat = collections.Counter()
    uniq_tex_fmt_notbuf = collections.Counter()
    uniq_tex_cat_notbuf = collections.Counter()
    uniq_rt_fmt = collections.Counter()
    uniq_f32_ex = []
    n_fs = 0
    n_cs = 0
    n_tbuf = 0
    seen_rt_passes = set()
    all_pass_rt_fmt = collections.Counter()

    with open(log_path, errors="replace") as f:
        for line in f:
            if not line.startswith(prefix):
                continue
            m = RE_PASS_C.match(line)
            if m:
                pid, cidx, fid = int(m[2]), int(m[3]), int(m[4])
                pass_rts[pid][cidx] = fid
                continue
            m = RE_KEY.match(line)
            if m:
                pid, st, key = int(m[2]), int(m[3]), m[4]
                cur_key[(pid, st)] = key
                cur_tex[(pid, st)] = {}
                continue
            m = RE_TEX.match(line)
            if m:
                pid, st, reg, fid = int(m[2]), int(m[3]), int(m[4]), int(m[5])
                w, h, d = int(m[6]), int(m[7]), max(int(m[8]), int(m[11]))
                mips, tgt = int(m[10]), int(m[12])
                cur_tex[(pid, st)][reg] = (fid, w, h, d, mips, tgt)
                continue
            m = RE_DRAW.match(line)
            if m:
                pid, key = int(m[2]), m[3]
                if pid not in seen_rt_passes and pid in pass_rts:
                    seen_rt_passes.add(pid)
                    for fid in pass_rts[pid].values():
                        all_pass_rt_fmt[fid] += 1
                sk = ("fs", key)
                if sk not in seen_shaders:
                    seen_shaders.add(sk)
                    n_fs += 1
                    for fid in pass_rts.get(pid, {}).values():
                        uniq_rt_fmt[fid] += 1
                    for reg, (fid, w, h, d, mips, tgt) in cur_tex.get((pid, 1), {}).items():
                        uniq_tex_fmt[fid] += 1
                        uniq_tex_cat[category(fid)] += 1
                        if tgt == 9:
                            n_tbuf += 1
                        else:
                            uniq_tex_fmt_notbuf[fid] += 1
                            uniq_tex_cat_notbuf[category(fid)] += 1
                        if fid in (55, 105, 125, 252, 260) and len(uniq_f32_ex) < 12:
                            tname = TARGET_NAME.get(tgt, str(tgt))
                            uniq_f32_ex.append(f"fs {fmt_name(fid)} {w}x{h}x{d} {tname} mips={mips} ({key[:10]})")
                continue
            m = RE_DISP.match(line)
            if m:
                pid, key = int(m[2]), m[3]
                sk = ("cs", key)
                if sk not in seen_shaders:
                    seen_shaders.add(sk)
                    n_cs += 1
                    for reg, (fid, w, h, d, mips, tgt) in cur_tex.get((pid, 5), {}).items():
                        uniq_tex_fmt[fid] += 1
                        uniq_tex_cat[category(fid)] += 1
                        if tgt == 9:
                            n_tbuf += 1
                        else:
                            uniq_tex_fmt_notbuf[fid] += 1
                            uniq_tex_cat_notbuf[category(fid)] += 1
                        if fid in (55, 105, 125, 252, 260) and len(uniq_f32_ex) < 12:
                            tname = TARGET_NAME.get(tgt, str(tgt))
                            uniq_f32_ex.append(f"cs {fmt_name(fid)} {w}x{h}x{d} {tname} mips={mips} ({key[:10]})")
                continue

    tot = sum(uniq_tex_fmt.values())
    tot_nb = sum(uniq_tex_fmt_notbuf.values())
    print(f"\n=== [{label}] (deduplicated by unique shader key) ===")
    print(f"Unique shaders: {len(seen_shaders)} (fs={n_fs}, cs={n_cs}), Sampled textures: {tot} (non-tbuf={tot_nb}, tbuf={n_tbuf}), Color passes: {len(seen_rt_passes)}")
    if tot:
        print("Categories (all sampled textures):")
        for cat, cnt in uniq_tex_cat.most_common():
            print(f"  {cat:36s}: {cnt:4d} ({100.0*cnt/tot:5.1f}%)")
        if n_tbuf and tot_nb:
            print("Categories (excluding target=9 texture buffers):")
            for cat, cnt in uniq_tex_cat_notbuf.most_common():
                print(f"  {cat:36s}: {cnt:4d} ({100.0*cnt/tot_nb:5.1f}%)")
        print("Top 15 sampled texture formats:")
        for fid, cnt in uniq_tex_fmt.most_common(15):
            print(f"  {fmt_name(fid):24s} ({fid:3d}): {cnt:4d} ({100.0*cnt/tot:5.1f}%)")
    rtot = sum(uniq_rt_fmt.values())
    if rtot:
        print(f"Color RT attachments (per unique FS, n={rtot}):")
        for fid, cnt in uniq_rt_fmt.most_common(12):
            print(f"  {fmt_name(fid):24s} ({fid:3d}): {cnt:4d} ({100.0*cnt/rtot:5.1f}%)")
    ptot = sum(all_pass_rt_fmt.values())
    if ptot:
        print(f"Color RT attachments (per render pass, n={ptot} across {len(seen_rt_passes)} passes):")
        for fid, cnt in all_pass_rt_fmt.most_common(12):
            print(f"  {fmt_name(fid):24s} ({fid:3d}): {cnt:4d} ({100.0*cnt/ptot:5.1f}%)")
    if uniq_f32_ex:
        print("Sample 32-bit float / D32F textures:")
        for ex in uniq_f32_ex[:10]:
            print(" ", ex)


def main():
    ap = argparse.ArgumentParser(
        description="Texture & render-target format census from fsbench scene.json globs and/or DM_NVN_PASSDUMP logs."
    )
    ap.add_argument(
        "--scene-glob",
        action="append",
        default=[],
        metavar="LABEL=GLOB",
        help="Repeatable: label and glob pattern for scene.json files",
    )
    ap.add_argument(
        "--combine-prefix",
        default=None,
        help="Optional label prefix to combine and deduplicate across scene groups",
    )
    ap.add_argument(
        "--passdump",
        action="append",
        default=[],
        metavar="LABEL=LOG_PATH:FRAME",
        help="Repeatable: label, passdump game.log path, and frame number",
    )
    args = ap.parse_args()
    if not args.scene_glob and not args.passdump:
        ap.error("Provide at least one --scene-glob or --passdump input.")

    groups = []
    for item in args.scene_glob:
        if "=" not in item:
            ap.error(f"--scene-glob must be LABEL=GLOB, got: {item}")
        lbl, pat = item.split("=", 1)
        groups.append((lbl, pat))
    if groups:
        analyze_scene_groups(groups, combine_prefix=args.combine_prefix)

    for item in args.passdump:
        if "=" not in item or ":" not in item.split("=", 1)[1]:
            ap.error(f"--passdump must be LABEL=LOG_PATH:FRAME, got: {item}")
        lbl, rest = item.split("=", 1)
        lp, fr_s = rest.rsplit(":", 1)
        analyze_passdump(lbl, lp, int(fr_s))


if __name__ == "__main__":
    main()
