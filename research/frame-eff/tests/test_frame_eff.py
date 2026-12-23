"""Offline unit tests for frame-eff instrument.py and summarize.py."""
from pathlib import Path
import sys
import unittest

HERE = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HERE))

import instrument
import summarize

SNIPPET = r"""
static inline uint64_t q4_commit_elapsed(const id<MTL4CommandBuffer> *buffers, NSUInteger count, MTL4CommitOptions *options) {
    uint64_t start = commit_now();
    if (options) [g_q4 commit:buffers count:count options:options];
    else [g_q4 commit:buffers count:count];
    return commit_now() - start;
}
static void res_commit_retiring(void) {
        dt = commit_now() - t0;
        pthread_mutex_lock(&g_res_mu); g_rs_commits++; g_rs_commit_ns += dt; pthread_mutex_unlock(&g_res_mu);
}
static void snap_res_add_many(void) {
        [g_snap_res commit];
        atomic_store_explicit(&g_snap_res_alloc_bytes, 0, memory_order_relaxed);
}
static void snap_res_remove_many(void) {
    [g_snap_res commit];
    atomic_store_explicit(&g_snap_res_alloc_bytes, 0, memory_order_relaxed);
}
static inline void m4_end(id e) {
    if ([e conformsToProtocol:@protocol(MTL4CommandEncoder)]) [(id<MTL4CommandEncoder>)e barrierAfterStages:MTLStageAll beforeQueueStages:MTLStageAll visibilityOptions:vis];
}
static inline id<MTL4RenderCommandEncoder> enc_r_begin_pass_ex(MTL4RenderPassDescriptor *d, int clear_only) {
    [e barrierAfterQueueStages:MTLStageAll beforeStages:MTLStageAll visibilityOptions:vis];
    [e barrierAfterQueueStages:MTLStageAll beforeStages:MTLStageAll visibilityOptions:resource_vis()];
    return e;
}
static inline id<MTL4RenderCommandEncoder> enc_r_begin(MTL4RenderPassDescriptor *d) { [e barrierAfterQueueStages:MTLStageAll beforeStages:MTLStageAll visibilityOptions:resource_vis()]; return e; }
static inline id<MTL4ComputeCommandEncoder> enc_c_begin(void) { [e barrierAfterQueueStages:MTLStageAll beforeStages:MTLStageAll visibilityOptions:resource_vis()]; return e; }
static id<MTL4ComputeCommandEncoder> blit_open(void) { if (g_tf_enc) tf_pass_end(); if (!g_blit) { [g_blit barrierAfterQueueStages:MTLStageAll beforeStages:MTLStageAll visibilityOptions:blit_vis()]; } return g_blit; }
static void more_bars(id ce) {
    // comment mentioning MTLStageAll should be ignored
    [ce barrierAfterQueueStages:MTLStageAll beforeStages:MTLStageBlit visibilityOptions:resource_vis()];
    [ce barrierAfterStages:MTLStageBlit beforeQueueStages:MTLStageAll visibilityOptions:resource_vis()];
    [ce barrierAfterQueueStages:MTLStageAll beforeStages:MTLStageBlit visibilityOptions:resource_vis()];
    [ce barrierAfterStages:MTLStageBlit beforeQueueStages:MTLStageAll visibilityOptions:resource_vis()];
    [ce barrierAfterQueueStages:MTLStageAll beforeStages:MTLStageAll visibilityOptions:resource_vis()];
}
void mtl_set_frame(uint64_t f) { atomic_store(&g_cur_frame, f); }
static void rp_end_at(const char *fn, int line) {
    sd_finish(); if (g_enc_mode == 1 && !g_enc_clear_relaxed) m4_end(g_enc); else enc_r_end_pass(g_enc); g_gp_bw_l0 = g_bw_load; g_gp_bw_s0 = g_bw_store;
}
static void rp_begin_ex(int clear_only) {
    int nload = 0, natt = 0;
    g_bw_load += 1024; g_bw_store += 2048;
    g_enc = enc_r_begin_pass_ex(pd, clear_only == 1);
}
static int present_offscreen_m4_ex(void) {
    [g_q4 commit:&cb count:1 options:options];
    return 1;
}
"""

SAMPLE_DUMP = """
noise line before
# EFF_SUMMARY reason=periodic frames=300 skip=120
METRIC\tname\ttotal\tper_frame
metric\tcb_commits\t900\t3.000
metric\tenc_render\t6000\t20.000
metric\tenc_compute\t1500\t5.000
metric\tenc_blit\t300\t1.000
metric\tres_commits\t60\t0.200
metric\tres_us\t120000.000\t400.000
metric\tres_max_us\t2500.000\t2500.000
RP_END\tfn\tline\tcalls\tcalls_pf\tzero_draws\tzero_pf\tload_bytes\tstore_bytes\tlb_mb_pf\tsb_mb_pf
rp_end\trp_begin\t11859\t4500\t15.000\t0\t0.000\t0\t0\t10.000\t20.000
rp_end\tubd_land\t3838\t900\t3.000\t300\t1.000\t0\t0\t5.000\t5.000
rp_end\tblit_note\t11091\t600\t2.000\t0\t0.000\t0\t0\t10.000\t10.000
STAGE_ALL\tfn\tline\tkind\thits\thits_pf
stage_all\tenc_c_begin\t3796\tafter\t2400\t8.000
stage_all\tm4_end\t3472\tbefore\t900\t3.000
# EFF_END reason=periodic frames=300
"""


class FrameEffTests(unittest.TestCase):
    def test_instrument_hooks_and_stats(self):
        out, stats = instrument.instrument_with_stats(SNIPPET, include_text="/* EFF_INC */\n")
        self.assertIn("/* EFF_INC */", out)
        self.assertIn("eff_cb_commit();", out)
        self.assertIn("eff_res_commit(0, dt);", out)
        self.assertIn("eff_res_commit(1,", out)
        self.assertIn("eff_res_commit(2,", out)
        self.assertIn("eff_enc_render();", out)
        self.assertIn("eff_enc_compute();", out)
        self.assertIn("eff_enc_blit();", out)
        self.assertIn("eff_frame(f);", out)
        self.assertIn("eff_rp_begin(g_stat_draw, g_bw_load, g_bw_store);", out)
        self.assertIn("eff_rp_end(fn, line, g_stat_draw, g_bw_load, g_bw_store);", out)
        self.assertEqual(stats["stage_all_sites"], 11)
        self.assertIn('{ eff_stage_all(__func__, __LINE__, "after");', out)
        self.assertIn('{ eff_stage_all(__func__, __LINE__, "before");', out)
        # Blocker #1: snapshot must appear BEFORE g_bw_load / g_bw_store tally
        self.assertLess(
            out.index("eff_rp_begin(g_stat_draw, g_bw_load, g_bw_store);"),
            out.index("int nload = 0, natt = 0;"),
        )
        self.assertLess(
            out.index("int nload = 0, natt = 0;"),
            out.index("g_bw_load += 1024;"),
        )

    def test_stage_all_unbraced_if_compound_stmt(self):
        src = (
            "static void f(id e, int cond) {\n"
            + "    if (cond) [e barrierAfterQueueStages:MTLStageAll beforeStages:MTLStageAll visibilityOptions:0];\n" * 10
            + "}\n"
        )
        out, count = instrument.instrument_stage_all(src)
        self.assertEqual(count, 10)
        for line in out.splitlines():
            if "barrierAfterQueueStages:MTLStageAll" in line:
                self.assertIn(
                    'if (cond) { eff_stage_all(__func__, __LINE__, "after"); [e barrierAfterQueueStages:MTLStageAll beforeStages:MTLStageAll visibilityOptions:0]; }',
                    line,
                )

    def test_instrument_fails_loudly_on_missing_anchor(self):
        with self.assertRaises(ValueError):
            instrument.instrument("int main(void) { return 0; }\n")

    def test_summarize_buckets_and_kill_lines(self):
        rep = summarize.parse_dump(SAMPLE_DUMP, label="oot")
        self.assertEqual(rep["frames"], 300)
        self.assertEqual(summarize.bucket_fn("rp_begin"), "rt_change")
        self.assertEqual(summarize.bucket_fn("ubd_land"), "ubd_conflict")
        self.assertEqual(summarize.bucket_fn("blit_note"), "blit_split")
        self.assertEqual(summarize.bucket_fn("clear_tex"), "clear_only")
        self.assertEqual(summarize.bucket_fn("dlss_eval"), "upscale_post")
        self.assertEqual(summarize.bucket_fn("rt_sub_check"), "rt_change")
        self.assertEqual(summarize.bucket_fn("fbc_keep"), "fb_feedback")
        self.assertEqual(summarize.bucket_fn("mdx_run"), "geo_convert")
        self.assertEqual(summarize.bucket_fn("image_prepare_one"), "blit_split")
        ev = summarize.evaluate_kill_lines(rep)
        self.assertTrue(ev["pass_phase1"])
        self.assertAlmostEqual(ev["non_rt_pct"], 25.0, places=2)
        self.assertAlmostEqual(ev["non_rt_bw_mb_pf"], 30.0, places=2)
        self.assertEqual(len(ev["hot_barriers"]), 1)
        md = summarize.render_markdown([rep])
        self.assertIn("| oot | 300 |", md)
        self.assertIn("TRIGGER", md)
        self.assertIn("ubd_conflict", md)
        self.assertIn("### Top `rp_end` Sites", md)
        self.assertIn("`rp_begin:11859`", md)


if __name__ == "__main__":
    unittest.main()
