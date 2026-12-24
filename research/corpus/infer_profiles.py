#!/usr/bin/env python3
"""Infer engine & rendering style for all game profiles in dm/games/ and update game.tsv.

Sources (in priority order):
  Engine:
    1. Existing `engine` key in dm/games/<id>/game.tsv (preserved unless --force)
    2. dm/games/README.md Games table (`Engine` column; inherited via `program_of` for sub-programs)

  Render style:
    1. Existing `render_style` key in game.tsv with manual/passdump source (preserved unless --force)
    2. Profile README.md explicit rendering-architecture statements (visbuf, hybrid, deferred, forward, 2d)
    3. pso_manifest.tsv.gz (or .tsv) MRT analysis of opaque depth-tested render pipelines:
       - deferred:     >=3 active color targets >=5% of opaque depth PSOs (>=5 unique FS) or >=15% (>=3 FS)
       - deferred_2rt: 2 active color targets >=30% of opaque depth PSOs (>=20 unique FS; thin G-buffer)
       - forward:      depth-tested opaque PSOs, mostly 1 color target
       - 2d:           no depth-tested opaque color PSOs

Usage:
  python3 -B research/corpus/infer_profiles.py             # dry-run summary
  python3 -B research/corpus/infer_profiles.py --write     # update dm/games/*/game.tsv
  python3 -B research/corpus/infer_profiles.py --write --game 0100000000010000
"""
from __future__ import annotations

import argparse
import gzip
import pathlib
import re
import struct
from collections import Counter
from typing import Any, Dict, List, Optional, Tuple

CORPUS_DIR = pathlib.Path(__file__).resolve().parent
REPO_ROOT = CORPUS_DIR.parent.parent
DM_GAMES_DIR = REPO_ROOT / "dm" / "games"

TID_RE = re.compile(r"^[0-9A-Fa-f]{16}$")

# Strict rendering-architecture patterns for profile README.md
RE_DEFERRED = re.compile(
    r"\b(?:deferred\s+(?:render\w*|shad\w*|light\w*|pass\w*|pipeline|path|g-?buffer|compos\w*|decals?)"
    r"|g-?buffer(?:s)?\b"
    r"|hybrid\s+deferred"
    r"|tiled\s+deferred"
    r"|clustered\s+deferred"
    r"|light\s+pre-?pass)\b",
    re.I,
)
RE_FORWARD = re.compile(
    r"\b(?:forward\+?\s*(?:render\w*|shad\w*|pass\w*|pipeline|path|light\w*)"
    r"|tiled\s+forward"
    r"|clustered\s+forward"
    r"|pure\s+forward"
    r"|forward-only)\b",
    re.I,
)
RE_VISBUF = re.compile(r"\b(?:visibility\s+buffer|visbuffer)\b", re.I)
RE_2D = re.compile(r"\b(?:2d\s+(?:engine|renderer|game|rendering|pixel-art|platformer|sprites?))\b", re.I)


def normalize_engine_family(engine: Optional[str]) -> str:
    """Map a free-text Engine description to a canonical engine family name."""
    if not engine or engine.strip() in ("", "-", "—", "?"):
        return "unknown"
    el = engine.lower()
    if "unity" in el:
        return "Unity"
    if "unreal" in el or re.search(r"\bue[345]\b", el):
        return "Unreal Engine"
    if "sead" in el or "agl" in el or "nintendo epd" in el or "epd" in el:
        return "Nintendo EPD"
    if "bezel" in el:
        return "NintendoWare Bezel"
    if "nintendoware" in el and ("intelligent systems" not in el and "grezzo" not in el and "hal" not in el and "camelot" not in el):
        return "NintendoWare"
    if "ktgl" in el or "koei tecmo" in el:
        return "KTGL"
    if "re engine" in el:
        return "RE Engine"
    if "mt framework" in el:
        return "MT Framework"
    if "platinum" in el:
        return "PlatinumGames"
    if "monolith" in el:
        return "Monolith"
    if "monogame" in el or "fna" in el:
        return "MonoGame / FNA"
    if "gamemaker" in el:
        return "GameMaker"
    if "snowdrop" in el:
        return "Snowdrop"
    if "idtech" in el or "id tech" in el:
        return "idTech"
    if "redengine" in el:
        return "REDengine"
    if "rage" in el or "rockstar" in el:
        return "RAGE"
    if "frostbite" in el:
        return "Frostbite"
    if "source" in el and "valve" in el:
        return "Source"
    if "phyre" in el:
        return "PhyreEngine"
    if "atlus" in el or "gfd" in el:
        return "Atlus GFD"
    if "vanillaware" in el:
        return "Vanillaware"
    if "retro studios" in el or "retro engine" in el:
        return "Retro Studios"
    if "intelligent systems" in el:
        return "Intelligent Systems"
    if "mercurysteam" in el:
        return "MercurySteam"
    if "next level games" in el:
        return "Next Level Games"
    if "hal laboratory" in el:
        return "HAL Laboratory"
    if "game freak" in el or "trinity" in el:
        return "Game Freak"
    if "god" in el and "godot" in el:
        return "Godot"
    if "hagi" in el:
        return "NERD Hagi"
    if "heaps" in el or "hashlink" in el:
        return "Heaps"
    if "löve" in el or "love2d" in el or "love-nx" in el:
        return "LOVE"
    if "steamworld" in el:
        return "SteamWorld"
    if "phx" in el or "aurora" in el:
        return "phx / Aurora"
    if "supergiant" in el:
        return "Supergiant"
    return "Other"


def parse_dm_games_readme(readme_path: pathlib.Path) -> Dict[str, Dict[str, str]]:
    """Parse dm/games/README.md Games table -> {title_id: {name, engine, gfx_api}}."""
    out: Dict[str, Dict[str, str]] = {}
    if not readme_path.is_file():
        return out
    in_table = False
    re_link = re.compile(r"^\[([^\]]+)\]\([^)]+\)$")
    for raw in readme_path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("| Game | Title ID |"):
            in_table = True
            continue
        if in_table:
            if not line.startswith("|"):
                break
            if re.match(r"^\|[\s:\-\|]+\|$", line):
                continue
            cols = [c.strip() for c in line.strip("|").split("|")]
            if len(cols) < 6:
                continue
            tid = cols[1].strip("` ").upper()
            if not TID_RE.match(tid):
                continue
            m = re_link.match(cols[0])
            name = m.group(1).strip() if m else cols[0]
            eng = cols[4].strip()
            if eng in ("", "-", "—", "?"):
                eng = ""
            out[tid] = {
                "name": name,
                "engine": eng,
                "gfx_api": cols[5].strip(),
            }
    return out


def read_game_tsv_kv(path: pathlib.Path) -> Dict[str, str]:
    """Read single-valued keys from game.tsv."""
    out: Dict[str, str] = {}
    if not path.is_file():
        return out
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split("\t", 1)
        if len(parts) == 2:
            out[parts[0].strip()] = parts[1].strip()
    return out


def infer_from_readme(readme_path: pathlib.Path) -> Optional[str]:
    """Return explicit rendering style from a profile README.md, or None."""
    if not readme_path.is_file():
        return None
    txt = readme_path.read_text(encoding="utf-8", errors="replace")
    has_vis = bool(RE_VISBUF.search(txt))
    has_def = bool(RE_DEFERRED.search(txt))
    has_fwd = bool(RE_FORWARD.search(txt))
    has_2d = bool(RE_2D.search(txt))
    if has_vis:
        return "visbuf"
    if has_def and has_fwd:
        return "hybrid"
    if has_def:
        return "deferred"
    if has_fwd:
        return "forward"
    if has_2d:
        return "2d"
    return None


def analyze_pso_manifest(game_dir: pathlib.Path) -> Optional[Dict[str, Any]]:
    """Decode pso_manifest.tsv.gz (or .tsv) and compute opaque depth-tested MRT counts."""
    gz_path = game_dir / "pso_manifest.tsv.gz"
    raw_path = game_dir / "pso_manifest.tsv"
    if gz_path.is_file():
        opener = lambda: gzip.open(gz_path, "rt", encoding="utf-8", errors="replace")
    elif raw_path.is_file():
        opener = lambda: raw_path.open("r", encoding="utf-8", errors="replace")
    else:
        return None

    n_r = 0
    depth_psos = 0
    od_rt1 = 0
    od_rt2 = 0
    od_rt3plus = 0
    fs_rt1 = set()
    fs_rt2 = set()
    fs_rt3plus = set()

    with opener() as f:
        for line in f:
            if not line.startswith("R\t"):
                continue
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            hx = parts[1].strip()
            if len(hx) < 320:
                continue
            try:
                b = bytes.fromhex(hx)
            except ValueError:
                continue
            n_r += 1
            fs_name = b[24:48].split(b"\x00", 1)[0]
            cfmt = struct.unpack_from("<8I", b, 104)
            dfmt, _sfmt, _samples, blend_en, chmask, _a2c = struct.unpack_from("<6I", b, 136)
            active_rt = 0
            for i in range(8):
                if cfmt[i] != 0 and ((chmask >> (4 * i)) & 0xF) != 0:
                    active_rt += 1
            if dfmt != 0:
                depth_psos += 1
                if active_rt > 0 and blend_en == 0:
                    if active_rt == 1:
                        od_rt1 += 1
                        fs_rt1.add(fs_name)
                    elif active_rt == 2:
                        od_rt2 += 1
                        fs_rt2.add(fs_name)
                    else:
                        od_rt3plus += 1
                        fs_rt3plus.add(fs_name)

    return {
        "n_r": n_r,
        "depth_psos": depth_psos,
        "od_rt1": od_rt1,
        "od_rt2": od_rt2,
        "od_rt3plus": od_rt3plus,
        "u_fs_rt1": len(fs_rt1),
        "u_fs_rt2": len(fs_rt2),
        "u_fs_rt3plus": len(fs_rt3plus),
    }


def classify_pso_stats(st: Optional[Dict[str, Any]]) -> Optional[str]:
    """Classify rendering style from analyze_pso_manifest() output."""
    if st is None or st["n_r"] == 0:
        return None
    if st["depth_psos"] == 0:
        return "2d"
    tot_od = st["od_rt1"] + st["od_rt2"] + st["od_rt3plus"]
    if tot_od == 0:
        return "2d"
    frac3 = st["od_rt3plus"] / tot_od
    frac2 = st["od_rt2"] / tot_od
    if (frac3 >= 0.05 and st["u_fs_rt3plus"] >= 5) or (frac3 >= 0.15 and st["u_fs_rt3plus"] >= 3):
        return "deferred"
    if frac2 >= 0.30 and st["u_fs_rt2"] >= 20:
        return "deferred_2rt"
    return "forward"


def update_game_tsv_text(text: str, updates: Dict[str, str]) -> Tuple[str, bool]:
    """Insert or update key<TAB>value rows in game.tsv text under Identity block.

    Returns (new_text, changed).
    """
    if not updates:
        return text, False
    lines = text.splitlines(keepends=True)
    # Detect newline style
    nl = "\n"
    for l in lines:
        if l.endswith("\r\n"):
            nl = "\r\n"
            break

    # First pass: update any existing keys in-place
    remaining = dict(updates)
    new_lines: List[str] = []
    for l in lines:
        stripped = l.strip()
        if stripped and not stripped.startswith("#") and "\t" in l:
            k = l.split("\t", 1)[0].strip()
            if k in remaining:
                new_lines.append(f"{k}\t{remaining.pop(k)}{nl}")
                continue
        new_lines.append(l)

    if remaining:
        # Find insertion index: right after the last of (program_id, program_of, title_id)
        insert_idx = None
        for idx, l in enumerate(new_lines):
            stripped = l.strip()
            if stripped and not stripped.startswith("#") and "\t" in l:
                k = l.split("\t", 1)[0].strip()
                if k in ("title_id", "program_id", "program_of", "engine", "render_style", "render_style_source"):
                    insert_idx = idx + 1
        if insert_idx is None:
            insert_idx = len(new_lines)
        # Keep deterministic key order
        key_order = ["engine", "render_style", "render_style_source"]
        to_insert = []
        for k in key_order:
            if k in remaining:
                to_insert.append(f"{k}\t{remaining.pop(k)}{nl}")
        for k, v in remaining.items():
            to_insert.append(f"{k}\t{v}{nl}")
        new_lines[insert_idx:insert_idx] = to_insert

    out_text = "".join(new_lines)
    return out_text, (out_text != text)


def infer_all(
    games_dir: pathlib.Path = DM_GAMES_DIR,
    only_tids: Optional[List[str]] = None,
    write: bool = False,
    force: bool = False,
) -> Dict[str, Any]:
    readme_meta = parse_dm_games_readme(games_dir / "README.md")
    dirs = sorted(
        d for d in games_dir.iterdir()
        if d.is_dir() and TID_RE.match(d.name) and (d / "game.tsv").is_file()
    )
    if only_tids:
        want = {t.upper() for t in only_tids}
        dirs = [d for d in dirs if d.name.upper() in want]

    counts = Counter()
    style_counts = Counter()
    source_counts = Counter()
    changed_files: List[str] = []

    for d in dirs:
        tid = d.name.upper()
        tsv_path = d / "game.tsv"
        kv = read_game_tsv_kv(tsv_path)
        updates: Dict[str, str] = {}

        # 1. Engine
        cur_eng = kv.get("engine", "").strip()
        if not cur_eng or force:
            eng = readme_meta.get(tid, {}).get("engine", "")
            if not eng and "program_of" in kv:
                parent_tid = kv["program_of"].strip().upper()
                eng = readme_meta.get(parent_tid, {}).get("engine", "")
            if eng:
                updates["engine"] = eng
                counts["engine_set"] += 1
        else:
            counts["engine_kept"] += 1

        # 2. Render style
        cur_style = kv.get("render_style", "").strip()
        cur_src = kv.get("render_style_source", "").strip()
        preserve = bool(cur_style) and (not force) and (cur_src in ("passdump", "manual", ""))
        if not preserve:
            style = infer_from_readme(d / "README.md")
            src = "readme" if style else ""
            if not style:
                st = analyze_pso_manifest(d)
                style = classify_pso_stats(st)
                src = "pso_mrt" if style else ""
            if style:
                updates["render_style"] = style
                updates["render_style_source"] = src
                style_counts[style] += 1
                source_counts[src] += 1
            else:
                style_counts["unknown"] += 1
                source_counts["none"] += 1
        else:
            style_counts[cur_style] += 1
            source_counts[cur_src or "existing"] += 1

        if updates:
            old_txt = tsv_path.read_text(encoding="utf-8", errors="replace")
            new_txt, changed = update_game_tsv_text(old_txt, updates)
            if changed:
                counts["files_changed"] += 1
                changed_files.append(tid)
                if write:
                    tsv_path.write_text(new_txt, encoding="utf-8")

    return {
        "profiles_scanned": len(dirs),
        "counts": dict(counts),
        "style_counts": dict(style_counts),
        "source_counts": dict(source_counts),
        "changed_files": changed_files,
        "wrote": write,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Infer engine & render_style for dm/games/*/game.tsv")
    ap.add_argument("--games-dir", type=pathlib.Path, default=DM_GAMES_DIR)
    ap.add_argument("--game", action="append", help="Restrict to specific title ID(s)")
    ap.add_argument("--write", action="store_true", help="Write changes into dm/games/*/game.tsv")
    ap.add_argument("--force", action="store_true", help="Re-infer and overwrite existing keys")
    args = ap.parse_args()

    res = infer_all(args.games_dir, only_tids=args.game, write=args.write, force=args.force)
    mode = "WROTE" if args.write else "DRY-RUN"
    print(f"[{mode}] Scanned {res['profiles_scanned']} profiles; changed={res['counts'].get('files_changed', 0)}")
    print(f"  Engine: {res['counts']}")
    print(f"  Render styles: {res['style_counts']}")
    print(f"  Render style sources: {res['source_counts']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
