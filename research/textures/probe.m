#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define CHECK(x) do {if(!(x)){fprintf(stderr,"failed line %d: %s\n",__LINE__,#x);exit(1);}}while(0)
static void finish(id<MTLCommandBuffer> c){
    [c commit]; [c waitUntilCompleted];
    if(c.error) NSLog(@"%@",c.error);
    CHECK(c.status==MTLCommandBufferStatusCompleted);
}
int main(void){ @autoreleasepool {
    id<MTLDevice> dev=MTLCreateSystemDefaultDevice(); CHECK(dev && dev.hasUnifiedMemory);
    id<MTLCommandQueue> q=[dev newCommandQueue]; CHECK(q);
    NSError *err=nil;
    NSString *src=@"#include <metal_stdlib>\nusing namespace metal;\nkernel void test(texture2d<float,access::read> t [[texture(0)]],device uint *out [[buffer(0)]],uint2 p [[thread_position_in_grid]]){float4 v=t.read(p);out[p.y*t.get_width()+p.x]=as_type<uint>(v.x+2.0f*v.y+4.0f*v.z+8.0f*v.w);}";
    id<MTLLibrary> lib=[dev newLibraryWithSource:src options:nil error:&err];
    if(!lib) NSLog(@"%@",err); CHECK(lib);
    id<MTLComputePipelineState> ps=[dev newComputePipelineStateWithFunction:[lib newFunctionWithName:@"test"] error:&err];
    CHECK(ps);
    printf("device %s\n",dev.name.UTF8String);
    int widths[]={480,640,1440}, heights[]={270,360,810};
    for(int fmt=0;fmt<2;fmt++)for(int i=0;i<3;i++) @autoreleasepool {
        NSUInteger w=widths[i],h=heights[i];
        MTLPixelFormat f=fmt?MTLPixelFormatRG11B10Float:MTLPixelFormatRGBA8Unorm;
        NSUInteger al=[dev minimumLinearTextureAlignmentForPixelFormat:f];
        if(!al){printf("unsupported %lu\n",(unsigned long)f);continue;}
        al=MAX(al,256); NSUInteger pitch=(w*4+al-1)/al*al;
        id<MTLBuffer> b=[dev newBufferWithLength:pitch*h options:MTLResourceStorageModeShared];
        CHECK(b);
        MTLTextureDescriptor *d=[MTLTextureDescriptor texture2DDescriptorWithPixelFormat:f width:w height:h mipmapped:NO];
        d.usage=MTLTextureUsageShaderRead|MTLTextureUsageRenderTarget;
        d.storageMode=MTLStorageModeShared;
        id<MTLTexture> t[2];
        t[1]=[b newTextureWithDescriptor:d offset:0 bytesPerRow:pitch];
        if(!t[1]){printf("unsupported %lu %lu\n",(unsigned long)f,(unsigned long)w);continue;}
        CHECK(t[1].buffer==b);
        d.storageMode=MTLStorageModePrivate;
        t[0]=[dev newTextureWithDescriptor:d]; CHECK(t[0]);
        id<MTLBuffer> out=[dev newBufferWithLength:w*h*4 options:MTLResourceStorageModeShared]; CHECK(out);
        uint32_t *expected=malloc(w*h*4); CHECK(expected);
        for(int variant=0;variant<2;variant++){
            for(int y=0;y<h;y++)for(int x=0;x<w;x++){
                int red=(x^y^variant)&1;
                ((uint32_t*)b.contents)[y*pitch/4+x]=red?(fmt?0x3c0:255):0;
                float value=red+(fmt?8:0);
                memcpy(expected+y*w+x,&value,4);
            }
            id<MTLCommandBuffer> c=[q commandBuffer];
            id<MTLBlitCommandEncoder> bl=[c blitCommandEncoder];
            [bl copyFromBuffer:b sourceOffset:0 sourceBytesPerRow:pitch sourceBytesPerImage:0 sourceSize:MTLSizeMake(w,h,1) toTexture:t[0] destinationSlice:0 destinationLevel:0 destinationOrigin:MTLOriginMake(0,0,0)];
            [bl endEncoding];finish(c);
            for(int r=-1;r<(variant?12:0);r++)for(int j=0;j<3;j++) @autoreleasepool {
                int arm=(j+r+3)%3;
                memset(out.contents,0xff,w*h*4);
                c=[q commandBuffer];
                id<MTLComputeCommandEncoder> en=[c computeCommandEncoder];
                [en setComputePipelineState:ps];[en setTexture:t[arm%2] atIndex:0];[en setBuffer:out offset:0 atIndex:0];
                for(int rep=0;rep<8;rep++)[en dispatchThreads:MTLSizeMake(w,h,1) threadsPerThreadgroup:MTLSizeMake(16,8,1)];
                [en endEncoding];finish(c);
                CHECK(!memcmp(out.contents,expected,w*h*4));
                if(r>=0)printf("time %lu %lu %d %d %.6f\n",(unsigned long)f,(unsigned long)w,r,arm,(c.GPUEndTime-c.GPUStartTime)*125000.);
            }
        }
        free(expected);
        MTLRenderPassDescriptor *rp=[MTLRenderPassDescriptor renderPassDescriptor];
        rp.colorAttachments[0].texture=t[1];rp.colorAttachments[0].loadAction=MTLLoadActionClear;
        rp.colorAttachments[0].storeAction=MTLStoreActionStore;rp.colorAttachments[0].clearColor=MTLClearColorMake(1,0,0,0);
        id<MTLCommandBuffer> c=[q commandBuffer];id<MTLRenderCommandEncoder> re=[c renderCommandEncoderWithDescriptor:rp];CHECK(re);[re endEncoding];finish(c);
        for(int y=0;y<h;y++)for(int x=0;x<w;x++)CHECK(((uint32_t*)b.contents)[y*pitch/4+x]==(fmt?0x3c0:255));
        printf("verified %lu %lu %lu %lu %lu %lu\n",(unsigned long)f,(unsigned long)w,(unsigned long)h,(unsigned long)pitch,(unsigned long)b.allocatedSize,(unsigned long)t[0].allocatedSize);
    }
}return 0;}
