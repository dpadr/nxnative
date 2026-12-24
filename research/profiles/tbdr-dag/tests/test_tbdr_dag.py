#!/usr/bin/env python3
"""Unit tests for tbdr_dag.py on small synthetic passdump logs."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import tbdr_dag  # noqa: E402

PRESENT = 99  # the last colour pass is the window texture


def rt(pid, ser, load="load", sl=0):
    return [f"P {pid} c0 ser={ser} fmt=70 1000x1000 ms1 lv0 sl0 {load} mtl=0x1", f"Z {pid} c ser={ser} lv0 sl{sl} store why=6 by=- slot=0"]


def depth(pid, ser, load="clear", sl=0):
    return [f"P {pid} d ser={ser} fmt=252 1000x1000 {load}", f"Z {pid} d ser={ser} lv0 sl{sl} store why=6 by=- slot=0"]


def draw(pid):
    return [f"d {pid} bv=0 bi=0 first=0 vs=a fs=b vc=3 inst=1"]


def sample(pid, ser, stage=1):
    return [f"R {pid} st{stage} ser={ser}"]


def end(pid, why="rp_flush"):
    return [f"E {pid} pass ends in {why}:1"]


def dispatch(pid, *binds, g_line=True):
    out = [f"o cmd=0x1 pass={pid} op=27 size=40"]
    if g_line:
        out.append(f"g {pid} dispatch k 1x1x1 indirect=0 (now 0 0 0)")
    return out + [f"K {pid} st5 key=k nb=1", *binds]


def buf(pid, stage, addr, rw="rw"):
    return f"B {pid} st{stage} sbufp reg0 real addr={addr:#x} size=64 {rw} direct=0 sparse=0"


def present(pid=900):
    return rt(pid, PRESENT, "clear") + draw(pid) + end(pid)


def run(*chunks, tail=True):
    lines = [x for c in chunks for x in c] + (present() if tail else [])
    with tempfile.TemporaryDirectory() as d:
        log = Path(d) / "game.log"
        log.write_text("".join(f"[pass] F1 {x}\n" for x in lines))
        return tbdr_dag.analyze(log)


def passes(r, layer, mode="upper"):
    return r["modes"][mode]["layers"][layer]["passes"]


class Dependencies(unittest.TestCase):
    def setUp(self):
        self.s = tbdr_dag.Sched(tbdr_dag.Frame([], 1, {}, {}, set(), [], {}, {}), False)

    def node(self, **kw):
        return tbdr_dag.Node("copy", 0, **kw)

    def test_raw_war_waw_block_and_readers_do_not(self):
        r, w = self.node(tr={1}), self.node(tw={1})
        self.assertTrue(self.s.depends(w, r))   # RAW
        self.assertTrue(self.s.depends(r, w))   # WAR
        self.assertTrue(self.s.depends(w, w))   # WAW
        self.assertFalse(self.s.depends(r, r))
        br, bw = self.node(br=[[0, 64]]), self.node(bw=[[32, 96]])
        self.assertTrue(self.s.depends(bw, br))
        self.assertTrue(self.s.depends(br, bw))
        self.assertFalse(self.s.depends(br, self.node(bw=[[64, 96]])))

    def test_fence_is_one_way(self):
        fence, work = tbdr_dag.Node("fence", 0), self.node(tw={1})
        self.assertTrue(self.s.depends(work, fence))
        self.assertFalse(self.s.depends(fence, work))


class Scheduling(unittest.TestCase):
    A1, A2 = rt(1, 10, "clear") + draw(1) + end(1), rt(3, 10) + draw(3) + end(3)

    def test_independent_aba_merges_in_layer1(self):
        r = run(self.A1, rt(2, 20, "clear") + draw(2) + end(2), self.A2)
        self.assertEqual((passes(r, "baseline"), passes(r, "l1")), (4, 3))
        self.assertAlmostEqual(r["modes"]["upper"]["l1_saved"], 8.0)  # 4 MB store + 4 MB load

    def test_read_after_write_chain_blocks(self):
        b = rt(2, 20, "clear") + sample(2, 10) + draw(2) + end(2)
        r = run(self.A1, b, rt(3, 10) + sample(3, 20) + draw(3) + end(3))
        self.assertEqual(passes(r, "l2"), 4)

    def test_far_merge_is_layer2_only(self):
        mid = [x for p in (4, 5) for x in rt(p, p * 10, "clear") + draw(p) + end(p)]
        r = run(self.A1, mid, rt(6, 10) + draw(6) + end(6))
        self.assertEqual((passes(r, "l1"), passes(r, "l2")), (5, 4))
        self.assertEqual(passes(r, "l1_wide"), 4)

    def test_compute_hoist(self):
        for g_line in (True, False):  # older dumps have no `g` lines
            c = dispatch(1, buf(1, 5, 0x1000), g_line=g_line)
            r = run(self.A1, c, self.A2)
            self.assertEqual((passes(r, "l1"), passes(r, "l2_nocompute"), passes(r, "l2")), (3, 3, 2))
            self.assertAlmostEqual(r["modes"]["upper"]["compute_hoist_saved"], 8.0)

    def test_compute_that_needs_the_first_pass_blocks(self):
        c = dispatch(1, "R 1 st5 ser=10", buf(1, 5, 0x1000))
        a2 = rt(3, 10) + [buf(3, 1, 0x1000, "ro")] + draw(3) + end(3)
        self.assertEqual(passes(run(self.A1, c, a2), "l2"), 3)

    def test_bindless_is_strict_only(self):
        b = rt(2, 20, "clear") + ["B 2 st1 texture pool base 0"] + draw(2) + end(2)
        r = run(self.A1, b, self.A2)
        self.assertEqual((passes(r, "l2", "upper"), passes(r, "l2", "strict")), (3, 4))

    def test_host_pass_split_is_not_counted(self):
        r = run(rt(1, 10, "clear") + draw(1) + end(1, "pass_split_try"), rt(2, 10) + draw(2) + end(2))
        self.assertEqual(passes(r, "l2"), 3)
        self.assertAlmostEqual(r["host_split_saved"], 8.0)


class Lifetimes(unittest.TestCase):
    def l3(self, *chunks, mode="upper"):
        return run(*chunks)["modes"][mode]["l3"]

    def test_memoryless_depth(self):
        chunks = (rt(1, 10, "clear") + depth(1, 11) + draw(1) + end(1),
                  rt(2, 20, "clear") + sample(2, 10) + draw(2) + end(2))
        r = self.l3(*chunks)  # upper: the depth buffer, and the colour target nothing reads
        self.assertEqual(r["memoryless_textures"], 2)
        self.assertAlmostEqual(r["memoryless"], 8.0)
        r = self.l3(*chunks, mode="strict")  # an unread colour target may be history
        self.assertEqual(r["memoryless_textures"], 1)
        self.assertAlmostEqual(r["memoryless"], 4.0)

    def test_dontcare_across_the_frame_wrap(self):
        a = rt(1, 10, "clear") + draw(1) + end(1)
        reader = rt(2, 20, "clear") + sample(2, 10) + draw(2) + end(2)
        again = rt(3, 10, "clear") + draw(3) + end(3)  # next frame's pass 1 clears it unread
        r = self.l3(a, reader, again)
        self.assertAlmostEqual(r["dontcare"], 4.0)    # pass 3's store; pass 1's is sampled
        self.assertAlmostEqual(r["memoryless"], 4.0)  # pass 2's target, never read

    def test_history_read_next_frame_keeps_the_store(self):
        first = rt(1, 20, "clear") + sample(1, 10) + draw(1) + end(1)  # reads last frame's 10
        write = rt(2, 10, "clear") + draw(2) + end(2)
        keep = rt(3, 30, "clear") + sample(3, 20) + draw(3) + end(3)
        r = self.l3(first, write, keep)
        self.assertEqual(r["dontcare"], 0.0)          # 10 is read after the wrap, 20 later in the frame
        self.assertAlmostEqual(r["memoryless"], 4.0)  # only 30, which nothing reads

    def test_ping_pong_history_twin_is_excluded(self):
        tex = "B 1 st1 tex reg0 tid=5 real ser=12 fmt=70 1000x1000x1 view_lv=0+1"
        r = self.l3(rt(1, 10, "clear") + [tex] + sample(1, 12) + draw(1) + end(1))
        self.assertAlmostEqual(r["history_excluded"], 4.0)
        self.assertEqual((r["dontcare"], r["memoryless"]), (0.0, 0.0))

    def test_depth_slices_come_from_the_store_line(self):
        cascades = depth(1, 11, sl=0) + draw(1) + end(1) + depth(2, 11, sl=1) + draw(2) + end(2)
        reader = rt(3, 20, "clear") + sample(3, 11) + sample(3, 20) + draw(3) + end(3)
        r = self.l3(cascades, reader)
        self.assertEqual((r["dontcare"], r["memoryless"]), (0.0, 0.0))


class Barriers(unittest.TestCase):
    OPEN = "I {} barrier bits 0x12 (render pass open; a later shader write is ordered after its draws)"

    def test_between_draws_versus_after_last_draw(self):
        between = rt(1, 10, "clear") + draw(1) + [self.OPEN.format(1)] + draw(1) + end(1)
        trailing = rt(2, 20, "clear") + draw(2) + [self.OPEN.format(2)] + end(2)
        b = run(between, trailing)["barriers"]
        self.assertEqual((b["total"], b["open_0x12"], b["open_0x12_between_draws"], b["split_0x12"]), (2, 2, 1, 0))

    def test_barrier_split_merges_only_in_layer4(self):
        a1 = rt(1, 10, "clear") + [buf(1, 1, 0x2000)] + draw(1) + ["I 1 barrier bits 0x12: ends the pass (shader writes)"]
        a2 = rt(2, 10) + [buf(2, 1, 0x2000)] + draw(2) + end(2)
        r = run(a1, a2)
        self.assertEqual((passes(r, "l2"), passes(r, "l4")), (3, 2))
        self.assertEqual(passes(r, "l4", "strict"), 3)
        self.assertEqual(r["barriers"]["split_0x12"], 1)


if __name__ == "__main__":
    unittest.main()
