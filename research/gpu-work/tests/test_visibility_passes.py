import unittest
from visibility_passes import read_dump, summarize
from visibility_warnings import warnings


class VisibilityTests(unittest.TestCase):
    def test_rank_and_join(self):
        rows = [('3', '1', 'v', 'f', '0', 0), ('4', '2', 'a', 'b', '1', 7)]
        streams = [('3', '1', 'v', 'f', 100)]
        log = """[pass] F11 P 3 d ser=8
[pass] F12 P 3 d ser=9
[pass] F12 D 3 dt=1
[pass] F12 d 3 vs=v fs=f dt=1
[pass] F12 P 4 c0 ser=11
[pass] F12 d 4 vs=a fs=b dt=0
[pass] F12 R 4 st1 ser=9
[pass] F12 R 5 st1 ser=8"""
        dump = read_dump(log.splitlines(), '12')
        first, second = summarize(rows[::-1], streams, dump)
        self.assertTrue(first['all_measured_zero'])
        self.assertEqual(first['counts']['zero_refs'], 100)
        self.assertEqual(first['later_sample_passes'], [4])
        self.assertEqual(first['state_values']['dt'], ['1'])
        self.assertEqual(second['counts']['indirect'], 1)
        self.assertFalse(second['all_measured_zero'])
        dump['3'].append(('d', 'vs=v fs=f'))
        with self.assertRaises(ValueError):
            summarize(rows, streams, dump)
        with self.assertRaises(ValueError):
            summarize([('4', '2', 'a', 'b', '1', 'unavailable')], [])

    def test_warnings(self):
        noise = '[dm] [RED] freeze: no frame'
        early = '[gpuprof] F60 '
        late = '[gpuprof] F120 '
        self.assertEqual(warnings([noise, early], 120)[1], [])
        for log in ([noise], [noise, late], [late, noise, early],
                    ['[RED] GPU fault', early]):
            self.assertTrue(warnings(log, 120)[1])

    def test_internal_draw_gap(self):
        rows = [('3', '8', 'v', 'f', '0', 0), ('3', '10', 'a', 'b', '0', 0)]
        dump = {'3': [('P', 'd ser=9'), ('d', 'vs=v fs=f dt=1'),
                      ('d', 'vs=- fs=x dt=0'), ('d', 'vs=a fs=b dt=1')]}
        result, = summarize(rows, [], dump)
        self.assertEqual(result['unmeasured_draws'], [dict(draw=9, vs='-', fs='x')])
        self.assertEqual(result['state_values']['dt'], ['1'])
        self.assertEqual(result['counts']['zero'], 2)
        dump['3'][-1] = ('d', 'vs=a fs=wrong')
        with self.assertRaises(ValueError):
            summarize(rows, [], dump)
