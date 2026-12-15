#!/usr/bin/env python3
"""summarize.py on a tiny corpus, and the phi_var_decl pattern on MSL lines."""
from __future__ import annotations

import csv
from pathlib import Path
import re
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))
import summarize  # noqa: E402


def pattern(name: str) -> re.Pattern:
    for line in (HERE / 'patterns.tsv').read_text().splitlines():
        if line.startswith(name + '\t'):
            return re.compile(line.split('\t', 1)[1], re.M)
    raise KeyError(name)


class TestPhiPattern(unittest.TestCase):
    def test_counts_uninitialized_locals_only(self):
        msl = ('    float _2729;\n    uint2 _12;\n    float _5 = _4 * 2.0;\n'
               '    float _7[4];\n    bool _9 = isnan(_8);\n    half4 _30;\n')
        self.assertEqual(len(pattern('phi_var_decl').findall(msl)), 3)


class TestSummarize(unittest.TestCase):
    def test_summary(self):
        with tempfile.TemporaryDirectory() as t:
            src, dst = Path(t, 'c'), Path(t, 'o')
            src.mkdir()
            (src / 'oot.tsv').write_text('key\tstage\tfamily\tvariants\tp_isnan\tp_phi_var_decl\n'
                                         'a\tpixel\tf\t1\t2\t0\nb\tpixel\tf\t1\t0\t3\nc\tvertex\tg\t1\t1\t0\n')
            (src / 'oot.chain').write_text('b-f734e024449d  note\n')
            (src / 'oot.f1.tsv').write_text('file\tflushes\tremovable\tkeep\na\t2\t2\t0\nb\t1\t0\t1\n')
            self.assertEqual(summarize.main(['summarize.py', str(src), str(dst)]), 0)
            rows = list(csv.DictReader(open(dst / 'summary.tsv'), delimiter='\t'))
            get = {(r['stage'], r['metric']): (r['shaders'], r['hits']) for r in rows}
            self.assertEqual(rows[0]['title_id'], '0400486024DEC000')
            self.assertEqual(get[('all', 'total')][0], '3')
            self.assertEqual(rows[0]['chain'], 'f734e024449d')
            self.assertEqual(get[('all', 'p_isnan')], ('2', '3'))
            self.assertEqual(get[('pixel', 'p_phi_var_decl')], ('1', '3'))
            self.assertEqual(get[('all', 'f1_removable')], ('1', '2'))
            self.assertIn('p_phi_var_decl', (dst / 'summary.md').read_text())


if __name__ == '__main__':
    unittest.main()
