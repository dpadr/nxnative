import unittest
from elimination import candidates, generate


class EliminationTests(unittest.TestCase):
    def test_exclude_reused(self):
        one = ['index 3 6 vs fs 4 0 0 1 2 3 000001000200',
               'query 3 6 vs fs 0 pending', 'samples 3 6 0']
        keys = candidates(one, '3')
        self.assertEqual(len(keys), 1)
        other = [r.replace('3 6', '4 7') for r in one]
        self.assertFalse(candidates(one + other, '3'))
        with self.assertRaises(ValueError):
            candidates(one[:-1] + ['samples 3 6 5'], '3')
        with self.assertRaises(ValueError):
            generate('unknown source', keys, 100, 100)
        out = generate('static void draw_issue(\n    draw_issue(en, mp, prim, dw, di, tr, mdx, !pm_split);', keys, 100, 100)
        self.assertIn('case 3:', out)
        self.assertIn('pm_split || !ab_skip', out)

    def test_blocks(self):
        from elimination_report import ARMS, METRICS, summarize
        log, times = [], []
        for f in range(1680, 2640):
            arm = int(ARMS[(f-1680)//120])
            log.append(f'[depth-ab] {f} {arm} 150 200000')
            times.extend(f'{f} {k} {10-arm}' for k in METRICS)
        blocks = summarize(log, times, [1900])
        self.assertEqual([b['@gpu_ms'] for b in blocks], [10, 9, 9, 10, 10, 9, 9, 10])
        self.assertEqual(blocks[1]['frames'], 94)
        with self.assertRaises(ValueError):
            summarize(log[120:], times, [])
