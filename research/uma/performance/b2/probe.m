#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
static id<MTLDevice> dev;
static id<MTLBuffer> readbuf(NSString *file) {
    NSData *d=[NSData dataWithContentsOfFile:file];
    if (!d.length) abort();
    return [dev newBufferWithBytes:d.bytes length:d.length options:MTLResourceStorageModeShared];
}
int main(void) { @autoreleasepool {
    dev=MTLCreateSystemDefaultDevice();
    NSError *err=nil;
    id<MTLLibrary> lib=[dev newLibraryWithSource:[NSString stringWithContentsOfFile:@"probe.metal" encoding:NSUTF8StringEncoding error:nil] options:nil error:&err];
    if(!lib){NSLog(@"%@",err);return 1;}
    id<MTLCommandQueue> q=[dev newCommandQueue];
    id<MTLComputePipelineState> ps[2];
    for(int a=0;a<2;a++){
        ps[a]=[dev newComputePipelineStateWithFunction:[lib newFunctionWithName:a?@"pages":@"stock"] error:&err];
        if(!ps[a]){NSLog(@"%@",err);return 2;}
    }
    id<MTLBuffer> map=readbuf(@"table"),pages=readbuf(@"pages"),heap=readbuf(@"heap");
    for(NSString *file in @[@"edges",@"stream"]){
        id<MTLBuffer> input=readbuf(file),ref=readbuf([file stringByAppendingString:@".ref"]);
        NSUInteger n=input.length/8;
        id<MTLBuffer> out=[dev newBufferWithLength:n*4 options:MTLResourceStorageModeShared];
        BOOL timed=[file isEqualToString:@"stream"];
        int reps=timed?MIN(128,MAX(1,2097152/n)):1;
        for(int j=0;j<(timed?44:2);j++) @autoreleasepool {
            int a=(j^(j>>1))&1;
            memset(out.contents,255,n*4);
            id<MTLCommandBuffer> cb=[q commandBuffer];
            id<MTLComputeCommandEncoder> e=[cb computeCommandEncoder];
            [e setComputePipelineState:ps[a]];
            [e setBuffer:map offset:0 atIndex:0];
            [e setBuffer:input offset:0 atIndex:1];
            [e setBuffer:pages offset:0 atIndex:2];
            [e setBuffer:heap offset:0 atIndex:3];
            [e setBuffer:out offset:0 atIndex:4];
            for(int k=0;k<reps;k++) [e dispatchThreads:MTLSizeMake(n,1,1) threadsPerThreadgroup:MTLSizeMake(128,1,1)];
            [e endEncoding]; [cb commit]; [cb waitUntilCompleted];
            if(cb.error || ref.length!=4*n || memcmp(out.contents,ref.contents,4*n)){
                NSLog(@"mismatch %@ arm %d %@",file,a,cb.error); return 3;
            }
            if(timed && j>=4) printf("%d %.4f\n",a,(cb.GPUEndTime-cb.GPUStartTime)*1e9/(n*reps));
        }
        printf("validated %s %lu\n",file.UTF8String,(unsigned long)n);
    }
} return 0; }
