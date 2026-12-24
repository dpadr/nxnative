#!/usr/bin/env python3
"""Central research corpus SQLite database and CLI.

Auto-builds `research/corpus/corpus.db` from committed toolkit research snapshots
whenever any source file is newer than the database:
  - research/census/corpus/summary.tsv            -> shader_msl
  - research/sm86/corpus/summary.tsv              -> shader_sm86
  - research/passdump-census/corpus/summary.tsv   -> passdumps
  - research/mem-census/reports/memory_census_pass2.json (fallback pass1) -> memory
  - research/corpus/reports/cpu_census.json       -> cpu
  - research/frame-eff/reports/phase0_census.md   -> frame_eff
  - dm/games/<title_id>/smoke.tsv (+ --library)   -> routes
  - Optional --library PATH (LIBRARY.md)          -> enriches games metadata

Python 3.9+, standard library + sqlite3 only, zero hardcoded local paths.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple

CORPUS_DIR = Path(__file__).resolve().parent
RESEARCH_DIR = CORPUS_DIR.parent
DEFAULT_DB = CORPUS_DIR / "corpus.db"
ALIASES_PATH = CORPUS_DIR / "aliases.json"

# Built-in fallback aliases (canonical source is research/corpus/aliases.json)
_FALLBACK_ALIASES: Dict[str, str] = {
    "oot": "0400486024DEC000",
    "pragmata": "0400C76024710000",
    "orbitals": "040032B023CA4000",
    "dk": "040074A01BF12000",
    "dkb": "040074A01BF12000",
    "sr": "0400380020056000",
    "mkw": "0400C3F00006E000",
    "kar": "040077201BE50000",
    "cp2077": "0400DDB020648000",
}


def load_aliases(aliases_path: Path = ALIASES_PATH) -> Dict[str, str]:
    """Load canonical game alias -> title_id map from aliases.json."""
    out = dict(_FALLBACK_ALIASES)
    if aliases_path.is_file():
        try:
            data = json.loads(aliases_path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k, v in data.items():
                    if isinstance(k, str) and isinstance(v, str) and v.strip():
                        out[k.strip().lower()] = v.strip().upper()
        except (OSError, ValueError):
            pass
    return out


FRAME_EFF_ALIASES: Dict[str, str] = load_aliases()

TID_RE = re.compile(r"^[0-9A-Fa-f]{16}$")


def normalize_opmode(val: Any, hint: str = "") -> str:
    """Normalize opmode string to 'handheld' | 'docked' | 'unknown'."""
    if val is not None:
        s = str(val).strip().lower()
        if "docked" in s or s in ("1", "console"):
            return "docked"
        if "handheld" in s or s == "0":
            return "handheld"
    if hint:
        h = hint.lower()
        if "docked" in h:
            return "docked"
        if "handheld" in h:
            return "handheld"
    return "unknown"


def normalize_device(val: Any) -> str:
    """Normalize host device string (e.g. 'Apple M2', 'Apple M2 (16 GB)', or 'unknown')."""
    if val is None:
        return "unknown"
    s = re.sub(r"\s+", " ", str(val).strip())
    if not s or s.lower() in ("-", "—", "?", "none", "null", "unknown"):
        return "unknown"
    return s


def _float(val: Any) -> Optional[float]:
    if val is None:
        return None
    s = str(val).strip().rstrip("%")
    if not s or s in ("-", "—", "?", "None", "null"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def _int(val: Any) -> Optional[int]:
    f = _float(val)
    return int(round(f)) if f is not None else None


def source_paths(research_dir: Path = RESEARCH_DIR, library_path: Optional[Path] = None) -> Dict[str, Path]:
    mem_p2 = research_dir / "mem-census/reports/memory_census_pass2.json"
    mem_p1 = research_dir / "mem-census/reports/memory_census_pass1.json"
    paths: Dict[str, Path] = {
        "shader_msl": research_dir / "census/corpus/summary.tsv",
        "shader_sm86": research_dir / "sm86/corpus/summary.tsv",
        "passdumps": research_dir / "passdump-census/corpus/summary.tsv",
        "memory": mem_p2 if mem_p2.is_file() else mem_p1,
        "cpu": research_dir / "corpus/reports/cpu_census.json",
        "frame_eff": research_dir / "frame-eff/reports/phase0_census.md",
        "aliases": research_dir / "corpus/aliases.json",
        "dm_games_readme": research_dir.parent / "dm/games/README.md",
        "dm_games_dir": research_dir.parent / "dm/games",
    }
    if library_path is not None:
        paths["library"] = library_path
    return paths


def newest_source_mtime(research_dir: Path = RESEARCH_DIR, library_path: Optional[Path] = None) -> float:
    newest = 0.0
    for key, p in source_paths(research_dir, library_path).items():
        if key == "dm_games_dir":
            if p.is_dir():
                for child in p.glob("*/smoke.tsv"):
                    if child.is_file():
                        newest = max(newest, child.stat().st_mtime)
                for child in p.glob("*/game.tsv"):
                    if child.is_file():
                        newest = max(newest, child.stat().st_mtime)
        elif p.is_file():
            newest = max(newest, p.stat().st_mtime)
    return newest


def parse_library_md(path: Path) -> Dict[str, Dict[str, Any]]:
    """Parse LIBRARY.md summary table into {title_id: metadata_dict}."""
    out: Dict[str, Dict[str, Any]] = {}
    if not path.is_file():
        return out
    in_table = False
    headers: List[str] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("| Game | Title ID |"):
            in_table = True
            headers = [c.strip().lower() for c in line.strip("|").split("|")]
            continue
        if in_table:
            if not line.startswith("|"):
                break
            if re.match(r"^\|[\s:\-\|]+\|$", line):
                continue
            cols = [c.strip() for c in line.strip("|").split("|")]
            if len(cols) < 2:
                continue
            row = dict(zip(headers, cols))
            tid = row.get("title id", "").strip("` ").upper()
            if not TID_RE.match(tid):
                continue
            sw_s = row.get("switch", "") or row.get("sw", "")
            out[tid] = {
                "title_id": tid,
                "name": row.get("game", "").strip(),
                "sw_gen": _int(sw_s),
                "engine": row.get("engine", "").strip() or None,
                "gfx_api": row.get("graphics", "").strip() or None,
                "tags": row.get("tags", "").strip() or None,
                "lib_census": row.get("census", "").strip() or None,
                "lib_testpack": row.get("testpack", "").strip() or None,
                "lib_passdumps": row.get("passdumps", "").strip() or None,
                "lib_routes": row.get("regress", "").strip() or None,
                "lib_fsbench": row.get("fsbench", "").strip() or None,
                "lib_run_prep": row.get("run prep", "").strip() or None,
                "lib_boots": row.get("boots", "").strip() or None,
                "lib_shader_analysis": row.get("shader analysis", "").strip() or None,
            }
    return out


def parse_dm_games_readme(path: Path) -> Dict[str, Dict[str, Any]]:
    """Parse dm/games/README.md Games table into {title_id: metadata_dict}."""
    out: Dict[str, Dict[str, Any]] = {}
    if not path.is_file():
        return out
    in_table = False
    re_md_link = re.compile(r"^\[([^\]]+)\]\([^)]+\)$")
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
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
            name_raw = cols[0].strip()
            m = re_md_link.match(name_raw)
            name = m.group(1).strip() if m else name_raw
            sw_gen = 2 if tid.startswith("0400") else (1 if tid.startswith("0100") else None)
            out[tid] = {
                "title_id": tid,
                "name": name,
                "sw_gen": sw_gen,
                "engine": cols[4].strip() or None,
                "gfx_api": cols[5].strip() or None,
            }
    return out


def parse_frame_eff_md(path: Path, aliases: Optional[Dict[str, str]] = None) -> List[Dict[str, Any]]:
    """Parse Phase 0 summary table from research/frame-eff/reports/phase0_census.md."""
    rows: List[Dict[str, Any]] = []
    if not path.is_file():
        return rows
    alias_map = aliases if aliases is not None else FRAME_EFF_ALIASES
    in_table = False
    headers: List[str] = []
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if line.startswith("| Game/Run |"):
            in_table = True
            headers = [c.strip().lower() for c in line.strip("|").split("|")]
            continue
        if in_table:
            if not line.startswith("|"):
                break
            if re.match(r"^\|[\s:\-\|]+\|$", line):
                continue
            cols = [c.strip() for c in line.strip("|").split("|")]
            if len(cols) < 12:
                continue
            row_map = dict(zip(headers, cols))
            run_key = cols[0]
            prefix = run_key.split("-", 1)[0].lower()
            tid = alias_map.get(prefix)
            if tid is None and TID_RE.match(run_key):
                tid = run_key.upper()
            opmode = normalize_opmode(row_map.get("opmode"), hint=run_key)
            device = normalize_device(row_map.get("device"))
            rows.append({
                "title_id": tid or run_key,
                "run_key": run_key,
                "opmode": opmode,
                "device": device,
                "frames": _int(row_map.get("frames", cols[1])),
                "cb_f": _float(row_map.get("cb/f", cols[2])),
                "rp_f": _float(row_map.get("rp/f", cols[3])),
                "cs_f": _float(row_map.get("cs/f", cols[4])),
                "blit_f": _float(row_map.get("blit/f", cols[5])),
                "non_rt_rp_pct": _float(row_map.get("non-rt rp%", cols[6])),
                "non_rt_mb_f": _float(row_map.get("non-rt mb/f", cols[7])),
                "res_ms_f": _float(row_map.get("res ms/f", cols[8])),
                "res_max_us": _int(row_map.get("res max us", cols[9])),
                "stage_all_ge5": _int(row_map.get("stageall>=5/f", cols[10])),
                "phase1_gate": row_map.get("phase 1 gate", cols[11]),
            })
    return rows


SCHEMA_SQL = """
CREATE TABLE meta (
    key TEXT PRIMARY KEY,
    value TEXT
);

CREATE TABLE games (
    title_id TEXT PRIMARY KEY,
    name TEXT,
    sw_gen INTEGER,
    engine TEXT,
    engine_family TEXT,
    render_style TEXT,
    render_style_source TEXT,
    gfx_api TEXT,
    tags TEXT,
    has_profile INTEGER NOT NULL DEFAULT 0,
    in_library INTEGER NOT NULL DEFAULT 0,
    lib_census TEXT,
    lib_testpack TEXT,
    lib_passdumps TEXT,
    lib_routes TEXT,
    lib_fsbench TEXT,
    lib_run_prep TEXT,
    lib_boots TEXT,
    lib_shader_analysis TEXT
);
CREATE INDEX idx_games_engine_family ON games(engine_family);
CREATE INDEX idx_games_render_style ON games(render_style);

CREATE TABLE shader_msl (
    title_id TEXT NOT NULL,
    game TEXT,
    name TEXT,
    chain TEXT,
    stage TEXT NOT NULL,
    metric TEXT NOT NULL,
    shaders INTEGER,
    hits INTEGER
);
CREATE INDEX idx_shader_msl_tid ON shader_msl(title_id, stage, metric);

CREATE TABLE shader_sm86 (
    title_id TEXT NOT NULL,
    game TEXT,
    arch TEXT,
    scope TEXT,
    stage TEXT NOT NULL,
    shaders INTEGER,
    ok INTEGER,
    unknown_ops INTEGER,
    errors INTEGER,
    insts_total INTEGER,
    insts_med REAL,
    insts_p90 REAL,
    insts_p99 REAL,
    regs_med REAL,
    regs_p90 REAL,
    regs_gt64_pct REAL,
    regs_gt128_pct REAL,
    pred_pct REAL,
    cbuf_inline_pct REAL,
    raw_mem_pct REAL,
    ldg_ops INTEGER,
    stg_ops INTEGER,
    lmem_pct REAL,
    smem_pct REAL,
    bar_pct REAL,
    warp_pct REAL,
    atom_pct REAL,
    fp16_any_pct REAL,
    fp16_ge10_pct REAL,
    tex_pct REAL,
    top_cats TEXT
);
CREATE INDEX idx_shader_sm86_tid ON shader_sm86(title_id, stage);

CREATE TABLE passdumps (
    title_id TEXT NOT NULL,
    scene TEXT NOT NULL,
    passdump TEXT NOT NULL,
    opmode TEXT NOT NULL DEFAULT 'unknown',
    device TEXT NOT NULL DEFAULT 'unknown',
    frames INTEGER,
    passes REAL,
    total_mb_f REAL,
    hoist_p1_cnt REAL,
    hoist_p1_mb REAL,
    hoist_p3_cnt REAL,
    hoist_p3_mb REAL,
    hoist_p4_cnt REAL,
    hoist_p4_mb REAL,
    hoist_haz_cnt REAL,
    hoist_haz_mb REAL,
    rt_texu_unk_cnt REAL,
    rt_texu_unk_mb REAL,
    rt_texu_cln_cnt REAL,
    rt_texu_cln_mb REAL,
    sub_depth_pre_cnt REAL,
    sub_depth_pre_mb REAL,
    sub_depth_drp_cnt REAL,
    sub_depth_drp_mb REAL,
    dd_clr_cnt REAL,
    dd_clr_mb REAL,
    dd_eofd_cnt REAL,
    dd_eofd_mb REAL,
    dead_load_c_cnt REAL,
    dead_load_c_mb REAL,
    dead_load_d_cnt REAL,
    dead_load_d_mb REAL,
    op_end_direct_cnt REAL,
    op_end_direct_mb REAL,
    mdx_cnt REAL,
    mdx_mb REAL,
    pass_split_cnt REAL,
    pass_split_mb REAL,
    zpre_clean_draws REAL,
    zpre_read_draws REAL
);
CREATE INDEX idx_passdumps_tid ON passdumps(title_id);

CREATE TABLE memory (
    title_id TEXT PRIMARY KEY,
    name TEXT,
    sw_gen INTEGER,
    opmode TEXT NOT NULL DEFAULT 'unknown',
    device TEXT NOT NULL DEFAULT 'unknown',
    tsv_src TEXT,
    heap_gb REAL,
    alias_mapped_gb REAL,
    app_pool_gb REAL,
    peak_resident_mb REAL,
    peak_gpu_alloc_mb REAL,
    peak_wired_mb REAL,
    min_free_mb REAL,
    restop_total_mb REAL,
    restop_total_objs INTEGER,
    rec_working_set_mb REAL,
    mem_pressure_lines INTEGER,
    ready INTEGER,
    log_mtime TEXT
);

CREATE TABLE cpu (
    title_id TEXT PRIMARY KEY,
    game TEXT,
    date TEXT,
    opmode TEXT NOT NULL DEFAULT 'unknown',
    device TEXT NOT NULL DEFAULT 'unknown',
    binary TEXT,
    host_git_sha TEXT,
    dmsh_chain TEXT,
    enc_thread INTEGER,
    replay_mode TEXT,
    settings_summary TEXT,
    n_frames INTEGER,
    frame_ms REAL,
    gpu_ms REAL,
    sub_cpu_ms REAL,
    draws REAL,
    nq_total INTEGER,
    nq_idle INTEGER,
    nq_active INTEGER,
    dm_encode_active_pct REAL,
    dm_ub_copy_active_pct REAL,
    staleness_count INTEGER,
    top_bucket TEXT,
    top_bucket_pct REAL
);

CREATE TABLE frame_eff (
    title_id TEXT NOT NULL,
    run_key TEXT PRIMARY KEY,
    opmode TEXT NOT NULL DEFAULT 'unknown',
    device TEXT NOT NULL DEFAULT 'unknown',
    frames INTEGER,
    cb_f REAL,
    rp_f REAL,
    cs_f REAL,
    blit_f REAL,
    non_rt_rp_pct REAL,
    non_rt_mb_f REAL,
    res_ms_f REAL,
    res_max_us INTEGER,
    stage_all_ge5 INTEGER,
    phase1_gate TEXT
);
CREATE INDEX idx_frame_eff_tid ON frame_eff(title_id);

CREATE TABLE routes (
    title_id TEXT NOT NULL,
    route_name TEXT NOT NULL,
    keys_path TEXT NOT NULL,
    has_readme INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (title_id, route_name)
);
"""


def build_db(
    db_path: Path = DEFAULT_DB,
    research_dir: Path = RESEARCH_DIR,
    library_path: Optional[Path] = None,
) -> Path:
    srcs = source_paths(research_dir, library_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = db_path.with_suffix(".db.tmp")
    if tmp_path.exists():
        tmp_path.unlink()

    con = sqlite3.connect(str(tmp_path))
    try:
        con.executescript(SCHEMA_SQL)
        games: Dict[str, Dict[str, Any]] = {}

        def ensure_game(tid: str, name: Optional[str] = None, sw_gen: Optional[int] = None) -> None:
            t = tid.strip().upper()
            if not t:
                return
            g = games.setdefault(t, {"title_id": t, "name": None, "sw_gen": None, "in_library": 0})
            if name and not g["name"]:
                g["name"] = name.strip()
            if sw_gen is not None and g["sw_gen"] is None:
                g["sw_gen"] = sw_gen
            elif g["sw_gen"] is None and TID_RE.match(t):
                if t.startswith("0400"):
                    g["sw_gen"] = 2
                elif t.startswith("0100"):
                    g["sw_gen"] = 1

        # 0. Optional LIBRARY.md metadata + dm/games/README.md fallback metadata
        dm_games_meta = parse_dm_games_readme(srcs["dm_games_readme"])
        aliases = load_aliases(srcs["aliases"])
        if library_path and library_path.is_file():
            for tid, meta in parse_library_md(library_path).items():
                games[tid] = dict(meta, in_library=1)

        # 1. shader_msl (research/census/corpus/summary.tsv)
        p_msl = srcs["shader_msl"]
        if p_msl.is_file():
            with p_msl.open(encoding="utf-8", errors="replace") as f:
                rows = []
                for r in csv.DictReader(f, delimiter="\t"):
                    tid = (r.get("title_id") or r.get("game") or "").strip().upper()
                    if not tid:
                        continue
                    ensure_game(tid, r.get("name"))
                    rows.append((
                        tid,
                        r.get("game"),
                        r.get("name"),
                        r.get("chain"),
                        r.get("stage", ""),
                        r.get("metric", ""),
                        _int(r.get("shaders")),
                        _int(r.get("hits")),
                    ))
                con.executemany(
                    "INSERT INTO shader_msl VALUES (?,?,?,?,?,?,?,?)",
                    rows,
                )

        # 2. shader_sm86 (research/sm86/corpus/summary.tsv)
        p_sm86 = srcs["shader_sm86"]
        if p_sm86.is_file():
            with p_sm86.open(encoding="utf-8", errors="replace") as f:
                rows = []
                for r in csv.DictReader(f, delimiter="\t"):
                    tid = (r.get("title_id") or "").strip().upper()
                    if not tid:
                        continue
                    ensure_game(tid, r.get("game"))
                    rows.append((
                        tid,
                        r.get("game"),
                        r.get("arch"),
                        r.get("scope"),
                        r.get("stage", ""),
                        _int(r.get("shaders")),
                        _int(r.get("ok")),
                        _int(r.get("unknown_ops")),
                        _int(r.get("errors")),
                        _int(r.get("insts_total")),
                        _float(r.get("insts_med")),
                        _float(r.get("insts_p90")),
                        _float(r.get("insts_p99")),
                        _float(r.get("regs_med")),
                        _float(r.get("regs_p90")),
                        _float(r.get("regs_gt64_pct")),
                        _float(r.get("regs_gt128_pct")),
                        _float(r.get("pred_pct")),
                        _float(r.get("cbuf_inline_pct")),
                        _float(r.get("raw_mem_pct")),
                        _int(r.get("ldg_ops")),
                        _int(r.get("stg_ops")),
                        _float(r.get("lmem_pct")),
                        _float(r.get("smem_pct")),
                        _float(r.get("bar_pct")),
                        _float(r.get("warp_pct")),
                        _float(r.get("atom_pct")),
                        _float(r.get("fp16_any_pct")),
                        _float(r.get("fp16_ge10_pct")),
                        _float(r.get("tex_pct")),
                        r.get("top_cats"),
                    ))
                con.executemany(
                    "INSERT INTO shader_sm86 VALUES (" + ",".join(["?"] * 31) + ")",
                    rows,
                )

        # 3. passdumps (research/passdump-census/corpus/summary.tsv)
        p_pd = srcs["passdumps"]
        if p_pd.is_file():
            pd_cols = [
                "frames", "passes", "total_mb_f",
                "hoist_p1_cnt", "hoist_p1_mb", "hoist_p3_cnt", "hoist_p3_mb",
                "hoist_p4_cnt", "hoist_p4_mb", "hoist_haz_cnt", "hoist_haz_mb",
                "rt_texu_unk_cnt", "rt_texu_unk_mb", "rt_texu_cln_cnt", "rt_texu_cln_mb",
                "sub_depth_pre_cnt", "sub_depth_pre_mb", "sub_depth_drp_cnt", "sub_depth_drp_mb",
                "dd_clr_cnt", "dd_clr_mb", "dd_eofd_cnt", "dd_eofd_mb",
                "dead_load_c_cnt", "dead_load_c_mb", "dead_load_d_cnt", "dead_load_d_mb",
                "op_end_direct_cnt", "op_end_direct_mb", "mdx_cnt", "mdx_mb",
                "pass_split_cnt", "pass_split_mb", "zpre_clean_draws", "zpre_read_draws",
            ]
            with p_pd.open(encoding="utf-8", errors="replace") as f:
                rows = []
                for r in csv.DictReader(f, delimiter="\t"):
                    pd = (r.get("passdump") or "").strip()
                    if not pd:
                        continue
                    if "/" in pd:
                        tid_raw, scene = pd.split("/", 1)
                    else:
                        tid_raw, scene = pd, "default"
                    tid = tid_raw.upper()
                    ensure_game(tid)
                    opmode = normalize_opmode(r.get("opmode"), hint=scene)
                    device = normalize_device(r.get("device"))
                    vals: List[Any] = [tid, scene, pd, opmode, device]
                    for c in pd_cols:
                        vals.append(_int(r.get(c)) if c == "frames" else _float(r.get(c)))
                    rows.append(tuple(vals))
                con.executemany(
                    "INSERT INTO passdumps VALUES (" + ",".join(["?"] * (5 + len(pd_cols))) + ")",
                    rows,
                )

        # 4. memory (research/mem-census/reports/memory_census_pass1.json)
        p_mem = srcs["memory"]
        if p_mem.is_file():
            data = json.loads(p_mem.read_text(encoding="utf-8"))
            rows = []
            for item in data:
                tid = str(item.get("tid") or "").strip().upper()
                if not tid:
                    continue
                ensure_game(tid, item.get("name"), _int(item.get("sw")))
                log = item.get("log") or {}
                opmode = normalize_opmode(item.get("opmode") or log.get("opmode"))
                device = normalize_device(item.get("device") or log.get("device"))
                rows.append((
                    tid,
                    item.get("name"),
                    _int(item.get("sw")),
                    opmode,
                    device,
                    item.get("tsv_src"),
                    _float(log.get("heap_gb")),
                    _float(log.get("alias_mapped_gb")),
                    _float(log.get("app_pool_gb")),
                    _float(log.get("peak_resident_mb")),
                    _float(log.get("peak_gpu_alloc_mb")),
                    _float(log.get("peak_wired_mb")),
                    _float(log.get("min_free_mb")),
                    _float(log.get("restop_total_mb")),
                    _int(log.get("restop_total_objs")),
                    _float(log.get("rec_working_set_mb")),
                    _int(log.get("mem_pressure_lines")),
                    1 if item.get("ready") else 0,
                    log.get("mtime"),
                ))
            con.executemany(
                "INSERT OR REPLACE INTO memory VALUES (" + ",".join(["?"] * 19) + ")",
                rows,
            )

        # 5. cpu (research/corpus/reports/cpu_census.json)
        p_cpu = srcs["cpu"]
        if p_cpu.is_file():
            data = json.loads(p_cpu.read_text(encoding="utf-8"))
            rows = []
            for item in data.get("selected") or []:
                tid = str(item.get("title_id") or "").strip().upper()
                if not tid:
                    continue
                ensure_game(tid, item.get("game"))
                fr = item.get("frames") or {}
                settings = item.get("settings") or {}
                opmode = normalize_opmode(item.get("opmode") or settings.get("opmode"))
                device = normalize_device(item.get("device"))
                buckets = item.get("bucket_incl_pct") or {}
                top_b, top_pct = (None, None)
                if buckets:
                    top_b, top_pct = max(
                        ((k, _float(v) or 0.0) for k, v in buckets.items()),
                        key=lambda kv: kv[1],
                    )
                rows.append((
                    tid,
                    item.get("game"),
                    item.get("date"),
                    opmode,
                    device,
                    item.get("binary"),
                    item.get("host_git_sha"),
                    item.get("dmsh_chain"),
                    1 if item.get("enc_thread") else 0,
                    item.get("replay_mode"),
                    item.get("settings_summary"),
                    _int(fr.get("n_frames")),
                    _float(fr.get("frame_ms")),
                    _float(fr.get("gpu_ms")),
                    _float(fr.get("sub_cpu_ms")),
                    _float(fr.get("draws")),
                    _int(item.get("nq_total")),
                    _int(item.get("nq_idle")),
                    _int(item.get("nq_active")),
                    _float(item.get("dm_encode_active_pct")),
                    _float(item.get("dm_ub_copy_active_pct")),
                    len(item.get("staleness_flags") or []),
                    top_b,
                    top_pct,
                ))
            con.executemany(
                "INSERT OR REPLACE INTO cpu VALUES (" + ",".join(["?"] * 24) + ")",
                rows,
            )

        # 6. frame_eff (research/frame-eff/reports/phase0_census.md)
        p_fe = srcs["frame_eff"]
        if p_fe.is_file():
            rows = []
            for r in parse_frame_eff_md(p_fe, aliases=aliases):
                ensure_game(r["title_id"])
                rows.append((
                    r["title_id"],
                    r["run_key"],
                    r["opmode"],
                    r["device"],
                    r["frames"],
                    r["cb_f"],
                    r["rp_f"],
                    r["cs_f"],
                    r["blit_f"],
                    r["non_rt_rp_pct"],
                    r["non_rt_mb_f"],
                    r["res_ms_f"],
                    r["res_max_us"],
                    r["stage_all_ge5"],
                    r["phase1_gate"],
                ))
            con.executemany(
                "INSERT OR REPLACE INTO frame_eff VALUES (" + ",".join(["?"] * 15) + ")",
                rows,
            )

        # 7. routes (upstream dm/games/<title_id>/smoke.tsv + local LIBRARY.md testpack routes)
        dm_games_dir = srcs["dm_games_dir"]
        rows = []
        if dm_games_dir.is_dir():
            for tid in sorted(games.keys()):
                smoke = dm_games_dir / tid / "smoke.tsv"
                if smoke.is_file():
                    has_readme = 1 if (dm_games_dir / tid / "README.md").is_file() else 0
                    rows.append((tid, "smoke", f"dm/games/{tid}/smoke.tsv", has_readme))
        for tid, g in sorted(games.items()):
            lr = (g.get("lib_routes") or "").strip()
            if lr and lr.lower() not in ("no route", "none", "-"):
                m = re.search(r"testpack\s*\(([^)]+)\)", lr)
                if m:
                    for item in m.group(1).split(","):
                        name = item.strip()
                        if name and name != "…":
                            rows.append((tid, name.removesuffix(".keys"), f"local-testpack:{name}", 1))
        if rows:
            con.executemany(
                "INSERT OR REPLACE INTO routes VALUES (?,?,?,?)",
                rows,
            )

        # Enrich and ingest all profiled games from dm/games/<id>/game.tsv + dm/games/README.md
        try:
            sys.path.insert(0, str(CORPUS_DIR))
            from infer_profiles import normalize_engine_family, read_game_tsv_kv
        except Exception:
            def normalize_engine_family(e: Optional[str]) -> str:  # type: ignore[misc]
                return "unknown"
            def read_game_tsv_kv(p: Path) -> Dict[str, str]:  # type: ignore[misc]
                return {}

        if dm_games_dir.is_dir():
            for child in sorted(dm_games_dir.iterdir()):
                if not child.is_dir() or not TID_RE.match(child.name):
                    continue
                tsv = child / "game.tsv"
                if not tsv.is_file():
                    continue
                tid = child.name.upper()
                kv = read_game_tsv_kv(tsv)
                ensure_game(tid, kv.get("name"))
                g = games[tid]
                g["has_profile"] = 1
                if kv.get("engine") and (not g.get("engine") or g.get("engine") in ("?", "-", "—")):
                    g["engine"] = kv["engine"]
                if kv.get("render_style"):
                    g["render_style"] = kv["render_style"]
                if kv.get("render_style_source"):
                    g["render_style_source"] = kv["render_style_source"]

        for tid, g in games.items():
            dm_meta = dm_games_meta.get(tid)
            if dm_meta:
                if not g.get("name") and dm_meta.get("name"):
                    g["name"] = dm_meta["name"]
                if g.get("sw_gen") is None and dm_meta.get("sw_gen") is not None:
                    g["sw_gen"] = dm_meta["sw_gen"]
                if (not g.get("engine") or g.get("engine") in ("?", "-", "—")) and dm_meta.get("engine"):
                    g["engine"] = dm_meta["engine"]
                if not g.get("gfx_api") and dm_meta.get("gfx_api"):
                    g["gfx_api"] = dm_meta["gfx_api"]
            if g.get("engine") in ("?", "-", "—"):
                g["engine"] = None
            g["engine_family"] = normalize_engine_family(g.get("engine"))

        # Insert unified games table
        game_rows = []
        for tid in sorted(games.keys()):
            g = games[tid]
            game_rows.append((
                tid,
                g.get("name"),
                g.get("sw_gen"),
                g.get("engine"),
                g.get("engine_family"),
                g.get("render_style"),
                g.get("render_style_source"),
                g.get("gfx_api"),
                g.get("tags"),
                g.get("has_profile", 0),
                g.get("in_library", 0),
                g.get("lib_census"),
                g.get("lib_testpack"),
                g.get("lib_passdumps"),
                g.get("lib_routes"),
                g.get("lib_fsbench"),
                g.get("lib_run_prep"),
                g.get("lib_boots"),
                g.get("lib_shader_analysis"),
            ))
        con.executemany(
            "INSERT OR REPLACE INTO games VALUES (" + ",".join(["?"] * 19) + ")",
            game_rows,
        )

        con.executemany(
            "INSERT OR REPLACE INTO meta VALUES (?,?)",
            [
                ("library_path", str(library_path) if library_path else ""),
                ("source_mtime", str(newest_source_mtime(research_dir, library_path))),
            ],
        )
        con.commit()
    finally:
        con.close()

    os.replace(tmp_path, db_path)
    return db_path


def ensure_db(
    db_path: Path = DEFAULT_DB,
    research_dir: Path = RESEARCH_DIR,
    library_path: Optional[Path] = None,
    force: bool = False,
) -> sqlite3.Connection:
    need_build = force or not db_path.is_file()
    if not need_build:
        db_mtime = db_path.stat().st_mtime
        if newest_source_mtime(research_dir, library_path) > db_mtime:
            need_build = True
        else:
            # Also rebuild if library_path changed from what built the DB
            try:
                c = sqlite3.connect(str(db_path))
                row = c.execute("SELECT value FROM meta WHERE key='library_path'").fetchone()
                c.close()
                prev_lib = row[0] if row else ""
                want_lib = str(library_path) if library_path else ""
                if prev_lib != want_lib:
                    need_build = True
            except sqlite3.Error:
                need_build = True
    if need_build:
        build_db(db_path=db_path, research_dir=research_dir, library_path=library_path)
    con = sqlite3.connect(str(db_path))
    con.row_factory = sqlite3.Row
    return con


def resolve_game(con: sqlite3.Connection, query: str) -> Optional[sqlite3.Row]:
    q = query.strip()
    row = con.execute("SELECT * FROM games WHERE UPPER(title_id) = UPPER(?)", (q,)).fetchone()
    if row:
        return row
    row = con.execute("SELECT * FROM games WHERE LOWER(name) = LOWER(?)", (q,)).fetchone()
    if row:
        return row
    # Check aliases
    alias_tid = FRAME_EFF_ALIASES.get(q.lower())
    if alias_tid:
        row = con.execute("SELECT * FROM games WHERE title_id = ?", (alias_tid,)).fetchone()
        if row:
            return row
    rows = con.execute(
        "SELECT * FROM games WHERE LOWER(name) LIKE LOWER(?) OR UPPER(title_id) LIKE UPPER(?) ORDER BY title_id",
        (f"%{q}%", f"%{q}%"),
    ).fetchall()
    if len(rows) == 1:
        return rows[0]
    if len(rows) > 1:
        # Prefer shortest name match
        rows.sort(key=lambda r: len(r["name"] or r["title_id"]))
        return rows[0]
    return None


def _opmode_tag(modes: Iterable[str]) -> str:
    uniq = sorted({m for m in modes if m and m != "unknown"})
    if not uniq:
        return ""
    short = {"handheld": "H", "docked": "D"}
    return "[" + "/".join(short.get(m, m) for m in uniq) + "]"


def _domain_coverage(con: sqlite3.Connection, device: Optional[str] = None) -> List[Dict[str, Any]]:
    games = con.execute("SELECT * FROM games ORDER BY COALESCE(sw_gen, 0) DESC, COALESCE(name, title_id)").fetchall()
    dev_q = f"%{device.strip()}%" if device and device.strip() else None

    msl_map = {
        r["title_id"]: (r["shaders"], r["chain"])
        for r in con.execute(
            "SELECT title_id, shaders, chain FROM shader_msl WHERE stage='all' AND metric='total'"
        )
    }
    sm86_map = {
        r["title_id"]: (r["shaders"], r["arch"], r["scope"])
        for r in con.execute(
            "SELECT title_id, shaders, arch, scope FROM shader_sm86 WHERE stage='all'"
        )
    }
    if dev_q:
        pd_rows = con.execute(
            "SELECT title_id, COUNT(*) AS cnt, MAX(total_mb_f) AS max_mb, "
            "GROUP_CONCAT(DISTINCT opmode) AS modes, GROUP_CONCAT(DISTINCT device) AS devs "
            "FROM passdumps WHERE LOWER(device) LIKE LOWER(?) GROUP BY title_id",
            (dev_q,),
        )
        fe_rows = con.execute(
            "SELECT title_id, COUNT(*) AS cnt, MAX(rp_f) AS max_rp, "
            "GROUP_CONCAT(DISTINCT opmode) AS modes, GROUP_CONCAT(DISTINCT device) AS devs "
            "FROM frame_eff WHERE LOWER(device) LIKE LOWER(?) GROUP BY title_id",
            (dev_q,),
        )
        cpu_rows = con.execute(
            "SELECT title_id, frame_ms, replay_mode, opmode, device FROM cpu WHERE LOWER(device) LIKE LOWER(?)",
            (dev_q,),
        )
        mem_rows = con.execute(
            "SELECT title_id, peak_resident_mb, ready, opmode, device FROM memory WHERE LOWER(device) LIKE LOWER(?)",
            (dev_q,),
        )
    else:
        pd_rows = con.execute(
            "SELECT title_id, COUNT(*) AS cnt, MAX(total_mb_f) AS max_mb, "
            "GROUP_CONCAT(DISTINCT opmode) AS modes, GROUP_CONCAT(DISTINCT device) AS devs "
            "FROM passdumps GROUP BY title_id"
        )
        fe_rows = con.execute(
            "SELECT title_id, COUNT(*) AS cnt, MAX(rp_f) AS max_rp, "
            "GROUP_CONCAT(DISTINCT opmode) AS modes, GROUP_CONCAT(DISTINCT device) AS devs "
            "FROM frame_eff GROUP BY title_id"
        )
        cpu_rows = con.execute("SELECT title_id, frame_ms, replay_mode, opmode, device FROM cpu")
        mem_rows = con.execute("SELECT title_id, peak_resident_mb, ready, opmode, device FROM memory")

    pd_map = {
        r["title_id"]: (r["cnt"], r["max_mb"], (r["modes"] or "").split(","), (r["devs"] or "").split(","))
        for r in pd_rows
    }
    fe_map = {
        r["title_id"]: (r["cnt"], r["max_rp"], (r["modes"] or "").split(","), (r["devs"] or "").split(","))
        for r in fe_rows
    }
    cpu_map = {
        r["title_id"]: (r["frame_ms"], r["replay_mode"], r["opmode"], r["device"])
        for r in cpu_rows
    }
    mem_map = {
        r["title_id"]: (r["peak_resident_mb"], r["ready"], r["opmode"], r["device"])
        for r in mem_rows
    }
    rt_map = {
        r["title_id"]: r["cnt"]
        for r in con.execute("SELECT title_id, COUNT(*) AS cnt FROM routes GROUP BY title_id")
    }

    out = []
    for g in games:
        tid = g["title_id"]
        pd = pd_map.get(tid)
        if not g["in_library"] and not any((
            msl_map.get(tid),
            sm86_map.get(tid),
            pd,
            fe_map.get(tid),
            cpu_map.get(tid),
            mem_map.get(tid),
        )):
            continue
        fe = fe_map.get(tid)
        cpu = cpu_map.get(tid)
        mem = mem_map.get(tid)
        if dev_q and not (pd or fe or cpu or mem):
            continue
        dev_set: List[str] = []
        raw_devs: List[str] = []
        if pd:
            raw_devs.extend(pd[3])
        if fe:
            raw_devs.extend(fe[3])
        if cpu:
            raw_devs.append(cpu[3])
        if mem:
            raw_devs.append(mem[3])
        for dv in raw_devs:
            if dv and dv != "unknown" and dv not in dev_set:
                dev_set.append(dv)
        out.append({
            "title_id": tid,
            "name": g["name"] or tid,
            "sw_gen": g["sw_gen"],
            "tags": g["tags"] or "",
            "in_library": g["in_library"],
            "devices": dev_set,
            "msl": msl_map.get(tid),
            "sm86": sm86_map.get(tid),
            "passdump": pd,
            "frame_eff": fe,
            "cpu": cpu,
            "mem": mem,
            "routes": rt_map.get(tid, 0),
        })
    return out


def cmd_game(con: sqlite3.Connection, query: str) -> int:
    g = resolve_game(con, query)
    if not g:
        print(f"Game not found: {query}", file=sys.stderr)
        return 1
    tid = g["title_id"]
    name = g["name"] or tid
    sw = f"Switch {g['sw_gen']}" if g["sw_gen"] else "Switch ?"
    print(f"# {name} (`{tid}`, {sw})")
    if g["tags"]:
        print(f"- **Tags:** {g['tags']}")
    if g["engine"] or g["gfx_api"]:
        fam = f" [{g['engine_family']}]" if g["engine_family"] and g["engine_family"] != "unknown" else ""
        print(f"- **Engine / API:** {g['engine'] or '?'}{fam} / {g['gfx_api'] or '?'}")
    if g["render_style"]:
        src = f" ({g['render_style_source']})" if g["render_style_source"] else ""
        print(f"- **Render Style:** {g['render_style']}{src}")

    gaps: List[str] = []

    # MSL census
    msl = con.execute(
        "SELECT chain, shaders FROM shader_msl WHERE title_id=? AND stage='all' AND metric='total'",
        (tid,),
    ).fetchone()
    if msl:
        stages = con.execute(
            "SELECT stage, shaders FROM shader_msl WHERE title_id=? AND metric='total' AND stage!='all' ORDER BY shaders DESC",
            (tid,),
        ).fetchall()
        st_str = ", ".join(f"{r['stage']}={r['shaders']}" for r in stages)
        print(f"- **MSL Census:** {msl['shaders']} shaders (chain `{msl['chain']}`; {st_str})")
    else:
        gaps.append("shader_msl")

    # SM86/SM53
    sm = con.execute(
        "SELECT arch, scope, shaders, insts_med, regs_med, regs_p90, raw_mem_pct, fp16_any_pct, tex_pct "
        "FROM shader_sm86 WHERE title_id=? AND stage='all'",
        (tid,),
    ).fetchone()
    if sm:
        print(
            f"- **Guest SASS ({sm['arch']}, {sm['scope']}):** {sm['shaders']} shaders, "
            f"med={sm['insts_med']:.0f} insts, regs med/p90={sm['regs_med']:.0f}/{sm['regs_p90']:.0f}, "
            f"raw_mem={sm['raw_mem_pct']:.1f}%, fp16={sm['fp16_any_pct']:.1f}%, tex={sm['tex_pct']:.1f}%"
        )
    else:
        gaps.append("shader_sm86")

    # Passdumps
    pds = con.execute(
        "SELECT scene, opmode, device, frames, passes, total_mb_f, hoist_p1_mb, hoist_haz_mb, dd_clr_mb, dd_eofd_mb "
        "FROM passdumps WHERE title_id=? ORDER BY scene",
        (tid,),
    ).fetchall()
    if pds:
        for pd in pds:
            print(
                f"- **Passdump (`{pd['scene']}`, {pd['opmode']}, {pd['device']}):** {pd['passes']:.0f} passes, {pd['total_mb_f']:.1f} MB/f "
                f"(hoist_p1={pd['hoist_p1_mb']:.1f}, hoist_haz={pd['hoist_haz_mb']:.1f}, "
                f"dd_clr={pd['dd_clr_mb']:.1f}, dd_eofd={pd['dd_eofd_mb']:.1f} MB/f)"
            )
    else:
        gaps.append("passdumps")

    # Frame-eff
    fes = con.execute("SELECT * FROM frame_eff WHERE title_id=? ORDER BY run_key", (tid,)).fetchall()
    if fes:
        for fe in fes:
            print(
                f"- **Frame-Eff (`{fe['run_key']}`, {fe['opmode']}, {fe['device']}):** {fe['rp_f']:.1f} RP/f, {fe['cb_f']:.2f} CB/f, "
                f"non-RT={fe['non_rt_rp_pct']:.1f}% ({fe['non_rt_mb_f']:.1f} MB/f), "
                f"StageAll>=5={fe['stage_all_ge5']}, gate={fe['phase1_gate']}"
            )
    else:
        gaps.append("frame_eff")

    # CPU
    cpu = con.execute("SELECT * FROM cpu WHERE title_id=?", (tid,)).fetchone()
    if cpu:
        fms = f"{cpu['frame_ms']:.2f} ms" if cpu["frame_ms"] is not None else "?"
        gms = f"{cpu['gpu_ms']:.2f} ms" if cpu["gpu_ms"] is not None else "?"
        top = f"{cpu['top_bucket']}={cpu['top_bucket_pct']:.1f}%" if cpu["top_bucket"] else "?"
        print(
            f"- **CPU Census ({cpu['date']}, {cpu['opmode']}, {cpu['device']}):** mode={cpu['replay_mode']}, frame={fms}, gpu={gms}, "
            f"nq_active={cpu['nq_active']}/{cpu['nq_total']}, top_bucket={top}, stale_flags={cpu['staleness_count']}"
        )
    else:
        gaps.append("cpu")

    # Memory
    mem = con.execute("SELECT * FROM memory WHERE title_id=?", (tid,)).fetchone()
    if mem:
        res = f"{mem['peak_resident_mb']:.0f} MB" if mem["peak_resident_mb"] is not None else "?"
        gpu_a = f"{mem['peak_gpu_alloc_mb']:.0f} MB" if mem["peak_gpu_alloc_mb"] is not None else "?"
        wired = f"{mem['peak_wired_mb']:.0f} MB" if mem["peak_wired_mb"] is not None else "?"
        print(
            f"- **Memory Census ({mem['opmode']}, {mem['device']}):** heap={mem['heap_gb']} GB, peak_res={res}, "
            f"peak_gpu_alloc={gpu_a}, peak_wired={wired}, ready={bool(mem['ready'])}"
        )
    else:
        gaps.append("memory")

    # Routes
    rts = con.execute("SELECT route_name, keys_path FROM routes WHERE title_id=? ORDER BY route_name", (tid,)).fetchall()
    if rts:
        print(f"- **Routes ({len(rts)}):** " + ", ".join(r["route_name"] for r in rts))
    else:
        gaps.append("routes")

    print(f"- **Gaps:** {', '.join(gaps) if gaps else 'none'}")
    return 0


def format_coverage_table(rows: List[Dict[str, Any]], domain: str = "all") -> str:
    lines: List[str] = []
    if domain == "all":
        lines.append("| Game | Title ID | Sw | Device | MSL | SM86/53 | Passdump | Frame-Eff | CPU | Mem | Routes |")
        lines.append("|---|---|---:|---|---:|---:|---:|---:|---:|---:|---:|")
        for r in rows:
            dev_s = ", ".join(r.get("devices") or []) or "—"
            msl_s = f"{r['msl'][0]:,}" if r["msl"] else "—"
            sm_s = f"{r['sm86'][0]:,} ({r['sm86'][1]})" if r["sm86"] else "—"
            if r["passdump"]:
                t = _opmode_tag(r["passdump"][2])
                pd_s = f"{r['passdump'][0]} ({r['passdump'][1]:.0f} MB/f){(' ' + t) if t else ''}"
            else:
                pd_s = "—"
            if r["frame_eff"]:
                t = _opmode_tag(r["frame_eff"][2])
                fe_s = f"{r['frame_eff'][0]} ({r['frame_eff'][1]:.0f} RP/f){(' ' + t) if t else ''}"
            else:
                fe_s = "—"
            if r["cpu"]:
                t = _opmode_tag([r["cpu"][2]])
                base = f"{r['cpu'][0]:.1f} ms" if r["cpu"][0] is not None else "yes"
                cpu_s = f"{base}{(' ' + t) if t else ''}"
            else:
                cpu_s = "—"
            if r["mem"]:
                t = _opmode_tag([r["mem"][2]])
                base = f"{r['mem'][0]:.0f} MB" if r["mem"][0] is not None else "tsv"
                mem_s = f"{base}{(' ' + t) if t else ''}"
            else:
                mem_s = "—"
            rt_s = str(r["routes"]) if r["routes"] else "—"
            sw_s = str(r["sw_gen"]) if r["sw_gen"] else "?"
            lines.append(
                f"| {r['name']} | `{r['title_id']}` | {sw_s} | {dev_s} | {msl_s} | {sm_s} | {pd_s} | {fe_s} | {cpu_s} | {mem_s} | {rt_s} |"
            )
    else:
        col_map = {
            "gpu": ("MSL Shaders", lambda r: f"{r['msl'][0]:,} (chain `{r['msl'][1]}`)" if r["msl"] else "—"),
            "sm86": ("Guest SASS", lambda r: f"{r['sm86'][0]:,} ({r['sm86'][1]}, {r['sm86'][2]})" if r["sm86"] else "—"),
            "frame": (
                "Passdump / Frame-Eff (opmode, device)",
                lambda r: (
                    f"pd={r['passdump'][0]} ({','.join(sorted(set(r['passdump'][2])))}; {','.join(sorted(set(r['passdump'][3])))}), "
                    if r["passdump"]
                    else "pd=0, "
                ) + (
                    f"fe={r['frame_eff'][0]} ({','.join(sorted(set(r['frame_eff'][2])))}; {','.join(sorted(set(r['frame_eff'][3])))})"
                    if r["frame_eff"]
                    else "fe=0"
                ),
            ),
            "cpu": (
                "CPU Census (opmode, device)",
                lambda r: (
                    f"{r['cpu'][1]} ({r['cpu'][0]:.1f} ms, {r['cpu'][2]}, {r['cpu'][3]})"
                    if (r["cpu"] and r["cpu"][0] is not None)
                    else (f"{r['cpu'][1]} ({r['cpu'][2]}, {r['cpu'][3]})" if r["cpu"] else "—")
                ),
            ),
            "mem": (
                "Memory Census (opmode, device)",
                lambda r: (
                    f"{r['mem'][0]:.0f} MB ({r['mem'][2]}, {r['mem'][3]}, ready={bool(r['mem'][1])})"
                    if (r["mem"] and r["mem"][0] is not None)
                    else (f"tsv-only ({r['mem'][2]}, {r['mem'][3]})" if r["mem"] else "—")
                ),
            ),
            "routes": ("Routes", lambda r: str(r["routes"]) if r["routes"] else "—"),
        }
        hdr, fn = col_map[domain]
        lines.append(f"| Game | Title ID | Sw | {hdr} |")
        lines.append("|---|---|---:|---|")
        for r in rows:
            sw_s = str(r["sw_gen"]) if r["sw_gen"] else "?"
            lines.append(f"| {r['name']} | `{r['title_id']}` | {sw_s} | {fn(r)} |")
    return "\n".join(lines)


def cmd_corpus(con: sqlite3.Connection, domain: str, device: Optional[str] = None) -> int:
    rows = _domain_coverage(con, device=device)
    n = len(rows)
    cov = {
        "MSL": sum(1 for r in rows if r["msl"]),
        "SM86/53": sum(1 for r in rows if r["sm86"]),
        "Passdump": sum(1 for r in rows if r["passdump"]),
        "Frame-Eff": sum(1 for r in rows if r["frame_eff"]),
        "CPU": sum(1 for r in rows if r["cpu"]),
        "Mem": sum(1 for r in rows if r["mem"]),
        "Routes": sum(1 for r in rows if r["routes"]),
    }
    dev_note = f" (device~={device!r})" if device else ""
    print(f"Games in corpus{dev_note}: {n} | " + ", ".join(f"{k}={v}/{n}" for k, v in cov.items()))
    print()
    print(format_coverage_table(rows, domain=domain))
    return 0


def cmd_gaps(con: sqlite3.Connection) -> int:
    rows = _domain_coverage(con)
    domains = [
        ("shader_msl", lambda r: bool(r["msl"])),
        ("shader_sm86", lambda r: bool(r["sm86"])),
        ("passdumps", lambda r: bool(r["passdump"])),
        ("frame_eff", lambda r: bool(r["frame_eff"])),
        ("cpu", lambda r: bool(r["cpu"])),
        ("memory", lambda r: bool(r["mem"])),
        ("routes", lambda r: bool(r["routes"])),
    ]
    print(f"# Corpus Coverage Gaps ({len(rows)} games)")
    for dname, pred in domains:
        missing = [r for r in rows if not pred(r)]
        have = len(rows) - len(missing)
        names = ", ".join(f"{r['name']} (`{r['title_id']}`)" for r in missing) if missing else "none"
        print(f"- **{dname}** ({have}/{len(rows)} covered; {len(missing)} missing): {names}")

    # Surface stale MSL chains if multiple chains present
    chains = con.execute(
        "SELECT chain, COUNT(DISTINCT title_id) AS n FROM shader_msl WHERE stage='all' AND metric='total' GROUP BY chain ORDER BY n DESC"
    ).fetchall()
    if len(chains) > 1:
        c_str = ", ".join(f"`{r['chain']}` ({r['n']})" for r in chains)
        print(f"- **MSL chain spread:** {c_str}")
    return 0


def cmd_sql(con: sqlite3.Connection, query: str, catalog_path: Optional[Path]) -> int:
    if catalog_path is not None:
        if not catalog_path.is_file():
            print(f"Catalog DB not found: {catalog_path}", file=sys.stderr)
            return 1
        con.execute("ATTACH DATABASE ? AS catalog", (str(catalog_path),))
    cur = con.execute(query)
    if cur.description is None:
        print("OK")
        return 0
    cols = [d[0] for d in cur.description]
    print("\t".join(cols))
    for row in cur.fetchall():
        print("\t".join("" if v is None else str(v) for v in row))
    return 0


def render_readme(con: sqlite3.Connection, out_path: Path) -> Path:
    rows = _domain_coverage(con)
    n = len(rows)
    counts = {
        "MSL": sum(1 for r in rows if r["msl"]),
        "SM86/53": sum(1 for r in rows if r["sm86"]),
        "Passdump": sum(1 for r in rows if r["passdump"]),
        "Frame-Eff": sum(1 for r in rows if r["frame_eff"]),
        "CPU": sum(1 for r in rows if r["cpu"]),
        "Memory": sum(1 for r in rows if r["mem"]),
        "Routes": sum(1 for r in rows if r["routes"]),
    }
    table = format_coverage_table(rows, domain="all")
    md = f"""# Research Corpus (`research/corpus/`)

Unified SQLite index (`corpus.db`, gitignored and auto-rebuilt on demand) joining all committed cross-game research snapshots in `nxnative-toolkit`.

## Sources ingested

| Table | Source |
|---|---|
| `shader_msl` | [`research/census/corpus/summary.tsv`](../census/corpus/summary.tsv) |
| `shader_sm86` | [`research/sm86/corpus/summary.tsv`](../sm86/corpus/summary.tsv) |
| `passdumps` | [`research/passdump-census/corpus/summary.tsv`](../passdump-census/corpus/summary.tsv) |
| `memory` | [`research/mem-census/reports/memory_census_pass1.json`](../mem-census/reports/memory_census_pass1.json) (or `memory_census_pass2.json` when present) |
| `cpu` | [`research/corpus/reports/cpu_census.json`](reports/cpu_census.json) ([`cpu_census.md`](reports/cpu_census.md)) |
| `frame_eff` | [`research/frame-eff/reports/phase0_census.md`](../frame-eff/reports/phase0_census.md) |
| `routes` | `dm/games/<title_id>/smoke.tsv` (+ local testpack routes when `--library` is passed) |
| `games` | Unified title ID index (enriched when `--library <LIBRARY.md>` is passed) |

## Usage

```bash
python3 -B research/corpus/corpus.py build [--library /path/to/LIBRARY.md]
python3 -B research/corpus/corpus.py game OoT [--library /path/to/LIBRARY.md]
python3 -B research/corpus/corpus.py corpus [--domain all|gpu|sm86|frame|cpu|mem|routes] [--device SUBSTR]
python3 -B research/corpus/corpus.py gaps [--library /path/to/LIBRARY.md]
python3 -B research/corpus/corpus.py sql "SELECT title_id, name FROM games" [--catalog /path/to/catalog.db]
python3 -B research/corpus/corpus.py render [--library /path/to/LIBRARY.md]
```

## Games × Census Coverage Matrix

Tracked games: **{n}** — MSL `{counts['MSL']}/{n}`, SM86/53 `{counts['SM86/53']}/{n}`, Passdump `{counts['Passdump']}/{n}`, Frame-Eff `{counts['Frame-Eff']}/{n}`, CPU `{counts['CPU']}/{n}`, Memory `{counts['Memory']}/{n}`, Routes `{counts['Routes']}/{n}`.

{table}

## Tests

```bash
python3 -B -m unittest discover -s research/corpus/tests
```
"""
    out_path.write_text(md, encoding="utf-8")
    return out_path


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Central research corpus SQLite DB & CLI.")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB, help="Path to SQLite DB (default: research/corpus/corpus.db)")
    ap.add_argument("--research-dir", type=Path, default=RESEARCH_DIR, help="Path to research/ directory")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_build = sub.add_parser("build", help="Rebuild corpus.db from snapshots")
    p_build.add_argument("--library", type=Path, default=None, help="Optional LIBRARY.md path")

    p_game = sub.add_parser("game", help="Show single-game profile across all domains + gaps")
    p_game.add_argument("query", help="Game name or 16-hex title ID")
    p_game.add_argument("--library", type=Path, default=None, help="Optional LIBRARY.md path")

    p_corp = sub.add_parser("corpus", help="Cross-game summary and coverage matrix")
    p_corp.add_argument("--domain", choices=["all", "gpu", "sm86", "frame", "cpu", "mem", "routes"], default="all")
    p_corp.add_argument("--device", default=None, help="Filter runtime corpora by device substring (case-insensitive, e.g. M2)")
    p_corp.add_argument("--library", type=Path, default=None, help="Optional LIBRARY.md path")

    p_gaps = sub.add_parser("gaps", help="Show missing/stale games per domain")
    p_gaps.add_argument("--library", type=Path, default=None, help="Optional LIBRARY.md path")

    p_sql = sub.add_parser("sql", help="Run SQL against corpus.db")
    p_sql.add_argument("query", help="SQL query string")
    p_sql.add_argument("--catalog", type=Path, default=None, help="Optional catalog.db to ATTACH as `catalog`")
    p_sql.add_argument("--library", type=Path, default=None, help="Optional LIBRARY.md path")

    p_ren = sub.add_parser("render", help="Render research/corpus/README.md")
    p_ren.add_argument("--library", type=Path, default=None, help="Optional LIBRARY.md path")
    p_ren.add_argument("--out", type=Path, default=None, help="Output README path (default: <research-dir>/corpus/README.md)")

    args = ap.parse_args(argv)
    lib_path = getattr(args, "library", None)

    if args.cmd == "build":
        p = build_db(db_path=args.db, research_dir=args.research_dir, library_path=lib_path)
        print(f"Built {p}")
        return 0

    con = ensure_db(db_path=args.db, research_dir=args.research_dir, library_path=lib_path)
    try:
        if args.cmd == "game":
            return cmd_game(con, args.query)
        if args.cmd == "corpus":
            return cmd_corpus(con, args.domain, device=args.device)
        if args.cmd == "gaps":
            return cmd_gaps(con)
        if args.cmd == "sql":
            return cmd_sql(con, args.query, args.catalog)
        if args.cmd == "render":
            out = args.out or (args.research_dir / "corpus/README.md")
            render_readme(con, out)
            print(f"Rendered {out}")
            return 0
    finally:
        con.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
