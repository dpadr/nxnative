"""Emit a frame-eff instrumented nvn_mtl.m on stdout. Never edit the input."""
from pathlib import Path
import re
import sys

HERE = Path(__file__).parent


def replace_once(source, old, new, label):
    n = source.count(old)
    if n != 1:
        raise ValueError(f"anchor {label!r} matched {n} times (expected 1)")
    return source.replace(old, new, 1)


def replace_any(source, candidates, label):
    for old, new in candidates:
        n = source.count(old)
        if n == 1:
            return source.replace(old, new, 1)
    raise ValueError(f"anchor {label!r} matched none of {len(candidates)} candidate patterns")


def instrument_stage_all(source):
    """Hook every MTLStageAll barrier call line in nvn_mtl.m.

    Returns (new_source, count). Ignores comment lines (// ...).
    """
    out = []
    count = 0
    for line in source.splitlines(keepends=True):
        stripped = line.lstrip()
        if stripped.startswith("//") or "MTLStageAll" not in line:
            out.append(line)
            continue
        has_after_q = "barrierAfterQueueStages:MTLStageAll" in line
        has_before_q = "beforeQueueStages:MTLStageAll" in line
        if not (has_after_q or has_before_q):
            out.append(line)
            continue
        if has_after_q and has_before_q:
            kind = "both"
        elif has_after_q:
            kind = "after"
        else:
            kind = "before"
        # Handle single-line function definitions like enc_r_begin / enc_c_begin / blit_open
        m = re.search(
            r"(\[[^\]]*barrier(?:AfterQueueStages|AfterStages):[^\]]*MTLStageAll[^\]]*\];)",
            line,
        )
        if not m:
            raise ValueError(f"unrecognized MTLStageAll barrier syntax: {line.strip()}")
        call = m.group(1)
        hook = f'{{ eff_stage_all(__func__, __LINE__, "{kind}"); {call} }}'
        out.append(line.replace(call, hook, 1))
        count += 1
    if count < 10:
        raise ValueError(f"unexpectedly low MTLStageAll barrier site count: {count}")
    return "".join(out), count


def instrument_with_stats(source, include_text=None):
    if include_text is None:
        include_text = (HERE / "eff.inc").read_text()

    # 1. Include eff.inc right before q4_commit_elapsed (after standard includes & typedefs).
    anchor_inc = "static inline uint64_t q4_commit_elapsed("
    source = replace_once(
        source,
        anchor_inc,
        include_text + "\n" + anchor_inc,
        "q4_commit_elapsed include anchor",
    )

    # 2. CB commits.
    source = replace_once(
        source,
        "    if (options) [g_q4 commit:buffers count:count options:options];",
        "    eff_cb_commit();\n    if (options) [g_q4 commit:buffers count:count options:options];",
        "q4_commit_elapsed body",
    )
    source = replace_once(
        source,
        "    [g_q4 commit:&cb count:1 options:options];",
        "    eff_cb_commit();\n    [g_q4 commit:&cb count:1 options:options];",
        "present_offscreen_m4_ex commit",
    )

    # 3. Residency set commits (g_res, g_snap_res add, g_snap_res remove).
    source = replace_any(
        source,
        [
            (
                "        dt = commit_now() - t0;\n"
                "        pthread_mutex_lock(&g_res_mu); g_rs_commits++; g_rs_commit_ns += dt; pthread_mutex_unlock(&g_res_mu);",
                "        dt = commit_now() - t0;\n"
                "        eff_res_commit(0, dt);\n"
                "        pthread_mutex_lock(&g_res_mu); g_rs_commits++; g_rs_commit_ns += dt; pthread_mutex_unlock(&g_res_mu);",
            ),
            (
                "        dt = commit_now() - t0;\n"
                "        os_unfair_lock_lock(&g_res_mu); g_rs_commits++; g_rs_commit_ns += dt; os_unfair_lock_unlock(&g_res_mu);",
                "        dt = commit_now() - t0;\n"
                "        eff_res_commit(0, dt);\n"
                "        os_unfair_lock_lock(&g_res_mu); g_rs_commits++; g_rs_commit_ns += dt; os_unfair_lock_unlock(&g_res_mu);",
            ),
        ],
        "res_commit_retiring",
    )
    source = replace_once(
        source,
        "        [g_snap_res commit];\n"
        "        atomic_store_explicit(&g_snap_res_alloc_bytes",
        "        uint64_t eff_rt0 = eff_active() ? eff_now_ns() : 0;\n"
        "        [g_snap_res commit];\n"
        "        if (eff_rt0) eff_res_commit(1, eff_now_ns() - eff_rt0);\n"
        "        atomic_store_explicit(&g_snap_res_alloc_bytes",
        "snap_res_add_many",
    )
    source = replace_once(
        source,
        "    [g_snap_res commit];\n"
        "    atomic_store_explicit(&g_snap_res_alloc_bytes",
        "    uint64_t eff_rt0 = eff_active() ? eff_now_ns() : 0;\n"
        "    [g_snap_res commit];\n"
        "    if (eff_rt0) eff_res_commit(2, eff_now_ns() - eff_rt0);\n"
        "    atomic_store_explicit(&g_snap_res_alloc_bytes",
        "snap_res_remove_many",
    )

    # 4. Encoder open counts (render, compute, blit).
    source = replace_any(
        source,
        [
            (
                "static inline id<MTL4RenderCommandEncoder> enc_r_begin_pass_ex(MTL4RenderPassDescriptor *d, int clear_only, uint16_t att_mask) {",
                "static inline id<MTL4RenderCommandEncoder> enc_r_begin_pass_ex(MTL4RenderPassDescriptor *d, int clear_only, uint16_t att_mask) { eff_enc_render();",
            ),
            (
                "static inline id<MTL4RenderCommandEncoder> enc_r_begin_pass_ex(MTL4RenderPassDescriptor *d, int clear_only) {",
                "static inline id<MTL4RenderCommandEncoder> enc_r_begin_pass_ex(MTL4RenderPassDescriptor *d, int clear_only) { eff_enc_render();",
            ),
            (
                "static inline id<MTL4RenderCommandEncoder> enc_r_begin_pass(MTL4RenderPassDescriptor *d) {",
                "static inline id<MTL4RenderCommandEncoder> enc_r_begin_pass(MTL4RenderPassDescriptor *d) { eff_enc_render();",
            ),
        ],
        "enc_r_begin_pass_ex",
    )
    source = replace_once(
        source,
        "static inline id<MTL4RenderCommandEncoder> enc_r_begin(MTL4RenderPassDescriptor *d) {",
        "static inline id<MTL4RenderCommandEncoder> enc_r_begin(MTL4RenderPassDescriptor *d) { eff_enc_render();",
        "enc_r_begin",
    )
    source = replace_once(
        source,
        "static inline id<MTL4ComputeCommandEncoder> enc_c_begin(void) {",
        "static inline id<MTL4ComputeCommandEncoder> enc_c_begin(void) { eff_enc_compute();",
        "enc_c_begin",
    )
    source = replace_any(
        source,
        [
            (
                "static id<MTL4ComputeCommandEncoder> blit_open(void) {\n"
                "    if (g_tf_enc) tf_pass_end();\n"
                "    if (!g_blit) {",
                "static id<MTL4ComputeCommandEncoder> blit_open(void) {\n"
                "    if (g_tf_enc) tf_pass_end();\n"
                "    if (!g_blit) {\n"
                "        eff_enc_blit();",
            ),
            (
                "static id<MTL4ComputeCommandEncoder> blit_open(void) { if (g_tf_enc) tf_pass_end(); if (!g_blit) {",
                "static id<MTL4ComputeCommandEncoder> blit_open(void) { if (g_tf_enc) tf_pass_end(); if (!g_blit) { eff_enc_blit();",
            ),
        ],
        "blit_open",
    )

    # 5. Frame boundary.
    source = replace_once(
        source,
        "void mtl_set_frame(uint64_t f) { atomic_store(&g_cur_frame, f);",
        "void mtl_set_frame(uint64_t f) { atomic_store(&g_cur_frame, f); eff_frame(f);",
        "mtl_set_frame",
    )

    # 6. Render pass begin & end (tracks all rp_end() and direct rp_end_at() callers).
    # Snapshot g_bw_load/g_bw_store BEFORE rp_begin_ex tallies this pass's attachments.
    source = replace_once(
        source,
        "    int nload = 0, natt = 0;\n",
        "    eff_rp_begin(g_stat_draw, g_bw_load, g_bw_store);\n"
        "    int nload = 0, natt = 0;\n",
        "rp_begin_ex bw snapshot",
    )
    source = replace_any(
        source,
        [
            (
                "    sd_finish(); if (g_enc_mode == 1 && !g_enc_clear_relaxed) m4_end(g_enc); else enc_r_end_pass(g_enc); g_gp_bw_l0 = g_bw_load; g_gp_bw_s0 = g_bw_store;",
                "    sd_finish(); eff_rp_end(fn, line, g_stat_draw, g_bw_load, g_bw_store); if (g_enc_mode == 1 && !g_enc_clear_relaxed) m4_end(g_enc); else enc_r_end_pass(g_enc); g_gp_bw_l0 = g_bw_load; g_gp_bw_s0 = g_bw_store;",
            ),
            (
                "    sd_finish(); enc_r_end_pass(g_enc); g_gp_bw_l0 = g_bw_load; g_gp_bw_s0 = g_bw_store;",
                "    sd_finish(); eff_rp_end(fn, line, g_stat_draw, g_bw_load, g_bw_store); enc_r_end_pass(g_enc); g_gp_bw_l0 = g_bw_load; g_gp_bw_s0 = g_bw_store;",
            ),
        ],
        "rp_end_at",
    )

    # 7. Every MTLStageAll barrier call site.
    source, stage_all_count = instrument_stage_all(source)

    stats = {
        "cb_commit_sites": 2,
        "res_commit_sites": 3,
        "enc_sites": 4,
        "frame_sites": 1,
        "rp_sites": 2,
        "stage_all_sites": stage_all_count,
    }
    return source, stats


def instrument(source):
    out, _ = instrument_with_stats(source)
    return out


if __name__ == "__main__":
    if len(sys.argv) < 2:
        sys.exit("usage: instrument.py <path/to/nvn_mtl.m> [--stats]")
    text = Path(sys.argv[1]).read_text()
    out, stats = instrument_with_stats(text)
    if "--stats" in sys.argv[2:]:
        print(stats, file=sys.stderr)
    sys.stdout.write(out)
