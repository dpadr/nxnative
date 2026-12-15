#!/usr/bin/env python3
"""diskscan: find what can be freed on APFS volumes, sized net of clones.

    diskscan.py scan    --config CFG [--machine NAME] [--out DIR] [--root PATH ...]
    diskscan.py combine --out DIR REPORT.json [REPORT.json ...]

`scan` walks the roots in the config (never following links or crossing into
another volume), classifies what it finds (traces, libraries, apps, trees,
builds, runs, protected game data ...), sizes every item three ways and writes
<date>-<machine>.md, .tsv and .json to the output folder:

  alloc    what du says (st_blocks * 512, hard links once)
  private  blocks only this item holds: what deleting it alone frees
  real     private plus an equal share of every clone group it is part of

Clone groups come from getattrlist(2) (ATTR_CMNEXT_PRIVATESIZE, CLONEID,
CLONE_REFCNT). Items that share clone groups form a family; the report gives
what deleting a whole family frees next to what any one member frees.

Holds (reasons not to delete) are checked read-only: modified recently, a keep
list, and mentions of the path in job files. Nothing is ever deleted.

`combine` merges the JSON reports of several machines into one summary; a
volume seen in several reports (an external drive moved between machines,
recognised by its volume UUID) counts once, from its latest scan.

Python 3.9+, standard library only. The config format is in README.md.
"""
from __future__ import annotations

import argparse
import collections
import concurrent.futures
import ctypes
import ctypes.util
import datetime
import fnmatch
import hashlib
import json
import os
import plistlib
import socket
import struct
import subprocess
import sys
import time

GB = 1e9

# ---------------------------------------------------------------- APFS attrs

_libc = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)


class _attrlist(ctypes.Structure):
    _fields_ = [("bitmapcount", ctypes.c_ushort), ("reserved", ctypes.c_ushort),
                ("commonattr", ctypes.c_uint32), ("volattr", ctypes.c_uint32),
                ("dirattr", ctypes.c_uint32), ("fileattr", ctypes.c_uint32),
                ("forkattr", ctypes.c_uint32)]


ATTR_CMN_RETURNED_ATTRS = 0x80000000
ATTR_FILE_ALLOCSIZE = 0x4
ATTR_CMNEXT_PRIVATESIZE = 0x8
ATTR_CMNEXT_CLONEID = 0x100
ATTR_CMNEXT_CLONE_REFCNT = 0x1000
FSOPT_NOFOLLOW = 0x1
FSOPT_PACK_INVAL_ATTRS = 0x8
FSOPT_ATTR_CMN_EXTENDED = 0x20

_AL = _attrlist(5, 0, ATTR_CMN_RETURNED_ATTRS, 0, 0, ATTR_FILE_ALLOCSIZE,
                ATTR_CMNEXT_PRIVATESIZE | ATTR_CMNEXT_CLONEID | ATTR_CMNEXT_CLONE_REFCNT)
_BUF = ctypes.create_string_buffer(256)
_OPTS = FSOPT_NOFOLLOW | FSOPT_PACK_INVAL_ATTRS | FSOPT_ATTR_CMN_EXTENDED
_libc.getattrlist.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p,
                              ctypes.c_size_t, ctypes.c_uint64]



# Volume metadata folders macOS keeps at a volume's top (root-owned, often unreadable): never walked;
# their space shows in the volume's 'not scanned' remainder.
SYSTEM_DIRS = {".Trashes", ".Spotlight-V100", ".fseventsd", ".DocumentRevisions-V100", ".TemporaryItems"}

def apfs_attrs(path):
    """(private, cloneid, refcnt) of a file; None for what the volume does not report."""
    if _libc.getattrlist(os.fsencode(path), ctypes.byref(_AL), _BUF, 256, _OPTS) != 0:
        e = ctypes.get_errno()
        raise OSError(e, os.strerror(e), path)
    raw = _BUF.raw
    ret = struct.unpack_from("<5I", raw, 4)
    off = 24 + 8  # length + attribute_set_t, then ATTR_FILE_ALLOCSIZE (off_t)
    priv = struct.unpack_from("<q", raw, off)[0]
    cid = struct.unpack_from("<Q", raw, off + 8)[0]
    rc = struct.unpack_from("<I", raw, off + 16)[0]
    f = ret[4]
    return (priv if f & ATTR_CMNEXT_PRIVATESIZE else None,
            cid if f & ATTR_CMNEXT_CLONEID else None,
            rc if f & ATTR_CMNEXT_CLONE_REFCNT else None)


def io_throttle():
    """Run this process's disk I/O at the throttled tier (setiopolicy_np)."""
    try:
        IOPOL_TYPE_DISK, IOPOL_SCOPE_PROCESS, IOPOL_THROTTLE = 0, 0, 3
        _libc.setiopolicy_np(IOPOL_TYPE_DISK, IOPOL_SCOPE_PROCESS, IOPOL_THROTTLE)
    except (AttributeError, OSError):
        pass


# ---------------------------------------------------------------- volumes

def volume_of(path):
    """Mount point, UUID, filesystem, size, in-use and free bytes of the volume holding path."""
    out = subprocess.run(["df", "-P", path], capture_output=True, text=True).stdout.splitlines()
    mount = out[-1].split(None, 5)[5] if len(out) > 1 else "/"
    v = {"mount": mount, "uuid": "", "fs": "", "size": 0, "used": 0, "free": 0}
    try:
        p = plistlib.loads(subprocess.run(["diskutil", "info", "-plist", mount],
                                          capture_output=True).stdout)
        v["uuid"] = p.get("VolumeUUID", "")
        v["fs"] = p.get("FilesystemType", "")
        v["size"] = p.get("APFSContainerSize") or p.get("TotalSize", 0)
        v["used"] = p.get("CapacityInUse", 0)
        v["free"] = p.get("APFSContainerFree") or p.get("FreeSpace", 0)
    except Exception:
        st = os.statvfs(mount)
        v["size"], v["free"] = st.f_blocks * st.f_frsize, st.f_bavail * st.f_frsize
        v["used"] = v["size"] - v["free"]
    return v


# ---------------------------------------------------------------- classification

# kind -> (replaceable?, how it comes back)
KINDS = {
    "trace": (False, "no"), "capture": (False, "no"), "route": (False, "no, kept"),
    "library": (True, "hours (shader build)"), "archive": (True, "a prewarm run"),
    "app": (True, "minutes (mostly clones)"), "tree": (True, "checkout + build"),
    "build": (True, "a build"), "run": (True, "partly (verdict recorded)"),
    "snap": (True, "after its job ends"), "protected": (False, "never"),
    "cache": (False, "report only"), "other": (False, "decide"),
}

PROTECTED_FILE_EXT = (".nsp", ".xci", ".nca", ".nsz", ".xcz", ".keys")
PROTECTED_DIR_NAMES = {"venv", ".venv", "romfs", "exefs", "toolchain"}
BUILD_DIR_NAMES = {"DerivedData", "build", "builds", ".build", "cas"}


def _match(pattern, rel, absp):
    """A pattern with a / matches the path (relative to the root, or absolute
    when it starts with / or ~); one without matches the basename."""
    if pattern.startswith(("/", "~")):
        return fnmatch.fnmatchcase(absp, os.path.expanduser(pattern))
    if "/" in pattern:
        return fnmatch.fnmatchcase(rel, pattern)
    return fnmatch.fnmatchcase(os.path.basename(absp), pattern)


def classify_dir(path, rel, entries, rules):
    """Kind of a directory from config rules, then built-in markers; None to descend."""
    for kind, pat in rules:
        if _match(pat, rel, path):
            return kind
    name = os.path.basename(path)
    names = {e.name for e in entries}
    low = name.lower()
    if name == ".git" or (low.endswith(".git") and "HEAD" in names and "objects" in names):
        return "protected"
    if name in PROTECTED_DIR_NAMES or "pyvenv.cfg" in names:
        return "protected"
    if low.endswith((".trace", ".gputrace")):
        return "trace"
    if low.endswith((".app", ".xcarchive")):
        return "app"
    if any(e.name == ".git" and e.is_file(follow_symlinks=False) for e in entries):
        return "tree"  # a git worktree (its .git is a file)
    if low.startswith("pso_archive") or low.endswith((".mtl4archive", ".binarchive")):
        return "archive"
    if sum(1 for n in names if n.endswith(".metallib")) >= 2:
        return "library"
    if name in BUILD_DIR_NAMES and ".git" not in names:
        return "build"
    if "frames.tsv" in names or any(n.startswith("CMDLOG") for n in names):
        return "capture"
    if "log.txt" in names and any(n.endswith(".tsv") for n in names):
        return "run"
    return None


def classify_file(path, rel, rules):
    for kind, pat in rules:
        if _match(pat, rel, path):
            return kind
    low = path.lower()
    if low.endswith(PROTECTED_FILE_EXT):
        return "protected"
    if low.endswith(".ipa"):
        return "app"
    if low.endswith((".metallib",)):
        return "library"
    return None


# ---------------------------------------------------------------- scan

class Item:
    __slots__ = ("idx", "path", "kind", "root", "files", "apparent", "alloc", "private",
                 "mtime", "cids", "dir")

    def __init__(self, idx, path, kind, root, is_dir=True):
        self.idx, self.path, self.kind, self.root, self.dir = idx, path, kind, root, is_dir
        self.files = self.apparent = self.alloc = self.private = 0
        self.mtime = 0.0
        self.cids = {}  # cloneid -> files of this item in it


class Scanner:
    def __init__(self, cfg, log=print):
        self.cfg = cfg
        self.log = log
        self.rules = [(r["kind"], r["glob"]) for r in cfg.get("rules", [])]
        # Clone lookups (one getattrlist per file) only for files of at least this size: clones that matter are big
        # (apps, libraries, archives, traces); skipping small files saves most of the calls. 0 = every file.
        self.clone_min = int(cfg.get("clone_min_bytes", 16 << 20))
        self.skip = [os.path.expanduser(s) for s in cfg.get("skip", [])]
        self.pause = [os.path.expanduser(p) for p in cfg.get("pause_while", [])]
        self.items = []
        self.by_path = {}
        self.clones = {}  # cid -> [shared_max, refcnt, files_seen]
        self.seen_ino = set()
        self.files = self.errors = 0
        self.blocked = []
        self.unreadable = []
        self.t_start = self.last_progress = time.time()
        self.volumes = {}
        self.roots = []
        self.paused_s = 0.0
        self._pool = concurrent.futures.ThreadPoolExecutor(1)

    def gate(self):
        t = None
        while any(os.path.exists(p) for p in self.pause):
            if t is None:
                t = time.time()
                self.log("PAUSE (" + ", ".join(p for p in self.pause if os.path.exists(p)) + ") " + time.strftime("%H:%M:%S"))
            time.sleep(30)
        if t is not None:
            self.paused_s += time.time() - t
            self.log("RESUME " + time.strftime("%H:%M:%S"))

    def item(self, path, kind, root, is_dir=True):
        it = self.by_path.get(path)
        if it is None:
            it = Item(len(self.items), path, kind, root, is_dir)
            self.items.append(it)
            self.by_path[path] = it
        return it

    def listdir(self, d):
        fut = self._pool.submit(lambda: list(os.scandir(d)))
        try:
            return fut.result(timeout=self.cfg.get("dir_timeout_s", 30))
        except concurrent.futures.TimeoutError:
            self.log("SKIP-BLOCKED " + d)
            self.blocked.append(d)
            self._pool = concurrent.futures.ThreadPoolExecutor(1)
            return None
        except OSError as e:   # a folder we may not read (root-owned .Trashes, another user's home): log it, go on
            self.log(f"SKIP-UNREADABLE {d} ({e.strerror or e})")
            self.unreadable.append(d)
            return None

    def add_file(self, it, path, st):
        it.files += 1
        if st.st_nlink > 1:
            key = (st.st_dev, st.st_ino)
            if key in self.seen_ino:
                return
            self.seen_ino.add(key)
        alloc = st.st_blocks * 512
        priv, cid, rc = None, None, None
        if alloc >= self.clone_min:   # small files: no clone lookup, counted at their allocated size
            try:
                t0 = time.time()
                priv, cid, rc = apfs_attrs(path)
                dt = time.time() - t0
                if dt >= 5:   # APFS works out a file's private size from its extents: slow for big, fragmented files
                    self.log(f"SLOW clone lookup {dt:.0f} s ({alloc / GB:.1f} GB): {path}")
            except OSError:
                self.errors += 1
        if priv is None:
            priv = alloc
        priv = min(priv, alloc)
        it.apparent += st.st_size
        it.alloc += alloc
        it.private += priv
        if st.st_mtime > it.mtime:
            it.mtime = st.st_mtime
        if alloc > priv and cid is not None:
            c = self.clones.get(cid)
            if c is None:
                self.clones[cid] = c = [0, rc or 0, 0]
            c[0] = max(c[0], alloc - priv)
            c[1] = max(c[1], rc or 0)
            c[2] += 1
            it.cids[cid] = it.cids.get(cid, 0) + 1
        self.files += 1
        if self.files % 20000 == 0:
            self.gate()
        now = time.time()
        if now - self.last_progress >= 30:   # a line every 30 s, so a slow or stuck scan shows where it is
            self.last_progress = now
            self.log(f"{self.files} files, {self.files / max(now - self.t_start, 1):.0f}/s, at {os.path.dirname(path)}")

    def scan_root(self, root, report_only=False, label=None):
        root = os.path.realpath(os.path.expanduser(root))
        if not os.path.isdir(root):
            self.log("absent: " + root)
            return False
        vol = volume_of(root)
        key = vol["uuid"] or vol["mount"]
        self.volumes.setdefault(key, vol)
        self.roots.append({"path": root, "label": label or root, "volume": key,
                           "report_only": report_only})
        rdev = os.lstat(root).st_dev
        # stack of (dir, item or None)
        stack = [(root, self.item(root, "cache", root) if report_only else None)]
        while stack:
            d, it = stack.pop()
            if d.count(os.sep) - root.count(os.sep) <= 1:
                self.gate()
            entries = self.listdir(d)
            if entries is None:
                continue
            rel_d = os.path.relpath(d, root)
            if it is None and d != root:
                kind = classify_dir(d, rel_d, entries, self.rules)
                if kind == "skip":
                    continue
                if kind:
                    it = self.item(d, kind, root)
            for e in entries:
                p = e.path
                if p in self.skip or e.name in SYSTEM_DIRS:
                    continue
                try:
                    if e.is_dir(follow_symlinks=False):
                        if e.stat(follow_symlinks=False).st_dev == rdev:
                            stack.append((p, it))
                        continue
                    if not e.is_file(follow_symlinks=False):
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    self.errors += 1
                    continue
                target = it
                if target is None:
                    rel = os.path.relpath(p, root)
                    kind = classify_file(p, rel, self.rules)
                    if kind == "skip":
                        continue
                    if kind in ("library", "protected"):
                        target = self.item(d + os.sep + "*." + p.rsplit(".", 1)[-1], kind, root)
                    elif kind:
                        target = self.item(p, kind, root, is_dir=False)
                    else:
                        target = self.item(self.other_key(root, d), "other", root)
                self.add_file(target, p, st)
        return True

    def other_key(self, root, d):
        """Unclassified files group under the root's folder two levels down."""
        rel = os.path.relpath(d, root)
        if rel == ".":
            return os.path.join(root, "(files)")
        parts = rel.split(os.sep)[:self.cfg.get("other_depth", 2)]
        return os.path.join(root, *parts)


# ---------------------------------------------------------------- sizing

def size_items(sc):
    """Fill real, frees (alone) per item and clone families (union of items sharing clone groups)."""
    members = collections.defaultdict(dict)  # cid -> {item idx: files}
    for it in sc.items:
        for cid, n in it.cids.items():
            members[cid][it.idx] = n
    real = [float(it.private) for it in sc.items]
    frees = [float(it.private) for it in sc.items]
    parent = list(range(len(sc.items)))

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    outside = 0.0
    for cid, mem in members.items():
        shared, rc, seen = sc.clones[cid]
        whole = rc <= seen  # no file outside the scan holds this group
        if not whole:
            outside += shared
        for idx, n in mem.items():
            real[idx] += shared * n / seen
        if len(mem) == 1:
            if whole:
                frees[next(iter(mem))] += shared
        else:
            ids = list(mem)
            r0 = find(ids[0])
            for i in ids[1:]:
                parent[find(i)] = r0
    fams = collections.defaultdict(list)
    for it in sc.items:
        if it.cids:
            fams[find(it.idx)].append(it.idx)
    families = []
    for root_idx, ids in fams.items():
        if len(ids) < 2:
            continue
        idset = set(ids)
        together = sum(sc.items[i].private for i in ids)
        shared_total = 0
        for cid in {c for i in ids for c in sc.items[i].cids}:
            shared, rc, seen = sc.clones[cid]
            shared_total += shared
            if rc <= seen and set(members[cid]) <= idset:
                together += shared
        families.append({"items": sorted(ids, key=lambda i: -real[i]), "together": together,
                         "shared": shared_total,
                         "alloc": sum(sc.items[i].alloc for i in ids)})
    families.sort(key=lambda f: -f["together"])
    fam_of = {}
    for n, f in enumerate(families):
        for i in f["items"]:
            fam_of[i] = n
    return real, frees, families, fam_of, outside


# ---------------------------------------------------------------- holds

def load_holds(cfg):
    h = cfg.get("holds", {})
    keep = [os.path.expanduser(k) for k in h.get("keep", [])]
    kf = h.get("keep_file")
    if kf and os.path.exists(os.path.expanduser(kf)):
        for line in open(os.path.expanduser(kf)):
            line = line.split("#", 1)[0].strip()
            if line:
                keep.append(os.path.expanduser(line))
    text = []
    for g in h.get("mention_dirs", []):
        g = os.path.expanduser(g)
        for dp, _, fns in os.walk(g):
            for fn in fns:
                fp = os.path.join(dp, fn)
                try:
                    if os.path.getsize(fp) < 1 << 20:
                        with open(fp, "rb") as f:
                            text.append(f.read().decode("utf-8", "replace"))
                except OSError:
                    pass
    return {"keep": keep, "text": "\n".join(text), "recent_h": h.get("recent_hours", 24)}


def holds_of(it, holds, now):
    out = []
    if now - it.mtime < holds["recent_h"] * 3600:
        out.append(f"modified {(now - it.mtime) / 3600:.0f} h ago")
    for k in holds["keep"]:
        if fnmatch.fnmatchcase(it.path, k) or it.path == k or it.path.startswith(k.rstrip("/") + "/"):
            out.append("keep list")
            break
    t = holds["text"]
    if t:
        name = os.path.basename(it.path)
        if it.path in t or (len(name) >= 8 and name in t):
            out.append("named in a job file")
    return out


# ---------------------------------------------------------------- report

def gb(x):
    return f"{x / GB:,.1f}"


def tool_rev():
    d = os.path.dirname(os.path.abspath(__file__))
    try:
        r = subprocess.run(["git", "-C", d, "rev-parse", "--short=10", "HEAD"],
                           capture_output=True, text=True, timeout=10)
        dirty = subprocess.run(["git", "-C", d, "status", "--porcelain", "--", "."],
                               capture_output=True, text=True, timeout=10).stdout.strip()
        return r.stdout.strip() + ("+dirty" if dirty else "") if r.returncode == 0 else "unknown"
    except Exception:
        return "unknown"


def build_report(sc, cfg, machine, t0, t1):
    real, frees, families, fam_of, outside = size_items(sc)
    holds = load_holds(cfg)
    now = time.time()
    min_item = cfg.get("min_item_gb", 0.5) * GB
    rows = []
    for it in sc.items:
        rep, back = KINDS[it.kind]
        h = holds_of(it, holds, now) if rep else []
        iid = hashlib.sha1(f"{machine}:{it.path}".encode()).hexdigest()[:8]
        rows.append({
            "id": iid, "kind": it.kind, "path": it.path, "root": it.root,
            "volume": next(r["volume"] for r in sc.roots if r["path"] == it.root),
            "files": it.files, "apparent": it.apparent, "alloc": it.alloc,
            "private": it.private, "real": round(real[it.idx]), "frees": round(frees[it.idx]),
            "family": fam_of.get(it.idx, -1),
            "mtime": datetime.datetime.fromtimestamp(it.mtime).isoformat(timespec="minutes") if it.mtime else "",
            "replaceable": back, "candidate": bool(rep and not h), "holds": h,
        })
    fam_out = []
    for n, f in enumerate(families):
        alone = [rows[i]["frees"] for i in f["items"]]
        fam_out.append({"family": n, "items": [rows[i]["id"] for i in f["items"]],
                        "kinds": sorted({rows[i]["kind"] for i in f["items"]}),
                        "together": f["together"], "alloc": f["alloc"],
                        "any_one_max": max(alone), "any_one_min": min(alone)})
    return {
        "machine": machine, "started": datetime.datetime.fromtimestamp(t0).isoformat(timespec="seconds"),
        "seconds": round(t1 - t0), "paused_s": round(sc.paused_s), "tool": tool_rev(), "clone_min_bytes": sc.clone_min,
        "files": sc.files, "errors": sc.errors, "blocked": sc.blocked, "unreadable": sc.unreadable,
        "outside_shared": outside, "min_item": min_item,
        "volumes": sc.volumes, "roots": sc.roots, "items": rows, "families": fam_out,
    }


def write_md(rep, path):
    rows = rep["items"]
    by_id = {r["id"]: r for r in rows}
    min_item = rep["min_item"]
    L = []
    w = L.append
    w(f"# Disk scan: {rep['machine']}, {rep['started']}")
    w("")
    w(f"{rep['files']:,} files in {rep['seconds']} s (paused {rep['paused_s']} s), "
      f"{rep['errors']} errors, {len(rep['blocked'])} blocked folders; tool {rep['tool']}."
      + (f" Files under {rep['clone_min_bytes'] / (1 << 20):g} MB are counted at their allocated size (no clone lookup)."
         if rep.get('clone_min_bytes') else ""))
    w("Sizes in GB (10^9). alloc = what du says; real = private + a share of each clone group; "
      "frees = what deleting that item alone frees.")
    w("")
    w("## Volumes")
    w("")
    w("| volume | uuid | fs | size | in use | free | scanned alloc | scanned real | not scanned |")
    w("|---|---|---|---:|---:|---:|---:|---:|---:|")
    for key, v in rep["volumes"].items():
        vr = [r for r in rows if r["volume"] == key]
        a = sum(r["alloc"] for r in vr)
        re_ = sum(r["real"] for r in vr)
        w(f"| {v['mount']} | {v['uuid'][:8]} | {v['fs']} | {gb(v['size'])} | {gb(v['used'])} | "
          f"{gb(v['free'])} | {gb(a)} | {gb(re_)} | {gb(v['used'] - re_)} |")
    w("")
    w("'not scanned' = in use minus scanned real: other folders, snapshots, and APFS metadata.")
    if rep["outside_shared"] > GB:
        w(f"{gb(rep['outside_shared'])} GB of clone groups are shared with files outside the roots "
          "(counted inside; deleting the scanned side does not free them).")
    w("")
    w("## By root and kind (real)")
    w("")
    kinds = [k for k in KINDS if any(r["kind"] == k for r in rows)]
    w("| root | " + " | ".join(kinds) + " | total |")
    w("|---|" + "---:|" * (len(kinds) + 1))
    for root in rep["roots"]:
        rr = [r for r in rows if r["root"] == root["path"]]
        cells = [gb(sum(r["real"] for r in rr if r["kind"] == k)) for k in kinds]
        w(f"| {root['label']} | " + " | ".join(cells) + f" | {gb(sum(r['real'] for r in rr))} |")
    w("")
    w("## Candidates (replaceable, no hold), by what deleting frees")
    w("")
    cand = sorted((r for r in rows if r["candidate"] and max(r["frees"], r["real"]) >= min_item),
                  key=lambda r: (-r["frees"], -r["real"]))
    w("| id | kind | path | alloc | real | frees | family | modified | comes back |")
    w("|---|---|---|---:|---:|---:|---:|---|---|")
    for r in cand[:60]:
        fam = str(r["family"]) if r["family"] >= 0 else ""
        w(f"| {r['id']} | {r['kind']} | `{r['path']}` | {gb(r['alloc'])} | {gb(r['real'])} | "
          f"{gb(r['frees'])} | {fam} | {r['mtime'][:10]} | {r['replaceable']} |")
    if len(cand) > 60:
        w(f"| | | ... {len(cand) - 60} more in the TSV | | | | | | |")
    w(f"\n{len(cand)} candidates, {gb(sum(r['frees'] for r in cand))} GB freed one by one; "
      "families below free more together.")
    w("")
    w("## Clone families (delete together to free)")
    w("")
    w("| family | items | kinds | alloc | frees together | any one frees | largest members |")
    w("|---:|---:|---|---:|---:|---:|---|")
    for f in rep["families"][:25]:
        if f["together"] < min_item:
            continue
        names = ", ".join(f"`{os.path.basename(by_id[i]['path'])}`" for i in f["items"][:3])
        w(f"| {f['family']} | {len(f['items'])} | {','.join(f['kinds'])} | {gb(f['alloc'])} | "
          f"{gb(f['together'])} | {gb(f['any_one_min'])}–{gb(f['any_one_max'])} | {names} |")
    w("")
    w("## Held (replaceable, but something still needs it)")
    w("")
    held = sorted((r for r in rows if r["holds"] and r["real"] >= min_item), key=lambda r: -r["real"])
    w("| id | kind | path | real | frees | holds |")
    w("|---|---|---|---:|---:|---|")
    for r in held[:40]:
        w(f"| {r['id']} | {r['kind']} | `{r['path']}` | {gb(r['real'])} | {gb(r['frees'])} | "
          f"{'; '.join(r['holds'])} |")
    w("")
    w("## Kept kinds (traces, captures, protected, caches) and unclassified")
    w("")
    w("| id | kind | path | alloc | real | modified |")
    w("|---|---|---|---:|---:|---|")
    kept = sorted((r for r in rows if not KINDS[r["kind"]][0] and r["real"] >= min_item),
                  key=lambda r: -r["real"])
    for r in kept[:50]:
        w(f"| {r['id']} | {r['kind']} | `{r['path']}` | {gb(r['alloc'])} | {gb(r['real'])} | {r['mtime'][:10]} |")
    if rep["blocked"]:
        w("\n## Blocked folders (listing timed out)\n")
        for b in rep["blocked"]:
            w(f"- `{b}`")
    if rep.get("unreadable"):
        w("\n## Unreadable folders (no permission; not counted)\n")
        for b in rep["unreadable"]:
            w(f"- `{b}`")
    with open(path, "w") as f:
        f.write("\n".join(L) + "\n")


TSV_COLS = ["id", "kind", "path", "files", "apparent", "alloc", "private", "real", "frees",
            "family", "mtime", "candidate", "holds", "replaceable", "volume", "root"]


def write_outputs(rep, out):
    os.makedirs(out, exist_ok=True)
    base = os.path.join(out, f"{rep['started'][:10]}-{rep['machine']}")
    with open(base + ".json", "w") as f:
        json.dump(rep, f, indent=1)
    with open(base + ".tsv", "w") as f:
        f.write("\t".join(TSV_COLS) + "\n")
        for r in sorted(rep["items"], key=lambda r: -r["real"]):
            f.write("\t".join(";".join(r[c]) if c == "holds" else str(r[c]) for c in TSV_COLS) + "\n")
    write_md(rep, base + ".md")
    return base


# ---------------------------------------------------------------- combine

def combine(paths, out):
    reps = []
    for p in paths:
        with open(p) as f:
            reps.append(json.load(f))
    reps.sort(key=lambda r: r["started"])
    latest = {}  # volume key -> (machine, started, volume)
    for r in reps:
        for k, v in r["volumes"].items():
            latest[k] = (r["machine"], r["started"], v, r)
    L = ["# Disk scan: all machines", "",
         "A volume seen in several reports counts once, from its latest scan.", "",
         "| volume | uuid | scanned on | at | in use | free | scanned real | candidates frees |",
         "|---|---|---|---|---:|---:|---:|---:|"]
    tot_free = tot_cand = 0
    for k, (m, at, v, r) in sorted(latest.items(), key=lambda kv: kv[1][2]["mount"]):
        vr = [x for x in r["items"] if x["volume"] == k]
        cand = sum(x["frees"] for x in vr if x["candidate"])
        tot_free += v["free"]
        tot_cand += cand
        L.append(f"| {v['mount']} | {v['uuid'][:8]} | {m} | {at} | {gb(v['used'])} | {gb(v['free'])} | "
                 f"{gb(sum(x['real'] for x in vr))} | {gb(cand)} |")
    L += ["", f"Free now {gb(tot_free)} GB; candidates without holds free {gb(tot_cand)} GB one by one."]
    os.makedirs(out, exist_ok=True)
    p = os.path.join(out, f"{datetime.date.today().isoformat()}-all.md")
    with open(p, "w") as f:
        f.write("\n".join(L) + "\n")
    return p


# ---------------------------------------------------------------- main

def load_config(path):
    with open(os.path.expanduser(path)) as f:
        return json.load(f)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("scan")
    s.add_argument("--config", required=True)
    s.add_argument("--machine", help="name in the report (default: the config's, else the host name)")
    s.add_argument("--out", help="output folder (default: the config's out_dir)")
    s.add_argument("--root", action="append", help="scan only these roots (paths from the config)")
    s.add_argument("--throttle", action="store_true",
                   help="throttled disk I/O tier: for a scan that shares the disk with other work (default: normal)")
    s.add_argument("--no-throttle", action="store_true", help=argparse.SUPPRESS)   # the old opt-out; normal is the default now
    c = sub.add_parser("combine")
    c.add_argument("--out", required=True)
    c.add_argument("reports", nargs="+")
    a = ap.parse_args(argv)
    if a.cmd == "combine":
        print(combine(a.reports, a.out))
        return 0
    cfg = load_config(a.config)
    machine = a.machine or cfg.get("machine") or socket.gethostname().split(".")[0]
    out = os.path.expanduser(a.out or cfg.get("out_dir", "."))
    if a.throttle:
        io_throttle()
    sc = Scanner(cfg, log=lambda m: print(m, flush=True))
    t0 = time.time()
    want = {os.path.realpath(os.path.expanduser(r)) for r in a.root} if a.root else None
    scanned = 0
    for r in cfg.get("roots", []):
        r = {"path": r} if isinstance(r, str) else r
        p = os.path.realpath(os.path.expanduser(r["path"]))
        if want and p not in want:
            continue
        if r.get("volume_uuid") and os.path.isdir(p) and volume_of(p)["uuid"] != r["volume_uuid"]:
            print("skip (other volume): " + p)
            continue
        print("scan " + p, flush=True)
        scanned += sc.scan_root(p, r.get("report_only", False), r.get("label"))
    if not scanned:
        print("no root found", file=sys.stderr)
        return 2
    rep = build_report(sc, cfg, machine, t0, time.time())
    base = write_outputs(rep, out)
    print(f"DONE {sc.files} files, {sc.errors} errors, {len(sc.blocked)} blocked, "
          f"{rep['seconds']} s -> {base}.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
