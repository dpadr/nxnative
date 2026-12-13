#!/usr/bin/env python3
# research/abstats: CPU-only tests on tiny synthetic runs (a few rows each); each checks a tool's main output line(s).
# Stubs stand in for nxnative's gpuprof.py, runcond.py (research/gpustate) and the manifest gate, so no checkout, host or GPU is needed.
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import textwrap
import unittest

HERE = Path(__file__).resolve().parents[1]

GPUPROF_STUB = textwrap.dedent('''
    import collections, re
    Enc = collections.namedtuple('Enc', 'frame idx us kind w h colors depth draws dispatches load_kb store_kb')
    def parse(lines):   # "ENC <frame> <idx> <us> <w>x<h> <draws>": a render pass per line
        fr = collections.OrderedDict()
        for l in lines:
            m = re.match(r'ENC (\\d+) (\\d+) ([\\d.]+) (\\d+)x(\\d+) (\\d+)', l)
            if m: fr.setdefault(int(m[1]), []).append(Enc(int(m[1]), int(m[2]), float(m[3]), 'R', int(m[4]), int(m[5]), 1, 1, int(m[6]), 0, 0, 0))
        return fr, None
    def frame_stats(es): return {'span_us': sum(e.us for e in es)}
    def shape_key(e): return f'{e.w}x{e.h}'
''')

RUNCOND_STUB = textwrap.dedent('''
    STALL_MS = 300; STALL_SHARE = 70
    def spoiled_windows(r): return []
    def guest_off(r): return ''
    def loaded(r): return ''
    def occluded(r): return ''
''')


def run(args, env=None, cwd=None):
    e = dict(os.environ); e.update(env or {})
    p = subprocess.run([sys.executable] + [str(a) for a in args], capture_output=True, text=True, env=e, cwd=cwd)
    return p.returncode, p.stdout + p.stderr


class Tmp(unittest.TestCase):
    def setUp(self):
        self.td = tempfile.TemporaryDirectory(); self.t = Path(self.td.name)
        (self.t / 'stubs').mkdir()
        (self.t / 'stubs/gpuprof.py').write_text(GPUPROF_STUB); (self.t / 'stubs/runcond.py').write_text(RUNCOND_STUB)
        self.env = {'GPUPROF_DIR': str(self.t / 'stubs'), 'RUNCOND_DIR': str(self.t / 'stubs'), 'AB_WORK': str(self.t)}

    def tearDown(self): self.td.cleanup()


def ab_log(n=100, phases=12, b_extra=2.0, clock=2.5, aa=False):
    """An in-run A/B game.log: DM_AB=<n>, phases alternating base / sw, B's frame time b_extra ms higher; clock lines every 100 frames."""
    L = [f'DM_AB: switches set to ab alternate every {n} frames']
    for k in range(phases):
        lab = 'base' if k % 2 == 0 else 'sw'
        fr = 16.0 + 0.01 * k + (b_extra if lab == 'sw' else 0) + (0.05 if k % 4 == 1 else 0)
        L.append(f'[ab] phase {k} {lab}: {n} frames, GPU p50 10.0 / p90 11.0 / mean 10.5 ms, frame p50 {fr:.2f} / p90 {fr + 1:.2f} / mean {fr + 0.5:.2f} ms; '
                 f'per frame: attachments load 5 MB store 6 MB, passes 20.0')
    for f in range(100, n * phases + 1, 100): L.append(f'translation detail up to frame {f}: submit per frame 30.0 M cycles (1.5 cycles per instruction), mean clock {clock} GHz')
    return '\n'.join(L) + '\n'


class AbinrunTest(Tmp):
    def test_frame_p50_b_higher(self):
        d = self.t / 'r1'; d.mkdir(); (d / 'game.log').write_text(ab_log())
        rc, out = run([HERE / 'abinrun.py', d, '--from', '0', '--boot', '200'], self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn('A = base (6 phases), B = sw (6 phases)', out)
        line = next(l for l in out.splitlines() if l.strip().startswith('frame p50'))
        self.assertIn('B higher', line); self.assertIn('+2.0', line)
        self.assertNotIn('clock gate', out)   # gates off: the report is as before the fold

    def test_minclk_gate_drops_every_phase(self):   # folded in from abinrun_clk.py
        d = self.t / 'r2'; d.mkdir(); (d / 'game.log').write_text(ab_log(clock=2.0))
        rc, out = run([HERE / 'abinrun.py', d, '--from', '0', '--boot', '200', '--minclk', '2.4'], self.env)
        self.assertEqual(rc, 4, out); self.assertIn('CLOCK GATE LEFT OUT EVERY B PHASE', out)
        rc, out = run([HERE / 'abinrun.py', d, '--from', '0', '--boot', '200', '--minclk', 'auto'], self.env)
        self.assertEqual(rc, 0, out); self.assertIn('clock gate: 5 of 5 B phases kept', out)


class AbinrunBandsTest(Tmp):
    def test_band_line(self):
        d = self.t / 'r1'; d.mkdir(); (d / 'game.log').write_text(ab_log(clock=2.3))
        rc, out = run([HERE / 'abinrun_bands.py', d, '--from', '0', '--boot', '200'], self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn('5 B phases with A on both sides from 1 runs', out)
        self.assertIn('~2.3 GHz: 5 B phases', out)
        line = next(l for l in out.splitlines() if l.strip().startswith('frame p50'))
        self.assertIn('B higher', line)


class AbphaseTest(Tmp):
    def test_arms(self):
        d = self.t / 'r1'; d.mkdir()
        (d / 'run.env').write_text('host_start_epoch\t1000.0\n')
        rows = []; t = 0.0
        for f in range(0, 1200):
            on = (f // 100) % 2 == 1; ms = 20.0 if on else 16.0; t += ms / 1000
            rows += [f'{f}\t@t_s\t{t:.4f}', f'{f}\t@frame_ms\t{ms}', f'{f}\t@gpu_ms\t10.0']
        (d / 'frames.tsv').write_text('\n'.join(rows) + '\n')
        rc, out = run([HERE / 'abphase.py', d, '--ab', '100', '--n', '2', '--mask', '1', '--from', '0', '--settle', '10'], self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn('DM_AB=100, on in phases mod 2 in [1]', out)
        self.assertIn('frame ms: on - off = +4.000 (+25.00 %)', out)


class McSumTest(Tmp):
    def test_run_line_and_moved_passes(self):
        for name, us in (('mcD1', 1000), ('mcC1', 1500)):
            d = self.t / 'runs' / name; d.mkdir(parents=True); L = []
            for f in range(1300, 1310):
                L.append(f'timing up to frame {f}: frame time p50 16.5 / p95 18.0 ms, GPU p50 9.0 ms')
                L.append(f'[gpuprof] frame {f}: render 8.0 ms, compute / copy 1.0 ms over 30 encoders (25 render passes), first start to last end 9.5 ms')
                L.append(f'[gpuprof] F{f}  1  {us}.0 us render pass 0 1440x810 colors 1 depth 1 loads 0 draws 40')
            (d / 'game.log').write_text('\n'.join(L) + '\n')
        rc, out = run([HERE / 'mc_sum.py', 'mcD1', 'mcC1'], self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn('mcD1: frame p50 16.5 ms, p95 18.0 (median over 10 windows), log GPU p50 9.0; gpuprof 10 frames: busy 9.0 ms, span 9.5 ms', out)
        self.assertIn('1440x810 c1 d1 draws40 #1: 1.00 -> 1.50 (+0.50; n 10/10)', out)


class AbstatTest(Tmp):
    def test_block_verdict(self):
        R = self.t / 'runs'; R.mkdir()
        (self.t / 'manifest_check.sh').write_text('#!/bin/sh\nexit 0\n'); (self.t / 'manifest_check.sh').chmod(0o755)
        block = ['# env.txt: test']
        for i, (side, fr) in enumerate((('A', 16.0), ('B', 18.0), ('A', 16.1), ('B', 18.1))):
            name = f'blk-{i}'; d = R / name; d.mkdir(); L = []
            for f in range(1800, 3300, 300):
                L.append(f'timing up to frame {f}: frame time p50 {fr + 0.01 * f / 300:.2f} / p95 {fr + 2:.2f} ms, submit+present p50 3.0 ms, GPU p50 9.0 ms')
                L.append(f'translation detail up to frame {f}: submit per frame 30.0 M cycles (1.5 cycles per instruction), mean clock 2.5 GHz')
            L.append('[gpuprof] F1500  1  100.0 us render pass 0 1440x810 colors 1 depth 1 loads 0 draws 50')
            (d / 'game.log').write_text('\n'.join(L) + '\n')
            block.append(f'{side}\t{name}\tapp\tman.tsv\tsw')
        (R / 'blk.ab').write_text('\n'.join(block) + '\n')
        rc, out = run([HERE / 'abstat.py', 'blk', '--boot', '200', '--model-k', '0'], self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn('abpair blk: windows from frame 1800, main pass must be 1440x810; env.txt: test', out)
        line = next(l for l in out.splitlines() if l.startswith('frame p50'))
        self.assertIn('B higher', line); self.assertIn('+2.0', line)


class AbmodelTest(unittest.TestCase):
    def test_selftest(self):
        rc, out = run([HERE / 'abmodel.py', '--selftest'])
        self.assertEqual(rc, 0, out); self.assertIn('abmodel selftest PASS', out)


class AbreplayTest(Tmp):
    def test_from_logs(self):
        logs = []
        for c in range(3):
            for k, (name, us) in enumerate((('A', 1000), ('B', 1200)) if c % 2 == 0 else (('B', 1200), ('A', 1000))):
                p = self.t / f'cap.{2 * c + k:02d}.{name}.log'; L = []
                for rep in range(4):
                    L.append(f'ENC {rep} 0 {us + c} 1440x810 40'); L.append(f'ENC {rep} 1 500 720x405 10')
                    L.append(f'replay {rep}: digest abc == live, GPU {(us + 500) / 1000:.2f} ms; 2 passes')
                p.write_text('\n'.join(L) + '\n'); logs.append(p)
        rc, out = run([HERE / 'abreplay.py', self.t / 'cap.bin', '--a', 'A=DM_X=0', '--b', 'B=DM_X=1', '--out', self.t / 'cap.A-B', '--boot', '200', '--from-logs'] + logs, self.env)
        self.assertEqual(rc, 0, out)
        self.assertIn('3 cycles, A = ', out)
        self.assertIn('B - A: frame span +0.200 ms [+0.200, +0.200]', out)
        self.assertIn('| 0 | pass 1440x810 c1 d1 draws 40 | 1001.0 | +200.0 |', out)
        self.assertTrue((self.t / 'cap.A-B.ab.tsv').exists())


if __name__ == '__main__': unittest.main()
