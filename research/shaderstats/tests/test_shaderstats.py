#!/usr/bin/env python3
"""Cheap tests on tiny synthetic inputs: no GPU, no Metal compiles, no game data."""
import contextlib, io, os, sqlite3, struct, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__)); TOOL = os.path.dirname(HERE)
sys.path.insert(0, TOOL)
import expansion, corpus_raw_lookup, analyze_sass_msl  # noqa: E402


def ampere(op):   # one 16-byte instruction whose low 12 bits are the opcode
    return struct.pack('<QQ', op, 0)


class Expansion(unittest.TestCase):
    def test_guest_insts_and_tsv(self):
        with tempfile.TemporaryDirectory() as t:
            game, pkg = os.path.join(t, 'game'), os.path.join(t, 'pkg'); os.makedirs(game); os.makedirs(pkg)
            open(os.path.join(game, 'shader_map.tsv'), 'w').write('vs_0.bin\t0\tvs\t0123456789abcdef\n')
            code = b'\0' * 0x80 + ampere(0x7a1) + ampere(0x918) + ampere(0x235) + ampere(0x947) + ampere(0x918)   # SPH, 2 real, a NOP, trailing BRA + NOP
            ctl = bytes.fromhex('34127698') + b'\0' * 0x34 + struct.pack('<I', len(code)) + b'\0' * 0x10
            open(os.path.join(pkg, 'vs_0.bin'), 'wb').write(b'BTCDBTCD' + b'\0' * 0x30 + code + ctl)
            g = expansion.Guest(expansion.load_map(game), pkg)
            self.assertEqual(g.insts('0123456789abcdef'), ('vs', 2))
            cas = os.path.join(t, 'cas.db'); db = sqlite3.connect(cas)
            db.executescript('create table blob(id integer primary key, data blob); create table entry(name text, blob int);'); db.commit(); db.close()
            keys = os.path.join(t, 'keys.txt'); open(keys, 'w').write('0123456789abcdef\t3\nnot a key\n')
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                expansion.main([keys, '--game', game, '--pkg', pkg, '--cas', cas, '--jobs', '1'])
            lines = out.getvalue().splitlines()
            self.assertEqual(lines[0], expansion.HEADER)
            self.assertEqual(lines[1], '0123456789abcdef\tvs\t2\tNone\tNone\t-\tNone\tNone')   # no MSL in the cache: no compile

    def test_helpers(self):
        src = 'uint _12(thread const int& _1, thread const int& _2, device _5& cp_s0, thread uint& _3)\n{\n}\nx = _12(a); y = _12(b);\n'
        self.assertEqual(expansion.helpers_of(src), (1, 2))


class CorpusRawLookup(unittest.TestCase):
    SRC = ('static __attribute__((noinline))\nuint dmsh_raw_find(thread uint& a)\n{\n    return a;\n}\n'
           'uint dmsh_raw_base(uint a)\n{\n    return a;\n}\n'
           'uint ld_raw(uint a)\n{\n    return dmsh_raw_find(a);\n}\n'
           'fragment float4 main0(uint a)\n{\n    uint x = ld_raw(a) + ld_raw(a) + dmsh_raw_base(a);\n    return float4(x);\n}\n')

    def test_count(self):
        self.assertEqual(corpus_raw_lookup.count(self.SRC), (3, 1, 1))
        self.assertEqual(corpus_raw_lookup.count('fragment float4 main0()\n{\n}\n'), (0, 0, 0))

    def test_merge(self):
        with tempfile.TemporaryDirectory() as t:
            scan, corpus = os.path.join(t, 'scan.tsv'), os.path.join(t, 'g.tsv')
            open(scan, 'w').write('# lib\tx.img\n# chain\tb-abc\nkey\tstage\tp_raw_lookup\tp_raw_base\tp_raw_find_fn\naaaaaaaaaaaaaaaa\tfs\t3\t1\t1\n')
            open(corpus, 'w').write('key\tinstr\naaaaaaaaaaaaaaaa\t10\nbbbbbbbbbbbbbbbb\t20\n')
            with contextlib.redirect_stdout(io.StringIO()) as o:
                corpus_raw_lookup.merge(scan, corpus)
            self.assertIn('1/2 rows tagged from b-abc', o.getvalue())
            self.assertEqual(open(corpus).read().splitlines(), ['key\tinstr\tp_raw_lookup\tp_raw_base\tp_raw_find_fn',
                                                                'aaaaaaaaaaaaaaaa\t10\t3\t1\t1', 'bbbbbbbbbbbbbbbb\t20\t\t\t'])
            self.assertTrue(os.path.exists(corpus + '.bak-t326'))


class AnalyzeSassMsl(unittest.TestCase):
    def test_summary(self):
        with tempfile.TemporaryDirectory() as t:
            open(os.path.join(t, 'disasm_manifest.tsv'), 'w').write('game\trank\tkey\tstage\tstatus\tinst_bytes\ng1\t1\tk1\tfs\tok\t64\n')
            os.makedirs(os.path.join(t, 'g1', 'sass')); src = os.path.join(t, 'src'); os.makedirs(src)
            open(os.path.join(t, 'g1', 'sass', 'k1.sass'), 'w').write(
                '        /*0000*/                   FFMA.FTZ R0, R1, R2, R3 ;\n        /*0010*/               @P0 HFMA2 R4, R5, R6, R7 ;\n        /*0020*/                   EXIT ;\n')
            open(os.path.join(src, 'k1.metal'), 'w').write('float a = fma(x, y, z);\nhalf2 h = half2(a);\nreturn;\n')
            with contextlib.redirect_stdout(io.StringIO()) as o:
                analyze_sass_msl.main(['--root', t, '--msl-dir', 'g1=' + src])
            txt = o.getvalue()
            self.assertIn('Wrote 1 rows', txt)
            self.assertIn('=== G1 (n=1, msl=1, cuts=0', txt)
            self.assertIn('SASS insns : sum=3', txt)
            row = open(os.path.join(t, 'summary.tsv')).read().splitlines()[1].split('\t')
            self.assertEqual(row[:11], ['g1', '1', 'k1', 'fs', 'ok', '64', '3', '3', '3', '1.0', '1.0'])


if __name__ == '__main__':
    unittest.main()
