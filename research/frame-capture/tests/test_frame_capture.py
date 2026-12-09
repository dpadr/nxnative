#!/usr/bin/env python3
# research/frame-capture: cheap checks (no host, no capture): every tool compiles, the shell scripts parse,
# the CLIs fail cleanly without input, capture_e.sh refuses to run without its paths, and no tool carries a local path.
import py_compile
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
PY = sorted(HERE.glob('*.py')) + sorted((HERE / 'p43').glob('*.py'))
SH = sorted(HERE.glob('*.sh'))
ZSH = shutil.which('zsh')


def run(args, **kw):
    return subprocess.run(args, capture_output=True, text=True, timeout=60, **kw)


class Tools(unittest.TestCase):
    def test_python_compiles(self):
        self.assertTrue(PY)
        with tempfile.TemporaryDirectory() as t:
            for p in PY:
                py_compile.compile(str(p), cfile=str(Path(t) / (p.name + 'c')), doraise=True)

    @unittest.skipUnless(ZSH, 'zsh not installed')
    def test_shell_parses(self):
        for p in SH:
            r = run([ZSH, '-n', str(p)])
            self.assertEqual(r.returncode, 0, f'{p.name}: {r.stderr}')

    def test_frame_capture_usage_and_missing_log(self):
        r = run([sys.executable, str(HERE / 'frame_capture.py')])
        self.assertEqual(r.returncode, 2)
        with tempfile.TemporaryDirectory() as t:
            r = run([sys.executable, str(HERE / 'frame_capture.py'), t])
            self.assertEqual(r.returncode, 1)
            self.assertIn('no ', r.stdout)

    def test_buf_edges_usage(self):
        self.assertEqual(run([sys.executable, str(HERE / 'buf_edges.py')]).returncode, 2)

    @unittest.skipUnless(ZSH, 'zsh not installed')
    def test_capture_e_needs_paths(self):
        env = {'PATH': '/usr/bin:/bin', 'SCENE': 'kk', 'TAG': 'x', 'DRY': '1'}
        r = run([ZSH, str(HERE / 'capture_e.sh')], env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('WORK', r.stderr + r.stdout)
        with tempfile.TemporaryDirectory() as t:
            r = run([ZSH, str(HERE / 'capture_e.sh')], env=dict(env, WORK=t))
            self.assertEqual(r.returncode, 2)
            self.assertIn('TEMPLATE', r.stdout)

    @unittest.skipUnless(ZSH, 'zsh not installed')
    def test_join_counters_usage(self):
        self.assertEqual(run([ZSH, str(HERE / 'join_counters.sh')]).returncode, 2)

    def test_no_local_paths(self):
        for p in PY + SH + [HERE / 'README.md']:
            s = p.read_text(errors='replace')
            for bad in ('/Users/', '/Volumes/', 'mainreg/'):
                self.assertNotIn(bad, s, f'{p.name} contains {bad}')


if __name__ == '__main__':
    unittest.main()
