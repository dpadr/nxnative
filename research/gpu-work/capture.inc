// Replay thread only. Completion handlers write one complete line under stdio's lock.
static uint64_t gw_frame;
static int gw_active(void) {
    static dispatch_once_t once;
    dispatch_once(&once, ^{
        const char *path = getenv("DM_WORK_OUT"), *frame = getenv("DM_WORK_FRAME");
        if (!path || !frame || !*frame) return;
        char *end;
        gw_frame = strtoull(frame, &end, 10);
        if (*end || !(gw_file = fopen(path, "wx"))) {
            fprintf(stderr, "[RED] GPU work capture failed to open a fresh output\n");
            return;
        }
        setvbuf(gw_file, NULL, _IOLBF, 0);
        fprintf(gw_file, "frame %llu\n", (unsigned long long)gw_frame);
    });
    if (!gw_file) return 0;
    uint64_t current = atomic_load(&g_cur_frame);
    if (current == gw_frame) gw_submission = 1;
    if (current > gw_frame) {
        static dispatch_once_t closed;
        dispatch_once(&closed, ^{ fprintf(gw_file, "end %llu\n", (unsigned long long)gw_frame); });
    }
    return current == gw_frame;
}
static void gw_geometry(const p_draw_idx *di, int prim, const char *vs, const char *fs) {
    if (!di || di->ind || di->count <= 0 || di->mdi_cnt || !getenv("DM_WORK_INDEX")) return;
    unsigned size = di->itype == 0 ? 1 : di->itype == 1 ? 2 : 4;
    uint64_t len = (uint64_t)di->count * size, off;
    void *obj;
    const unsigned char *bytes = NULL;
    // A pending GPU write makes the CPU view stale. Do not force a synchronization.
    uint64_t addr = di->ibuf;
    if ((unsigned)di->itype <= 2 && len <= (8u << 20) && addr <= UINT64_MAX-len &&
        !g_sbw_over && !pend_hits(addr, len) && !sbw_hits(addr, addr+len) &&
        !gw_live(addr, addr+len) && mtl_addr(addr, len, &obj, &off)) {
        id<MTLBuffer> b = (__bridge id<MTLBuffer>)obj;
        if (b.storageMode == MTLStorageModeShared && off <= b.length && len <= b.length-off && b.contents)
            bytes = (const unsigned char *)b.contents + off;
    }
    char *hex = bytes ? malloc(2*len+1) : NULL;
    if (hex) {
        const char *digits = "0123456789abcdef";
        for (size_t j=0; j<len; j++) {
            hex[2*j] = digits[bytes[j] >> 4];
            hex[2*j+1] = digits[bytes[j] & 15];
        }
        hex[len*2] = 0;
    }
    fprintf(gw_file, "index %llu %llu %s %s %d %d %u %u %u %u %s\n",
        (unsigned long long)g_stat_pass, (unsigned long long)g_stat_draw,
        vs, fs,
        prim, (int)di->base_vertex, (unsigned)di->base_instance,
        (unsigned)(di->instances ? di->instances : 1), size, (unsigned)di->count, hex ? hex : "-");
    free(hex);
}
