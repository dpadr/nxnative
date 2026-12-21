// A fresh result buffer per eligible encoder. Never use or resize guest slots.
static id<MTLBuffer> gw_results;
static NSUInteger gw_query_slot;
static void gw_prepare(MTL4RenderPassDescriptor *pd) {
    gw_results = nil;
    gw_query_slot = 0;
    if (!gw_active() || !getenv("DM_WORK_VIS") || g_vis_on || pd.visibilityResultBuffer) return;
    gw_results = [g_dev newBufferWithLength:4096*8 options:MTLResourceStorageModeShared];
    if (!gw_results) return;
    res_add(gw_results);
    defer_obj_release(gw_results);
    pd.visibilityResultBuffer = gw_results;
}

static int gw_begin(id<MTL4RenderCommandEncoder> en, const char *vs, const char *fs, int indirect) {
    if (!gw_active() || !getenv("DM_WORK_VIS")) return 0;
    id<MTLBuffer> b = gw_results;
    unsigned long long p = g_stat_pass, d = g_stat_draw;
    int ok = b && !g_vis_on && !g_enc_vis && !g_enc_has_vis && g_commit_blocks && gw_query_slot < b.length/8;
    fprintf(gw_file, "query %llu %llu %s %s %d %s\n", p, d, vs, fs, indirect, ok ? "pending" : "unavailable");
    if (!ok) return 0;
    NSUInteger slot = gw_query_slot++;
    enc_r_visibility(en, MTLVisibilityResultModeCounting, slot*8);
    [g_commit_blocks addObject:^{
        unsigned long long samples = ((uint64_t *)b.contents)[slot];
        fprintf(gw_file, "samples %llu %llu %llu\n", p, d, samples);
    }];
    return 1;
}

#define GW_DRAW(call) do { \
    int gw_counting = 0; \
    if (pr && gw_active()) { \
        const char *gw_vs = pr->sh[0] ? pr->sh[0]->key : "-"; \
        const char *gw_fs = pr->sh[1] ? pr->sh[1]->key : "-"; \
        gw_geometry(di, prim, gw_vs, gw_fs); \
        gw_counting = gw_begin(en, gw_vs, gw_fs, dw ? !!dw->ind : !!di->ind); \
    } \
    call; \
    if (gw_counting) enc_r_visibility(en, MTLVisibilityResultModeDisabled, 0); \
} while (0)
