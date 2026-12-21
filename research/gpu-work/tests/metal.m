// Test the production probe includes with a tiny Metal 4 workload.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <stdatomic.h>
#include <assert.h>

static id<MTLDevice> g_dev;
static id<MTLResidencySet> residency;
static NSMutableArray<dispatch_block_t> *g_commit_blocks;
#define VIS_SLOTS 8192
static id<MTLBuffer> g_vis;
static int g_vis_cur = -1, g_vis_on, g_enc_vis, g_enc_has_vis;
static uint64_t g_stat_pass, g_stat_draw;
static _Atomic uint64_t g_cur_frame;
static FILE *gw_file;
static int gw_submission;
static id<MTLBuffer> indices;
typedef struct { unsigned itype, count, base_instance, instances, ind; int base_vertex; uint64_t ibuf, mdi_cnt; } p_draw_idx;
typedef struct { const char *key; } Shader;
typedef struct { Shader *sh[2]; } NvProg;

static int g_sbw_over, pending;
static int pend_hits(uint64_t addr, uint64_t len) { return pending == 1; }
static int sbw_hits(uint64_t lo, uint64_t hi) { return pending == 2; }
static int gw_live(uint64_t lo, uint64_t hi) { return pending == 3; }
static int mtl_addr(uint64_t addr, uint64_t size, void **obj, uint64_t *off) {
    *obj = (__bridge void *)indices;
    *off = addr;
    return size <= indices.length;
}
static void res_add(id<MTLBuffer> b) { [residency addAllocation:b]; }
static void defer_obj_release(id obj) {} // residency lives to exit
static void enc_r_visibility(id<MTL4RenderCommandEncoder> e, MTLVisibilityResultMode m, NSUInteger offset) {
    [e setVisibilityResultMode:m offset:offset];
}
#include "../capture.inc"
#include "../visibility.inc"
#include "../bandwidth.inc"

int main(void) {
    @autoreleasepool {
        NSError *err = nil;
        g_dev = MTLCreateSystemDefaultDevice();
        assert(g_dev && gw_active());
        residency = [g_dev newResidencySetWithDescriptor:[MTLResidencySetDescriptor new] error:&err];
        NSString *source = @"#include <metal_stdlib>\nusing namespace metal;\n"
            "vertex float4 vs(uint i [[vertex_id]]) {"
            "float2 p[3] = {float2(-1,-1),float2(3,-1),float2(-1,3)};"
            "return float4(p[i%3]+(i>=3 ? 8.0f : 0.0f),0,1); }\n"
            "fragment float4 fs(){return float4(1);}";
        id<MTLLibrary> lib = [g_dev newLibraryWithSource:source options:nil error:&err];
        if (!lib) { NSLog(@"%@", err); return 1; }
        MTLRenderPipelineDescriptor *ps = [MTLRenderPipelineDescriptor new];
        ps.vertexFunction = [lib newFunctionWithName:@"vs"];
        ps.fragmentFunction = [lib newFunctionWithName:@"fs"];
        ps.colorAttachments[0].pixelFormat = MTLPixelFormatRGBA8Unorm;
        id<MTLRenderPipelineState> pipeline = [g_dev newRenderPipelineStateWithDescriptor:ps error:&err];
        assert(pipeline);
        MTLTextureDescriptor *td = [MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatRGBA8Unorm width:16 height:16 mipmapped:NO];
        td.usage = MTLTextureUsageRenderTarget;
        td.storageMode = MTLStorageModePrivate;
        id<MTLTexture> target = [g_dev newTextureWithDescriptor:td];
        [residency addAllocation:target];
        id<MTLBuffer> guest = [g_dev newBufferWithLength:(VIS_SLOTS+8192)*8 options:MTLResourceStorageModeShared];
        g_vis = guest;
        res_add(guest);
        MTLDrawIndexedPrimitivesIndirectArguments indirect = {.indexCount=3, .instanceCount=1};
        id<MTLBuffer> args = [g_dev newBufferWithBytes:&indirect length:sizeof(indirect) options:MTLResourceStorageModeShared];
        res_add(args);
        indices = [g_dev newBufferWithBytes:(uint16_t[]){0,1,2} length:6 options:MTLResourceStorageModeShared];
        res_add(indices);
        id<MTL4CommandQueue> queue = [g_dev newMTL4CommandQueue];
        [queue addResidencySet:residency];
        id<MTL4CommandAllocator> allocator = [g_dev newCommandAllocator];
        id<MTL4CommandBuffer> cb = [g_dev newCommandBuffer];
        [cb beginCommandBufferWithAllocator:allocator];
        g_commit_blocks = [NSMutableArray array];
        for (int pass=0; pass<4; pass++) {
            g_stat_pass++;
            MTL4RenderPassDescriptor *pd = [MTL4RenderPassDescriptor new];
            pd.colorAttachments[0].texture = target;
            pd.colorAttachments[0].loadAction = MTLLoadActionClear;
            pd.colorAttachments[0].storeAction = MTLStoreActionStore;
            g_vis_on = g_enc_has_vis = pass != 0;
            if (pass) pd.visibilityResultBuffer = guest;
            gw_bandwidth(pd);
            gw_prepare(pd);
            if (pass) assert(pd.visibilityResultBuffer == guest);
            [residency commit];
            id<MTL4RenderCommandEncoder> en = [cb renderCommandEncoderWithDescriptor:pd];
            [en setRenderPipelineState:pipeline];
            g_enc_vis = 0;
            Shader v = {"vs"}, f = {"fs"};
            NvProg prog = {{&v,&f}}, *pr = &prog;
            p_draw_idx draw = {.itype=1, .count=3, .instances=1}, *di = &draw, *dw = NULL;
            if (pass == 3) {
                // Reference guest query. Same two visible triangles and one clipped.
                enc_r_visibility(en, MTLVisibilityResultModeCounting, 0);
                for (int i=0; i<3; i++) {
                    [en drawIndexedPrimitives:MTLPrimitiveTypeTriangle indexCount:3 indexType:MTLIndexTypeUInt16
                        indexBuffer:indices.gpuAddress indexBufferLength:6 instanceCount:1 baseVertex:(i%2)*3 baseInstance:0];
                }
            } else for (int i=0; i<(pass==1 ? 4 : 2); i++) {
                if (pass == 1 && i < 3) {
                    gw_split_guest();
                    assert(g_vis_cur == -1);
                    g_vis_cur = i+1;
                    g_enc_vis = g_vis_cur+1;
                    enc_r_visibility(en, MTLVisibilityResultModeCounting, g_vis_cur*8);
                } else if (g_enc_vis) {
                    enc_r_visibility(en, MTLVisibilityResultModeDisabled, 0);
                    g_enc_vis = 0;
                }
                g_stat_draw++;
                draw.base_vertex = (i%2)*3;
                int prim = 4;
                if (pass == 1 && i == 2) {
                    draw.ind = 1;
                    GW_DRAW([en drawIndexedPrimitives:MTLPrimitiveTypeTriangle indexType:MTLIndexTypeUInt16
                        indexBuffer:indices.gpuAddress indexBufferLength:6 indirectBuffer:args.gpuAddress]);
                    draw.ind = 0;
                } else {
                    GW_DRAW([en drawIndexedPrimitives:MTLPrimitiveTypeTriangle indexCount:3 indexType:MTLIndexTypeUInt16
                        indexBuffer:indices.gpuAddress indexBufferLength:6 instanceCount:1 baseVertex:draw.base_vertex baseInstance:0]);
                }
            }
            [en endEncoding];
        }
        [cb endCommandBuffer];
        id<MTLSharedEvent> event = [g_dev newSharedEvent];
        id<MTL4CommandBuffer> list[] = { cb };
        [queue commit:list count:1];
        [queue signalEvent:event value:1];
        assert([event waitUntilSignaledValue:1 timeoutMS:5000]);
        p_draw_idx stale = {.itype=1, .count=3, .instances=1};
        for (pending=1; pending<=4; pending++) {
            g_stat_draw++;
            g_sbw_over = pending == 4;
            gw_geometry(&stale, 4, "vs", "fs");
        }
        g_cur_frame = 1;
        assert(!gw_active());
        for (dispatch_block_t block in g_commit_blocks) block();
        const uint64_t *counts = guest.contents;
        assert(counts[0] == 512 && counts[1]+counts[2]+counts[3] == counts[0]);
        printf("Guest aggregate %llu, split %llu + %llu + %llu\n", counts[0],counts[1],counts[2],counts[3]);
    }
    return 0;
}
