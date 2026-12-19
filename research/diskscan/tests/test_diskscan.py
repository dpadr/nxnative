#!/usr/bin/env python3
"""diskscan top on small fixtures: ranking against an exhaustive stat walk, deadline with a hung root,
pipes, empty matches, unreadable folders, the pause lock, interrupts, input errors (TOP.md acceptance)."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(HERE, "diskscan.py")
KB, MB = 1024, 1 << 20


def write(path, size):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(os.urandom(min(size, 4096)) * (size // 4096) + os.urandom(size % 4096))


def run(*args, env=None, timeout=30):
    e = dict(os.environ, **(env or {}))
    t0 = time.monotonic()
    p = subprocess.run([sys.executable, TOOL, "top", *args], capture_output=True, text=True, env=e, timeout=timeout)
    return p, time.monotonic() - t0


def tsv(out):
    lines = out.strip().splitlines()
    assert lines[0] == "reclaim\tprivate\tallocated\tlogical\tcopies\trefcnt\tpath", lines[:1]
    return [(int(r), int(pv), int(a), int(s), int(c), int(rc), p)
            for r, pv, a, s, c, rc, p in (ln.split("\t", 6) for ln in lines[1:])]


def tsv_raw(out):
    lines = out.strip().splitlines()
    assert lines[0] == "allocated\tlogical\tpath", lines[:1]
    return [(int(a), int(s), p) for a, s, p in (ln.split("\t", 2) for ln in lines[1:])]


class TopTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="diskscan-top-")
        t = cls.t = os.path.realpath(cls.tmp.name)
        write(f"{t}/a/big.bin", 3 * MB)
        write(f"{t}/a/App.app/Contents/Resources/lib.img", 2 * MB)       # inside a bundle
        write(f"{t}/a/x-work/runs/r1/trace.bin", 1 * MB + 512 * KB)       # priority folders
        os.link(f"{t}/a/big.bin", f"{t}/a/big-link.bin")                  # hard link: one slot
        with open(f"{t}/a/sparse.bin", "wb") as f:                        # sparse: small allocation
            f.truncate(50 * MB)
        subprocess.run(["cp", "-c", f"{t}/a/App.app/Contents/Resources/lib.img", f"{t}/a/clone.img"])
        os.symlink(f"{t}/a/big.bin", f"{t}/a/link-to-big")               # symlinks skipped
        write(f"{t}/a/node_modules/huge.bin", 4 * MB)                      # excluded by a skip rule
        write(f"{t}/a/.Trashes/gone.bin", 4 * MB)                          # volume metadata folder
        for i in range(30):
            write(f"{t}/a/small/f{i}.txt", KB)
        write(f"{t}/b/second.bin", 2 * MB + 256 * KB)
        write(f"{t}/locked/inside.bin", 2 * MB)
        cls.cfg = f"{t}/cfg.json"
        with open(cls.cfg, "w") as f:
            json.dump({"roots": [{"path": f"{t}/a"}, {"path": f"{t}/b"}, {"path": f"{t}/a/x-work"}],
                       "rules": [{"kind": "skip", "glob": "node_modules"}],
                       "pause_while": [f"{t}/pause.lock"]}, f)

    @classmethod
    def tearDownClass(cls):
        os.chmod(f"{cls.t}/locked", 0o755)
        cls.tmp.cleanup()

    def exhaustive(self, roots, min_b, skip=("node_modules", ".Trashes")):
        seen, rows = set(), []
        for r in roots:
            for dp, dns, fns in os.walk(r):
                dns[:] = [d for d in dns if d not in skip]
                for fn in fns:
                    p = os.path.join(dp, fn)
                    st = os.lstat(p)
                    if not os.path.isfile(p) or os.path.islink(p) or (st.st_dev, st.st_ino) in seen:
                        continue
                    seen.add((st.st_dev, st.st_ino))
                    if st.st_blocks * 512 >= min_b:
                        rows.append((st.st_blocks * 512, st.st_size, p))
        return {(a, s) for a, s, _ in rows}, len(rows)

    def test_ranking_matches_exhaustive_walk(self):
        p, _ = run("--config", self.cfg, "--min-mib", "1", "--seconds", "10", "--no-clones")
        self.assertEqual(p.returncode, 0, p.stderr)
        rows = tsv_raw(p.stdout)
        want, n = self.exhaustive([f"{self.t}/a", f"{self.t}/b"], MB)
        self.assertEqual({(a, s) for a, s, _ in rows}, want)
        self.assertEqual(len(rows), n)
        paths = [r[2] for r in rows]
        self.assertEqual(rows, sorted(rows, key=lambda r: (-r[0], r[2])))
        self.assertFalse(any("node_modules" in x or ".Trashes" in x or x.endswith("link-to-big") for x in paths))
        self.assertEqual(sum(x.endswith(("big.bin", "big-link.bin")) for x in paths), 1)   # hard link once
        self.assertNotIn(f"{self.t}/a/sparse.bin", paths)
        self.assertIn("Complete", p.stderr)

    def test_clone_grouping_subtracts_clones(self):
        p, _ = run("--config", self.cfg, "--min-mib", "1", "--seconds", "10")
        self.assertEqual(p.returncode, 0, p.stderr)
        rows = tsv(p.stdout)
        # lib.img and clone.img (APFS clone) should collapse into 1 family row on APFS
        clone_rows = [r for r in rows if r[6].endswith(("lib.img", "clone.img"))]
        self.assertEqual(len(clone_rows), 1, rows)
        self.assertIn("APFS clones subtracted", p.stderr)
        self.assertIn("Complete", p.stderr)

    def test_hung_root_returns_healthy_result_by_deadline(self):
        p, dt = run(f"{self.t}/a", f"{self.t}/b", "--min-mib", "1",
                    env={"DISKSCAN_TOP_TEST_HANG": f"{self.t}/a"})
        self.assertLess(dt, 5.5 + 1.0)   # 5 s default + cleanup, plus interpreter start on a loaded machine
        self.assertEqual(p.returncode, 1)
        self.assertIn(f"{self.t}/b/second.bin", p.stdout)
        self.assertIn("not finished (deadline)", p.stderr)

    def test_root_lists_queued_beyond_four_workers(self):
        dirs = [f"{self.t}/a"] * 0 + [f"{self.t}/q{i}" for i in range(6)]
        for d in dirs:
            os.makedirs(d, exist_ok=True)
        hang = {"DISKSCAN_TOP_TEST_HANG": dirs[0]}
        p, _ = run(*dirs, "--seconds", "1.5", env=hang)
        self.assertEqual(p.returncode, 1)
        self.assertIn("6/6 roots started", p.stderr)   # five fast ones finish and free their slots

    def test_empty_matches(self):
        p, _ = run(f"{self.t}/a/small", "--min-mib", "1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual(tsv(p.stdout), [])
        self.assertIn("try a lower --min-mib", p.stderr)
        self.assertIn("30 files checked", p.stderr)

    def test_min_mib_zero_lists_small_files(self):
        p, _ = run(f"{self.t}/a/small", "--min-mib", "0", "--limit", "5")
        self.assertEqual(len(tsv(p.stdout)), 5)

    def test_unreadable_folder_is_partial(self):
        os.chmod(f"{self.t}/locked", 0)
        try:
            p, _ = run(f"{self.t}/locked", f"{self.t}/b", "--min-mib", "1")
        finally:
            os.chmod(f"{self.t}/locked", 0o755)
        self.assertEqual(p.returncode, 1)
        self.assertIn("unreadable", p.stderr)
        self.assertIn(f"{self.t}/b/second.bin", p.stdout)

    def test_pause_lock_returns_at_once(self):
        open(f"{self.t}/pause.lock", "w").close()
        try:
            p, dt = run("--config", self.cfg)
        finally:
            os.remove(f"{self.t}/pause.lock")
        self.assertEqual(p.returncode, 1)
        self.assertIn("pause lock present", p.stderr)
        self.assertLess(dt, 3)

    def test_root_narrows_config_and_rejects_outside(self):
        p, _ = run("--config", self.cfg, "--root", f"{self.t}/a/x-work", "--min-mib", "1")
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertEqual([r[6] for r in tsv(p.stdout)], [f"{self.t}/a/x-work/runs/r1/trace.bin"])
        p, _ = run("--config", self.cfg, "--root", "/usr")
        self.assertEqual(p.returncode, 2)
        self.assertIn("outside", p.stderr)

    def test_input_errors(self):
        self.assertEqual(run()[0].returncode, 2)                                   # nothing to search
        self.assertEqual(run(f"{self.t}/a", "--config", self.cfg)[0].returncode, 2)   # both forms
        self.assertEqual(run(f"{self.t}/nope")[0].returncode, 2)                   # no usable root

    def test_interrupt_prints_ranking(self):
        p = subprocess.Popen([sys.executable, TOOL, "top", f"{self.t}/a", f"{self.t}/b", "--min-mib", "1",
                              "--seconds", "20"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                             env=dict(os.environ, DISKSCAN_TOP_TEST_HANG=f"{self.t}/a"))
        time.sleep(1.5)
        p.send_signal(signal.SIGINT)
        out, err = p.communicate(timeout=5)
        self.assertEqual(p.returncode, 130)
        self.assertIn(f"{self.t}/b/second.bin", out)
        self.assertIn("Interrupted", err)


if __name__ == "__main__":
    unittest.main()
