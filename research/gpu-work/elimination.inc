// Diagnostic only. Uses the serial replay thread and existing encoder labels.
// A signature can collide across objects. Never use this as a culling rule.
static int ab_skip(NvProg *pr, int prim, const p_draw_idx *di) {
    static int enabled = -1;
    if (enabled < 0) enabled = getenv("DM_AB_DEPTH") && enc_label_on();
    if (!enabled) return 0;
    static uint64_t prev = 0;
    static unsigned hits, refs;
    static int skip;
    uint64_t f = atomic_load(&g_cur_frame);
    if (prev != f) {
        if (prev >= 1680 && prev < 2640)
            fprintf(stderr, "[depth-ab] %llu %d %u %u\n", (unsigned long long)prev, skip, hits, refs);
        prev = f;
        hits = refs = 0;
        skip = f >= 1680 && f < 2640 && "01100110"[(f-1680)/120] == '1';
    }
    if (f < 1680 || f >= 2640 || !di || di->ind || di->mdi_cnt ||
        g_el_w != AB_WIDTH || g_el_h != AB_HEIGHT || !pr || !pr->sh[0] || !pr->sh[1] ||
        S.chmask.mask || !S.ds.dt || !S.ds.dw || S.ds.df != 2 || S.ds.st || S.color.blend_en)
        return 0;
    int hit = 0;
    switch (di->count) {
        AB_CASES
        default: break;
    }
    if (hit) { hits++; refs += di->count * di->instances; }
    return hit && skip;
}
