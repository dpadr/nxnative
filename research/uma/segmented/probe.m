#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <sys/mman.h>
#include <stdint.h>
#include <math.h>
#define REQUIRE(x) do { if (!(x)) {fprintf(stderr,"failed %s at %d\n",#x,__LINE__); exit(1);} } while(0)
enum { Segment=16<<20, Total=8*Segment, Row=65536, N=65536, Batch=128 };
static uint32_t mix(uint32_t v) {
    v ^= v>>16; v *= 0x7feb352du; v ^= v>>15; v *= 0x846ca68bu;
    return v ^ (v>>16);
}
int main(void) {
 @autoreleasepool {
    id<MTLDevice> dev=MTLCreateSystemDefaultDevice();
    REQUIRE(dev && dev.hasUnifiedMemory);
    NSError *err=nil;
    NSString *src=[NSString stringWithContentsOfFile:@"probe.metal" encoding:NSUTF8StringEncoding error:&err];
    REQUIRE(src);
    id<MTLLibrary> lib=[dev newLibraryWithSource:src options:nil error:&err];
    if (!lib) NSLog(@"%@",err);
    REQUIRE(lib);
    id<MTLComputePipelineState> pso=[dev newComputePipelineStateWithFunction:[lib newFunctionWithName:@"gather"] error:&err];
    id<MTLCommandQueue> queue=[dev newCommandQueue];
    REQUIRE(queue && pso && pso.maxTotalThreadsPerThreadgroup>=128);
    printf("# %s N=%d batch=%d\n",dev.name.UTF8String,N,Batch);
    uint32_t *data=mmap(NULL,Total,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON,-1,0);
    REQUIRE(data!=MAP_FAILED);
    for(unsigned i=0;i<Total/4;i++) data[i]=mix(i);
    id<MTLBuffer> buf[2][8], table[2];
    for(int arm=0;arm<2;arm++) {
        int size=arm ? Segment : Total;
        table[arm]=[dev newBufferWithLength:Total/Row*8 options:MTLResourceStorageModeShared];
        REQUIRE(table[arm]);
        uint64_t *rows=table[arm].contents;
        for(int j=0;j<Total/size;j++) {
            int k=arm ? ((5*j+3)%8) : 0;
            buf[arm][k]=[dev newBufferWithBytesNoCopy:data+k*(size/4) length:size options:MTLResourceStorageModeShared deallocator:nil];
            REQUIRE(buf[arm][k] && buf[arm][k].gpuAddress);
            for(int off=0;off<size;off+=Row)
                rows[(k*size+off)/Row]=buf[arm][k].gpuAddress+off;
        }
    }
    int breaks=0;
    for(int k=1;k<8;k++) breaks+=buf[1][k].gpuAddress!=buf[1][k-1].gpuAddress+Segment;
    printf("# segmented GPU address discontinuities %d/7\n",breaks);
    id<MTLBuffer> input=[dev newBufferWithLength:N*4 options:MTLResourceStorageModeShared];
    id<MTLBuffer> output=[dev newBufferWithLength:N*16 options:MTLResourceStorageModeShared];
    uint32_t *ref=malloc(N*16);
    REQUIRE(input && output && ref);
    const int order[6][3]={{0,1,2},{1,2,0},{2,0,1},{2,1,0},{0,2,1},{1,0,2}};
    for(int scene=0;scene<3;scene++) {
        for(unsigned t=0;t<N;t++) {
            unsigned part=scene==0 ? 0 : scene==1 ? t%8 : mix(t)%8;
            unsigned index=scene==2 ? mix(t+N)%4096 : (t/8)%4096;
            unsigned s=part*Segment+2080+64*index;
            ((uint32_t *)input.contents)[t]=s;
            unsigned v=data[s/4+12], d=data[part*Segment/4+8+(v&65535)];
            for(int l=0;l<4;l++) {
                uint32_t x=(l&1)?d:v;
                for(int g=2;g>=0;g--) x=x*33u+data[s/4+4*g+l];
                ref[t*4+l]=x;
            }
        }
        for(int r=-3;r<18;r++) for(int j=0;j<3;j++) @autoreleasepool {
            int label=order[(r+6)%6][j], a=label%2;
            memset(output.contents,0xff,N*16);
            id<MTLCommandBuffer> cb=[queue commandBuffer];
            id<MTLComputeCommandEncoder> enc=[cb computeCommandEncoder];
            [enc setComputePipelineState:pso];
            [enc setBuffer:table[a] offset:0 atIndex:0];
            [enc setBuffer:input offset:0 atIndex:1];
            [enc setBuffer:output offset:0 atIndex:2];
            for(int k=0;k<(a ? (scene ? 8 : 1) : 1);k++)
                [enc useResource:buf[a][k] usage:MTLResourceUsageRead];
            for(int b=0;b<Batch;b++) [enc dispatchThreadgroups:MTLSizeMake(N/128,1,1)
                                       threadsPerThreadgroup:MTLSizeMake(128,1,1)];
            [enc endEncoding];
            [cb commit];
            [cb waitUntilCompleted];
            if(cb.error) NSLog(@"%@",cb.error);
            REQUIRE(cb.status==MTLCommandBufferStatusCompleted);
            REQUIRE(!memcmp(ref,output.contents,N*16));
            double us=(cb.GPUEndTime-cb.GPUStartTime)*1e6/Batch;
            REQUIRE(isfinite(us) && us>0);
            if(r>=0) printf("%d %d %d %.6f\n",scene,r,label,us);
        }
    }
    free(ref);
    // Both sets of wrappers share the mapping until process exit.
 }
 return 0;
}
