#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <stdio.h>
#include <stdlib.h>

#define REQUIRE(x) do { if (!(x)) { fprintf(stderr, "failed line %d: %s\n", __LINE__, #x); exit(1); } } while (0)
enum { W=2048, H=256, Groups=192, Batch=32 };
static float pixels[H][W];

int main(void) {
 @autoreleasepool {
    id<MTLDevice> d = MTLCreateSystemDefaultDevice();
    REQUIRE(d && d.hasUnifiedMemory);
    id<MTLCommandQueue> q = [d newCommandQueue];
    id<MTLComputePipelineState> p[2];
    for (int i=0;i<2;i++) {
        NSError *err=nil;
        NSURL *url=[NSURL fileURLWithPath:i ? @"single.metallib" : @"pool.metallib"];
        id<MTLLibrary> lib=[d newLibraryWithURL:url error:&err];
        if (!lib) NSLog(@"%@",err);
        REQUIRE(lib);
        p[i]=[d newComputePipelineStateWithFunction:[lib newFunctionWithName:@"main0"] error:&err];
        REQUIRE(p[i]);
    }
    MTLTextureDescriptor *td=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:MTLPixelFormatR32Float
        width:W height:H mipmapped:NO];
    td.storageMode=MTLStorageModeShared;
    td.usage=MTLTextureUsageShaderWrite;
    id<MTLTexture> tex=[d newTextureWithDescriptor:td];
    REQUIRE(tex);
    // Argument table, bounds, two inputs, lookup table, compact allocation, image pool.
    id<MTLBuffer> b[7];
    for (int i=0;i<7;i++) {
        b[i]=[d newBufferWithLength:i==4 ? 8192*32 : 1024 options:MTLResourceStorageModeShared];
        REQUIRE(b[i]);
        memset(b[i].contents,0,b[i].length);
    }
    uint64_t *args=b[0].contents, *mem=b[5].contents, *pool=b[6].contents;
    uint32_t *bounds=b[1].contents, *table=b[4].contents, *tiles=(uint32_t *)(mem+2);
    args[0]=b[1].gpuAddress;
    args[1]=b[2].gpuAddress;
    args[2]=b[3].gpuAddress;
    args[4]=b[6].gpuAddress;
    pool[2]=tex.gpuResourceID._impl;
    bounds[1]=2;
    bounds[3]=5;
    const uint64_t base=0x123400000ull;
    mem[0]=base;
    mem[1]=256;
    *(uint64_t *)b[2].contents=base;
    // Slot 1 maps the same data used by the direct path. Unused entries sort last.
    for (int i=2;i<8192;i++) table[8*i]=table[8*i+1]=UINT32_MAX;
    uint64_t *slot=(uint64_t *)(table+8);
    slot[0]=base;
    slot[1]=base+256;
    slot[2]=b[5].gpuAddress+16-base;
    table[15]=256;
    for (int i=0;i<64;i++) tiles[i]=(i*17+9)%64;
    printf("device=%s batch=%d\n",d.name.UTF8String,Batch);
    for (int hit=1;hit>=0;hit--) {
        uint32_t tag=base>>21;
        table[8*(tag&8191)+6]=hit ? (tag<<13)|1 : 0;
        // One unfused correctness dispatch per path, warmup, balanced paired batches.
        for (int pair=-3;pair<24;pair++) for (int order=0;order<2;order++) @autoreleasepool {
            int variant=order^(pair&1);
            args[3]=b[variant ? 5 : 4].gpuAddress;
            if (pair==-3) {
                for (size_t y=0;y<H;y++) for (size_t x=0;x<W;x++) pixels[y][x]=1;
                [tex replaceRegion:MTLRegionMake2D(0,0,W,H) mipmapLevel:0 withBytes:pixels bytesPerRow:4*W];
            }
            id<MTLCommandBuffer> cb=[q commandBuffer];
            id<MTLComputeCommandEncoder> e=[cb computeCommandEncoder];
            [e setComputePipelineState:p[variant]];
            [e setBuffer:b[0] offset:0 atIndex:0];
            for (int i=1;i<7;i++) if (!(variant && i==4)) [e useResource:b[i] usage:MTLResourceUsageRead];
            [e useResource:tex usage:MTLResourceUsageWrite];
            for (int j=0;j<(pair==-3 ? 1 : Batch);j++)
                [e dispatchThreadgroups:MTLSizeMake(Groups,H/8,1) threadsPerThreadgroup:MTLSizeMake(8,8,1)];
            [e endEncoding];
            [cb commit];
            [cb waitUntilCompleted];
            if (cb.error) NSLog(@"%@",cb.error);
            REQUIRE(cb.status==MTLCommandBufferStatusCompleted);
            if (pair==-3) {
                [tex getBytes:pixels bytesPerRow:4*W fromRegion:MTLRegionMake2D(0,0,W,H) mipmapLevel:0];
                BOOL expected[64]={0};
                for (int i=0;i<Groups/4;i++) expected[tiles[i]]=YES;
                for (int y=0;y<H;y++) for (int x=0;x<W;x++)
                    REQUIRE(pixels[y][x]==(expected[x/32] ? 0 : 1));
                printf("verified hit=%d variant=%d\n",hit,variant);
            } else if (pair>=0) {
                double us=(cb.GPUEndTime-cb.GPUStartTime)*1e6/Batch;
                REQUIRE(us>0);
                printf("%d %d %d %.6f\n",hit,pair,variant,us);
            }
        }
    }
 }
}
