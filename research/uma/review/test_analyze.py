import json
from pathlib import Path
import tempfile
import unittest
import analyze


class Review(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.d=Path(tmp.name)/'key'/'scene'
        self.d.mkdir(parents=True)

    def fixture(self):
        times=dict(A=10,B=9,C=8,D=6,E=10.1)
        (self.d/'verified.json').write_text(json.dumps(
            dict(fc='test',key='key',scene='scene',pairs_ms=[times]*4)))
        for i,order in enumerate(['ABCDE','ABCDE','EDCBA','CDABE','EBADC']):
            lines=[f'diff\t{x}@spec\tbit-exact\tpixels differing 0' for x in order[1:]]
            lines.extend(f'time\t{x}@spec\tignored\t{times[x]}' for x in order)
            (self.d/f'{i}.log').write_text('\n'.join(lines))

    def test_failed_before_summary(self):
        (self.d/'1.log').write_text('diff\tB@spec\tbit-exact\n'
                                     'diff\tC@spec\tnot exact\tpixels differing 303\n'
                                     'diff\tD@spec\tnot exact\tpixels differing 303\n')
        with self.assertRaisesRegex(ValueError, '1.log output mismatch.*C@spec.*303.*D@spec'):
            analyze.read_scene(self.d, True, 'test')

    def test_stack(self):
        self.fixture()
        ratios,noise=analyze.read_scene(self.d,True,'test')
        self.assertAlmostEqual(ratios['DA'],-40)
        self.assertAlmostEqual(ratios['DC'],-25)
        self.assertAlmostEqual(noise,1)
        with self.assertRaises(ValueError):
            analyze.read_scene(self.d,True,'old')

    def test_reject(self):
        for before,after in [('bit-exact','not exact'),('D@spec','B@spec'),('ignored\t10.1','ignored\t11')]:
            self.fixture()
            f=self.d/'3.log'
            f.write_text(f.read_text().replace(before,after))
            with self.assertRaises(ValueError):
                analyze.read_scene(self.d,True,'test')

    def test_pass(self):
        f=self.d/'pass.tsv'
        f.write_text('frame\tpass\tdraw_rows\tgpu_draws\tencoders\tencoder_us\thot_keys\tall_keys\n'
                     '4200\t8\t3\t3\t1\t120\ta,b\ta,b,c\n')
        self.assertEqual(list(analyze.passes(f,{'a','b'})),[('8','120',3,'a,b')])
        f.write_text(f.read_text().replace('3\t3','3\t2'))
        with self.assertRaises(ValueError):
            list(analyze.passes(f,{'a','b'}))

    def test_no_fragment_placeholder(self):
        f=self.d/'pass.tsv'
        f.write_text('frame\tpass\tdraw_rows\tgpu_draws\tencoders\tencoder_us\thot_keys\tall_keys\n'
                     '4200\t8\t3\t3\t1\t120\ta,b\t-,a,b\n')
        self.assertEqual(list(analyze.passes(f,{'a','b'})),[('8','120',2,'a,b')])

    def test_stats(self):
        f=self.d/'A.stats'
        f.write_text('FSBENCH_FC=test\na.metallib\tregs=128 spill=48 instr=1245 ureg=60')
        self.assertEqual(analyze.stats(f,'test'),(128,48,1245))
        with self.assertRaises(ValueError):
            analyze.stats(f,'other')

    def test_control(self):
        lines=[f'verified hit={h} variant={v}' for h in range(2) for v in range(2)]
        lines.extend(f'{h} {p} {v} {1 if v else 2+h}' for p in range(24) for h in range(2) for v in range(2))
        for i in range(4):
            (self.d/f'control{i}.txt').write_text('\n'.join(lines))
        self.assertEqual(analyze.control(self.d),[3,2])
        (self.d/'control2.txt').write_text('\n'.join(lines[:-1]))
        with self.assertRaises(ValueError):
            analyze.control(self.d)
