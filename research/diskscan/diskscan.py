#!/usr/bin/env python3
"""diskscan: the largest individual files under some folders, back in a few seconds (TOP.md).

    diskscan.py top DIR [DIR ...]            [--limit N] [--seconds S] [--min-mib M]
    diskscan.py top --config CFG [--root DIR ...] [--limit N] [--seconds S] [--min-mib M]

Ranks regular files by allocated size (st_blocks * 512), with the logical size beside it. No clone
lookups, no content reads, no holds, no reports: one non-following stat per entry. Allocation can include
blocks shared with clones, so rows are never summed as space to free.

Filesystem work runs in disposable worker subprocesses (one per root, at most four at once); the parent
merges their rankings, owns the terminal and enforces the deadline whatever the workers are doing.
Exit: 0 complete, 1 partial (deadline, unreadable folders, omitted roots, pause lock), 2 bad input or
no usable root, 130 interrupted.
"""
from __future__ import annotations

import argparse
import collections
import ctypes
import ctypes.util
import fnmatch
import heapq
import json
import os
import plistlib
import select
import signal
import struct
import subprocess
import sys
import threading
import time

T_ENTRY = time.monotonic()   # the deadline counts from command entry

MIB = 1 << 20
MAX_WORKERS = 4
EMIT_S = 0.1            # worker: ranking updates at most every 100 ms (the first hit at once)
BATCH_N, BATCH_S = 256, 0.02
RENDER_S = 0.25         # parent: at most four refreshes a second
CLEANUP_S = 0.2
PRIORITY = ("*-work", "*_build", "runs", "captures", "archives", "build", "DerivedData")
SYSTEM_DIRS = {".Trashes", ".Spotlight-V100", ".fseventsd", ".DocumentRevisions-V100", ".TemporaryItems"}
FAST_SKIP_DIRS = {".git", "venv", ".venv", "macnative-venv", "node_modules", "__pycache__", "site-packages"}
WORKER_THREADS = 4


# ---------------------------------------------------------------- APFS clone lookup (post-walk only)
_APFS_READY = False
_libc = None
_AL = None
_OPTS = 0x1 | 0x8 | 0x20   # FSOPT_NOFOLLOW | FSOPT_PACK_INVAL_ATTRS | FSOPT_ATTR_CMN_EXTENDED
_ATTR_FILE_ALLOCSIZE = 0x4
_ATTR_CMNEXT_PRIVATESIZE = 0x8
_ATTR_CMNEXT_CLONEID = 0x100
_ATTR_CMNEXT_CLONE_REFCNT = 0x1000


def _init_apfs():
    global _APFS_READY, _libc, _AL
    if _APFS_READY:
        return _libc is not None
    _APFS_READY = True
    if sys.platform != "darwin":
        return False
    try:
        lib = ctypes.CDLL(ctypes.util.find_library("c"), use_errno=True)

        class _attrlist(ctypes.Structure):
            _fields_ = [("bitmapcount", ctypes.c_ushort), ("reserved", ctypes.c_ushort),
                        ("commonattr", ctypes.c_uint32), ("volattr", ctypes.c_uint32),
                        ("dirattr", ctypes.c_uint32), ("fileattr", ctypes.c_uint32),
                        ("forkattr", ctypes.c_uint32)]

        lib.getattrlist.argtypes = [ctypes.c_char_p, ctypes.c_void_p, ctypes.c_void_p,
                                    ctypes.c_size_t, ctypes.c_uint64]
        _AL = _attrlist(5, 0, 0x80000000, 0, 0, _ATTR_FILE_ALLOCSIZE,
                        _ATTR_CMNEXT_PRIVATESIZE | _ATTR_CMNEXT_CLONEID | _ATTR_CMNEXT_CLONE_REFCNT)
        _libc = lib
        return True
    except Exception:
        return False


def apfs_clone_info(path, alloc_fallback):
    """Return (private_bytes, clone_id, clone_refcnt) for one regular file; fallback off APFS."""
    if not _init_apfs():
        return alloc_fallback, 0, 1
    buf = ctypes.create_string_buffer(256)
    try:
        if _libc.getattrlist(os.fsencode(path), ctypes.byref(_AL), buf, 256, _OPTS) != 0:
            return alloc_fallback, 0, 1
        raw = buf.raw
        ret = struct.unpack_from("<5I", raw, 4)
        alloc, priv, cid = struct.unpack_from("<qqQ", raw, 24)
        rc = struct.unpack_from("<I", raw, 48)[0]
        f = ret[4]
        pv = priv if (f & _ATTR_CMNEXT_PRIVATESIZE) else alloc_fallback
        if alloc_fallback and pv is not None:
            pv = min(pv, alloc_fallback)
        cid = cid if (f & _ATTR_CMNEXT_CLONEID) else 0
        rc = rc if (f & _ATTR_CMNEXT_CLONE_REFCNT) else 1
        return pv, cid, max(1, rc)
    except OSError:
        return alloc_fallback, 0, 1


def _match(pattern, rel, absp):
    """As diskscan's: a pattern with a / matches the path (relative to the root, or absolute when it starts
    with / or ~); one without matches the basename."""
    if pattern.startswith(("/", "~")):
        return fnmatch.fnmatchcase(absp, os.path.expanduser(pattern))
    if "/" in pattern:
        return fnmatch.fnmatchcase(rel, pattern)
    return fnmatch.fnmatchcase(os.path.basename(absp), pattern)


def volume_uuid(path):
    """APFS volume UUID of the volume holding path ('' if unknown). Runs in a worker: df and diskutil may block."""
    out = subprocess.run(["df", "-P", path], capture_output=True, text=True).stdout.splitlines()
    mount = out[-1].split(None, 5)[5] if len(out) > 1 else "/"
    try:
        return plistlib.loads(subprocess.run(["diskutil", "info", "-plist", mount],
                                             capture_output=True).stdout).get("VolumeUUID", "")
    except Exception:
        return ""


def esc(path):
    """The path with control and unprintable characters escaped, so it prints on one line and copies."""
    if path.isprintable():
        return path
    return "".join(c if c.isprintable() else
                   (f"\\x{ord(c):02x}" if ord(c) < 0x100 else f"\\u{ord(c):04x}") for c in path)


def human(n):
    if n >= 1 << 30:
        return f"{n / (1 << 30):.1f} GiB"
    if n >= 10 * MIB:
        return f"{n / MIB:.0f} MiB"
    return f"{n / MIB:.1f} MiB"


# ---------------------------------------------------------------- worker (runs in a subprocess)

def worker(spec):
    """Walk one root (plus requested descendants as priority starting points), stream ranking updates as
    JSON lines on stdout. spec: id, root, starts, skip, skip_globs, pause, uuid, min, limit."""
    rid = spec["id"]
    out = sys.stdout

    def emit(**m):
        m["root"] = rid
        out.write(json.dumps(m) + "\n")
        out.flush()

    hang = os.environ.get("DISKSCAN_TOP_TEST_HANG")   # tests: a root whose filesystem calls never return
    if hang and spec["root"] == hang:
        time.sleep(3600)
    root = spec["root"]
    if not os.path.isdir(root):
        emit(ev="omit", why="not a directory")
        return
    if spec.get("uuid"):
        if volume_uuid(root) != spec["uuid"]:   # only when the config asks for the check
            emit(ev="omit", why="other volume (UUID differs)")
            return
    emit(ev="start")
    skip = set(spec["skip"])
    globs = spec["skip_globs"]
    fast_skip = not spec.get("all", False)
    pause = spec["pause"]
    minb = spec["min"]
    # Keep extra headroom in the worker heap so APFS clones don't crowd out unique files
    heap_cap = max(spec["limit"] * 6, 200) if spec.get("clones", True) else spec["limit"]
    heap = []          # (alloc, size, path, dev, ino): min-heap of the top `heap_cap`
    held = {}          # (dev, ino) -> alloc, for rows in the heap: a hard link takes one slot
    files = dirs = unreadable = 0
    last_emit = 0.0
    hits = 0

    def excluded(p, name):
        if name in SYSTEM_DIRS or (fast_skip and name in FAST_SKIP_DIRS) or p in skip:
            return True
        if not globs:
            return False
        rel = os.path.relpath(p, root)
        return any(_match(g, rel, p) for g in globs)

    def rank_msg():
        rows = sorted(heap, key=lambda r: (-r[0], r[2]))
        return [[a, s, p, dv, ino] for a, s, p, dv, ino in rows]

    later = set(spec["starts"]) - {root}   # descendants scanned first: skip them when the walk gets there
    queue = collections.deque()
    for s in [x for x in spec["starts"] if x != root] + [root]:   # requested descendants first, then the root
        try:
            st = os.lstat(s)
        except OSError:
            unreadable += 1
            continue
        queue.append((s, st.st_dev))
    seen_start = set()
    lock = threading.Lock()
    cond = threading.Condition(lock)
    active = 0
    stop_flag = False
    paused_flag = False
    n_batch, t_batch = 0, time.monotonic()

    def scan_one_dir(d, dev):
        nonlocal files, dirs, unreadable, last_emit, hits, n_batch, t_batch, stop_flag, paused_flag
        try:
            it = os.scandir(d)
        except OSError:
            with lock:
                unreadable += 1
            return []
        subdirs = []
        loc_files = loc_unread = 0
        loc_hits = []
        with it:
            for e in it:
                if stop_flag:
                    break
                try:
                    if e.is_symlink():
                        continue
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    loc_unread += 1
                    continue
                mode = st.st_mode
                if (mode & 0o170000) == 0o040000:   # directory
                    p = e.path
                    if st.st_dev != dev or excluded(p, e.name):
                        continue
                    subdirs.append((e.name, p))
                elif (mode & 0o170000) == 0o100000:   # regular file
                    loc_files += 1
                    alloc = st.st_blocks * 512
                    if alloc >= minb:
                        loc_hits.append((alloc, st.st_size, e.path, st.st_dev, st.st_ino))
        if len(subdirs) > 1:
            subdirs.sort(key=lambda x: (not any(fnmatch.fnmatchcase(x[0], g) for g in PRIORITY), x[0]))
        with lock:
            dirs += 1
            files += loc_files
            unreadable += loc_unread
            first_hit = False
            for alloc, sz, p, dv, ino in loc_hits:
                key = (dv, ino)
                if key in held:
                    continue
                if len(heap) < heap_cap:
                    heapq.heappush(heap, (alloc, sz, p, dv, ino))
                    held[key] = alloc
                    hits += 1
                    if hits == 1:
                        first_hit = True
                elif (alloc, sz, p) > heap[0][:3]:
                    old = heapq.heapreplace(heap, (alloc, sz, p, dv, ino))
                    held.pop((old[3], old[4]), None)
                    held[key] = alloc
                    hits += 1
            n_batch += loc_files + len(subdirs) + 1
            now = time.monotonic()
            if first_hit:
                last_emit = now
                emit(ev="rank", files=files, dirs=dirs, unreadable=unreadable, rows=rank_msg())
            elif n_batch >= BATCH_N or now - t_batch >= BATCH_S:
                n_batch, t_batch = 0, now
                if pause and any(os.path.exists(x) for x in pause):
                    paused_flag = True
                    stop_flag = True
                elif now - last_emit >= EMIT_S:
                    last_emit = now
                    emit(ev="rank", files=files, dirs=dirs, unreadable=unreadable, rows=rank_msg())
        return [(p, dev) for _, p in subdirs]

    def thread_loop():
        nonlocal active
        while True:
            with cond:
                while not queue and active > 0 and not stop_flag:
                    cond.wait(timeout=0.05)
                if stop_flag or (not queue and active == 0):
                    cond.notify_all()
                    return
                d, dev = queue.popleft()
                if d in seen_start:
                    continue
                if d in later or d == root:
                    seen_start.add(d)
                active += 1
            new_dirs = scan_one_dir(d, dev)
            with cond:
                for p, dv in new_dirs:
                    if not (p in later and p in seen_start):
                        queue.append((p, dv))
                active -= 1
                cond.notify_all()

    threads = [threading.Thread(target=thread_loop, daemon=True) for _ in range(WORKER_THREADS)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()
    emit(ev="done", files=files, dirs=dirs, unreadable=unreadable, rows=rank_msg(), paused=paused_flag)


# ---------------------------------------------------------------- parent

def _under(p, root):
    return p == root or p.startswith(root.rstrip(os.sep) + os.sep)


def plan(a, cfg):
    """Roots to walk as worker specs, or (None, message) for bad input. No filesystem calls beyond the
    config itself: paths are made absolute and normalized, the workers check them."""
    norm = lambda p: os.path.normpath(os.path.abspath(os.path.expanduser(p)))
    minb = int(a.min_mib * MIB)
    if cfg is None:
        if not a.dirs:
            return None, "give directories, or --config CFG (top never searches the whole machine)"
        if a.root:
            return None, "--root narrows a config's roots: use it with --config"
        roots = [{"path": norm(d), "skip": [], "skip_globs": [], "uuid": "", "label": d} for d in a.dirs]
        pause = []
        reqs = None
    else:
        if a.dirs:
            return None, "give directories or --config, not both (use --root to narrow a config)"
        skip = [norm(s) for s in cfg.get("skip", [])]
        globs = [r["glob"] for r in cfg.get("rules", []) if r.get("kind") == "skip"]
        pause = [norm(p) for p in cfg.get("pause_while", [])]
        roots = []
        for r in cfg.get("roots", []):
            r = {"path": r} if isinstance(r, str) else r
            roots.append({"path": norm(r["path"]), "skip": skip, "skip_globs": globs,
                          "uuid": r.get("volume_uuid", ""), "label": r.get("label") or r["path"]})
        if not roots:
            return None, "the config has no roots"
        reqs = [norm(x) for x in a.root] if a.root else None
    # --root: any descendant of a configured root; it inherits that root's checks and exclusions
    if reqs is not None:
        picked = []
        for q in reqs:
            owner = max((r for r in roots if _under(q, r["path"])), key=lambda r: len(r["path"]), default=None)
            if owner is None:
                return None, f"--root {q} is outside the config's roots"
            picked.append(dict(owner, path=q, label=q))
        roots = picked
    # overlapping roots: a root under another becomes a priority starting point of the outer one
    roots.sort(key=lambda r: len(r["path"]))
    groups = []
    for r in roots:
        outer = next((g for g in groups if _under(r["path"], g["root"])), None)
        if outer is not None:
            if r["path"] != outer["root"]:
                outer["starts"].append(r["path"])
            continue
        groups.append({"root": r["path"], "starts": [], "skip": r["skip"], "skip_globs": r["skip_globs"],
                       "uuid": r["uuid"], "label": r["label"], "pause": pause, "min": minb, "limit": a.limit,
                       "clones": not getattr(a, "no_clones", False), "all": getattr(a, "all", False)})
    for i, g in enumerate(groups):
        g["id"] = i
    return groups, pause


class Top:
    def __init__(self, groups, limit, seconds, tty, out, err, clones=True):
        self.groups = groups
        self.limit = limit
        self.clones = clones
        self.deadline = T_ENTRY + seconds
        self.tty = tty
        self.out, self.err = out, err
        self.state = {g["id"]: {"st": "queued", "files": 0, "unreadable": 0, "rows": [], "why": "",
                                "paused": False} for g in groups}
        self.procs = {}
        self.bufs = {}
        self.drawn = 0
        self.last_render = 0.0
        self.dirty = False
        self.first = False
        self.stopping = False

    # -- workers
    def start_next(self):
        while len(self.procs) < MAX_WORKERS:
            g = next((g for g in self.groups if self.state[g["id"]]["st"] == "queued"), None)
            if g is None:
                return
            p = subprocess.Popen([sys.executable, os.path.abspath(__file__), "--worker", json.dumps(g)],
                                 stdout=subprocess.PIPE, stdin=subprocess.DEVNULL, start_new_session=True)
            os.set_blocking(p.stdout.fileno(), False)
            self.procs[g["id"]] = p
            self.bufs[g["id"]] = b""
            self.state[g["id"]]["st"] = "started"

    def handle(self, m):
        s = self.state[m["root"]]
        ev = m["ev"]
        if ev == "omit":
            s["st"], s["why"] = "omitted", m["why"]
        elif ev in ("rank", "done"):
            s["files"], s["unreadable"] = m["files"], m["unreadable"]
            s["rows"] = m["rows"]
            if ev == "done":
                s["st"] = "paused" if m.get("paused") else "done"
            self.dirty = True
            if m["rows"] and not self.first:
                self.first = True
                self.render(force=True)

    def pump(self, timeout):
        fds = {p.stdout.fileno(): rid for rid, p in self.procs.items()}
        if not fds:
            time.sleep(min(timeout, 0.05))
            return
        try:
            ready, _, _ = select.select(list(fds), [], [], max(0.0, timeout))
        except InterruptedError:
            return
        for fd in ready:
            rid = fds[fd]
            try:
                chunk = os.read(fd, 1 << 16)
            except BlockingIOError:
                continue
            except OSError:
                chunk = b""
            if not chunk:
                self.reap(rid)
                continue
            buf = self.bufs[rid] + chunk
            *lines, self.bufs[rid] = buf.split(b"\n")
            for ln in lines:
                if ln.strip():
                    try:
                        self.handle(json.loads(ln))
                    except (ValueError, KeyError):
                        pass

    def reap(self, rid):
        p = self.procs.pop(rid)
        try:
            p.stdout.close()
        except OSError:
            pass
        p.poll()
        s = self.state[rid]
        if s["st"] == "started" and not self.stopping:   # stopped at the deadline: still "started"
            s["st"], s["why"] = "omitted", f"worker ended without a result (exit {p.returncode})"

    def stop(self):
        """Stop the workers: TERM, then KILL whatever is left after CLEANUP_S in all; read what they sent."""
        t_end = time.monotonic() + CLEANUP_S
        self.stopping = True
        for p in self.procs.values():
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except (ProcessLookupError, PermissionError):
                pass
        while self.procs and time.monotonic() < t_end:
            self.pump(t_end - time.monotonic())
            for rid, p in list(self.procs.items()):
                if p.poll() is not None and rid in self.procs:
                    self.pump(0)
                    if rid in self.procs:
                        self.reap(rid)
        for rid, p in list(self.procs.items()):
            try:
                os.killpg(p.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
            self.procs.pop(rid)
            try:
                p.stdout.close()
            except OSError:
                pass

    # -- results
    def _all_candidates(self):
        best = {}   # (dev, ino) -> (alloc, size, path, dev, ino)
        for s in self.state.values():
            for a, sz, p, dv, ino in s["rows"]:
                k = (dv, ino)
                if k not in best or p < best[k][2]:
                    best[k] = (a, sz, p, dv, ino)
        return sorted(best.values(), key=lambda r: (-r[0], r[2]))

    def ranking(self):
        return [(a, sz, p) for a, sz, p, _, _ in self._all_candidates()[:self.limit]]

    def clone_ranking(self):
        """Post-walk APFS clone grouping on the candidate set. Returns (entries, total_priv, total_reclaim, dt_ms).
        Each entry: {'alloc', 'private', 'logical', 'reclaim', 'clone_id', 'refcnt', 'paths'}."""
        t0 = time.monotonic()
        cands = self._all_candidates()
        families = {}
        singles = []
        for a, sz, p, dv, _ in cands:
            pv, cid, rc = apfs_clone_info(p, a)
            if cid and (rc > 1 or pv < a):
                k = (dv, cid)
                fam = families.get(k)
                if fam is None:
                    fam = {"alloc": a, "private": pv, "logical": sz, "clone_id": cid, "refcnt": rc, "paths": [(pv, a, sz, p)]}
                    families[k] = fam
                else:
                    fam["alloc"] = max(fam["alloc"], a)
                    fam["private"] += pv
                    fam["logical"] = max(fam["logical"], sz)
                    fam["refcnt"] = max(fam["refcnt"], rc)
                    fam["paths"].append((pv, a, sz, p))
            else:
                singles.append({"alloc": a, "private": pv, "logical": sz, "reclaim": pv,
                                "clone_id": cid, "refcnt": 1, "paths": [(pv, a, sz, p)]})
        entries = list(singles)
        for fam in families.values():
            fam["paths"].sort(key=lambda x: (-x[0], x[3]))
            # If we saw all clones (len == refcnt), deleting the whole group frees shared + private (= alloc + extra priv)
            n_seen = len(fam["paths"])
            shared = max(0, fam["alloc"] - fam["paths"][0][0])
            fam["reclaim"] = fam["private"] + (shared if n_seen >= fam["refcnt"] else 0)
            entries.append(fam)
        entries.sort(key=lambda e: (-e["reclaim"], -e["alloc"], e["paths"][0][3]))
        entries = entries[:self.limit]
        tot_priv = sum(e["private"] for e in entries)
        tot_reclaim = sum(e["reclaim"] for e in entries)
        return entries, tot_priv, tot_reclaim, (time.monotonic() - t0) * 1000.0

    def clone_table(self, entries):
        L = [f"{'Reclaim':>10}  {'Private':>10}  {'Allocated':>10}  {'Copies':>6}   Path"]
        for e in entries:
            n = len(e["paths"])
            cp = f"{n}/{e['refcnt']}" if e["refcnt"] > 1 else "1"
            L.append(f"{human(e['reclaim']):>10}  {human(e['private']):>10}  {human(e['alloc']):>10}  {cp:>6}   {esc(e['paths'][0][3])}")
            for pv, a, sz, p in e["paths"][1:4]:
                L.append(f"{'':>10}  {human(pv):>10}  {'(clone)':>10}  {'':>6}     ↳ {esc(p)}")
            if n > 4:
                L.append(f"{'':>38}     ↳ … +{n - 4} more clones")
        return L

    def status(self, final, interrupted=False):
        el = time.monotonic() - T_ENTRY
        files = sum(s["files"] for s in self.state.values())
        unread = sum(s["unreadable"] for s in self.state.values())
        n = len(self.groups)
        started = sum(1 for s in self.state.values() if s["st"] != "queued")
        complete = all(s["st"] == "done" for s in self.state.values()) and not unread
        word = "Complete" if complete and final else ("Interrupted" if interrupted else "Partial")
        line = f"{word} · {el:.1f} s · {files:,} files · {started}/{n} roots started"
        if unread:
            line += f" · {unread:,} unreadable"
        return line, complete

    def table(self, rows):
        L = [f"{'Allocated':>10}  {'Logical':>10}   Path"]
        for a, sz, p in rows:
            L.append(f"{human(a):>10}  {human(sz):>10}   {esc(p)}")
        return L

    def render(self, force=False):
        if not self.tty:
            return
        now = time.monotonic()
        if not force and (not self.dirty or now - self.last_render < RENDER_S):
            return
        self.last_render, self.dirty = now, False
        rows = self.ranking()
        L = self.table(rows) if rows else ["(no file at or above the threshold yet)"]
        line, _ = self.status(False)
        L += ["", line, "Largest seen so far · allocation can include shared blocks"]
        w = self.out
        if self.drawn:
            w.write(f"\x1b[{self.drawn}F\x1b[J")
        w.write("\n".join(L) + "\n")
        w.flush()
        self.drawn = len(L)

    def final(self, interrupted, min_mib):
        line, complete = self.status(True, interrupted)
        detail = []
        for g in self.groups:
            s = self.state[g["id"]]
            why = {"queued": "never started (deadline)", "started": "not finished (deadline)",
                   "paused": "stopped: pause lock present", "omitted": s["why"], "done": ""}[s["st"]]
            if s["unreadable"]:
                why = (why + "; " if why else "") + f"{s['unreadable']:,} unreadable"
            detail.append(f"  {esc(g['root'])}: {s['files']:,} files" + (f" · {why}" if why else ""))
        if self.clones:
            entries, tot_priv, tot_reclaim, c_ms = self.clone_ranking()
            note = (f"APFS clones subtracted ({c_ms:.0f} ms) · top-{len(entries)} single-delete private: "
                    f"{human(tot_priv)} · full-group reclaim: {human(tot_reclaim)}")
            if self.tty:
                if self.drawn:
                    self.out.write(f"\x1b[{self.drawn}F\x1b[J")
                L = self.clone_table(entries) if entries else []
                if not entries:
                    L.append(f"No file at or above {min_mib:g} MiB among {sum(s['files'] for s in self.state.values()):,} "
                             f"files checked; try a lower --min-mib.")
                L += ["", line, note] + detail
                self.out.write("\n".join(L) + "\n")
                self.out.flush()
            else:
                self.out.write("reclaim\tprivate\tallocated\tlogical\tcopies\trefcnt\tpath\n")
                for e in entries:
                    n = len(e["paths"])
                    self.out.write(f"{e['reclaim']}\t{e['private']}\t{e['alloc']}\t{e['logical']}\t{n}\t{e['refcnt']}\t{esc(e['paths'][0][3])}\n")
                self.out.flush()
                if not entries:
                    self.err.write(f"no file at or above {min_mib:g} MiB among "
                                   f"{sum(s['files'] for s in self.state.values()):,} files checked; try a lower --min-mib\n")
                self.err.write(line + "\n" + note + "\n" + "\n".join(detail) + "\n")
            return complete
        rows = self.ranking()
        if self.tty:
            if self.drawn:
                self.out.write(f"\x1b[{self.drawn}F\x1b[J")
            L = self.table(rows) if rows else []
            if not rows:
                L.append(f"No file at or above {min_mib:g} MiB among {sum(s['files'] for s in self.state.values()):,} "
                         f"files checked; try a lower --min-mib.")
            L += ["", line, "Largest seen so far · allocation can include shared blocks"] + detail
            self.out.write("\n".join(L) + "\n")
            self.out.flush()
        else:
            self.out.write("allocated\tlogical\tpath\n")
            for a, sz, p in rows:
                self.out.write(f"{a}\t{sz}\t{esc(p)}\n")
            self.out.flush()
            if not rows:
                self.err.write(f"no file at or above {min_mib:g} MiB among "
                               f"{sum(s['files'] for s in self.state.values()):,} files checked; try a lower --min-mib\n")
            self.err.write(line + "\n" + "\n".join(detail) + "\n")
        return complete

    def run(self):
        """Returns 'done', 'deadline' or 'interrupt'."""
        self.start_next()
        last_progress = 0.0
        while True:
            now = time.monotonic()
            if now >= self.deadline:
                return "deadline"
            if not self.procs and all(s["st"] != "queued" for s in self.state.values()):
                return "done"
            self.pump(min(0.05, self.deadline - now))
            for rid, p in list(self.procs.items()):   # a worker that exited: drain it, then free its slot
                if p.poll() is not None:
                    self.pump(0)
                    if rid in self.procs:
                        self.reap(rid)
            self.start_next()
            self.render()
            if not self.tty and time.monotonic() - last_progress >= 1:
                last_progress = time.monotonic()
                self.err.write(self.status(False)[0] + "\n")
                self.err.flush()


def main(a, cfg):
    groups, pause = plan(a, cfg)
    if groups is None:
        print(f"diskscan top: {pause}", file=sys.stderr)
        return 2
    tty = sys.stdout.isatty()
    t = Top(groups, a.limit, a.seconds, tty, sys.stdout, sys.stderr, clones=not getattr(a, "no_clones", False))
    locked = [p for p in pause if os.path.exists(p)]
    if locked:
        for g in groups:
            t.state[g["id"]].update(st="paused")
        t.final(False, a.min_mib)
        print(f"pause lock present: {', '.join(locked)} (top never waits for it)", file=sys.stderr)
        return 1
    interrupted = False

    def on_int(*_):
        raise KeyboardInterrupt
    old = signal.signal(signal.SIGINT, on_int)
    try:
        how = t.run()
    except KeyboardInterrupt:
        how, interrupted = "interrupt", True
    finally:
        signal.signal(signal.SIGINT, old)
    t.stop()
    complete = t.final(interrupted, a.min_mib)
    if interrupted:
        return 130
    if not any(s["st"] in ("done", "started", "paused") for s in t.state.values()) and \
            all(s["st"] == "omitted" for s in t.state.values()):
        return 2
    return 0 if complete and how == "done" else 1


def cli(argv=None):
    ap = argparse.ArgumentParser(prog="diskscan.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    add_parser(sub)
    a = ap.parse_args(argv)
    try:
        cfg = json.load(open(os.path.expanduser(a.config))) if a.config else None
    except (OSError, ValueError) as e:
        print(f"diskscan top: config: {e}", file=sys.stderr)
        return 2
    return main(a, cfg)


def add_parser(sub):
    p = sub.add_parser("top", help="the largest files found so far, back in a few seconds")
    p.add_argument("dirs", nargs="*", help="directories to search (the standalone form)")
    p.add_argument("--config", help="use the config's roots, exclusions and pause lock")
    p.add_argument("--root", action="append", help="with --config: search only this descendant of a configured root")
    p.add_argument("--limit", type=int, default=30, help="rows (default 30)")
    p.add_argument("--seconds", type=float, default=5.0, help="deadline from launch (default 5)")
    p.add_argument("--min-mib", type=float, default=256.0, help="smallest allocated size listed (default 256; 0 = all)")
    p.add_argument("--no-clones", action="store_true", help="skip post-walk APFS clone grouping (raw allocated only)")
    p.add_argument("--all", action="store_true", help="also walk .git, venv, node_modules, __pycache__")
    return p


if __name__ == "__main__":
    if sys.argv[1:2] == ["--worker"]:
        signal.signal(signal.SIGINT, signal.SIG_IGN)
        signal.signal(signal.SIGPIPE, signal.SIG_DFL)
        try:
            worker(json.loads(sys.argv[2]))
        except (BrokenPipeError, KeyboardInterrupt):
            pass
    else:
        sys.exit(cli())
