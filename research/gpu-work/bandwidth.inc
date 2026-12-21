static unsigned gw_bytes(MTLPixelFormat f, char aspect) {
    switch (f) {
        case MTLPixelFormatR8Unorm: case MTLPixelFormatR8Uint: case MTLPixelFormatStencil8: return 1;
        case MTLPixelFormatR16Float: case MTLPixelFormatR16Uint: case MTLPixelFormatR16Unorm:
        case MTLPixelFormatRG8Unorm: case MTLPixelFormatDepth16Unorm: return 2;
        case MTLPixelFormatDepth32Float_Stencil8: return aspect == 's' ? 1 : 4;
        case MTLPixelFormatBGRA8Unorm: case MTLPixelFormatBGRA8Unorm_sRGB:
        case MTLPixelFormatRGBA8Unorm: case MTLPixelFormatRGBA8Unorm_sRGB:
        case MTLPixelFormatRGBA8Uint: case MTLPixelFormatRG16Float: case MTLPixelFormatRG16Unorm:
        case MTLPixelFormatRGB10A2Unorm: case MTLPixelFormatRG11B10Float:
        case MTLPixelFormatR32Float: case MTLPixelFormatR32Uint: case MTLPixelFormatDepth32Float: return 4;
        case MTLPixelFormatRG32Float: case MTLPixelFormatRGBA16Float: case MTLPixelFormatRGBA16Unorm: return 8;
        case MTLPixelFormatRGBA32Float: return 16;
        default: return 0;
    }
}

static void gw_attachment(MTLRenderPassAttachmentDescriptor *a, char aspect, NSUInteger layers) {
    id<MTLTexture> t = a.texture;
    if (!t) return;
    fprintf(gw_file, "attachment %llu %llu %c %lu %lu %lu %lu %lu %lu %lu %lu %u %d %lu %lu\n",
        (unsigned long long)g_stat_pass, (unsigned long long)t.gpuResourceID._impl, aspect,
        a.level, a.slice, a.depthPlane, t.width, t.height, MAX(1ul,layers), t.sampleCount,
        (NSUInteger)t.pixelFormat, gw_bytes(t.pixelFormat, aspect), t.storageMode == MTLStorageModeMemoryless,
        (NSUInteger)a.loadAction, (NSUInteger)a.storeAction);
}
static void gw_bandwidth(MTL4RenderPassDescriptor *pd) {
    if (!gw_active() || !getenv("DM_WORK_BYTES")) return;
    for (int i=0; i<8; i++) gw_attachment(pd.colorAttachments[i], 'c', pd.renderTargetArrayLength);
    gw_attachment(pd.depthAttachment, 'd', pd.renderTargetArrayLength);
    gw_attachment(pd.stencilAttachment, 's', pd.renderTargetArrayLength);
}
