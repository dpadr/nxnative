"""Synthetic checks for ledger.py's SPIR-V, IR and MSL counters (no translator, no compiler)."""
import json, os, struct, sys, tempfile, unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))
import ledger  # noqa: E402


def words(*ins):
    out = [0x07230203, 0x10000, 0, 100, 0]
    for op, *ops in ins: out += [((len(ops) + 1) << 16) | op] + ops
    return struct.pack(f'<{len(out)}I', *out)


class T(unittest.TestCase):
    def test_spirv(self):
        b = words((21, 1, 64, 0), (20, 2), (54, 3, 4, 0, 5), (248, 6), (61, 1, 7, 8), (180, 2, 9, 7, 8), (250, 9, 10, 11), (56,))
        with tempfile.NamedTemporaryFile(suffix='.spv', delete=False) as f: f.write(b)
        r = ledger.spirv_row(f.name); os.unlink(f.name)
        self.assertEqual((r['instr'], r['loads'], r['branches'], r['addr64']), (3, 1, 1, 1))
        self.assertIn('bool=1', r['notes'])

    def test_ir_last_context(self):
        rows = [dict(ctx=1, phase='opt', func=0, blocks=1, ops=99, phi=0, locals=1, live_peak=9, by_inst={}, by_storage={}),
                dict(ctx=2, phase='opt', func=0, blocks=2, ops=12, phi=1, locals=5, live_peak=4, by_inst={'Comment': 2, 'BranchIfTrue': 1, 'TextureSample': 1, 'Call': 3},
                     by_storage={'Load.GlobalMemory': 2, 'Load.ConstantBuffer': 1})]
        with tempfile.NamedTemporaryFile('w', suffix='.jsonl', delete=False) as f: f.write('\n'.join(map(json.dumps, rows)) + '\n')
        (r,) = ledger.ir_rows(f.name); os.unlink(f.name)
        self.assertEqual((r['instr'], r['live'], r['branches'], r['tex'], r['addr64'], r['cbuf'], r['loads']), (10, 4, 1, 1, 2, 1, 3))
        self.assertIn('call=3', r['notes'])

    def test_msl_variants_cut(self):
        src = ('static inline int _5(int a)\n{\n    int _6 = a + 1;\n    return _6;\n}\n'
               'fragment main0_out main0(float4 p [[position]])\n{\n    int _7 = _5(1);\n    if (_7 > 0)\n    {\n    }\n}\n'
               'fragment main0_out_u main0_u(float4 p [[position]])\n{\n    int _8 = _5(2);\n    int _9 = _5(3);\n}\n')
        r = ledger.msl_row(src, None)
        self.assertIn('helper_calls=1', r['notes']); self.assertEqual(r['branches'], 1)


if __name__ == '__main__':
    unittest.main()
