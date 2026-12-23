#!/usr/bin/env python3
"""Cross-game Memory Census miner & DM_CTL restop / memory-pressure parser.

Mines static game.tsv profiles, LIBRARY.md, and existing or Pass 2 captured
game.log / frames.tsv files across OoT work dirs, /Volumes/2TB/nxnative-external,
and any --extra-dir capture directories (prioritized).

Supports:
  - Cross-game Markdown report (--out <md>) and machine-readable JSON (--json <json>)
  - Full DM_CTL restop / memory pressure census parsing:
      * Residency set totals (textures, heaps, shared/private buffers, rec. working set)
      * Textures by Metal pixel format (decoded via Xcode MTLPixelFormat enum names)
      * Multi-texture storage aliasing (storage addresses with several Metal textures)
      * Small-object fragmentation (residency objects of 64 KB or less)
      * Resident memory pool breakdown (direct vs gmem_map-only vs non-resident + reasons)
      * Double-held vs single-stored textures & host extras
      * Top 5 largest resident objects per game
  - Single-log ad-hoc inspection mode (--log <game.log> [--frames <frames.tsv>])
"""

from __future__ import annotations

import argparse
import json
import os
import re
import statistics
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

DEFAULT_REPO = Path(os.environ.get("NXNATIVE_REPO", "/Users/d/GitHub/nxnative"))
DEFAULT_EXT = Path(os.environ.get("NXNATIVE_EXT", "/Volumes/2TB/nxnative-external"))
DEFAULT_OOT_WORK = Path(os.environ.get("OOT_WORK_DIR", "/Users/d/Games/OOT/0400486024DEC000-work"))
SCRIPT_DIR = Path(__file__).resolve().parent
DEFAULT_OUT_MD = SCRIPT_DIR / "reports" / "memory_census_pass1.md"

# Exact MTLPixelFormat enum values from macOS SDK Metal.framework/Headers/MTLPixelFormat.h
MTL_PIXEL_FORMATS: dict[int, str] = {
    0: "Invalid", 1: "A8Unorm", 10: "R8Unorm", 11: "R8Unorm_sRGB", 12: "R8Snorm", 13: "R8Uint",
    14: "R8Sint", 20: "R16Unorm", 22: "R16Snorm", 23: "R16Uint", 24: "R16Sint", 25: "R16Float",
    30: "RG8Unorm", 31: "RG8Unorm_sRGB", 32: "RG8Snorm", 33: "RG8Uint", 34: "RG8Sint", 40: "B5G6R5Unorm",
    41: "A1BGR5Unorm", 42: "ABGR4Unorm", 43: "BGR5A1Unorm", 45: "RGB8Unorm", 46: "RGB8Snorm", 47: "RGB8Uint",
    48: "RGB8Sint", 53: "R32Uint", 54: "R32Sint", 55: "R32Float", 60: "RG16Unorm", 62: "RG16Snorm",
    63: "RG16Uint", 64: "RG16Sint", 65: "RG16Float", 70: "RGBA8Unorm", 71: "RGBA8Unorm_sRGB", 72: "RGBA8Snorm",
    73: "RGBA8Uint", 74: "RGBA8Sint", 80: "BGRA8Unorm", 81: "BGRA8Unorm_sRGB", 90: "RGB10A2Unorm", 91: "RGB10A2Uint",
    92: "RG11B10Float", 93: "RGB9E5Float", 94: "BGR10A2Unorm", 95: "RGB16Unorm", 96: "RGB16Snorm", 97: "RGB16Uint",
    98: "RGB16Sint", 99: "RGB16Float", 103: "RG32Uint", 104: "RG32Sint", 105: "RG32Float", 110: "RGBA16Unorm",
    112: "RGBA16Snorm", 113: "RGBA16Uint", 114: "RGBA16Sint", 115: "RGBA16Float", 120: "RGB32Uint", 121: "RGB32Sint",
    122: "RGB32Float", 123: "RGBA32Uint", 124: "RGBA32Sint", 125: "RGBA32Float", 130: "BC1_RGBA", 131: "BC1_RGBA_sRGB",
    132: "BC2_RGBA", 133: "BC2_RGBA_sRGB", 134: "BC3_RGBA", 135: "BC3_RGBA_sRGB", 140: "BC4_RUnorm", 141: "BC4_RSnorm",
    142: "BC5_RGUnorm", 143: "BC5_RGSnorm", 150: "BC6H_RGBFloat", 151: "BC6H_RGBUfloat", 152: "BC7_RGBAUnorm", 153: "BC7_RGBAUnorm_sRGB",
    170: "EAC_R11Unorm", 172: "EAC_R11Snorm", 174: "EAC_RG11Unorm", 176: "EAC_RG11Snorm", 178: "EAC_RGBA8", 179: "EAC_RGBA8_sRGB",
    180: "ETC2_RGB8", 181: "ETC2_RGB8_sRGB", 182: "ETC2_RGB8A1", 183: "ETC2_RGB8A1_sRGB", 186: "ASTC_4x4_sRGB", 187: "ASTC_5x4_sRGB",
    188: "ASTC_5x5_sRGB", 189: "ASTC_6x5_sRGB", 190: "ASTC_6x6_sRGB", 192: "ASTC_8x5_sRGB", 193: "ASTC_8x6_sRGB", 194: "ASTC_8x8_sRGB",
    195: "ASTC_10x5_sRGB", 196: "ASTC_10x6_sRGB", 197: "ASTC_10x8_sRGB", 198: "ASTC_10x10_sRGB", 199: "ASTC_12x10_sRGB", 200: "ASTC_12x12_sRGB",
    204: "ASTC_4x4_LDR", 205: "ASTC_5x4_LDR", 206: "ASTC_5x5_LDR", 207: "ASTC_6x5_LDR", 208: "ASTC_6x6_LDR", 210: "ASTC_8x5_LDR",
    211: "ASTC_8x6_LDR", 212: "ASTC_8x8_LDR", 213: "ASTC_10x5_LDR", 214: "ASTC_10x6_LDR", 215: "ASTC_10x8_LDR", 216: "ASTC_10x10_LDR",
    217: "ASTC_12x10_LDR", 218: "ASTC_12x12_LDR", 222: "ASTC_4x4_HDR", 223: "ASTC_5x4_HDR", 224: "ASTC_5x5_HDR", 225: "ASTC_6x5_HDR",
    226: "ASTC_6x6_HDR", 228: "ASTC_8x5_HDR", 229: "ASTC_8x6_HDR", 230: "ASTC_8x8_HDR", 231: "ASTC_10x5_HDR", 232: "ASTC_10x6_HDR",
    233: "ASTC_10x8_HDR", 234: "ASTC_10x10_HDR", 235: "ASTC_12x10_HDR", 236: "ASTC_12x12_HDR", 240: "GBGR422", 241: "BGRG422",
    250: "Depth16Unorm", 252: "Depth32Float", 253: "Stencil8", 255: "Depth24Unorm_Stencil8",
    260: "Depth32Float_Stencil8", 261: "X32_Stencil8", 262: "X24_Stencil8", 263: "Unspecialized",
    552: "BGRA10_XR", 553: "BGRA10_XR_sRGB", 554: "BGR10_XR", 555: "BGR10_XR_sRGB",
}


def decode_mtl_format(fmt_id: int) -> str:
    return MTL_PIXEL_FORMATS.get(fmt_id, f"fmt_{fmt_id}")


# Target games (order: Switch 2 first, then heavy Switch 1)
TARGET_GAMES = [
    # Switch 2
    ("0400486024DEC000", "OoT", 2, ["oot", "0400486024dec000", "castle_town", "p12-oot", "t219-ab-oot", "t410-ab-oot", "t182-", "t075-"]),
    ("0400C76024710000", "PRAGMATA", 2, ["pragmata", "prag", "0400c76024710000"]),
    ("0400DDB020648000", "Cyberpunk 2077", 2, ["cyberpunk", "cp2077", "0400ddb020648000"]),
    ("040074A01BF12000", "Donkey Kong Bananza", 2, ["dkb", "dk-", "dk_", "040074a01bf12000", "bananza"]),
    ("0400380020056000", "Splatoon Raiders", 2, ["sr-", "sr_", "/sr/", "sr rom", "splatoon", "0400380020056000", "ab-sr-"]),
    ("0400C3F00006E000", "Mario Kart World", 2, ["mkw", "0400c3f00006e000", "mariokart"]),
    ("040077201BE50000", "Kirby Air Riders", 2, ["kirby", "kar", "040077201be50000"]),
    ("040032B023CA4000", "Orbitals", 2, ["orbitals", "040032b023ca4000"]),
    ("0400FF500E34A001", "XCDE S2", 2, ["xcde", "0400ff500e34a001"]),
    ("040000B0196AA000", "Red Dead Redemption", 2, ["rdr", "red dead", "040000b0196aa000"]),
    ("04007EF01F8AE000", "FE Fortune's Weave", 2, ["fe-fw", "fe fortunes", "04007ef01f8ae000"]),
    ("0400E88025B1A000", "Star Fox", 2, ["starfox", "star fox", "0400e88025b1a000"]),
    ("040041E0212AE000", "Fast Fusion", 2, ["fast fusion", "fast-fusion", "fastfusion", "040041e0212ae000", "capture-race"]),
    # Switch 1 heavy / major
    ("010019A01E2F2000", "Metroid Prime 4", 1, ["metroid", "mp4", "010019a01e2f2000"]),
    ("0100F2C0115B6000", "Zelda: TotK", 1, ["totk", "0100f2c0115b6000"]),
    ("0100B7C00933A000", "Pikmin 4", 1, ["pikmin4", "pikmin 4", "0100b7c00933a000"]),
    ("01004A4010FEA000", "Bayonetta 3", 1, ["bayo3", "bayonetta", "01004a4010fea000"]),
    ("0100DCA0064A6000", "Luigi's Mansion 3", 1, ["lm3", "luigis mansion", "0100dca0064a6000"]),
    ("0100B1A00D8CE000", "DOOM: Eternal", 1, ["doom", "0100b1a00d8ce000"]),
    ("0100B04011742000", "Monster Hunter Rise", 1, ["mhr", "mhrise", "0100b04011742000"]),
    ("0100B8E016F76000", "NieR:Automata", 1, ["nier", "0100b8e016f76000"]),
]

TID_TO_NAME = {tid: name for tid, name, _, _ in TARGET_GAMES}
TID_TO_SW = {tid: sw for tid, _, sw, _ in TARGET_GAMES}


def fmt_bytes_hex(val: str | None) -> str:
    if not val:
        return "-"
    try:
        n = int(val, 0)
    except ValueError:
        return val
    if n == 0:
        return "0"
    gb = n / (1024 ** 3)
    if gb >= 0.5:
        return f"{gb:.2f}G"
    mb = n / (1024 ** 2)
    return f"{mb:.0f}M"


def parse_library_md(library_md: Path) -> dict[str, dict[str, str]]:
    info: dict[str, dict[str, str]] = {}
    if not library_md.exists():
        return info
    cur_tid = None
    with open(library_md, errors="replace") as f:
        for line in f:
            m = re.match(r"^### .*\(`([0-9A-Fa-f]{16})`,\s*Switch (\d)\)", line)
            if m:
                cur_tid = m.group(1).upper()
                info[cur_tid] = {"sw": m.group(2)}
                continue
            if cur_tid and line.startswith("- **Paths**:"):
                bm = re.search(r"build `([^`]+)`", line)
                lm = re.search(r"library `([^`]+)`", line)
                rm = re.search(r"run\.cmd `([^`]+)`", line)
                if bm:
                    info[cur_tid]["build"] = bm.group(1)
                if lm:
                    info[cur_tid]["library"] = lm.group(1)
                if rm:
                    info[cur_tid]["run_cmd"] = rm.group(1)
            elif cur_tid and line.startswith("- **Uses**:"):
                info[cur_tid]["uses"] = line.strip()
            elif cur_tid and line.startswith("- **Is**:"):
                info[cur_tid]["is"] = line.strip()
    return info


def find_game_tsv(
    tid: str,
    lib_info: dict[str, dict[str, str]],
    repo: Path = DEFAULT_REPO,
    ext: Path = DEFAULT_EXT,
) -> tuple[Path | None, str]:
    repo_p = repo / "dm" / "games" / tid / "game.tsv"
    if repo_p.exists():
        return repo_p, "repo"
    bdir = lib_info.get(tid, {}).get("build")
    candidates = []
    if bdir:
        bp = Path(bdir)
        for sub in [bp / "runprofile" / tid / "game.tsv", bp / "profile" / tid / "game.tsv"]:
            if sub.exists():
                candidates.append(sub)
        if bp.parent.exists():
            for p in bp.parent.glob(f"*/profile/{tid}/game.tsv"):
                candidates.append(p)
            for p in bp.parent.glob(f"*/runprofile/{tid}/game.tsv"):
                candidates.append(p)
    t401 = ext / "t401-runs"
    if t401.is_dir():
        for p in t401.glob(f"*/profile/{tid}/game.tsv"):
            candidates.append(p)
    if candidates:
        candidates.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return candidates[0], "prov"
    return None, "none"


def parse_game_tsv(path: Path | None) -> dict[str, Any]:
    out: dict[str, Any] = {
        "mem_reserve": None,
        "mem_alias": None,
        "mem_stack": None,
        "app_pool": None,
        "sys_resource": None,
        "extra_mem_keys": {},
    }
    if not path or not path.exists():
        return out
    with open(path, errors="replace") as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            k, v = parts[0].strip(), parts[1].strip()
            if k in ("mem_reserve", "mem_alias", "mem_stack", "app_pool", "sys_resource"):
                out[k] = v
            elif k.startswith(("nvn_", "shader_", "mem_", "heap_", "dma_", "tex_", "pool_")):
                if any(
                    w in k
                    for w in (
                        "mem", "heap", "pool", "alias", "tex", "upload", "pull",
                        "uma", "virt", "res", "budget", "limit", "cache", "sparse", "staging",
                    )
                ):
                    out["extra_mem_keys"][k] = v
    return out


def identify_game_from_log(log_path: Path) -> str | None:
    """Identify title_id from relative path (ignoring OoT work root), then early log lines."""
    s = str(log_path).lower().replace("0400486024dec000-work", "")
    m = re.search(r"(0[14]00[0-9a-f]{12})", s)
    if m:
        tid = m.group(1).upper()
        if tid in TID_TO_NAME:
            return tid
    for tid, _, _, aliases in TARGET_GAMES:
        if tid == "0400486024DEC000":
            continue
        for a in aliases:
            if a in s:
                return tid
    try:
        with open(log_path, errors="replace") as f:
            for i, line in enumerate(f):
                if i > 120:
                    break
                clean_line = line.lower().replace("0400486024dec000-work", "")
                m2 = re.search(r"(0[14]00[0-9a-f]{12})", clean_line)
                if m2:
                    tid = m2.group(1).upper()
                    if tid in TID_TO_NAME:
                        return tid
    except OSError:
        pass
    for a in TARGET_GAMES[0][3]:
        if a in s:
            return "0400486024DEC000"
    return None


def _walk_logs_and_frames(
    roots: list[tuple[Path, int]],
    min_size: int = 2000,
) -> tuple[list[tuple[float, Path]], list[tuple[float, Path]]]:
    skip_dirs = {
        "romfs", "unpacked", "pkg", "shaders", "shader", "passdumps", "scenes",
        "cache", "save_gameplay", "save_regress", "save_castle_town", "save_docked",
        "save_handheld", "Archive", ".git", "node_modules", "dm", "exefs", "control",
        "save.work", "save", "temp", "tmp",
    }
    raw_logs: list[tuple[float, Path]] = []
    raw_frames: list[tuple[float, Path]] = []
    for root, max_depth in roots:
        if not root.is_dir():
            continue
        root_depth = str(root).rstrip("/").count("/")
        for dirpath, dirnames, filenames in os.walk(root):
            depth = dirpath.rstrip("/").count("/") - root_depth
            dirnames[:] = [
                d for d in dirnames
                if d not in skip_dirs and not d.endswith((".app", ".trace", ".dSYM")) and not d.startswith("b-")
            ]
            if depth >= max_depth:
                dirnames[:] = []
            for fn in filenames:
                if fn == "game.log":
                    p = Path(dirpath) / fn
                    try:
                        st = p.stat()
                        if st.st_size >= min_size:
                            raw_logs.append((st.st_mtime, p))
                    except OSError:
                        pass
                elif fn == "frames.tsv":
                    p = Path(dirpath) / fn
                    try:
                        st = p.stat()
                        if st.st_size >= min_size:
                            raw_frames.append((st.st_mtime, p))
                    except OSError:
                        pass
    raw_logs.sort(key=lambda x: x[0], reverse=True)
    raw_frames.sort(key=lambda x: x[0], reverse=True)
    return raw_logs, raw_frames


def scan_logs_and_frames(
    oot_work: Path = DEFAULT_OOT_WORK,
    ext: Path = DEFAULT_EXT,
    extra_dirs: list[Path] | None = None,
) -> tuple[dict[str, list[Path]], dict[str, list[Path]], set[Path]]:
    """Scan extra_dirs (prioritized) plus runs/, scratch/, and 2TB for game.log and frames.tsv."""
    extra_logs, extra_frames = _walk_logs_and_frames([(d, 4) for d in (extra_dirs or [])], min_size=200)
    priority_paths = {p for _, p in extra_logs} | {p for _, p in extra_frames}

    base_logs, base_frames = _walk_logs_and_frames([
        (oot_work / "runs", 2),
        (oot_work / "scratch", 3),
        (ext, 4),
    ])

    # Keep extra_dirs first so they are never truncated by the per-game cap
    seen_logs: set[Path] = set()
    all_logs: list[Path] = []
    for _, p in extra_logs + base_logs:
        rp = p.resolve()
        if rp not in seen_logs:
            seen_logs.add(rp)
            all_logs.append(p)

    seen_frames: set[Path] = set()
    all_frames: list[Path] = []
    for _, p in extra_frames + base_frames:
        rp = p.resolve()
        if rp not in seen_frames:
            seen_frames.add(rp)
            all_frames.append(p)

    logs_by_game: dict[str, list[Path]] = defaultdict(list)
    frames_by_game: dict[str, list[Path]] = defaultdict(list)
    dir_to_tid: dict[Path, str] = {}

    for p in all_logs:
        tid = identify_game_from_log(p)
        if tid:
            dir_to_tid[p.parent] = tid
            if len(logs_by_game[tid]) < 8:
                logs_by_game[tid].append(p)

    for p in all_frames:
        tid = dir_to_tid.get(p.parent)
        if not tid:
            sib = p.parent / "game.log"
            if sib.exists():
                tid = identify_game_from_log(sib)
            if not tid:
                s = str(p).lower().replace("0400486024dec000-work", "")
                m = re.search(r"(0[14]00[0-9a-f]{12})", s)
                if m and m.group(1).upper() in TID_TO_NAME:
                    tid = m.group(1).upper()
                else:
                    for t, _, _, aliases in TARGET_GAMES:
                        if t == "0400486024DEC000":
                            continue
                        if any(a in s for a in aliases):
                            tid = t
                            break
                    if not tid and any(a in s for a in TARGET_GAMES[0][3]):
                        tid = "0400486024DEC000"
        if tid and len(frames_by_game[tid]) < 6:
            frames_by_game[tid].append(p)

    return logs_by_game, frames_by_game, priority_paths


def parse_restop_object_line(line: str) -> dict[str, Any] | None:
    """Parse one 'the largest:' child line from res_top()."""
    m = re.search(
        r"\btexture (\d+)x(\d+)x(\d+) format (\d+) levels (\d+)(\s*\(sparse\))?:\s*(\d+)\s*MB",
        line,
    )
    if m:
        w, h, dep, fmt_id, lvls = map(int, m.groups()[:5])
        sparse = bool(m.group(6))
        mb = int(m.group(7))
        fmt_name = decode_mtl_format(fmt_id)
        label = f"tex {w}x{h}" + (f"x{dep}" if dep > 1 else "") + f" {fmt_name}" + (f" L{lvls}" if lvls > 1 else "") + (" sparse" if sparse else "")
        return {"kind": "texture", "mb": mb, "format_id": fmt_id, "format": fmt_name, "label": label}

    m = re.search(r"\bheap:\s*(\d+)\s*MB", line)
    if m:
        mb = int(m.group(1))
        return {"kind": "heap", "mb": mb, "label": f"heap ({mb} MB)"}

    m = re.search(r"\bbuffer\s+(0x[0-9a-fA-F]+|\(nil\)|0x0)\+(0x[0-9a-fA-F]+)\s+\((shared|private)\):\s*(\d+)\s*MB", line)
    if m:
        addr, length, mode, mb_s = m.groups()
        mb = int(mb_s)
        return {"kind": f"{mode}_buffer", "mb": mb, "label": f"{mode} buf +{length}"}

    return None


def detect_opmode(
    capture_dir: Path | None = None,
    log_path: Path | None = None,
    scene: str = "",
) -> str:
    """Detect Switch operation mode ('handheld' | 'docked' | 'unknown')."""
    dirs: list[Path] = []
    if capture_dir is not None:
        dirs.append(capture_dir)
    elif log_path is not None:
        dirs.append(log_path.parent)

    re_opmode = re.compile(r"\bDM_OPMODE\s*[=\t]\s*[\"']?([01])\b")
    re_docked = re.compile(r"\bDM_DOCKED\s*[=\t]\s*[\"']?([01])\b")
    re_op_txt = re.compile(r"operation mode\s*[:=]\s*(docked|console|handheld)\b", re.IGNORECASE)

    for d in dirs:
        for fname in ("launch.txt", "run.env", "env.txt", "settings.env"):
            fp = d / fname
            if not fp.is_file():
                continue
            try:
                txt = fp.read_text(encoding="utf-8", errors="replace")[:8192]
            except OSError:
                continue
            m = re_opmode.search(txt)
            if m:
                return "docked" if m.group(1) == "1" else "handheld"
            m = re_docked.search(txt)
            if m:
                return "docked" if m.group(1) == "1" else "handheld"
            m = re_op_txt.search(txt)
            if m:
                return "handheld" if m.group(1).lower() == "handheld" else "docked"
            if re.search(r"\bDocked\b", txt):
                return "docked"
            if re.search(r"\bHandheld\b", txt):
                return "handheld"

    if log_path is not None and log_path.is_file():
        try:
            with log_path.open("r", encoding="utf-8", errors="replace") as f:
                for i, line in enumerate(f):
                    if i >= 400:
                        break
                    if (
                        "turns it off" in line
                        or "turns them on" in line
                        or "overrides" in line
                        or "hid supported controller" in line
                    ):
                        continue
                    m = re_opmode.search(line)
                    if m:
                        return "docked" if m.group(1) == "1" else "handheld"
                    m = re_docked.search(line)
                    if m:
                        return "docked" if m.group(1) == "1" else "handheld"
                    m = re_op_txt.search(line)
                    if m:
                        return "handheld" if m.group(1).lower() == "handheld" else "docked"
                    if "launcher:" in line:
                        low = line.lower()
                        if "docked" in low:
                            return "docked"
                        if "handheld" in low:
                            return "handheld"
                    if "player 1 (npad handheld)" in line:
                        return "handheld"
                    if "player 1 (npad No1)" in line or "player 1 (npad 1)" in line:
                        return "docked"
                    if re.search(r"\bDocked\b", line):
                        return "docked"
                    if re.search(r"\bHandheld\b", line):
                        return "handheld"
        except OSError:
            pass

    hints = " ".join(x for x in (scene, dirs[0].name if dirs else "") if x).lower()
    if "docked" in hints:
        return "docked"
    if "handheld" in hints:
        return "handheld"
    return "unknown"


def _normalize_device_str(raw: str) -> str:
    s = re.sub(r"\s+", " ", raw.strip())
    if not s or s.lower() in ("-", "—", "?", "none", "null", "unknown"):
        return "unknown"
    return s


def _format_mem_gb(raw_val: str) -> str | None:
    v = raw_val.strip()
    m_gb = re.match(r"^(\d+(?:\.\d+)?)\s*GB$", v, re.IGNORECASE)
    if m_gb:
        num = float(m_gb.group(1))
        return f"{int(round(num))} GB" if abs(num - round(num)) < 0.05 else f"{num:.1f} GB"
    if v.isdigit():
        n = int(v)
        if n >= 1024 ** 3:
            return f"{int(round(n / (1024 ** 3)))} GB"
        if 1 <= n <= 4096:
            return f"{n} GB"
    return None


def detect_device(
    capture_dir: Path | None = None,
    log_path: Path | None = None,
) -> str:
    """Detect host device (e.g. 'Apple M2', 'Apple M2 (16 GB)', 'Mac14,2', or 'unknown')."""
    dirs: list[Path] = []
    if capture_dir is not None:
        dirs.append(capture_dir)
    elif log_path is not None:
        dirs.append(log_path.parent)

    re_dev_kv = re.compile(r"^(?:device|host_device|DM_DEVICE)\s*[:=\t]\s*(.+)$", re.IGNORECASE | re.MULTILINE)
    re_brand = re.compile(r"^(?:machdep\.cpu\.brand_string|chip|cpu)\s*[:=\t]\s*(.+)$", re.IGNORECASE | re.MULTILINE)
    re_model = re.compile(r"^(?:hw\.model|hardware\s+model)\s*[:=\t]\s*(.+)$", re.IGNORECASE | re.MULTILINE)
    re_mem = re.compile(r"^(?:hw\.memsize|memsize|ram|mem)\s*[:=\t]\s*([^\s,;]+(?:\s*GB)?)", re.IGNORECASE | re.MULTILINE)

    chip: str | None = None
    model: str | None = None
    mem_gb: str | None = None

    for d in dirs:
        for fname in ("launch.txt", "run.env", "env.txt", "settings.env"):
            fp = d / fname
            if not fp.is_file():
                continue
            try:
                txt = fp.read_text(encoding="utf-8", errors="replace")[:8192]
            except OSError:
                continue
            m = re_dev_kv.search(txt)
            if m:
                cand = _normalize_device_str(m.group(1).strip("\"'"))
                if cand != "unknown":
                    return cand
            if not chip:
                mb = re_brand.search(txt)
                if mb:
                    cand = _normalize_device_str(mb.group(1).strip("\"'"))
                    if cand != "unknown":
                        chip = cand
            if not model:
                mm = re_model.search(txt)
                if mm:
                    cand = _normalize_device_str(mm.group(1).strip("\"'"))
                    if cand != "unknown":
                        model = cand
            if not mem_gb:
                mr = re_mem.search(txt)
                if mr:
                    mem_gb = _format_mem_gb(mr.group(1).strip("\"'"))

    if not chip and log_path is not None and log_path.is_file():
        re_mtl_dev = re.compile(r"\[nvn-mtl\]\s+(?:Metal device|device:)\s+(.+)$")
        try:
            with log_path.open("r", encoding="utf-8", errors="replace") as f:
                for i, line in enumerate(f):
                    if i >= 2000:
                        break
                    m = re_mtl_dev.search(line)
                    if m:
                        cand = _normalize_device_str(m.group(1))
                        if cand != "unknown":
                            chip = cand
                            break
        except OSError:
            pass

    if not chip and not model:
        for d in dirs:
            sp = d / "sample.txt"
            if not sp.is_file():
                continue
            try:
                with sp.open("r", encoding="utf-8", errors="replace") as f:
                    for i, line in enumerate(f):
                        if i >= 40 or line.startswith("Call graph:"):
                            break
                        if line.startswith("Hardware Model:"):
                            cand = _normalize_device_str(line.split(":", 1)[1])
                            if cand != "unknown":
                                model = cand
                                break
            except OSError:
                pass

    base = chip or model
    if not base:
        return "unknown"
    if mem_gb and f"({mem_gb})" not in base:
        return f"{base} ({mem_gb})"
    return base


def parse_game_log(path: Path) -> dict[str, Any]:
    st = path.stat()
    d: dict[str, Any] = {
        "path": str(path),
        "opmode": detect_opmode(capture_dir=path.parent, log_path=path),
        "device": detect_device(capture_dir=path.parent, log_path=path),
        "mtime": time.strftime("%m-%d %H:%M", time.localtime(st.st_mtime)),
        "size_mb": round(st.st_size / (1024 * 1024), 2),
        "heap_gb": None,
        "heap_region_gb": None,
        "alias_mapped_gb": None,
        "alias_up_to_gb": None,
        "app_pool_gb": None,
        "mode1_files": None,
        "mode1_gb": None,
        "wrap_mb": None,
        "virt_pools": 0,
        "virt_pool_sizes": [],
        "sparse_heaps": None,
        "sparse_tiles": None,
        "sys_mem_samples": 0,
        "sys_mem_max_frame": 0,
        "min_free_mb": None,
        "peak_wired_mb": None,
        "peak_compressed_mb": None,
        "peak_res_set_mb": None,
        "mem_up_to_frame": None,
        "peak_resident_mb": None,
        "peak_gpu_alloc_mb": None,
        "peak_res_objs": None,
        "peak_serial_objs": None,
        "peak_pools": None,
        # Full DM_CTL restop / memory pressure census fields
        "restop_line": None,
        "restop_why": None,
        "restop_total_objs": None,
        "restop_total_mb": None,
        "rec_working_set_mb": None,
        "restop_gpu_alloc_mb": None,
        "tex_cnt_mb": None,
        "heap_cnt_mb": None,
        "sbuf_cnt_mb": None,
        "pbuf_cnt_mb": None,
        "restop_top_objects": [],
        "restop_formats": [],  # list of {"format_id", "format", "count", "mb"} sorted by mb desc
        "restop_multi_tex_addrs": None,
        "restop_multi_tex_extra": None,
        "restop_multi_tex_mb": None,
        "restop_descriptors": None,
        "restop_descriptors_retired": None,
        "restop_tex_live_cnt_mb": None,
        "restop_tex_retired_cnt_mb": None,
        "restop_tex_deferred_cnt_mb": None,
        "restop_tex_unnamed_cnt_mb": None,
        "restop_small_objs": None,  # dict with buf_shared, buf_private, tex_shared, tex_private, total_cnt, total_kb
        "restop_pool_residency": None,  # direct, gmem_map_only, other, non_resident (cnt, mb)
        "restop_gmem_only_detail": None,  # virtual, ordinary, vbuf, vtouch, partial_vtex, no_vtex, cpu_no_access, compressible
        "restop_double_held_total": None,  # (cnt, metal_mb, guest_mb, wired_mb)
        "restop_single_stored": None,  # summary dict
        "restop_host_extras": None,  # raw summary string
        # Upload / aliasing / pager counters
        "pkg_first_uploads": None,
        "pkg_reuploads": None,
        "pkg_beside": None,
        "reg_tex_cpu_writes": 0,
        "reg_tex_cpu_last_n": 0,
        "multi_tex_storage_lines": 0,
        "alias_take_over_lines": 0,
        "image_heap_lines": 0,
        "recycled_rt_heaps_lines": 0,
        "mlock_lines": 0,
        "copy_tex_lines": 0,
        "dirty_page_miss": 0,
        "gmem_map_pools": None,
        "gmem_map_only_lines": 0,
        "direct_pool_lines": 0,
        "mem_pressure_lines": 0,
        "staging_swaps": None,
    }

    in_restop_top = False
    cur_top: list[dict[str, Any]] = []

    try:
        with open(path, errors="replace") as f:
            for line in f:
                # Collect child lines of "the largest:" right after a restop header
                if in_restop_top:
                    obj = parse_restop_object_line(line)
                    if obj is not None:
                        cur_top.append(obj)
                        continue
                    else:
                        if cur_top:
                            d["restop_top_objects"] = cur_top[:5]
                        in_restop_top = False
                        cur_top = []

                if "[mem]" in line:
                    m = re.search(r"heap ([0-9.]+) GB \(heap region ([0-9.]+) GB\)", line)
                    if m:
                        d["heap_gb"] = float(m.group(1))
                        d["heap_region_gb"] = float(m.group(2))
                    m = re.search(r"alias region mapped ([0-9.]+) GB \(application pool ([0-9.]+) GB\)", line)
                    if m:
                        v = float(m.group(1))
                        d["alias_mapped_gb"] = max(d["alias_mapped_gb"] or 0.0, v)
                        d["app_pool_gb"] = float(m.group(2))
                    m = re.search(r"alias region mapped up to \+([0-9.]+) GB", line)
                    if m:
                        v = float(m.group(1))
                        d["alias_up_to_gb"] = max(d["alias_up_to_gb"] or 0.0, v)
                    m = re.search(r"guest memory: (\d+) files of .*?, ([0-9.]+) GB in all", line)
                    if m:
                        d["mode1_files"] = int(m.group(1))
                        d["mode1_gb"] = float(m.group(2))
                    if "memory pressure" in line.lower():
                        d["mem_pressure_lines"] += 1
                    if "mlock" in line.lower():
                        d["mlock_lines"] += 1

                if "wrap_mb" in line:
                    m = re.search(r"wrap_mb[=:]\s*(\d+)", line)
                    if m:
                        d["wrap_mb"] = int(m.group(1))

                if "virtual pool " in line and "sparse" in line:
                    d["virt_pools"] += 1
                    m = re.search(r"\((0x[0-9a-fA-F]+) bytes", line)
                    if m:
                        d["virt_pool_sizes"].append(int(m.group(1), 16))

                if "sparse tiles: placement heap" in line:
                    m = re.search(r"placement heap (\d+) .*?, (\d+) tiles mapped", line)
                    if m:
                        d["sparse_heaps"] = int(m.group(1))
                        d["sparse_tiles"] = int(m.group(2))

                if "system memory at frame " in line:
                    m = re.search(
                        r"system memory at frame (\d+): free (\d+) MB, wired (\d+) MB, compressed (\d+) MB,.*?residency set (\d+) MB",
                        line,
                    )
                    if m:
                        d["sys_mem_samples"] += 1
                        fr, free_mb, wired_mb, comp_mb, res_mb = map(int, m.groups())
                        d["sys_mem_max_frame"] = max(d["sys_mem_max_frame"], fr)
                        d["min_free_mb"] = free_mb if d["min_free_mb"] is None else min(d["min_free_mb"], free_mb)
                        d["peak_wired_mb"] = max(d["peak_wired_mb"] or 0, wired_mb)
                        d["peak_compressed_mb"] = max(d["peak_compressed_mb"] or 0, comp_mb)
                        d["peak_res_set_mb"] = max(d["peak_res_set_mb"] or 0, res_mb)

                if "memory up to frame " in line:
                    m = re.search(
                        r"memory up to frame (\d+): resident (\d+) MB, GPU allocated (\d+) MB, deferred-release queue \d+, residency set (\d+), serial objects (\d+), memory pools (\d+)",
                        line,
                    )
                    if m:
                        fr, res_mb, gpu_mb, res_n, ser_n, pools_n = map(int, m.groups())
                        d["mem_up_to_frame"] = max(d["mem_up_to_frame"] or 0, fr)
                        d["peak_resident_mb"] = max(d["peak_resident_mb"] or 0, res_mb)
                        d["peak_gpu_alloc_mb"] = max(d["peak_gpu_alloc_mb"] or 0, gpu_mb)
                        d["peak_res_objs"] = max(d["peak_res_objs"] or 0, res_n)
                        d["peak_serial_objs"] = max(d["peak_serial_objs"] or 0, ser_n)
                        d["peak_pools"] = max(d["peak_pools"] or 0, pools_n)
                    else:
                        m2 = re.search(r"memory up to frame (\d+): resident (\d+) MB, GPU allocated (\d+) MB", line)
                        if m2:
                            fr, res_mb, gpu_mb = map(int, m2.groups())
                            d["mem_up_to_frame"] = max(d["mem_up_to_frame"] or 0, fr)
                            d["peak_resident_mb"] = max(d["peak_resident_mb"] or 0, res_mb)
                            d["peak_gpu_alloc_mb"] = max(d["peak_gpu_alloc_mb"] or 0, gpu_mb)

                # --- DM_CTL restop / memory pressure census block ---
                if "the residency set holds " in line:
                    d["restop_line"] = line.strip()
                    wm = re.search(r"\]\s*([^:]+):\s*the residency set holds", line)
                    if wm:
                        d["restop_why"] = wm.group(1).strip()
                    m = re.search(
                        r"holds (\d+) objects, (\d+) MB \(Metal's recommended working set (\d+) MB, GPU allocated (\d+) MB\): "
                        r"textures (\d+), (\d+) MB; heaps (\d+), (\d+) MB; shared buffers (\d+), (\d+) MB; private buffers (\d+), (\d+) MB",
                        line,
                    )
                    if m:
                        vals = list(map(int, m.groups()))
                        d["restop_total_objs"] = vals[0]
                        d["restop_total_mb"] = vals[1]
                        d["peak_res_objs"] = max(d["peak_res_objs"] or 0, vals[0])
                        d["peak_res_set_mb"] = max(d["peak_res_set_mb"] or 0, vals[1])
                        d["rec_working_set_mb"] = vals[2]
                        d["restop_gpu_alloc_mb"] = vals[3]
                        d["peak_gpu_alloc_mb"] = max(d["peak_gpu_alloc_mb"] or 0, vals[3])
                        d["tex_cnt_mb"] = [vals[4], vals[5]]
                        d["heap_cnt_mb"] = [vals[6], vals[7]]
                        d["sbuf_cnt_mb"] = [vals[8], vals[9]]
                        d["pbuf_cnt_mb"] = [vals[10], vals[11]]
                    if "the largest:" in line:
                        in_restop_top = True
                        cur_top = []

                if "census: textures by Metal format:" in line:
                    payload = line.split("textures by Metal format:", 1)[1]
                    fmts = []
                    for fid_s, cnt_s, mb_s in re.findall(r"(\d+):\s*(\d+),\s*(\d+)\s*MB", payload):
                        fid, cnt, mb = int(fid_s), int(cnt_s), int(mb_s)
                        fmts.append({
                            "format_id": fid,
                            "format": decode_mtl_format(fid),
                            "count": cnt,
                            "mb": mb,
                        })
                    fmts.sort(key=lambda x: (-x["mb"], -x["count"]))
                    if fmts:
                        d["restop_formats"] = fmts

                if "storage addresses with several Metal textures" in line:
                    d["multi_tex_storage_lines"] += 1
                    m = re.search(
                        r"storage addresses with several Metal textures (\d+) \((\d+) extra textures, (\d+) MB\)",
                        line,
                    )
                    if m:
                        d["restop_multi_tex_addrs"] = int(m.group(1))
                        d["restop_multi_tex_extra"] = int(m.group(2))
                        d["restop_multi_tex_mb"] = int(m.group(3))
                    m2 = re.search(r"descriptors (\d+) \((\d+) retired\)", line)
                    if m2:
                        d["restop_descriptors"] = int(m2.group(1))
                        d["restop_descriptors_retired"] = int(m2.group(2))
                    m3 = re.search(
                        r"live descriptors' views (\d+), (\d+) MB; "
                        r"only by retired descriptors' views (\d+), (\d+) MB; "
                        r"only in the deferred-release queue (\d+), (\d+) MB; "
                        r"named by nothing (\d+), (\d+) MB",
                        line,
                    )
                    if m3:
                        g = list(map(int, m3.groups()))
                        d["restop_tex_live_cnt_mb"] = [g[0], g[1]]
                        d["restop_tex_retired_cnt_mb"] = [g[2], g[3]]
                        d["restop_tex_deferred_cnt_mb"] = [g[4], g[5]]
                        d["restop_tex_unnamed_cnt_mb"] = [g[6], g[7]]

                if "residency objects of 64 KB or less:" in line:
                    m = re.search(
                        r"buffers shared (\d+) \((\d+) KB\), private (\d+) \((\d+) KB\); "
                        r"textures shared (\d+) \((\d+) KB\), private (\d+) \((\d+) KB\)",
                        line,
                    )
                    if m:
                        bs_n, bs_kb, bp_n, bp_kb, ts_n, ts_kb, tp_n, tp_kb = map(int, m.groups())
                        d["restop_small_objs"] = {
                            "buf_shared": [bs_n, bs_kb],
                            "buf_private": [bp_n, bp_kb],
                            "tex_shared": [ts_n, ts_kb],
                            "tex_private": [tp_n, tp_kb],
                            "total_cnt": bs_n + bp_n + ts_n + tp_n,
                            "total_kb": bs_kb + bp_kb + ts_kb + tp_kb,
                        }

                if "resident memory pools:" in line:
                    m = re.search(
                        r"direct (\d+) \((\d+) MB\); gmem_map-only (\d+) \((\d+) MB\); "
                        r"(?:other (\d+) \((\d+) MB\); )?non-resident (\d+) \((\d+) MB\)",
                        line,
                    )
                    if m:
                        d["direct_pool_lines"] += 1
                        d["restop_pool_residency"] = {
                            "direct": [int(m.group(1)), int(m.group(2))],
                            "gmem_map_only": [int(m.group(3)), int(m.group(4))],
                            "other": [int(m.group(5) or 0), int(m.group(6) or 0)],
                            "non_resident": [int(m.group(7)), int(m.group(8))],
                        }

                if "gmem_map-only pools:" in line:
                    m = re.search(
                        r"virtual (\d+) \((\d+) MB\), ordinary (\d+) \((\d+) MB\); "
                        r"by reason: vbuf (\d+) \((\d+) MB\), vtouch (\d+) \((\d+) MB\), "
                        r"partial-vtex (\d+) \((\d+) MB\), no-vtex (\d+) \((\d+) MB\)"
                        r"(?:; flags: CPU_NO_ACCESS (\d+) \((\d+) MB\), COMPRESSIBLE (\d+) \((\d+) MB\))?",
                        line,
                    )
                    if m:
                        g = [int(x) if x is not None else 0 for x in m.groups()]
                        d["restop_gmem_only_detail"] = {
                            "virtual": [g[0], g[1]],
                            "ordinary": [g[2], g[3]],
                            "vbuf": [g[4], g[5]],
                            "vtouch": [g[6], g[7]],
                            "partial_vtex": [g[8], g[9]],
                            "no_vtex": [g[10], g[11]],
                            "cpu_no_access": [g[12], g[13]],
                            "compressible": [g[14], g[15]],
                        }

                if "census: double-held textures (guest + Metal):" in line:
                    m = re.search(
                        r"total (\d+) \(Metal ([0-9.]+) MB, guest ([0-9.]+) MB, wired ([0-9.]+) MB\)",
                        line,
                    )
                    if m:
                        d["restop_double_held_total"] = [
                            int(m.group(1)), float(m.group(2)), float(m.group(3)), float(m.group(4))
                        ]

                if "census: single-stored textures:" in line:
                    ss: dict[str, Any] = {}
                    for key, pat in [
                        ("gpu_only_cna", r"GPU-only CPU_NO_ACCESS (\d+) \(Metal ([0-9.]+) MB"),
                        ("gpu_only_cpu", r"GPU-only CPU-visible (\d+) \(Metal ([0-9.]+) MB"),
                        ("gpu_only_virt", r"GPU-only virtual/sparse (\d+) \(Metal ([0-9.]+) MB"),
                        ("zero_copy", r"zero-copy linear/buffer (\d+) \(guest ([0-9.]+) MB"),
                        ("d24s8_d32fs8", r"D24S8->D32F_S8 (\d+) \(Metal ([0-9.]+) MB vs guest ([0-9.]+) MB"),
                    ]:
                        sm = re.search(pat, line)
                        if sm:
                            ss[key] = [int(sm.group(1))] + [float(x) for x in sm.groups()[1:]]
                    if ss:
                        d["restop_single_stored"] = ss

                if "census: host extras:" in line:
                    d["restop_host_extras"] = line.split("census: host extras:", 1)[1].strip()

                # --- Packaging / aliasing / upload counters ---
                if "packaged textures: first uploads" in line:
                    m = re.search(
                        r"first uploads (\d+), re-uploads on pool content change (\d+), writes beside a texture only \(not re-uploaded\) (\d+)",
                        line,
                    )
                    if m:
                        d["pkg_first_uploads"], d["pkg_reuploads"], d["pkg_beside"] = map(int, m.groups())

                if "registered texture written by the CPU" in line:
                    d["reg_tex_cpu_writes"] += 1
                    m = re.search(r"(\d+) so far", line)
                    if m:
                        d["reg_tex_cpu_last_n"] = max(d["reg_tex_cpu_last_n"], int(m.group(1)))

                if "alias_take_over" in line:
                    d["alias_take_over_lines"] += 1
                if "image_heap" in line or "NvImageHeap" in line:
                    d["image_heap_lines"] += 1
                if "recycled render-target heaps" in line:
                    d["recycled_rt_heaps_lines"] += 1
                if "copy_tex" in line:
                    d["copy_tex_lines"] += 1
                if "dirty-page miss" in line:
                    d["dirty_page_miss"] += 1
                if "raw global memory: pool table of " in line:
                    m = re.search(r"pool table of (\d+) ranges", line)
                    if m:
                        d["gmem_map_pools"] = int(m.group(1))
                if "gmem_map-only" in line:
                    d["gmem_map_only_lines"] += 1
                if "upload staging blocks" in line:
                    m = re.search(r"swapped within a batch (\d+) times", line)
                    if m:
                        d["staging_swaps"] = int(m.group(1))
    except OSError:
        pass

    if in_restop_top and cur_top:
        d["restop_top_objects"] = cur_top[:5]

    return d


def log_richness_score(d: dict[str, Any], is_priority: bool = False) -> int:
    score = 50 if is_priority else 0
    if d["restop_line"] is not None:
        score += 25
    if d["restop_formats"]:
        score += 10
    if d["restop_pool_residency"] is not None:
        score += 8
    if d["sys_mem_samples"] > 0:
        score += 10
    if d["peak_resident_mb"] is not None:
        score += 10
    if d["pkg_first_uploads"] is not None:
        score += 5
    if d["heap_gb"] is not None or d["alias_mapped_gb"] is not None:
        score += 3
    if d["peak_pools"] is not None:
        score += 4
    return score


WANT_METRICS = {
    "@upload_ms", "@upload_gpu_ms", "@reuploads", "@faults",
    "@mprotect_ms", "@mprotect_pages", "@rt_load_mb", "@rt_store_mb",
    "@passes", "@draws", "@gpu_ms",
}


def parse_frames_tsv(path: Path) -> dict[str, Any]:
    """Parse frames.tsv for steady-state (frame >= 300 if available) medians/means."""
    vals_all: dict[str, list[float]] = defaultdict(list)
    vals_ss: dict[str, list[float]] = defaultdict(list)
    max_frame = 0
    try:
        with open(path, errors="replace") as f:
            for line in f:
                if not line or line[0] == "#" or line.startswith("frame\t"):
                    continue
                parts = line.rstrip("\n").split("\t")
                if len(parts) < 3:
                    continue
                name = parts[1]
                if name not in WANT_METRICS:
                    continue
                try:
                    fr = int(parts[0])
                    v = float(parts[2])
                except ValueError:
                    continue
                if fr > max_frame:
                    max_frame = fr
                vals_all[name].append(v)
                if fr >= 300:
                    vals_ss[name].append(v)
    except OSError:
        pass

    use_ss = max_frame >= 350 and any(len(v) >= 20 for v in vals_ss.values())
    src = vals_ss if use_ss else vals_all
    stats: dict[str, list[float]] = {}
    for k in WANT_METRICS:
        arr = src.get(k)
        if arr:
            stats[k] = [round(statistics.median(arr), 4), round(statistics.mean(arr), 4), round(max(arr), 4)]
    return {
        "path": str(path),
        "mtime": time.strftime("%m-%d %H:%M", time.localtime(path.stat().st_mtime)),
        "max_frame": max_frame,
        "steady_state": use_ss,
        "stats": stats,
    }


def check_pass2_readiness(
    tid: str,
    lib_info: dict[str, dict[str, str]],
    repo: Path = DEFAULT_REPO,
    ext: Path = DEFAULT_EXT,
) -> dict[str, Any]:
    tp = ext / "testpacks" / tid
    routes_dir = tp / "routes"
    keys = sorted(p.name for p in routes_dir.glob("*.keys")) if routes_dir.is_dir() else []
    smoke = repo / "dm" / "games" / tid / "smoke.tsv"
    if smoke.exists():
        keys.append("smoke.tsv")
    saves = sorted(p.name for p in routes_dir.glob("save_*") if p.is_dir()) if routes_dir.is_dir() else []

    bdir_s = lib_info.get(tid, {}).get("build")
    bdir = Path(bdir_s) if bdir_s and bdir_s != "-" else None
    libs = []
    has_dm = False
    has_runcmd = False
    pso_archives = []
    if bdir and bdir.exists():
        has_dm = (bdir / "dm").is_dir() or (bdir / "run").is_dir() or any(bdir.glob("patched_*"))
        has_runcmd = (bdir / "run.cmd").is_file()
        cache_dir = bdir / "shader" / "cache"
        if cache_dir.is_dir():
            libs = sorted(p.name for p in cache_dir.glob("b-*.img"))
        if not libs:
            for p in ext.glob(f"*/{tid}_build/shader/cache/b-*.img"):
                libs.append(p.name)
            libs = sorted(set(libs))
        for p in bdir.glob("*pso*"):
            pso_archives.append(p.name)
        if (bdir / "run").is_dir():
            for p in (bdir / "run").glob("*pso*"):
                pso_archives.append(p.name)

    if tid == "0400486024DEC000":
        has_dm = True
        has_runcmd = True

    return {
        "keys": keys,
        "saves": saves,
        "libs": libs,
        "has_dm": has_dm,
        "has_runcmd": has_runcmd,
        "pso_archives": sorted(set(pso_archives)),
        "ready": bool(keys) and bool(libs) and (has_dm or has_runcmd),
    }


def fmt_cnt_mb(pair: list[int] | tuple[int, int] | None) -> str:
    if not pair:
        return "-"
    return f"{pair[0]} ({pair[1]}M)"


def format_single_log_report(d: dict[str, Any], fr: dict[str, Any] | None = None) -> str:
    """Human-readable ad-hoc summary for --log mode."""
    out: list[str] = []
    out.append(f"=== Memory Census: {d['path']} ({d['mtime']}, {d['size_mb']} MB) ===")
    hp = f"{d['heap_gb']:.2f}G" if d["heap_gb"] is not None else "-"
    al = f"+{d['alias_mapped_gb']:.2f}G" if d["alias_mapped_gb"] is not None else "-"
    out.append(
        f"Memory: heap={hp}, alias={al}, peak wired={d['peak_wired_mb']} MB, "
        f"res_set={d['peak_res_set_mb']} MB, resident={d['peak_resident_mb']} MB, "
        f"gpu_alloc={d['peak_gpu_alloc_mb']} MB, pools={d['peak_pools']}"
    )
    if d["pkg_first_uploads"] is not None:
        out.append(
            f"Pkg uploads: 1st={d['pkg_first_uploads']}, reup={d['pkg_reuploads']}, beside={d['pkg_beside']}"
        )
    if d["restop_line"]:
        out.append(
            f"Restop ({d['restop_why'] or 'res_top'}): {d['restop_total_objs']} objs, {d['restop_total_mb']} MB "
            f"(rec working set {d['rec_working_set_mb']} MB, GPU alloc {d['restop_gpu_alloc_mb']} MB)"
        )
        out.append(
            f"  Breakdown: textures {fmt_cnt_mb(d['tex_cnt_mb'])}, heaps {fmt_cnt_mb(d['heap_cnt_mb'])}, "
            f"shared bufs {fmt_cnt_mb(d['sbuf_cnt_mb'])}, private bufs {fmt_cnt_mb(d['pbuf_cnt_mb'])}"
        )
    if d["restop_formats"]:
        top_f = ", ".join(f"{x['format']}={x['mb']}MB ({x['count']})" for x in d["restop_formats"][:8])
        out.append(f"  Top Metal formats: {top_f}")
    if d["restop_multi_tex_addrs"] is not None:
        out.append(
            f"  Multi-texture aliasing: {d['restop_multi_tex_addrs']} storage addrs "
            f"({d['restop_multi_tex_extra']} extra textures, {d['restop_multi_tex_mb']} MB)"
        )
    if d["restop_small_objs"]:
        so = d["restop_small_objs"]
        out.append(
            f"  <=64KB objects: {so['total_cnt']} ({so['total_kb']} KB) "
            f"[buf sh={so['buf_shared'][0]} pr={so['buf_private'][0]}; tex sh={so['tex_shared'][0]} pr={so['tex_private'][0]}]"
        )
    if d["restop_pool_residency"]:
        pr = d["restop_pool_residency"]
        out.append(
            f"  Resident pools: direct={fmt_cnt_mb(pr['direct'])}, gmem_map-only={fmt_cnt_mb(pr['gmem_map_only'])}, "
            f"non-resident={fmt_cnt_mb(pr['non_resident'])}"
        )
    if d["restop_gmem_only_detail"]:
        gd = d["restop_gmem_only_detail"]
        out.append(
            f"  gmem_map-only reasons: vbuf={fmt_cnt_mb(gd['vbuf'])}, vtouch={fmt_cnt_mb(gd['vtouch'])}, "
            f"partial-vtex={fmt_cnt_mb(gd['partial_vtex'])}, no-vtex={fmt_cnt_mb(gd['no_vtex'])}"
        )
    if d["restop_double_held_total"]:
        dh = d["restop_double_held_total"]
        out.append(f"  Double-held textures: {dh[0]} (Metal {dh[1]:.1f} MB, guest {dh[2]:.1f} MB, wired {dh[3]:.1f} MB)")
    if d["restop_top_objects"]:
        top5 = "; ".join(f"{o['label']} ({o['mb']}M)" for o in d["restop_top_objects"][:5])
        out.append(f"  Top 5 objects: {top5}")
    if fr and fr["stats"]:
        st = fr["stats"]
        parts = []
        for k in ("@gpu_ms", "@upload_ms", "@upload_gpu_ms", "@reuploads", "@faults", "@rt_load_mb", "@rt_store_mb", "@passes", "@draws"):
            if k in st:
                parts.append(f"{k}={st[k][0]:.2f}/{st[k][1]:.2f}")
        out.append(f"Frames ({fr['max_frame']}, {'SS' if fr['steady_state'] else 'all'}): " + ", ".join(parts))
    return "\n".join(out)


def render_markdown(rows: list[dict[str, Any]], title: str) -> str:
    lines: list[str] = []
    lines.append(f"# {title}")
    lines.append("")
    lines.append(f"Generated: {time.strftime('%Y-%m-%d %H:%M')} | Script: `{Path(__file__)}`")
    sw2_n = sum(1 for r in rows if r["sw"] == 2)
    sw1_n = sum(1 for r in rows if r["sw"] == 1)
    restop_n = sum(1 for r in rows if r["log"] and r["log"].get("restop_line"))
    lines.append(
        f"Mined {len(rows)} target titles ({sw2_n} Switch 2, {sw1_n} Switch 1; {restop_n} with live `restop` breakdown) "
        f"from `LIBRARY.md`, `game.tsv`, and `game.log` / `frames.tsv`."
    )
    lines.append("")

    # Table 1: Static Profile + Live Memory & Residency
    lines.append("## 1. Static Memory Layout & Live Log Residency Summary")
    lines.append("")
    lines.append("| Game | Sw | Opmode | Device | Profile | Reserve / Alias / Pool | Heap / Alias Mapped | Mode1 / Virt | Peak Wired / ResSet / Resident / GPU Alloc (MB) | Pools | Pkg Uploads (1st / Reup / Beside) | Log Date |")
    lines.append("|---|---:|---|---|---|---|---|---|---|---:|---|---|")
    for r in rows:
        t = r["tsv"]
        l = r["log"]
        opmode = r.get("opmode") or (l.get("opmode") if l else None) or "unknown"
        device = r.get("device") or (l.get("device") if l else None) or "unknown"
        layout = f"{fmt_bytes_hex(t['mem_reserve'])} / {fmt_bytes_hex(t['mem_alias'])} / {fmt_bytes_hex(t['app_pool'])}"
        if l:
            hp = f"{l['heap_gb']:.2f}G" if l["heap_gb"] is not None else "-"
            al = f"+{l['alias_mapped_gb']:.2f}G" if l["alias_mapped_gb"] is not None else "-"
            heap_al = f"{hp} / {al}"
            m1 = f"M1:{l['mode1_gb']:.0f}G" if l["mode1_gb"] else "-"
            vp = f"virt:{l['virt_pools']}" if l["virt_pools"] else "-"
            m1_v = f"{m1} / {vp}"
            w = str(l["peak_wired_mb"]) if l["peak_wired_mb"] is not None else "-"
            rs = str(l["peak_res_set_mb"]) if l["peak_res_set_mb"] is not None else "-"
            res = str(l["peak_resident_mb"]) if l["peak_resident_mb"] is not None else "-"
            ga = str(l["peak_gpu_alloc_mb"]) if l["peak_gpu_alloc_mb"] is not None else "-"
            mem_s = f"{w} / {rs} / {res} / {ga}"
            pools_s = str(l["peak_pools"]) if l["peak_pools"] is not None else "-"
            if l["pkg_first_uploads"] is not None:
                pkg_s = f"{l['pkg_first_uploads']} / {l['pkg_reuploads']} / {l['pkg_beside']}"
            elif l["reg_tex_cpu_last_n"]:
                pkg_s = f"cpu_wr:{l['reg_tex_cpu_last_n']}"
            else:
                pkg_s = "-"
            ldate = l["mtime"]
        else:
            heap_al = m1_v = mem_s = pools_s = pkg_s = ldate = "-"
        lines.append(f"| {r['name']} | {r['sw']} | {opmode} | {device} | {r['tsv_src']} | {layout} | {heap_al} | {m1_v} | {mem_s} | {pools_s} | {pkg_s} | {ldate} |")
    lines.append("")

    # Table 2: Upload, Aliasing, Faults & Frame Hotspots from frames.tsv + game.log
    lines.append("## 2. Texture UMA, Upload, Fault & RT Bandwidth Hotspots (`frames.tsv` steady-state med / mean)")
    lines.append("")
    lines.append("| Game | Frames (SS?) | `@upload_ms` (med/mean) | `@upload_gpu_ms` (med/mean) | `@reuploads` (med/mean) | `@faults` (med/mean) | `@mprotect_ms` / `pages` (mean) | `@rt_load` / `store` MB (med) | `@passes` / `@draws` (med) | Alias / CPU-wr / GMem Log Signals |")
    lines.append("|---|---|---|---|---|---|---|---|---|---|")
    for r in rows:
        fr = r["frames"]
        l = r["log"]
        if fr and fr["stats"]:
            st = fr["stats"]
            def fmm(k: str, dec: int = 2) -> str:
                if k not in st:
                    return "-"
                return f"{st[k][0]:.{dec}f}/{st[k][1]:.{dec}f}"
            def fm(k: str, idx: int = 0, dec: int = 2) -> str:
                if k not in st:
                    return "-"
                return f"{st[k][idx]:.{dec}f}"
            fr_s = f"{fr['max_frame']} ({'SS' if fr['steady_state'] else 'all'})"
            up_ms = fmm("@upload_ms", 2)
            up_gpu = fmm("@upload_gpu_ms", 2)
            reup = fmm("@reuploads", 1)
            faults = fmm("@faults", 1)
            mp = f"{fm('@mprotect_ms', 1, 2)} / {fm('@mprotect_pages', 1, 0)}"
            rt = f"{fm('@rt_load_mb', 0, 1)} / {fm('@rt_store_mb', 0, 1)}"
            pd_s = f"{fm('@passes', 0, 0)} / {fm('@draws', 0, 0)}"
        else:
            fr_s = up_ms = up_gpu = reup = faults = mp = rt = pd_s = "-"

        sigs = []
        if l:
            if l["reg_tex_cpu_last_n"]:
                sigs.append(f"cpu_tex_wr={l['reg_tex_cpu_last_n']}")
            if l["restop_multi_tex_addrs"] is not None:
                sigs.append(f"multi_tex={l['restop_multi_tex_addrs']} (+{l['restop_multi_tex_extra']}, {l['restop_multi_tex_mb']}M)")
            elif l["multi_tex_storage_lines"]:
                sigs.append(f"multi_tex_lines={l['multi_tex_storage_lines']}")
            if l["alias_take_over_lines"]:
                sigs.append(f"alias_take={l['alias_take_over_lines']}")
            if l["image_heap_lines"]:
                sigs.append(f"img_heap={l['image_heap_lines']}")
            if l["recycled_rt_heaps_lines"]:
                sigs.append(f"recyc_rt={l['recycled_rt_heaps_lines']}")
            if l["gmem_map_pools"] is not None:
                sigs.append(f"gmem_pools={l['gmem_map_pools']}")
            if l["dirty_page_miss"]:
                sigs.append(f"dirty_miss={l['dirty_page_miss']}")
            if l["staging_swaps"]:
                sigs.append(f"stage_swap={l['staging_swaps']}")
        sig_s = ", ".join(sigs) if sigs else "-"
        lines.append(f"| {r['name']} | {fr_s} | {up_ms} | {up_gpu} | {reup} | {faults} | {mp} | {rt} | {pd_s} | {sig_s} |")
    lines.append("")

    # Table 3: DM_CTL restop / Memory Pressure Census Breakdown
    lines.append("## 3. `DM_CTL restop` / Memory Pressure Census Breakdown")
    lines.append("")
    restop_rows = [r for r in rows if r["log"] and r["log"].get("restop_line")]
    if restop_rows:
        lines.append("| Game | ResSet / RecWS / GPU (MB) | Textures | Heaps | Shared Bufs | Private Bufs | Multi-Tex Alias (`T-409`) | <=64KB Objs | Double-Held (Mtl/Guest/Wired) | Top Metal Formats (MB) |")
        lines.append("|---|---|---|---|---|---|---|---|---|---|")
        for r in restop_rows:
            l = r["log"]
            tot_s = f"{l['restop_total_mb']} / {l['rec_working_set_mb']} / {l['restop_gpu_alloc_mb']}"
            mt_s = (
                f"{l['restop_multi_tex_addrs']} (+{l['restop_multi_tex_extra']}, {l['restop_multi_tex_mb']}M)"
                if l["restop_multi_tex_addrs"] is not None
                else "-"
            )
            so = l["restop_small_objs"]
            so_s = f"{so['total_cnt']} ({so['total_kb']}K)" if so else "-"
            dh = l["restop_double_held_total"]
            dh_s = f"{dh[0]} ({dh[1]:.0f}/{dh[2]:.0f}/{dh[3]:.0f}M)" if dh else "-"
            fmts = l["restop_formats"]
            fmt_s = ", ".join(f"{x['format']}:{x['mb']}M" for x in fmts[:4]) if fmts else "-"
            lines.append(
                f"| {r['name']} | {tot_s} | {fmt_cnt_mb(l['tex_cnt_mb'])} | {fmt_cnt_mb(l['heap_cnt_mb'])} | "
                f"{fmt_cnt_mb(l['sbuf_cnt_mb'])} | {fmt_cnt_mb(l['pbuf_cnt_mb'])} | {mt_s} | {so_s} | {dh_s} | {fmt_s} |"
            )
        lines.append("")

        # Pool residency + Top 5 objects sub-section
        lines.append("### 3a. Pool Residency (`direct` vs `gmem_map-only`) & Top 5 Largest Resident Objects")
        lines.append("")
        for r in restop_rows:
            l = r["log"]
            parts = []
            if l["restop_pool_residency"]:
                pr = l["restop_pool_residency"]
                p_str = f"direct {fmt_cnt_mb(pr['direct'])}; gmem_map-only {fmt_cnt_mb(pr['gmem_map_only'])}; non-resident {fmt_cnt_mb(pr['non_resident'])}"
                if l["restop_gmem_only_detail"]:
                    gd = l["restop_gmem_only_detail"]
                    p_str += (
                        f" [vbuf {fmt_cnt_mb(gd['vbuf'])}, vtouch {fmt_cnt_mb(gd['vtouch'])}, "
                        f"partial-vtex {fmt_cnt_mb(gd['partial_vtex'])}, no-vtex {fmt_cnt_mb(gd['no_vtex'])}]"
                    )
                parts.append(f"pools: {p_str}")
            if l["restop_top_objects"]:
                top5 = ", ".join(f"{o['label']} ({o['mb']}M)" for o in l["restop_top_objects"][:5])
                parts.append(f"top 5: {top5}")
            lines.append(f"- **{r['name']}**: " + (" | ".join(parts) if parts else "no object details"))
        lines.append("")
    else:
        lines.append("_No `DM_CTL restop` / `memory pressure census` blocks found in mined logs yet (collected in Pass 2)._")
        lines.append("")

    # Table 4: Pass 2 Gaps & Run Readiness
    lines.append("## 4. Pass 2 Gap Analysis & Capture Readiness")
    lines.append("")
    lines.append("| Priority | Game | Sw | Missing Live Signals | Routes (`.keys`) | Saves | Shader Lib (`b-*.img`) | `dm` / `run.cmd` | Ready for Pass 2? |")
    lines.append("|---|---|---:|---|---|---|---|---|---|")
    for r in rows:
        l = r["log"]
        fr = r["frames"]
        missing = []
        if not l:
            missing.append("no game.log")
        else:
            if l["peak_wired_mb"] is None and l["peak_resident_mb"] is None:
                missing.append("mem/residency")
            if l["restop_line"] is None:
                missing.append("restop breakdown")
            if l["pkg_first_uploads"] is None and not l["reg_tex_cpu_last_n"]:
                missing.append("pkg upload summary")
        if not fr or not fr["stats"]:
            missing.append("frames.tsv")
        elif "@upload_ms" not in fr["stats"] and "@reuploads" not in fr["stats"]:
            missing.append("upload/fault probes")

        rd = r["ready"]
        has_core_gap = any(x in missing for x in ("no game.log", "mem/residency", "frames.tsv"))
        if has_core_gap and rd["ready"]:
            prio = "P1 (ready)"
        elif has_core_gap and (rd["keys"] or rd["libs"]):
            prio = "P2 (partial)"
        elif has_core_gap:
            prio = "P3 (needs prep)"
        else:
            prio = "OK (restop only)" if "restop breakdown" in missing else "COMPLETE"

        keys_s = ", ".join(rd["keys"][:2]) + (f" (+{len(rd['keys'])-2})" if len(rd["keys"]) > 2 else "") if rd["keys"] else "-"
        saves_s = ", ".join(rd["saves"][:2]) if rd["saves"] else "-"
        libs_s = rd["libs"][-1] if rd["libs"] else "-"
        dm_s = f"{'Y' if rd['has_dm'] else 'N'} / {'Y' if rd['has_runcmd'] else 'N'}"
        lines.append(f"| {prio} | {r['name']} | {r['sw']} | {', '.join(missing) if missing else 'none'} | {keys_s} | {saves_s} | {libs_s} | {dm_s} | {'YES' if rd['ready'] else 'NO'} |")
    lines.append("")

    # Section 5: Source paths & extra profile keys
    lines.append("## 5. Mined Source Paths & Profile Memory Keys")
    lines.append("")
    for r in rows:
        ek = r["tsv"]["extra_mem_keys"]
        ek_s = ", ".join(f"`{k}={v}`" for k, v in ek.items()) if ek else "none"
        lp = r["log"]["path"] if r["log"] else "-"
        fp = r["frames"]["path"] if r["frames"] else "-"
        lines.append(f"- **{r['name']}** (`{r['tid']}`): profile `{r['tsv_path']}` (extra keys: {ek_s}) | log: `{lp}` | frames: `{fp}`")
    lines.append("")

    return "\n".join(lines)


def build_census(
    repo: Path = DEFAULT_REPO,
    ext: Path = DEFAULT_EXT,
    oot_work: Path = DEFAULT_OOT_WORK,
    extra_dirs: list[Path] | None = None,
) -> list[dict[str, Any]]:
    lib_info = parse_library_md(ext / "LIBRARY.md")
    logs_by_game, frames_by_game, priority_paths = scan_logs_and_frames(oot_work, ext, extra_dirs)

    rows = []
    for tid, name, sw, _ in TARGET_GAMES:
        tsv_path, tsv_src = find_game_tsv(tid, lib_info, repo=repo, ext=ext)
        tsv = parse_game_tsv(tsv_path)

        best_log = None
        best_score = -1
        all_log_parsed = []
        for lp in logs_by_game.get(tid, []):
            pd = parse_game_log(lp)
            all_log_parsed.append(pd)
            sc = log_richness_score(pd, is_priority=(lp in priority_paths))
            if sc > best_score:
                best_score = sc
                best_log = pd

        merged_log = dict(best_log) if best_log else None
        if merged_log:
            fill_keys = (
                "heap_gb", "heap_region_gb", "alias_mapped_gb", "app_pool_gb", "mode1_gb",
                "peak_wired_mb", "peak_res_set_mb", "peak_resident_mb", "peak_gpu_alloc_mb",
                "peak_pools", "pkg_first_uploads", "pkg_reuploads", "pkg_beside",
                "restop_line", "restop_why", "restop_total_objs", "restop_total_mb",
                "rec_working_set_mb", "restop_gpu_alloc_mb", "tex_cnt_mb", "heap_cnt_mb",
                "sbuf_cnt_mb", "pbuf_cnt_mb", "restop_multi_tex_addrs", "restop_multi_tex_extra",
                "restop_multi_tex_mb", "restop_small_objs", "restop_pool_residency",
                "restop_gmem_only_detail", "restop_double_held_total", "restop_single_stored",
                "restop_host_extras", "gmem_map_pools",
            )
            for pd in all_log_parsed:
                for k in fill_keys:
                    if merged_log.get(k) is None and pd.get(k) is not None:
                        merged_log[k] = pd[k]
                if not merged_log.get("restop_formats") and pd.get("restop_formats"):
                    merged_log["restop_formats"] = pd["restop_formats"]
                if not merged_log.get("restop_top_objects") and pd.get("restop_top_objects"):
                    merged_log["restop_top_objects"] = pd["restop_top_objects"]
                for k in (
                    "virt_pools", "reg_tex_cpu_writes", "reg_tex_cpu_last_n", "multi_tex_storage_lines",
                    "alias_take_over_lines", "image_heap_lines", "recycled_rt_heaps_lines", "mlock_lines",
                    "dirty_page_miss", "mem_pressure_lines",
                ):
                    merged_log[k] = max(merged_log.get(k, 0), pd.get(k, 0))

        best_fr = None
        best_fr_sc = -1
        for fp in frames_by_game.get(tid, []):
            fd = parse_frames_tsv(fp)
            sc = (
                (200 if fp in priority_paths else 0)
                + (100 if fd["steady_state"] else 0)
                + len(fd["stats"]) * 5
                + min(fd["max_frame"], 5000) // 100
            )
            if sc > best_fr_sc:
                best_fr_sc = sc
                best_fr = fd

        ready = check_pass2_readiness(tid, lib_info, repo=repo, ext=ext)
        opmode = (merged_log.get("opmode") if merged_log else None) or "unknown"
        if opmode == "unknown" and best_fr:
            opmode = detect_opmode(capture_dir=Path(best_fr["path"]).parent)
        device = (merged_log.get("device") if merged_log else None) or "unknown"
        if device == "unknown" and best_fr:
            device = detect_device(capture_dir=Path(best_fr["path"]).parent)
        rows.append({
            "tid": tid,
            "name": name,
            "sw": sw,
            "opmode": opmode,
            "device": device,
            "tsv_src": tsv_src,
            "tsv_path": str(tsv_path) if tsv_path else "-",
            "tsv": tsv,
            "log": merged_log,
            "frames": best_fr,
            "ready": ready,
        })
    return rows


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Cross-game Memory Census miner & DM_CTL restop parser")
    ap.add_argument("--log", type=Path, help="Single-log mode: inspect one game.log and print summary")
    ap.add_argument("--frames", type=Path, help="Optional frames.tsv companion for --log mode")
    ap.add_argument("--extra-dir", type=Path, action="append", default=[], help="Extra capture dir to prioritize (repeatable)")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT_MD, help="Output Markdown path (use '-' for stdout)")
    ap.add_argument("--json", dest="json_out", type=Path, help="Optional JSON output path")
    ap.add_argument("--title", default="Cross-Game Memory Census — Pass 1 (Zero-Run Mining)", help="Markdown report title")
    ap.add_argument("--repo", type=Path, default=DEFAULT_REPO, help="Path to nxnative repo")
    ap.add_argument("--ext", type=Path, default=DEFAULT_EXT, help="Path to 2TB nxnative-external dir")
    ap.add_argument("--oot-work", type=Path, default=DEFAULT_OOT_WORK, help="Path to OoT work dir")
    args = ap.parse_args(argv)

    if args.log:
        if not args.log.is_file():
            print(f"error: log file not found: {args.log}", file=sys.stderr)
            return 2
        d = parse_game_log(args.log)
        fr = parse_frames_tsv(args.frames) if args.frames and args.frames.is_file() else None
        if not fr and (args.log.parent / "frames.tsv").is_file():
            fr = parse_frames_tsv(args.log.parent / "frames.tsv")
        print(format_single_log_report(d, fr))
        if args.json_out:
            args.json_out.parent.mkdir(parents=True, exist_ok=True)
            args.json_out.write_text(json.dumps({"log": d, "frames": fr}, indent=2) + "\n")
        return 0

    rows = build_census(repo=args.repo, ext=args.ext, oot_work=args.oot_work, extra_dirs=args.extra_dir)
    md = render_markdown(rows, title=args.title)

    if str(args.out) == "-":
        print(md)
    else:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(md)
        print(f"Wrote {args.out} ({len(rows)} games)")

    if args.json_out:
        args.json_out.parent.mkdir(parents=True, exist_ok=True)
        args.json_out.write_text(json.dumps(rows, indent=2) + "\n")
        print(f"Wrote {args.json_out}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
