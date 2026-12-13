#!/usr/bin/env python3
# research/frame-capture: framegraph.py, rank.py, replayprof.py and pass_census.py on tiny synthetic inputs (no host, no capture).
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]

LOG = """\
[pass] F10 P 1 c0 ser=5 lv0 sl0
[pass] F10 B 1 st1 tex ser=3
[pass] F10 K 2 st5 key=aaaa1111
[pass] F10 X 2 dispatch aaaa1111 groups 4x1x1
[pass] F10 P 3 c0 ser=6 lv0 sl0
[pass] F10 B 3 st1 tex ser=5
[gpuprof] F10  0 100.0 us render pass 1 64x64 colors 1 depth 0 loads 0 draws 2
[gpuprof] F10  1 50.0 us compute / copy after pass 1 copies 0 dispatches 1
[gpuprof] F10  2 200.0 us render pass 3 64x64 colors 1 depth 0 loads 0 draws 3
[gpuprof] frame 10: render 0.30 ms, compute / copy 0.05 ms over 3 encoders, first start to last end 0.40 ms
[pass] F10 K 1 st1 key=fs000001
[pass] F10 K 3 st1 key=fs000003
"""

XML = """<?xml version="1.0"?>
<trace-query-result><node>
<row><thread id="1" fmt="NVN queue replay 0x1"/><thread-state id="2" fmt="Running"/>
<backtrace id="3"><frame id="4" name="encode_args_"><binary id="5" name="dmhost"/></frame><frame id="6" name="replay_main"><binary ref="5"/></frame></backtrace></row>
<row><thread ref="1"/><thread-state ref="2"/><backtrace ref="3"/></row>
<row><thread id="7" fmt="Main Thread"/><thread-state ref="2"/><backtrace ref="3"/></row>
</node></trace-query-result>
"""

PASSES = ("frame\teid\tkind\tlabel\tloadstore\tsplit\tsame_att\tidle_class\trole\talias\tvertex_ms\tfrag_ms\tls_ms\n"
          "1\t1\tR\tp1 main d1\tLS\t-\t-\t-\tmain\t-\t0.001\t0.005\t0.001\n"
          "1\t2\tR\tp2 post\tLS\tsplit\tsame\t-\tpost\t-\t0.010\t0.100\t0.000\n"
          "1\t3\tC\tcompute\t-\t-\t-\t-\t-\t-\t0\t0\t0\n")
EDGES = "frame\tproducer\tconsumer\thazard\n1\t1\t2\tfull\n"
READS = "frame\tconsumer\twriter\n1\t2\t1\n"


def run(args, **kw):
    return subprocess.run([sys.executable] + [str(a) for a in args], capture_output=True, text=True, timeout=60, **kw)


class MergedTools(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory(); self.d = Path(self.t.name)
        (self.d / 'game.log').write_text(LOG)

    def tearDown(self):
        self.t.cleanup()

    def test_framegraph(self):
        r = run([HERE / 'framegraph.py', self.d / 'game.log', '10', '--raw', 'aaaa'])
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], 'frame 10: 3 nodes (2 render passes, 1 dispatches, 0 copies / clears; raw-memory dispatches 1)')
        self.assertIn('host encoder sequence: 3 encoders = 2 render + 1 compute / copy  (gpuprof lists 3 encoder lines)', lines)
        self.assertTrue(any(l.startswith('graph: ') and 'node time summed 0.35 ms' in l for l in lines), r.stdout)
        self.assertEqual(run([HERE / 'framegraph.py']).returncode, 1)

    def test_rank(self):
        r = run([HERE / 'rank.py', self.d / 'game.log', '--key-frame', '10', '--top', '5'])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('frames 10-10: 1 profiled, key frame 10 with 3 encoders; per-encoder medians sum 0.35 ms', r.stdout)
        self.assertIn('| 1 | 2 | R | 200.0 | 57.1 | 57.1 |  | pass 64x64 c1 d0 draws 3 | fs000003×1 |', r.stdout)

    def test_replayprof(self):
        (self.d / 'tp.xml').write_text(XML)
        r = run([HERE / 'replayprof.py', self.d / 'tp.xml', '5'])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('replay samples running: 2', r.stdout)
        self.assertIn("100.0%  ('encode_args_', 'own')", r.stdout)

    def test_pass_census(self):
        for n, s in (('passes.tsv', PASSES), ('edges.tsv', EDGES), ('reads.tsv', READS)): (self.d / n).write_text(s)
        r = run([HERE / 'pass_census.py', self.d])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.splitlines()[0], f'{self.d.name} frames 1 R/f 2.0 all enc/f 3.0')
        self.assertIn('bucket <20: n/f 1.0 stage_a ms/f 0.001 whole ms/f 0.007', r.stdout)
        r = run([HERE / 'pass_census.py', self.d, 'tiny'])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn('tiny n/f 1.0', r.stdout)


if __name__ == '__main__':
    unittest.main()
