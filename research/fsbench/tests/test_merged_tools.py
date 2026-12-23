#!/usr/bin/env python3
# research/fsbench: fsbench_fc.py / fsbench_fc.sh constants and pairbench.py's no-GPU path (no differing shader: nothing timed).
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]

STUB = """import pathlib
def view(p): return pathlib.Path(p)
"""


class MergedTools(unittest.TestCase):
    def test_fc_constants(self):
        sys.path.insert(0, str(HERE))
        try:
            import fsbench_fc
        finally:
            sys.path.pop(0)
        self.assertEqual(fsbench_fc.IN_GAME_FC, '216=1,217=0,218=1,219=1,221=0,223=1,236=0')
        self.assertEqual(fsbench_fc.FALLBACK_FC, '216=1')

    @unittest.skipUnless(shutil.which('sh'), 'no sh')
    def test_fc_shell(self):
        r = subprocess.run(['sh', '-c', f'. "{HERE}/fsbench_fc.sh"; echo "$IN_GAME_FC|$FALLBACK_FC"'], capture_output=True, text=True)
        self.assertEqual(r.stdout, '216=1,217=0,218=1,219=1,221=0,223=1,236=0|216=1\n')

    def test_pairbench_requires_env(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith('PAIR_')}
        with tempfile.TemporaryDirectory() as t:
            Path(t, 'shader_lib.py').write_text(STUB)
            env['PAIR_SHADER_LIB'] = t
            r = subprocess.run([sys.executable, str(HERE / 'pairbench.py'), 'r', t + '/o'], capture_output=True, text=True, env=env)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('pairbench: set PAIR_RUNS', r.stderr)

    def test_pairbench_same_msl_times_nothing(self):
        with tempfile.TemporaryDirectory() as t:
            d = Path(t)
            (d / 'lib').mkdir(); (d / 'lib' / 'shader_lib.py').write_text(STUB)
            (d / 'img').mkdir(); (d / 'img' / '0123456789abcdef_b.metal').write_text('// same\n')
            (d / 'runs' / 'r1').mkdir(parents=True)
            (d / 'runs' / 'r1' / 'game.log').write_text('[pass] F7 j 3 draw-entry vs=x fs=0123456789abcdef_b\n' * 2)
            env = dict(os.environ, PAIR_SHADER_LIB=str(d / 'lib'), PAIR_RUNS=str(d / 'runs'), PAIR_FRAME='7', PAIR_FB='/nonexistent', PAIR_REF=str(d / 'img'))
            env.pop('PAIR_R2', None)
            r = subprocess.run([sys.executable, str(HERE / 'pairbench.py'), 'r1', str(d / 'out')], capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(r.stdout, f'0 timed into {d}/out/summary.tsv\n')
            self.assertEqual((d / 'out' / 'summary.tsv').read_text(), '')


if __name__ == '__main__':
    unittest.main()
