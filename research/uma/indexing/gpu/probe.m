#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <math.h>
#define CHECK(x) do { if (!(x)) {fprintf(stderr,"failed %s line %d\n",#x,__LINE__); exit(1);} } while(0)

int main(int argc, char **argv) {
 @autoreleasepool {
    CHECK(argc==3);
    id<MTLDevice> dev=MTLCreateSystemDefaultDevice();
    CHECK(dev && dev.hasUnifiedMemory);
    id<MTLCommandQueue> queue=[dev newCommandQueue];
    CHECK(queue);
    NSError *error=nil;
    NSString *source=[NSString stringWithContentsOfFile:@"probe.metal" encoding:NSUTF8StringEncoding error:&error];
    CHECK(source);
    id<MTLLibrary> lib=[dev newLibraryWithSource:source options:nil error:&error];
    if (!lib) NSLog(@"%@",error);
    CHECK(lib);
    id<MTLComputePipelineState> arms[2];
    for (int i=0;i<2;i++) {
        id<MTLFunction> fn=[lib newFunctionWithName:i ? @"direct354" : @"b3"];
        CHECK(fn);
        arms[i]=[dev newComputePipelineStateWithFunction:fn error:&error];
        if (!arms[i]) NSLog(@"%@",error);
        CHECK(arms[i] && arms[i].maxTotalThreadsPerThreadgroup>=128);
    }
    FILE *fp=fopen(argv[1],"rb");
    CHECK(fp);
    uint32_t n;
    CHECK(fread(&n,4,1,fp)==1 && n>0 && n<=262144 && n%128==0);
    const size_t sizes[]={8192*64,n*8,n*16};
    id<MTLBuffer> bufs[3];
    for(int i=0;i<3;i++) {
        bufs[i]=[dev newBufferWithLength:sizes[i] options:MTLResourceStorageModeShared];
        CHECK(bufs[i]);
    }
    CHECK(fread(bufs[0].contents,sizes[0],1,fp)==1);
    void *truth=malloc(sizes[2]);
    CHECK(truth);
    fprintf(stderr,"T-354 synthetic GPU device=%s n=%u mode=%s\n",dev.name.UTF8String,n,argv[2]);
    int verify=strcmp(argv[2],"verify")==0;
    enum {Batch=16, Rounds=18};
    for(int scene=0;scene<3;scene++) {
        CHECK(fread(bufs[1].contents,sizes[1],1,fp)==1);
        CHECK(fread(truth,sizes[2],1,fp)==1);
        for(int r=verify ? -1 : -3;r<(verify ? 0 : Rounds);r++) {
            // All six permutations of B3, direct and repeated B3.
            static const int order[6][3]={{0,1,2},{1,2,0},{2,0,1},{2,1,0},{0,2,1},{1,0,2}};
            for(int j=0;j<(verify ? 2 : 3);j++) @autoreleasepool {
                int arm=verify ? j : order[(r+6)%6][j];
                int reps=verify ? 1 : Batch;
                if(verify) memset(bufs[2].contents,0xff,sizes[2]);
                id<MTLCommandBuffer> cb=[queue commandBuffer];
                id<MTLComputeCommandEncoder> encoder=[cb computeCommandEncoder];
                CHECK(encoder);
                [encoder setComputePipelineState:arms[arm%2]];
                for(int i=0;i<3;i++) [encoder setBuffer:bufs[i] offset:0 atIndex:i];
                for(int b=0;b<reps;b++) [encoder dispatchThreadgroups:MTLSizeMake(n/128,1,1)
                                    threadsPerThreadgroup:MTLSizeMake(128,1,1)];
                [encoder endEncoding];
                [cb commit];
                [cb waitUntilCompleted];
                if (cb.error) NSLog(@"%@",cb.error);
                CHECK(cb.status==MTLCommandBufferStatusCompleted);
                if(memcmp(truth,bufs[2].contents,sizes[2])) {
                    fprintf(stderr,"GPU oracle mismatch scene=%d arm=%d round=%d\n",scene,arm,r);
                    exit(1);
                }
                if (r>=0) {
                    double us=(cb.GPUEndTime-cb.GPUStartTime)*1e6/reps;
                    CHECK(isfinite(us) && us>0);
                    printf("%d %d %d %.7f\n",scene,r,arm,us);
                }
            }
        }
    }
    CHECK(fgetc(fp)==EOF && !ferror(fp));
    fclose(fp);
    free(truth);
    fprintf(stderr,"verified all GPU outputs against CPU oracle\n");
 }
 return 0;
}
