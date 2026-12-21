// A guest buffer can stay attached after counting ends. Use only its dedicated
// suffix and advance across all encoders in the one captured frame. An earlier
// pass's GPU callback may still need its results when the next pass is encoded.
static NSUInteger gw_suffix = VIS_SLOTS;
static int gw_shared;
static id<MTLBuffer> gw_results;
static NSUInteger gw_query_slot;
static void gw_prepare(MTL4RenderPassDescriptor *pd) {
    gw_results = nil;
    gw_query_slot = 0;
    gw_shared = 0;
    if (!gw_active() || !getenv("DM_WORK_VIS")) return;
    if (g_vis_on || pd.visibilityResultBuffer) {
        if (g_vis_on && pd.visibilityResultBuffer == g_vis && g_vis.length >= (VIS_SLOTS+8192)*8) {
            gw_shared = 1;
            gw_results = g_vis;
        }
        return;
    }
    gw_results = [g_dev newBufferWithLength:4096*8 options:MTLResourceStorageModeShared];
    if (!gw_results) return;
    res_add(gw_results);
    defer_obj_release(gw_results);
    pd.visibilityResultBuffer = gw_results;
}

// The host records every allocated slot in g_vs and sums that list on
// completion. Invalidate only its cached slot, never the accumulated list.
static uint64_t gw_guest_draw;
static void gw_split_guest(void) {
    if (!gw_shared || !gw_active() || !getenv("DM_WORK_VIS")) return;
    g_vis_cur = -1;
    gw_guest_draw = g_stat_draw + 1;
}

static int gw_begin(id<MTL4RenderCommandEncoder> en, const char *vs, const char *fs, int indirect) {
    if (!gw_active() || !getenv("DM_WORK_VIS")) return 0;
    id<MTLBuffer> b = gw_results;
    unsigned long long p = g_stat_pass, d = g_stat_draw;
    int guest = g_enc_vis != 0;
    int fresh = gw_shared && gw_guest_draw == d && g_vis_cur >= 0 &&
                g_vis_cur < VIS_SLOTS && g_enc_vis == g_vis_cur + 1;
    NSUInteger slot = guest ? (NSUInteger)(g_enc_vis - 1) : (gw_shared ? gw_suffix : gw_query_slot);
    int eligible = gw_shared ? (g_enc_has_vis && b == g_vis) : !g_enc_has_vis;
    int ok = b && eligible && (!guest || fresh) && g_commit_blocks && slot < b.length/8;
    fprintf(gw_file, "query %llu %llu %s %s %d %s\n", p, d, vs, fs, indirect, ok ? "pending" : "unavailable");
    if (!ok) return 0;
    if (guest) {
        // Read the slot that the host just enabled. Leave its mode untouched.
        // Prevent a later draw outside the window from appending to this slot.
        g_vis_cur = -1;
    } else {
        if (gw_shared) gw_suffix++; else gw_query_slot++;
        enc_r_visibility(en, MTLVisibilityResultModeCounting, slot*8);
    }
    [g_commit_blocks addObject:^{
        unsigned long long samples = ((uint64_t *)b.contents)[slot];
        fprintf(gw_file, "samples %llu %llu %llu\n", p, d, samples);
    }];
    return !guest;
}

#define GW_DRAW(call) do { \
    int gw_counting = 0; \
    if (pr && gw_active()) { \
        const char *gw_vs = pr->sh[0] ? pr->sh[0]->key : "-"; \
        const char *gw_fs = pr->sh[1] ? pr->sh[1]->key : "-"; \
        gw_geometry(di, prim, gw_vs, gw_fs); \
        gw_counting = gw_begin((id<MTL4RenderCommandEncoder>)en, gw_vs, gw_fs, dw ? !!dw->ind : !!di->ind); \
    } \
    call; \
    if (gw_counting) enc_r_visibility((id<MTL4RenderCommandEncoder>)en, MTLVisibilityResultModeDisabled, 0); \
} while (0)
