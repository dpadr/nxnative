#!/usr/bin/env python3
"""Cheap tests on tiny synthetic run folders: no host runs, no game data."""
import os, subprocess, sys, tempfile, unittest

TOOL = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV = dict(os.environ, RUNCOND_DIR='', RESCHURN_CACHE='', NXNATIVE_REPO='', RESCHURN_MANIFESTS='')


def run(tool, *args, env=None):
    p = subprocess.run([sys.executable, os.path.join(TOOL, tool), *args], capture_output=True, text=True, env=env or ENV)
    return p.returncode, p.stdout


CENSUS = ('[mem] guest pager census at {t} s: the rest 100 MB, in the residency set 50, addressed 300 (cold 30 s 20), eligible 2000; '
          'eligible in memory 1500 MB, paged out 100 MB; cold 30 s (protected, unwritten) 1200 MB, of it in memory 900 MB, paged out 200 MB, of it not cold 10 MB; '
          'untracked 5 MB; probed now 40 MB, untouched 30 s 800 MB, of it in memory 600 MB, paged out 100 MB; 7 reopened by a read; 1.5 ms')


class PagerCensus(unittest.TestCase):
    def test_verdict(self):
        with tempfile.TemporaryDirectory() as r:
            open(os.path.join(r, 'game.log'), 'w').write('\n'.join(CENSUS.format(t=t) for t in (200, 210, 220)) + '\n')
            rc, out = run('pagercensus.py', r)
            self.assertEqual(rc, 0, out)
            self.assertIn('load: none seen (steady = from 180 s)', out)
            self.assertIn('never-addressed rule: eligible is 87 % of the non-resident pool bytes (2000 of 2300 MB)', out)
            self.assertIn('step 0, mode 1 (upper bound): GO at 1100 MB cold and held', out)
            self.assertIn('mode 2 (reads counted): NO-GO at 700 MB', out)
            self.assertIn('probe reads so far 7', out)

    def test_no_lines(self):
        with tempfile.TemporaryDirectory() as r:
            open(os.path.join(r, 'game.log'), 'w').write('nothing\n')
            self.assertEqual(run('pagercensus.py', r), (1, 'conditions: not read No module named \'runcond\'\nno census lines\n'))


class Mem9Read(unittest.TestCase):
    def test_sections(self):
        with tempfile.TemporaryDirectory() as r:
            open(os.path.join(r, 'fp-load.txt'), 'w').write('Footprint: 3 GB\n   2 GB   100 MB   0 B   10   IOAccelerator\n   500 MB   1 GB   0 B   3   mapped file\n   2.5 GB   1.1 GB   0 B   13   TOTAL\n')
            open(os.path.join(r, 'memstat.tsv'), 'w').write('# memstat\nt\tphys_footprint\tguest\n0\t1000\t1/200\n1\t3000\t1/400\n')
            open(os.path.join(r, 'game.log'), 'w').write('[nvn] pool census flags 0x24: 3 pools 100 MB\n')
            rc, out = run('mem9read.py', r)
            self.assertEqual(rc, 0, out)
            self.assertIn('    =     2048 dirty      100 clean       0 reclaim: Metal/IOKit', out)
            self.assertIn('TOTAL 2560 dirty, 1126 clean, 0 reclaimable', out)
            self.assertIn('  footprint                                      1000     1000     1000     1000     3000   peak 3000', out)
            self.assertIn('  guest resident                                  200      200      200      200      400   peak 400', out)
            self.assertIn('--- pool census by flags: flags 0x24: 3 pools 100 MB', out)


class ResChurn(unittest.TestCase):
    def test_windows(self):
        with tempfile.TemporaryDirectory() as r:
            L = '[nvn] residency set up to frame {f}: commits {c} / {ms} ms, added 10, 5.0 MB (line 1200: 8, 4.0 MB, line 900: 2, 1.0 MB), removed 5, 100 allocations in the set (800.0 MB)'
            open(os.path.join(r, 'game.log'), 'w').write('\n'.join([L.format(f=300, c=30, ms=3.0), L.format(f=600, c=30, ms=30.0)]) + '\n')
            open(os.path.join(r, 'frames.tsv'), 'w').write('450\t@frame_ms\t400\n450\t@sync_ms\t350\n')
            rc, out = run('reschurn.py', r)
            self.assertEqual(rc, 0, out)
            self.assertIn('SYNC-STALL frames 1 at 450..450', out)
            self.assertIn('     300 pre       0      30     3.0   0.10    0.1       5     800  line 1200 8/4MB, line 900 2/1MB', out)
            self.assertIn('  stall ( 1 windows): 30 commits, 30.0 ms, 1.00 ms/commit, 0.1 adds+removes/frame, 5 MB added, set 800 MB', out)
            rc, out = run('reschurn.py', r, '--brief')
            self.assertEqual(out.strip(), 'churn per 300 frames (median): stall 1.00 ms/commit, 30 commits, 0.1 ops/frame; pre 0.10 ms/commit, 30 commits, 0.1 ops/frame; other none')


if __name__ == '__main__':
    unittest.main()
