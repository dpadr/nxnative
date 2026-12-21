// Cross-encoder barrier scope (DM_NVN_BLIT_BARRIER_SCOPE) and unified g_last_end_bar state machine:
// checks aliased RT -> blit -> aliased RT, g_blit_alias == 1 buffer aliasing after a clean relaxed pass,
// ad_clear() placement in m4_end only on ResourceAlias, state resets across sub_cut_ / gpu_read_wait /
// as_mtl3_exec / mfx_order / mtl_queue_activate, and on_cb guarding in m4_end.
#include "../nvn/nvn_mtl.m"
uint64_t g_t0_ns;
int dm_guest_as_contains(uintptr_t address) { (void)address; return 0; }
void *front_metal_layer(void) { return NULL; }
module_t *module_of(const void *p) { (void)p; return NULL; }
module_t *g_mod; int g_nmod;
void svc_thread_dump(void) {}
uint64_t now_ns(void) { return bp_now(); }

static int checks, failed;
#define CHECK(label, c) do { checks++; if (!(c)) { failed++; fprintf(stderr, "FAIL: %s (line %d)\n", label, __LINE__); } } while (0)

int main(void) { @autoreleasepool {
    mtl_init();
    if (!g_dev) { fprintf(stderr, "FAIL: no Metal device\n"); return 1; }

    MTLTextureDescriptor *td = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:64 height:64 mipmapped:NO];
    td.storageMode = MTLStorageModePrivate;
    td.usage = MTLTextureUsageRenderTarget | MTLTextureUsageShaderRead;
    MTLSizeAndAlign sa = [g_dev heapTextureSizeAndAlignWithDescriptor:td];
    MTLHeapDescriptor *hd = [MTLHeapDescriptor new];
    hd.type = MTLHeapTypePlacement;
    hd.storageMode = MTLStorageModePrivate;
    hd.size = sa.size;
    id<MTLHeap> heap = [g_dev newHeapWithDescriptor:hd];
    id<MTLTexture> t1 = [heap newTextureWithDescriptor:td offset:0];
    id<MTLTexture> t2 = [heap newTextureWithDescriptor:td offset:0];
    id<MTLTexture> own = [g_dev newTextureWithDescriptor:td];
    id<MTLTexture> own_dst = [g_dev newTextureWithDescriptor:td];
    res_add(heap); res_add(t1); res_add(t2); res_add(own); res_add(own_dst);

    MTL4RenderPassDescriptor *d1 = [MTL4RenderPassDescriptor new];
    d1.colorAttachments[0].texture = t1; d1.colorAttachments[0].loadAction = MTLLoadActionClear; d1.colorAttachments[0].storeAction = MTLStoreActionStore;
    MTL4RenderPassDescriptor *d2 = [MTL4RenderPassDescriptor new];
    d2.colorAttachments[0].texture = t2; d2.colorAttachments[0].loadAction = MTLLoadActionLoad; d2.colorAttachments[0].storeAction = MTLStoreActionStore;
    MTL4RenderPassDescriptor *d_own = [MTL4RenderPassDescriptor new];
    d_own.colorAttachments[0].texture = own; d_own.colorAttachments[0].loadAction = MTLLoadActionClear; d_own.colorAttachments[0].storeAction = MTLStoreActionStore;

    // Enable placement-heap alias visibility so resource_vis() includes MTL4VisibilityOptionResourceAlias.
    atomic_fetch_add(&g_image_heap_n, 1);

    int bbs_on = barrier_game() && sw_on(blit_barrier_scope());
    int sc_on = alias_scope() && sw_on(alias_scope());

    mtl_sub_begin();
    CHECK("mtl_sub_begin resets g_last_end_bar to END_BAR_NONE", g_last_end_bar == END_BAR_NONE);

    // 1. Aliased RT (t1 on heap) -> blit copy -> aliased RT (t2 on same heap).
    ad_clear();
    g_stat_pass++;
    g_enc = enc_r_begin_pass(d1);
    rp_end();
    CHECK("Pass 1 leaves END_BAR_RELAXED and dirty heap", g_last_end_bar == END_BAR_RELAXED && g_ad_n == 1 && !g_ad_all);

    uint64_t bskip0 = g_bbs_blit_skip, bkeep0 = g_bbs_blit_keep, rskip0 = g_bbs_r_skip;
    id<MTL4ComputeCommandEncoder> be = blit_open();
    CHECK("Aliased RT -> blit keeps entry barrier when heap is dirty", g_bbs_blit_skip == bskip0 && g_bbs_blit_keep == bkeep0 + (uint64_t)bbs_on);
    CHECK("blit_open does not prematurely call ad_clear (P1-1)", g_ad_n == 1 && !g_ad_all);
    enc_b_copy_texture(be, t1, 0, 0, MTLOriginMake(0, 0, 0), MTLSizeMake(64, 64, 1), own_dst, 0, 0, MTLOriginMake(0, 0, 0));
    enc_b_end(g_blit); g_blit = nil;
    CHECK("Device-only blit m4_end sets END_BAR_FULL_DEVICE and preserves dirty heap", g_last_end_bar == END_BAR_FULL_DEVICE && g_ad_n == 1 && !g_ad_all);

    g_stat_pass++;
    g_enc = enc_r_begin_pass(d2);
    CHECK("Aliased RT after END_BAR_FULL_DEVICE does not skip ResourceAlias entry barrier", g_bbs_r_skip == rskip0);
    rp_end();

    // 2. Clean relaxed RT (g_ad_n == 0, g_ad_all == 0) -> g_blit_alias == 1 buffer copy (P0-2 & P1-1).
    ad_clear();
    g_stat_pass++;
    g_enc = enc_r_begin_pass(d_own);
    rp_end();
    CHECK("Clean relaxed RT leaves END_BAR_RELAXED with empty alias set", g_last_end_bar == END_BAR_RELAXED && g_ad_n == 0 && !g_ad_all);

    bskip0 = g_bbs_blit_skip; bkeep0 = g_bbs_blit_keep;
    g_blit_alias = 1;
    blit_open();
    CHECK("g_blit_alias == 1 never skips ResourceAlias in blit_open (P0-2)", g_bbs_blit_skip == bskip0 && g_bbs_blit_keep == bkeep0 + (uint64_t)bbs_on);
    g_ad_all = 1;
    g_blit_alias = 1;
    enc_b_end(g_blit); g_blit = nil;
    CHECK("Aliased blit m4_end sets END_BAR_FULL_ALIAS and calls ad_clear (P1-1)", g_last_end_bar == END_BAR_FULL_ALIAS && g_blit_alias == 0 && g_ad_n == 0 && !g_ad_all);

    rskip0 = g_bbs_r_skip;
    g_stat_pass++;
    g_enc = enc_r_begin_pass(d_own);
    CHECK("Render pass after END_BAR_FULL_ALIAS skips redundant entry barrier when bbs_on", g_bbs_r_skip == rskip0 + (uint64_t)bbs_on);
    rp_end();

    // 3. Clean relaxed RT -> non-aliased blit & compute skips when bbs_on && sc_on.
    ad_clear();
    g_stat_pass++;
    g_enc = enc_r_begin_pass(d_own);
    rp_end();
    bskip0 = g_bbs_blit_skip;
    g_blit_alias = 0;
    blit_open();
    CHECK("Clean relaxed RT -> non-aliased blit skips when bbs_on && sc_on", g_bbs_blit_skip == bskip0 + (uint64_t)(bbs_on && sc_on));
    enc_b_end(g_blit); g_blit = nil;

    ad_clear();
    g_stat_pass++;
    g_enc = enc_r_begin_pass(d_own);
    rp_end();
    uint64_t cskip0 = g_bbs_c_skip;
    id<MTL4ComputeCommandEncoder> ce = enc_c_begin();
    CHECK("Clean relaxed RT -> compute skips when bbs_on && sc_on", g_bbs_c_skip == cskip0 + (uint64_t)(bbs_on && sc_on));
    enc_c_end(ce);

    // 4. P0-1 resets: sub_cut_(1), gpu_read_wait, as_mtl3_exec, mfx_order, mtl_queue_activate.
    g_blit_alias = 1; blit_open(); g_blit_alias = 1; enc_b_end(g_blit); g_blit = nil;
    CHECK("Pre-sub_cut_ state is END_BAR_FULL_ALIAS", g_last_end_bar == END_BAR_FULL_ALIAS);
    sub_cut_(1);
    CHECK("sub_cut_(1) resets g_last_end_bar to END_BAR_NONE", g_last_end_bar == END_BAR_NONE);
    rskip0 = g_bbs_r_skip;
    g_stat_pass++;
    g_enc = enc_r_begin_pass(d_own);
    CHECK("Render pass after sub_cut_(1) does not skip entry barrier", g_bbs_r_skip == rskip0);
    rp_end();

    g_blit_alias = 1; blit_open(); g_blit_alias = 1; enc_b_end(g_blit); g_blit = nil;
    CHECK("gpu_read_wait completes and resets g_last_end_bar", gpu_read_wait(WS_DIAG) && g_last_end_bar == END_BAR_NONE);
    rskip0 = g_bbs_r_skip;
    g_stat_pass++;
    g_enc = enc_r_begin_pass(d_own);
    CHECK("Render pass after gpu_read_wait does not skip entry barrier", g_bbs_r_skip == rskip0);
    rp_end();

    g_blit_alias = 1; blit_open(); g_blit_alias = 1; enc_b_end(g_blit); g_blit = nil;
    as_mtl3_exec(^(id<MTLAccelerationStructureCommandEncoder> enc) { (void)enc; });
    CHECK("as_mtl3_exec resets g_last_end_bar to END_BAR_NONE", g_last_end_bar == END_BAR_NONE);
    rskip0 = g_bbs_r_skip;
    g_stat_pass++;
    g_enc = enc_r_begin_pass(d_own);
    CHECK("Render pass after as_mtl3_exec does not skip entry barrier", g_bbs_r_skip == rskip0);
    rp_end();

    g_blit_alias = 1; blit_open(); g_blit_alias = 1; enc_b_end(g_blit); g_blit = nil;
    mfx_order(g_cb, nil, MTLOriginMake(0, 0, 0), MTLSizeMake(0, 0, 0), nil);
    CHECK("mfx_order on g_cb resets g_last_end_bar to END_BAR_NONE", g_last_end_bar == END_BAR_NONE);

    g_blit_alias = 1; blit_open(); g_blit_alias = 1; enc_b_end(g_blit); g_blit = nil;
    mtl_queue_activate(99999);
    CHECK("mtl_queue_activate resets g_last_end_bar to END_BAR_NONE", g_last_end_bar == END_BAR_NONE);

    // 5. Non-g_cb encoder in m4_end must not clobber g_last_end_bar.
    g_stat_pass++;
    g_enc = enc_r_begin_pass(d_own);
    rp_end();
    CHECK("Pre-off-CB state is END_BAR_RELAXED", g_last_end_bar == END_BAR_RELAXED);
    id<MTL4CommandAllocator> other_alloc = [g_dev newCommandAllocatorWithDescriptor:[MTL4CommandAllocatorDescriptor new] error:nil];
    id<MTL4CommandBuffer> other_cb = [g_dev newCommandBuffer];
    [other_cb beginCommandBufferWithAllocator:other_alloc];
    id<MTL4ComputeCommandEncoder> other_ce = [other_cb computeCommandEncoder];
    m4_end(other_ce);
    [other_cb endCommandBuffer];
    CHECK("m4_end on non-g_cb encoder preserves g_last_end_bar", g_last_end_bar == END_BAR_RELAXED);

    // 6. Default-OFF check: when bbs_on == 0, no skips were counted.
    if (!bbs_on) {
        CHECK("bbs_on == 0 records zero skips", g_bbs_r_skip == 0 && g_bbs_blit_skip == 0 && g_bbs_c_skip == 0 && g_bbs_blit_keep == 0);
    }

    CHECK("Submission completes cleanly without GPU error", mtl_wait(mtl_sub_commit(), 10000000000ull) && !mtl_last_commit_error());
    mtl_finish();
    printf("t_blit_barrier_scope (bbs_on=%d): %d checks, %d failed\n", bbs_on, checks, failed);
    return failed != 0;
} }
