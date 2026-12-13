#!/usr/bin/env python3
"""Cheap checks of research/gpustate on tiny synthetic runs: no GPU, no host, no real trace (gpubusy.py gets a fake xcrun on PATH)."""
import os, subprocess, sys, tempfile, textwrap, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(HERE)


def run(tool, *args, env=None):
    e = dict(os.environ); e.update(env or {})
    p = subprocess.run([sys.executable, os.path.join(TOOLS, tool), *args], capture_output=True, text=True, env=e)
    if p.returncode: raise AssertionError(f'{tool} exited {p.returncode}: {p.stderr}')
    return p.stdout


def write(d, name, text):
    with open(os.path.join(d, name), 'w') as f: f.write(text)
    return os.path.join(d, name)


class GpuState(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_gpubusy(self):
        bin_ = os.path.join(self.d, 'bin'); os.mkdir(bin_)
        xml = ('<trace-query-result><node>'
               '<row><start-time id="1">0</start-time><duration id="2">750000000</duration><gpu-state id="3" fmt="Active">Active</gpu-state></row>'
               '<row><start-time id="4">750000000</start-time><duration id="5">250000000</duration><gpu-state id="6" fmt="Idle">Idle</gpu-state></row>'
               '</node></trace-query-result>')
        x = write(bin_, 'xcrun', f'#!{sys.executable}\nimport sys\nif "metal-gpu-state-intervals" in " ".join(sys.argv): print({xml!r})\n')
        os.chmod(x, 0o755)
        out = run('gpubusy.py', os.path.join(self.d, 'fake.trace'), env={'PATH': bin_ + os.pathsep + os.environ['PATH']})
        self.assertEqual(out.strip(), 'busy 75.0% of 1.00 s (active 0.75 s)')

    def test_gpubusy_kat(self):
        write(self.d, 'game.log', textwrap.dedent('''\
            DM_NVN_GPUPROF clock: GPU heap tick 0 (sample 0 ns) at unix 1000.0, 1000000 a second
            [gpuprof] F1 0 2000.0 us render pass main start +0.0
            [gpuprof] frame 1: 1 encoders, first start to last end 2.0 ms; busy 2.0 ms (union), idle 0.0 ms; ticks 0-2000 base 0
            [gpuprof] F2 0 2000.0 us render pass main start +0.0
            [gpuprof] frame 2: 1 encoders, first start to last end 2.0 ms; busy 2.0 ms (union), idle 0.0 ms; ticks 10000-12000 base 10000
            '''))
        act = write(self.d, 'active.txt', '1000.0 1000.002\n1000.01 1000.012\n')
        out = run('gpubusy_kat.py', self.d, '--active', act)
        self.assertIn('2 profiled frames inside the trace (of 2)', out)
        self.assertRegex(out, r'probe / trace\s+1\.000\s+PASS \(within 3 %\)')

    def test_runcond(self):
        keys = write(self.d, 'keys.txt', 'f100: A\nf2000: B\n')
        r = os.path.join(self.d, 'r1'); os.mkdir(r)
        write(r, 'run.env', f'started\t2026-11-20 10:00:00\nsave\t/x/castle/save\nkeys\t{keys}\nend\t5000\nroute\troute4\n'
                            'envtxt\tDM_GUEST_FILE=1\nextra\tDM_AB=300 DM_AB_ORDER=rand:1\n')
        write(r, 'power.tsv', '0\tx\tAC\n1\tx\tAC\n')
        write(r, 'therm.tsv', 't\tlevel\n0\t0\n1\t2\n')
        write(r, 'vmstat.tsv', 'time\ta\tb\tswapins\tswapouts\tc\td\tswapused\n'
              + ''.join(f'10:00:0{i}\t1\t2\t{100 + 64 * i}\t0\t0\t0\t0.5G\n' for i in range(6)))
        out = run('runcond.py', 'r1', env={'RUNS_DIR': self.d, 'AREA_ALIAS': 'castle=Castle Town'})
        self.assertEqual(out.strip(), 'r1: area Castle Town; input scripted: keys.txt (route4, to frame 5000); A/B DM_AB=300 order rand:1; '
                         'GUEST_FILE on; env.txt DM_GUEST_FILE=1; power AC; thermal 0..2; swap-in 5 MB (0.83 MB/s), swap 0.5G -> 0.5G')
        info = run('runcond.py', '--info', '/x/castle/save', keys, '5000', 'route4', env={'AREA_ALIAS': 'castle=Castle Town'})
        self.assertEqual(info, 'area\tCastle Town\ninput\tscripted: keys.txt (route4, to frame 5000)\n')

    def test_abpower(self):
        r = os.path.join(self.d, 'ab1'); os.mkdir(r)
        log = ['DM_AB: switches set to ab alternate every 100 frames']
        for k in range(10):
            lab, busy = ('base', 8.0) if k % 2 == 0 else ('sw', 6.0)
            log.append(f'[ab] phase {k} {lab}: 100 frames, frame p50 16.0 / p90 17.0 / mean 16.0 ms, GPU busy {busy} ms over 75 profiled frames')
        write(r, 'game.log', '\n'.join(log) + '\n')
        write(r, 'run.env', 'host_start_epoch\t1000\n')
        write(r, 'frames.tsv', ''.join(f'{f}\t@t_s\t{f / 60:.4f}\n' for f in range(1000)))
        write(r, 'gpustate.tsv', 'epoch_s\tmhz\tactive\tpwrctrl\n' + ''.join(f'{1000 + i / 4:.2f}\t1000\t0.5\tPERF\n' for i in range(80)))
        write(r, 'thermlog.tsv', 'epoch_s\tgpu_w\tpwrctrl\ttdie_mean\n' + ''.join(f'{1000 + i / 4:.2f}\t2.0\tPWR_ZONE\t50\n' for i in range(80)))
        out = run('abpower.py', r, '--from', '0')
        self.assertIn('abpower ab1: DM_AB=100, phases past f0: 5 A, 5 B', out)
        self.assertRegex(out, r'MHz: A 1000\.000  B 1000\.000  B-A \+0\.000')
        self.assertIn('ms busy/frame: A 8.000  B 6.000  B-A -2.000 [-2.000, -2.000] B lower (4 pairs)', out)
        self.assertIn('mJ GPU/frame: A 32.000  B 32.000', out)

    def test_hotbands(self):
        lines = []
        for f, fr, clk in ((1800, 20.0, 1.7), (2100, 18.0, 2.0), (2400, 15.0, 3.0)):
            lines.append(f'timing up to frame {f}: frame time p50 {fr} ms, NVN submit+present p50 3.0 ms, GPU p50 10.0 ms')
            lines.append(f'translation detail up to frame {f}: submit per frame 5.0 M cycles (1.25 cycles per instruction), CPU 3.0 ms of which kernel 0.5 ms, '
                         f'wall clock 4.0 ms; mean clock {clk} GHz')
        r = os.path.join(self.d, 'h1'); os.mkdir(r); write(r, 'game.log', '\n'.join(lines) + '\n')
        out = run('hotbands.py', r)
        self.assertIn('3 windows from 1 runs, frame >= 1500; submit clock 1.70-3.00 GHz', out)
        self.assertIn('| ~1.7 GHz (1.70) | 1 | 20.0 | 10.0 | 10.0 | 3.0 | 5.0 | 4.0 |', out)

    def test_soak_report(self):
        r = os.path.join(self.d, 's1'); os.mkdir(r)
        rows = []
        for i in range(12):
            rows += [f'{i}\t@t_s\t{i * 10}', f'{i}\t@frame_ms\t{40.0 if i == 3 else 16.0}', f'{i}\t@gpu_ms\t9.0']
        write(r, 'frames.tsv', '\n'.join(rows) + '\n'); write(r, 'game.log', '')
        out = run('soak_report.py', r).splitlines()
        self.assertEqual(out[0], 'soak s1: 12 frames over 2 min (frame times: wall clock, presented)')
        self.assertEqual(out[2].split('\t')[:8], ['0', '6', '16.00', '40.00', '40.00', '40.0', '1', '1'])
        self.assertEqual(out[3].split('\t')[:3], ['1', '6', '16.00'])

    def test_conditions(self):
        write(self.d, 'thermlog.tsv', 'epoch_s\ttdie_max\ttdie2_max\tbatt_max\tgpu_w\tpwrctrl\tcltm\tcltm_mhz\ttherm\n'
              '1000\t40\t41\t30\t2.0\tPERF\tNO_CLTM\t-\tNominal\n1001\t45\t44\t31\t3.0\tPWR_ZONE\tNO_CLTM\t-\tNominal\n')
        write(self.d, 'gpustate.tsv', 'epoch_s\tmhz\tactive\tpwrctrl\n1000\t1000\t0.5\tPERF\n1001\t1200\t0.6\tPWR_ZONE\n')
        out = run('conditions.py', self.d)
        self.assertEqual(out.strip(), 'die start 40 °C (PMU2 41, battery 30), max 45; GPU mean 1100 MHz over 2 busy s, PWR_ZONE 50 % '
                         '(from +1 s, 1200 MHz there); GPU 2.50 W busy; no CLTM cap; pressure Nominal')


if __name__ == '__main__':
    unittest.main()
