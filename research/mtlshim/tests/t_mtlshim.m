// t_mtlshim: a small Metal 4 program shaped like dmhost's use of Metal (see ../README.md, "Test"). Run it with mtlshim inserted; check_draws.py reads the output.
// - exports mtl_set_frame / dm_nvn_frame_count and keeps a static g_lib_file key, as dmhost does, so the shim's frame decoding and library naming are exercised; a second
//   library ("lib2", main0_u's) has no host key, so its name is the one the shim gives at load (the source digest, as the host's g_lib_tag);
// - function constants set with setConstantValue:type:atIndex: as fc_set_* does: a "direct" values object (218=0, 219=0), a "pre_fn" one (216=1, 218=0, 219=1) and an
//   "fn_off" copy of the direct one with 218 and 219 turned on;
// - an unspecialized base (colour attachment format/blend unspecialized) specialized by MTL4Compiler, a depth-stencil state, draws in frames 0-3.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <objc/runtime.h>
#include <stdatomic.h>

static _Atomic uint64_t g_cur_frame, g_frame;
__attribute__((visibility("default"), noinline)) void mtl_set_frame(uint64_t f) { atomic_store(&g_cur_frame, f); }
__attribute__((visibility("default"), noinline)) uint64_t dm_nvn_frame_count(void) { return g_frame; }
static char g_lib_file;

static NSString *src = @"#include <metal_stdlib>\nusing namespace metal;\n"
    "constant bool border [[function_constant(216)]];\nconstant uint bz [[function_constant(217)]];\nconstant bool pmark [[function_constant(218)]];\n"
    "constant bool sparse [[function_constant(219)]];\n"
    "struct V { float4 p [[position]]; };\n"
    "vertex V main0_vs(uint v [[vertex_id]]) { V o; o.p = float4((v & 1) ? 1.0 : -1.0, (v & 2) ? 1.0 : -1.0, 0.5, 1.0); return o; }\n"
    "fragment float4 main0(V i [[stage_in]]) { float4 c = float4(0.2); if (border) c.x = 1; if (pmark) c.y = 1; if (sparse) c.z = 1; c.w = float(bz & 1); return c; }\n"
    "fragment float4 main0_u(V i [[stage_in]]) { return float4(sparse ? 1.0 : 0.0); }\n";

static MTL4FunctionDescriptor *fd(id<MTLLibrary> lib, NSString *name, MTLFunctionConstantValues *cv) {
    MTL4LibraryFunctionDescriptor *l = [MTL4LibraryFunctionDescriptor new]; l.library = lib; l.name = name;
    if (!cv) return l;
    MTL4SpecializedFunctionDescriptor *s = [MTL4SpecializedFunctionDescriptor new]; s.functionDescriptor = l; s.constantValues = cv; return s;
}
static void setb(MTLFunctionConstantValues *cv, NSUInteger i, BOOL v) { [cv setConstantValue:&v type:MTLDataTypeBool atIndex:i]; }
static void setu(MTLFunctionConstantValues *cv, NSUInteger i, uint32_t v) { [cv setConstantValue:&v type:MTLDataTypeUInt atIndex:i]; }

int main(void) { @autoreleasepool {
    id<MTLDevice> dev = MTLCreateSystemDefaultDevice();
    if (!dev || ![dev respondsToSelector:@selector(newCompilerWithDescriptor:error:)]) { fprintf(stderr, "t_mtlshim: no Metal 4 device\n"); return 77; }
    NSError *e = nil;
    id<MTLLibrary> lib = [dev newLibraryWithSource:src options:nil error:&e];
    if (!lib) { fprintf(stderr, "t_mtlshim: library: %s\n", e.description.UTF8String); return 1; }
    objc_setAssociatedObject(lib, &g_lib_file, @"testkey_b.metallib", OBJC_ASSOCIATION_COPY_NONATOMIC);
    id<MTLLibrary> lib2 = [dev newLibraryWithSource:[src stringByAppendingString:@"// lib2\n"] options:nil error:&e];
    if (!lib2) { fprintf(stderr, "t_mtlshim: library 2: %s\n", e.description.UTF8String); return 1; }
    id<MTL4Compiler> comp = [dev newCompilerWithDescriptor:[MTL4CompilerDescriptor new] error:&e];

    MTLFunctionConstantValues *direct = [MTLFunctionConstantValues new];
    setu(direct, 217, 0x80000000u); setb(direct, 218, NO); setb(direct, 219, NO);
    MTLFunctionConstantValues *pre = [MTLFunctionConstantValues new];
    setb(pre, 216, YES); setu(pre, 217, 0x80000000u); setb(pre, 218, NO); setb(pre, 219, YES);
    MTLFunctionConstantValues *off = [direct copy]; setb(off, 216, YES); setb(off, 218, YES); setb(off, 219, YES);

    id<MTLRenderPipelineState> ps[4] = {0};
    MTLFunctionConstantValues *cvs[3] = {direct, pre, off};
    for (int i = 0; i < 3; i++) {
        MTL4RenderPipelineDescriptor *d = [MTL4RenderPipelineDescriptor new];
        d.vertexFunctionDescriptor = fd(lib, @"main0_vs", nil); d.fragmentFunctionDescriptor = i == 2 ? fd(lib2, @"main0_u", cvs[i]) : fd(lib, @"main0", cvs[i]);
        d.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA8Unorm; d.rasterSampleCount = 1;
        if (i == 1) { d.colorAttachments[0].blendingState = MTL4BlendStateEnabled; d.alphaToCoverageState = MTL4AlphaToCoverageStateEnabled; }
        ps[i] = [comp newRenderPipelineStateWithDescriptor:d compilerTaskOptions:nil error:&e];
        if (!ps[i]) { fprintf(stderr, "t_mtlshim: pipeline %d: %s\n", i, e.description.UTF8String); return 1; }
    }
    { // an unspecialized base, then its specialization (the host's pre_fn bases)
        MTL4RenderPipelineDescriptor *d = [MTL4RenderPipelineDescriptor new];
        d.vertexFunctionDescriptor = fd(lib, @"main0_vs", nil); d.fragmentFunctionDescriptor = fd(lib, @"main0", pre);
        d.colorAttachments[0].pixelFormat = MTLPixelFormatUnspecialized; d.colorAttachments[0].blendingState = MTL4BlendStateUnspecialized;
        d.colorAttachments[0].writeMask = MTLColorWriteMaskUnspecialized;
        id<MTLRenderPipelineState> base = [comp newRenderPipelineStateWithDescriptor:d compilerTaskOptions:nil error:&e];
        if (base) {
            d.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA8Unorm; d.colorAttachments[0].blendingState = MTL4BlendStateDisabled; d.colorAttachments[0].writeMask = MTLColorWriteMaskAll;
            ps[3] = [comp newRenderPipelineStateBySpecializationWithDescriptor:d pipeline:base error:&e];
        }
        if (!ps[3]) fprintf(stderr, "t_mtlshim: specialization skipped: %s\n", e.description.UTF8String);
    }
    MTLDepthStencilDescriptor *dsd = [MTLDepthStencilDescriptor new]; dsd.depthCompareFunction = MTLCompareFunctionGreaterEqual; dsd.depthWriteEnabled = YES;
    id<MTLDepthStencilState> ds = [dev newDepthStencilStateWithDescriptor:dsd];

    MTLTextureDescriptor *td = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:64 height:64 mipmapped:NO];
    td.usage = MTLTextureUsageRenderTarget; td.storageMode = MTLStorageModePrivate;
    id<MTLTexture> rt = [dev newTextureWithDescriptor:td];
    td.pixelFormat = MTLPixelFormatDepth32Float; id<MTLTexture> dt = [dev newTextureWithDescriptor:td];
    id<MTLBuffer> ib = [dev newBufferWithLength:64 options:MTLResourceStorageModeShared];
    uint16_t *ix = ib.contents; for (int i = 0; i < 6; i++) ix[i] = (uint16_t)(i < 3 ? i : i - 2);
    MTLResidencySetDescriptor *rsd = [MTLResidencySetDescriptor new];
    id<MTLResidencySet> rs = [dev newResidencySetWithDescriptor:rsd error:&e];
    [rs addAllocation:rt]; [rs addAllocation:dt]; [rs addAllocation:ib]; [rs commit];
    id<MTL4CommandQueue> q = [dev newMTL4CommandQueue]; [q addResidencySet:rs];
    id<MTL4CommandAllocator> al = [dev newCommandAllocator];
    id<MTLSharedEvent> ev = [dev newSharedEvent];
    for (uint64_t f = 0; f < 4; f++) {
        g_frame = f + 1; mtl_set_frame(f);
        id<MTL4CommandBuffer> cb = [dev newCommandBuffer]; [cb beginCommandBufferWithAllocator:al];
        MTL4RenderPassDescriptor *rp = [MTL4RenderPassDescriptor new];
        rp.colorAttachments[0].texture = rt; rp.colorAttachments[0].loadAction = MTLLoadActionClear; rp.colorAttachments[0].storeAction = MTLStoreActionStore;
        rp.depthAttachment.texture = dt; rp.depthAttachment.loadAction = MTLLoadActionClear; rp.depthAttachment.storeAction = MTLStoreActionDontCare;
        id<MTL4RenderCommandEncoder> en = [cb renderCommandEncoderWithDescriptor:rp];
        [en setDepthStencilState:ds];
        [en setRenderPipelineState:ps[0]]; [en drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4];
        [en setRenderPipelineState:ps[1]]; [en drawPrimitives:MTLPrimitiveTypeTriangleStrip vertexStart:0 vertexCount:4 instanceCount:2];
        [en setRenderPipelineState:ps[2]];
        [en drawIndexedPrimitives:MTLPrimitiveTypeTriangle indexCount:6 indexType:MTLIndexTypeUInt16 indexBuffer:ib.gpuAddress indexBufferLength:12 instanceCount:3 baseVertex:0 baseInstance:0];
        if (ps[3]) { [en setRenderPipelineState:ps[3]]; [en drawPrimitives:MTLPrimitiveTypeTriangle vertexStart:0 vertexCount:3]; }
        [en setLabel:[NSString stringWithFormat:@"p%02llu 64x64 testkey d%d", f, ps[3] ? 4 : 3]];
        [en endEncoding];
        [cb endCommandBuffer];
        id<MTL4CommandBuffer> cbs[1] = {cb}; [q commit:cbs count:1]; [q signalEvent:ev value:f + 1];
        [ev waitUntilSignaledValue:f + 1 timeoutMS:5000];
    }
    printf("t_mtlshim: 4 frames (last %llu), specialization %s\n", (unsigned long long)atomic_load(&g_cur_frame), ps[3] ? "yes" : "no");
    return 0;
} }
