#!/usr/bin/env python3
"""dmsh_rewrite.py unordered_compare: the translator's five statements for an unordered compare (X op Y || isnan(X) || isnan(Y)) become one IEEE predicate,
!(X inverse-op Y). Checks the rewrite's shape, that it is exact for every class of input (NaN, inf, signed zero, equal, ordered), and that it leaves alone what it must not touch."""
from pathlib import Path
import itertools
import math
import operator
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'tools'))
import dmsh_rewrite

OPS = {'>=': operator.ge, '>': operator.gt, '<': operator.lt, '<=': operator.le}
VALUES = [float('nan'), float('inf'), -float('inf'), 0.0, -0.0, 1.0, -1.0, 1e-38, 3.5]


def five(op, x='_10', y='_11', swap=False):
    nx, ny = (y, x) if swap else (x, y)
    return '\n'.join([f'    bool _20 = {x} {op} {y};', f'    bool _21 = isnan({nx});', '    bool _22 = _20 || _21;', f'    bool _23 = isnan({ny});', '    bool _24 = _22 || _23;'])


def evaluate(msl, x, y):
    """runs the statements as Python (bool, ||, !, isnan) and returns _24"""
    env = {'_10': x, '_11': y, 'isnan': math.isnan}
    for l in msl.split('\n'):
        l = l.strip().removeprefix('bool ').rstrip(';').replace('||', 'or').replace('!(', 'not (')
        name, expr = l.split(' = ', 1); env[name] = eval(expr, {}, env)
    return env['_24']


class UnorderedCompare(unittest.TestCase):
    def test_rewrites_to_one_predicate(self):
        for op, inv in (('>=', '<'), ('>', '<='), ('<', '>='), ('<=', '>')):
            out = dmsh_rewrite.unordered_compare(five(op)).split('\n')
            self.assertEqual(out[4], f'    bool _24 = !(_10 {inv} _11);')
            self.assertEqual(out[:4], five(op).split('\n')[:4])   # the other statements stay (the compiler drops them)

    def test_exact_for_every_input(self):
        for op, swap in itertools.product(OPS, (False, True)):
            src = five(op, swap=swap); out = dmsh_rewrite.unordered_compare(src)
            self.assertNotEqual(src, out)
            for x, y in itertools.product(VALUES, VALUES):
                want = OPS[op](x, y) or math.isnan(x) or math.isnan(y)
                self.assertEqual(evaluate(out, x, y), want, (op, swap, x, y))
                self.assertEqual(evaluate(src, x, y), want, (op, swap, x, y))

    def test_leaves_other_shapes(self):
        for src in (five('>=').replace('isnan(_11)', 'isnan(_12)'),        # a NaN test of another value
                    five('>=').replace('_20 || _21', '_20 && _21'),        # not an or
                    '    bool _20 = _10 == _11;\n    bool _21 = isnan(_10);\n    bool _22 = _20 || _21;\n    bool _23 = isnan(_11);\n    bool _24 = _22 || _23;'):   # == has no one-compare inverse
            self.assertEqual(dmsh_rewrite.unordered_compare(src), src)

    def test_switch_off_gives_the_input(self):   # DMSH_UNORD_CMP=0
        src = five('>=')
        self.assertNotEqual(dmsh_rewrite.unordered_compare(src), src)
        old = dmsh_rewrite.UNORD_CMP
        try:
            dmsh_rewrite.UNORD_CMP = False
            self.assertEqual(dmsh_rewrite.unordered_compare(src), src)
        finally: dmsh_rewrite.UNORD_CMP = old

    def test_switch_enters_the_key(self):
        self.assertIn("b'\\0unord_cmp\\0' + str(int(dmsh_rewrite.UNORD_CMP)).encode()", (Path(__file__).resolve().parents[1] / 'tools' / 'dmsh_build.py').read_text())


if __name__ == '__main__':
    unittest.main()
