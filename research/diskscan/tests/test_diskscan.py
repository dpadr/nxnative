"""diskscan on a small tree built in a temporary folder (needs an APFS volume for the clone checks)."""
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import diskscan  # noqa: E402

MB = 1 << 20


def write(path, size, seed=0):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(os.urandom(size))


class DiskscanTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix="diskscan-test-")
        t = cls.root = os.path.realpath(cls.tmp.name)
        cls.apfs = diskscan.volume_of(t)["fs"] == "apfs"
        # two app clones of one 4 MB binary, plus 1 MB private in the second
        write(f"{t}/apps/A.app/Contents/MacOS/bin", 4 * MB)
        os.makedirs(f"{t}/apps/B.app/Contents/MacOS")
        subprocess.run(["cp", "-c", f"{t}/apps/A.app/Contents/MacOS/bin",
                        f"{t}/apps/B.app/Contents/MacOS/bin"], check=True)
        write(f"{t}/apps/B.app/Contents/extra", MB)
        # a clone pair inside one item: deleting the item frees both
        write(f"{t}/libs/lib1/a.metallib", 2 * MB)
        subprocess.run(["cp", "-c", f"{t}/libs/lib1/a.metallib", f"{t}/libs/lib1/b.metallib"], check=True)
        # a worktree, a venv, game data, a trace, a run, a capture, an unclassified folder
        write(f"{t}/wt/feature/src/x.c", 64 * 1024)
        open(f"{t}/wt/feature/.git", "w").write("gitdir: /elsewhere\n")
        write(f"{t}/venv/lib/site.py", 1024)
        open(f"{t}/venv/pyvenv.cfg", "w").write("home = /usr\n")
        write(f"{t}/game/title.nsp", 512 * 1024)
        write(f"{t}/traces/one.gputrace/data", 256 * 1024)
        write(f"{t}/runs/r1/log.txt", 1024)
        write(f"{t}/runs/r1/stats.tsv", 1024)
        write(f"{t}/runs/c1/frames.tsv", 1024)
        write(f"{t}/misc/deep/stuff.bin", 128 * 1024)
        write(f"{t}/queue/snap/job1/run.sh", 1024)
        write(f"{t}/ignored/big.bin", 64 * 1024)
        # a folder the scan may not read (like a root-owned .Trashes) and a volume metadata folder
        write(f"{t}/locked/inside.bin", 1024)
        os.chmod(f"{t}/locked", 0)
        write(f"{t}/.Trashes/501/gone.bin", 1024)
        # an old app, mentioned in a job file
        write(f"{t}/apps/Old.app/Contents/x", 64 * 1024)
        old = time.time() - 3 * 86400
        for dp, _, fns in os.walk(f"{t}/apps/Old.app"):
            for fn in fns:
                os.utime(os.path.join(dp, fn), (old, old))
        os.makedirs(f"{t}/jobs")
        open(f"{t}/jobs/pending.sh", "w").write(f"run {t}/apps/Old.app\n")
        open(f"{t}/keep.txt", "w").write(f"{t}/wt/feature  # user pin\n")
        cls.cfg = {
            "machine": "testbox",
            "roots": [{"path": t, "label": "test"}, {"path": f"{t}/does-not-exist"}],
            "rules": [{"kind": "snap", "glob": "queue/snap/*"}, {"kind": "skip", "glob": "ignored"}],
            "holds": {"recent_hours": 24, "keep_file": f"{t}/keep.txt", "mention_dirs": [f"{t}/jobs"]},
            "min_item_gb": 0,
            "clone_min_bytes": 256 * 1024,
            "out_dir": f"{t}/out",
        }
        cfgp = f"{t}/cfg.json"
        json.dump(cls.cfg, open(cfgp, "w"))
        try:
            assert diskscan.main(["scan", "--config", cfgp, "--no-throttle"]) == 0
        finally:
            os.chmod(f"{t}/locked", 0o755)
        day = time.strftime("%Y-%m-%d")
        cls.base = f"{t}/out/{day}-testbox"
        cls.rep = json.load(open(cls.base + ".json"))
        cls.by_path = {r["path"]: r for r in cls.rep["items"]}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def item(self, rel):
        return self.by_path[os.path.join(self.root, rel)]

    def test_unreadable_and_system_dirs(self):
        # an unreadable folder is logged and listed, and the scan goes on; .Trashes is never walked
        self.assertEqual(self.rep["unreadable"], [os.path.join(self.root, "locked")])
        self.assertFalse(any("/.Trashes" in r["path"] for r in self.rep["items"]))
        self.assertIn("Unreadable folders", open(self.base + ".md").read())

    def test_small_files_skip_clone_lookup(self):
        # a file under clone_min_bytes is never looked up: its real size is its allocated size
        self.assertEqual(self.rep["clone_min_bytes"], 256 * 1024)
        r = self.item("runs/r1")
        self.assertEqual(r["real"], r["alloc"])

    def test_classify(self):
        t = self.root
        want = {
            "apps/A.app": "app", "apps/B.app": "app", "libs/lib1": "library", "wt/feature": "tree",
            "venv": "protected", "game/*.nsp": "protected", "traces/one.gputrace": "trace",
            "runs/r1": "run", "runs/c1": "capture", "queue/snap/job1": "snap", "misc/deep": "other",
        }
        for rel, kind in want.items():
            self.assertEqual(self.item(rel)["kind"], kind, rel)
        self.assertFalse(any("ignored" in p for p in self.by_path), "skip rule")
        self.assertTrue(all(p.startswith(t) for p in self.by_path))

    def test_clone_sizes(self):
        if not self.apfs:
            self.skipTest("not APFS")
        a, b = self.item("apps/A.app"), self.item("apps/B.app")
        self.assertEqual(a["alloc"], 4 * MB)
        self.assertLess(a["frees"], 64 * 1024)          # its blocks are shared with B
        self.assertGreaterEqual(b["frees"], MB)         # B's extra file is its own
        self.assertAlmostEqual(a["real"] + b["real"], 5 * MB, delta=128 * 1024)
        self.assertEqual(a["family"], b["family"])
        fam = self.rep["families"][a["family"]]
        self.assertAlmostEqual(fam["together"], 5 * MB, delta=128 * 1024)
        lib = self.item("libs/lib1")
        self.assertEqual(lib["alloc"], 4 * MB)
        self.assertAlmostEqual(lib["frees"], 2 * MB, delta=64 * 1024)  # clone group wholly inside
        self.assertEqual(lib["family"], -1)

    def test_holds(self):
        self.assertIn("keep list", self.item("wt/feature")["holds"])
        self.assertFalse(self.item("wt/feature")["candidate"])
        old = self.item("apps/Old.app")
        self.assertEqual(old["holds"], ["named in a job file"])
        self.assertTrue(any(h.startswith("modified") for h in self.item("apps/A.app")["holds"]))
        self.assertEqual(self.item("venv")["holds"], [])  # kept kinds carry no holds
        self.assertFalse(self.item("venv")["candidate"])

    def test_outputs(self):
        md = open(self.base + ".md").read()
        for s in ("## Volumes", "## Candidates", "## Clone families", "## Held", "B.app"):
            self.assertIn(s, md)
        tsv = open(self.base + ".tsv").read().splitlines()
        self.assertEqual(tsv[0].split("\t"), diskscan.TSV_COLS)
        self.assertEqual(len(tsv) - 1, len(self.rep["items"]))
        self.assertEqual(len(self.rep["roots"]), 1)

    def test_combine_dedups_volume(self):
        r2 = dict(self.rep, machine="otherbox", started="2099-01-01T00:00:00")
        p2 = os.path.join(self.root, "out", "other.json")
        json.dump(r2, open(p2, "w"))
        out = diskscan.combine([self.base + ".json", p2], os.path.join(self.root, "out"))
        md = open(out).read()
        self.assertIn("otherbox", md)
        self.assertNotIn("| testbox |", md)


if __name__ == "__main__":
    unittest.main()
