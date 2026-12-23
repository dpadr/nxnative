"""Emit an instrumented nvn_mtl.m on stdout. Never edit the input."""
from pathlib import Path
import re
import sys

HERE = Path(__file__).parent


def insert(source, anchor, code):
    if source.count(anchor) != 1:
        raise ValueError(f"unsupported host revision at {anchor}")
    return source.replace(anchor, code + "\n" + anchor)


def insert_any(source, anchors, code):
    for anchor in anchors:
        if source.count(anchor) == 1:
            return source.replace(anchor, code + "\n" + anchor)
    raise ValueError(f"unsupported host revision at {anchors[0]}")


def instrument(source):
    split = "static void draw_issue(" in source
    anchor = ("static void *rp_begin_ex_ref(int clear_only);" if split else
              "static id<MTL4RenderCommandEncoder> rp_begin_ex(int clear_only);")
    # Guest slots [0,VIS_SLOTS) retain their original allocation and overflow rules.
    allocation = "newBufferWithLength:VIS_SLOTS * 8"
    if source.count(allocation) != 2:
        raise ValueError("unknown visibility ring or overflow allocation")
    source = source.replace(allocation,
        'newBufferWithLength:(VIS_SLOTS + (getenv("DM_WORK_VIS") ? 8192 : 0)) * 8')
    includes = ("capture.inc", "visibility.inc", "bandwidth.inc")
    source = insert(source, anchor, "\n".join((HERE / name).read_text() for name in includes))
    source = insert_any(source, (
        "    g_enc = enc_r_begin_pass_ex(pd, clear_only == 1, rp_reuse ? att_mask : 0x3ffu);",
        "    g_enc = enc_r_begin_pass_ex(pd, clear_only == 1);",
        "    g_enc = enc_r_begin_pass(pd);",
    ), "    gw_bandwidth(pd);\n    gw_prepare(pd);")
    source = insert(source, "static inline void enc_b_copy_buffer(",
                    "static int gw_active(void); static FILE *gw_file; static int gw_submission;")
    copy = "[e copyFromBuffer:s sourceOffset:so toBuffer:d destinationOffset:doff size:n];"
    source = insert(source, copy, r"""
    if (gw_active() && getenv("DM_WORK_BYTES")) {
        fprintf(gw_file, "copy %llu %lu %llu %lu %lu\n", (unsigned long long)s.gpuAddress, so,
                (unsigned long long)d.gpuAddress, doff, n);
    }""")
    source = insert(source, "NSArray<dispatch_block_t> *commit_blocks = [g_commit_blocks copy];",
                    "FILE *gw_feedback = gw_submission ? gw_file : NULL; gw_submission = 0;")
    source = insert(source, "for (dispatch_block_t block in commit_blocks) block();",
                    r'if (gw_feedback && f.error) { fprintf(gw_feedback, "failed\n"); }')
    # Force the existing allocator to append one guest slot per physical draw.
    # Its normal post/reset/fold paths still own all guest accounting.
    source = insert(source, "            if (g_vis_cur < 0 || g_vis_cur_pass != g_pass.serial) {",
                    "            gw_split_guest();")
    mdx = "static int mdx_next(const p_draw *dw, const p_draw_idx *di) {"
    if source.count(mdx) != 1:
        raise ValueError("unknown chained indirect path")
    # The fast path would issue more draws into the first draw's slot.
    source = source.replace(mdx, mdx + '\n    if (getenv("DM_WORK_VIS") && gw_active()) return 0;')
    if split:
        # The marking replay uses the same draw ID. Exclude this synthetic draw.
        source = source.replace("static void draw_issue(", "static void draw_issue(NvProg *pr, ")
        for tail, arg in (("0", "NULL"), ("!pm_split", "pr")):
            call = f"draw_issue(en, mp, prim, dw, di, tr, mdx, {tail});"
            if source.count(call) != 1:
                raise ValueError("unexpected draw_issue caller")
            source = source.replace(call, call.replace("draw_issue(", f"draw_issue({arg}, "))
    anchor = "    // A draw with 0 primitives"
    start = source.index(anchor)
    end = source.index("\n}", start)
    body, count = re.subn(r"(enc_r_draw\w*\(en,[^;]+\));", r"GW_DRAW(\1);", source[start:end])
    if count != (13 if split else 11):
        raise ValueError(f"unexpected draw site count {count}")
    source = source[:start] + body + source[end:]
    return source


if __name__ == "__main__":
    sys.stdout.write(instrument(Path(sys.argv[1]).read_text()))
