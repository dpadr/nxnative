#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <mach/mach.h>
#include <sys/sysctl.h>
#include <sys/mman.h>
#include <unistd.h>
#include <time.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr,"failed %s line %d\n",#x,__LINE__); exit(1); } } while(0)
static const size_t M=1ul<<20, G=1ul<<30;
static uint64_t now(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }
static void sample(const char *stage,void *base,size_t len) {
    int p=0;
    size_t n=sizeof p, pg=getpagesize(), resident=0;
    CHECK(!sysctlbyname("kern.memorystatus_vm_pressure_level",&p,&n,NULL,0));
    vm_statistics64_data_t stats;
    mach_msg_type_number_t count=HOST_VM_INFO64_COUNT;
    mach_port_t host=mach_host_self();
    CHECK(host_statistics64(host,HOST_VM_INFO64,(host_info64_t)&stats,&count)==KERN_SUCCESS);
    mach_port_deallocate(mach_task_self(),host);
    char flags[4096];
    for(size_t i=0;i<len;i+=sizeof flags*pg) {
        size_t size=MIN(len-i,sizeof flags*pg);
        CHECK(!mincore((char *)base+i,size,flags));
        for(size_t j=0;j<size/pg;j++) if(flags[j]&MINCORE_INCORE) resident+=pg;
    }
    double wired=stats.wire_count*pg/(double)M;
    double anon=stats.internal_page_count*pg/(double)M;
    double compressed=stats.compressor_page_count*pg/(double)M;
    printf("%s mapped_resident_MiB=%.3f system_wired_MiB=%.1f anonymous_MiB=%.1f compressor_MiB=%.1f pressure=%d\n",
           stage,resident/(double)M,wired,anon,compressed,p);
    CHECK(p==1);
    if(!strcmp(stage,"before")) {
        size_t physical=NSProcessInfo.processInfo.physicalMemory;
        CHECK((wired+anon+compressed+2048)*M+len < physical);
    }
}
int main(void) {
 @autoreleasepool {
    setbuf(stdout,NULL);
    // Upper edge of a 6.20 GiB heap reported to two decimals, rounded up to MiB.
    size_t len=6354*M;
    id<MTLDevice> dev=MTLCreateSystemDefaultDevice();
    CHECK(dev && dev.hasUnifiedMemory && len<=dev.maxBufferLength);
    printf("device=%s length_MiB=%zu max_bytes=%lu\n",dev.name.UTF8String,len/M,(unsigned long)dev.maxBufferLength);
    NSError *err=nil;
    NSString *src=@"#include <metal_stdlib>\nusing namespace metal;\n"
        "kernel void touch(device uint *p [[buffer(0)]],constant ulong *offset [[buffer(1)]],"
        "uint i [[thread_position_in_grid]]) {p[offset[i]>>2]^=0x79ab31cdu;}";
    id<MTLLibrary> lib=[dev newLibraryWithSource:src options:nil error:&err];
    if(!lib) NSLog(@"%@",err);
    CHECK(lib);
    id<MTLComputePipelineState> state=[dev newComputePipelineStateWithFunction:[lib newFunctionWithName:@"touch"] error:&err];
    id<MTLCommandQueue> q=[dev newCommandQueue];
    id<MTLResidencySet> set=[dev newResidencySetWithDescriptor:[MTLResidencySetDescriptor new] error:&err];
    CHECK(state && q && set);
    [q addResidencySet:set];
    uint32_t *base=mmap(NULL,len,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON,-1,0);
    CHECK(base!=MAP_FAILED);
    sample("before",base,len);
    uint64_t offsets[16]={0,4};
    unsigned n=2;
    for(size_t at=G;at<len;at+=G) { offsets[n++]=at-4; offsets[n++]=at; }
    offsets[n++]=len-8; offsets[n++]=len-4;
    CHECK(n==16);
    for(unsigned i=0;i<n;i++) base[offsets[i]/4]=i+1;
    sample("touched",base,len);
    @autoreleasepool {
        id<MTLBuffer> buf=[dev newBufferWithBytesNoCopy:base length:len options:MTLResourceStorageModeShared deallocator:nil];
        CHECK(buf && buf.contents==base && buf.length==len);
        [set addAllocation:buf];
        [set commit];
        printf("set_bytes=%llu\n",(unsigned long long)set.allocatedSize);
        sample("registered",base,len);
        for(int k=0;k<126;k++) @autoreleasepool {
            if(k) usleep(20000);
            id<MTLCommandBuffer> cb=[q commandBuffer];
            id<MTLComputeCommandEncoder> e=[cb computeCommandEncoder];
            CHECK(e);
            [e setComputePipelineState:state];
            [e setBuffer:buf offset:0 atIndex:0];
            [e setBytes:offsets length:sizeof offsets atIndex:1];
            [e dispatchThreadgroups:MTLSizeMake(1,1,1) threadsPerThreadgroup:MTLSizeMake(n,1,1)];
            [e endEncoding];
            uint64_t start=now();
            [cb commit];
            [cb waitUntilCompleted];
            double ms=(now()-start)/1e6;
            if(cb.error) NSLog(@"%@",cb.error);
            CHECK(cb.status==MTLCommandBufferStatusCompleted);
            for(unsigned i=0;i<n;i++) CHECK(base[offsets[i]/4]==((i+1)^((k&1)?0:0x79ab31cdu)));
            if(k%25==0) {
                printf("dispatch=%d submit_wait_ms=%.3f\n",k,ms);
                sample("active",base,len);
            }
        }
        [set removeAllAllocations]; [set commit]; [q removeResidencySet:set];
    }
    CHECK(!munmap(base,len));
    sleep(2);
    sample("after",NULL,0);
    puts("pass 126 dispatches x 16 words");
 }
 return 0;
}
