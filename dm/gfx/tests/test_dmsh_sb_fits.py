#!/usr/bin/env python3
"""dmsh_rewrite.sb_fits: a shader with bounded storage buffers (TranslationFlags.MetalStorageBounds, test_dmsh_storage_bounds.py) gets the function constant dm_sb_fits
(dmsh_abi.h DMSH_SB_FITS_FC). Set (nvn_mtl.m sb_fits_ok: every bounded binding is an SBUFP / UBOP of known size inside the Metal buffer that holds it), it turns each
length-table test true and the sparse page lookup off, so the compiler drops both; unset, the shader is the checked one it was. Runs without the translator."""
import re, sys, unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / 'tools'
sys.path.insert(0, str(TOOLS))
import dmsh_abi as abi, dmsh_rewrite   # noqa: E402

B = abi.SBLEN_BANK
T = '(*spvDescriptorSet0.fp_c%d)._m0[%d].%s'
def test(v, slot): return '(uint(%s) + %s) < %s' % (v, T % (B, slot, 'x'), T % (B, slot, 'y'))

SPARSE = '''ulong dmsh_sparse_storage_address(bool _112, uint _113, uint4 _114)
{
    if ((!_112) && (_113 < _114.w))
    {
        return 1ul;
    }
    return 0ul;
}
'''
HEAD = '#include <metal_stdlib>\n#include <simd/simd.h>\n\nusing namespace metal;\n\n'
BODY = ('kernel void main0(device uint* o [[buffer(0)]])\n{\n'
        '    bool _a = %s;\n'
        '    bool _dmw0_in = %s && %s;\n'
        '    o[0] = select(0u, o[1], %s);\n}\n') % (test('_7', 0), test('_7 + 0', 1), test('_7 + 1', 1), test('_9', 2))


class SbFits(unittest.TestCase):
    def test_wraps_every_test_and_the_lookup(self):
        src = HEAD + SPARSE + BODY
        out = dmsh_rewrite.sb_fits(src)
        self.assertIn('[[function_constant(%d)]]' % abi.SB_FITS_FC, out)
        self.assertEqual(out.count('(dm_sb_fits_on || (uint('), 4)
        self.assertEqual(len(re.findall(r'(?<!\|\| )\(uint\(', out)), 0, 'a length-table test left unwrapped')
        self.assertIn('{\n    if (dm_sb_fits_on) return 0ul;\n    if ((!_112)', out)
        self.assertLess(out.index('dm_sb_fits_on = '), out.index('ulong dmsh_sparse_storage_address'))
        self.assertEqual(dmsh_rewrite.sb_fits(out), out, 'not idempotent')

    def test_unset_constant_is_the_checked_shader(self):   # each test becomes (false || test): the same value
        out = dmsh_rewrite.sb_fits(HEAD + BODY)
        self.assertEqual(out.replace(dmsh_rewrite.SB_FITS_FC, '').replace('(dm_sb_fits_on || ', '(', 4).count(test('_7', 0)), 1)
        self.assertIn('is_function_constant_defined(dm_sb_fits) && dm_sb_fits', out)

    def test_unbounded_shader_unchanged(self):
        src = HEAD + 'kernel void main0(device uint* o [[buffer(0)]]) { o[0] = 1u; }\n'
        self.assertEqual(dmsh_rewrite.sb_fits(src), src)

    def test_unknown_shape_fails(self):   # a compare with the table this pass does not know: the build reports it instead of leaving it checked unseen
        src = HEAD + BODY.replace(test('_9', 2), '(_9 + %s) < %s' % (T % (B, 2, 'x'), T % (B, 2, 'y')))   # no uint(): not the translator's shape
        with self.assertRaises(ValueError):
            dmsh_rewrite.sb_fits(src)


if __name__ == '__main__':
    unittest.main()
