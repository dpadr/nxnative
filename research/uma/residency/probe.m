#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <mach/mach.h>
#include <sys/mman.h>
#include <sys/sysctl.h>
#include <unistd.h>
#include <time.h>

#define CHECK(x) do { if (!(x)) { fprintf(stderr,"failed %s line %d\n",#x,__LINE__); exit(1); } } while(0)
enum { N=32, Active=4, Span=16<<20, Total=N*Span, Words=Span/4 };
static int pressure(void) {
    int p=0;
    size_t n=sizeof p;
    CHECK(!sysctlbyname("kern.memorystatus_vm_pressure_level",&p,&n,NULL,0));
    return p;
}
static uint64_t now(void) { return clock_gettime_nsec_np(CLOCK_UPTIME_RAW); }

static uint64_t (^pulse)(void);
static void wires(const char *mode, int step, const char *phase) {
    // Space samples to allow host VM statistics to refresh.
    if (!getenv("WIRE") || !(step==-1 || step==0 || step==8 || step==10)) return;
    if (!strcmp(phase,"initial") || !strcmp(phase,"commit")) return;
    int count=getenv("ACTIVE_WIRE") ? 5 : getenv("LONG_WIRE") ? 9 : 3;
    for(int i=0;i<count;i++) {
        if(getenv("ACTIVE_WIRE") && pulse) {
            for(int j=0;j<25;j++) {
                usleep(20000);
                pulse();
            }
        } else usleep(500000);
        vm_statistics64_data_t stats;
        mach_msg_type_number_t entries=HOST_VM_INFO64_COUNT;
        mach_port_t host=mach_host_self();
        CHECK(host_statistics64(host,HOST_VM_INFO64,(host_info64_t)&stats,&entries)==KERN_SUCCESS);
        mach_port_deallocate(mach_task_self(),host);
        printf("# wired %s %d %u %u\n",mode,step,stats.wire_count,stats.compressor_page_count);
    }
}
static void sample(const char *mode,int step,const char *phase,uint32_t *base,
                   id<MTLResidencySet> set,uint64_t ns) {
    wires(mode,step,phase);
    size_t page=getpagesize(), resident=0;
    char flags[4096];
    for (size_t i=0;i<Total;i+=page*sizeof flags) {
        size_t length=MIN(Total-i,page*sizeof flags);
        CHECK(!mincore((char *)base+i,length,flags));
        for (size_t j=0;j<length/page;j++)
            if (flags[j]&MINCORE_INCORE) resident+=page;
    }
    task_vm_info_data_t vm;
    mach_msg_type_number_t count=TASK_VM_INFO_COUNT;
    CHECK(task_info(mach_task_self(),TASK_VM_INFO,(task_info_t)&vm,&count)==KERN_SUCCESS);
    int p=pressure();
    printf("%s %d %s %zu %llu %llu %llu %d\n",mode,step,phase,resident,
           (unsigned long long)vm.phys_footprint,(unsigned long long)set.allocatedSize,
           (unsigned long long)ns,p);
    CHECK(p==1);
}
static NSString *source =
@"#include <metal_stdlib>\n"
"using namespace metal;\n"
"kernel void touch(device const ulong *ptr [[buffer(0)]], device uint *out [[buffer(1)]], "
"uint t [[thread_position_in_grid]]) {"
" device uint *p=reinterpret_cast<device uint *>(ptr[t/2]);"
" uint i=(t%2)*4194303u; uint v=p[i]; out[t]=v; p[i]=v+17u; }";

int main(int argc,char **argv) {
 @autoreleasepool {
    CHECK(argc==2);
    const char *mode=argv[1];
    BOOL release=!strcmp(mode,"release");
    BOOL whole=!strcmp(mode,"whole"), all=!strcmp(mode,"all"), grow=!strcmp(mode,"grow");
    CHECK(whole || all || grow || release || !strcmp(mode,"rotate"));
    CHECK(pressure()==1);
    id<MTLDevice> dev=MTLCreateSystemDefaultDevice();
    CHECK(dev && dev.hasUnifiedMemory && dev.maxBufferLength>=Total);
    id<MTLCommandQueue> queue=[dev newCommandQueue];
    NSError *err=nil;
    id<MTLLibrary> lib=[dev newLibraryWithSource:source options:nil error:&err];
    if(!lib) NSLog(@"%@",err);
    CHECK(lib);
    id<MTLComputePipelineState> pso=[dev newComputePipelineStateWithFunction:
        [lib newFunctionWithName:@"touch"] error:&err];
    id<MTLResidencySet> set=[dev newResidencySetWithDescriptor:[MTLResidencySetDescriptor new] error:&err];
    CHECK(set && pso && queue);
    [queue addResidencySet:set];
    id<MTLBuffer> pointers=[dev newBufferWithLength:Active*8 options:MTLResourceStorageModeShared];
    id<MTLBuffer> results=[dev newBufferWithLength:Active*8 options:MTLResourceStorageModeShared];
    CHECK(pointers && results);
    uint32_t *base=mmap(NULL,Total,PROT_READ|PROT_WRITE,MAP_PRIVATE|MAP_ANON,-1,0);
    CHECK(base!=MAP_FAILED);
    printf("# %s %s page=%d\n",dev.name.UTF8String,mode,getpagesize());
    uint32_t expected[N][2];
    for(int k=0;k<N;k++) for(int j=0;j<2;j++)
        base[k*Words+j*(Words-1)]=expected[k][j]=1234+k*2+j;
    sample(mode,-1,"initial",base,set,0);
    id<MTLBuffer> buf[N];
    int size=whole ? Total : Span;
    for(int k=0;k<Total/size;k++) {
        if(release && k%8) continue;
        buf[k]=[dev newBufferWithBytesNoCopy:base+k*(size/4) length:size
                        options:MTLResourceStorageModeShared deallocator:nil];
        CHECK(buf[k] && buf[k].contents==base+k*(size/4));
    }
    sample(mode,-1,"wrapped",base,set,0);
    // Two identical windows, then seven disjoint windows and a revisit.
    int windows[]={0,0,1,2,3,4,5,6,7,0};
    for(int step=0;step<10;step++) @autoreleasepool {
        int w=windows[step];
        uint64_t start=now();
        if(step==0 && (whole || all)) {
            for(int k=0;k<Total/size;k++) [set addAllocation:buf[k]];
        } else if(!whole && !all && (step==0 || w!=windows[step-1])) {
            for(int i=0;i<Active;i++) {
                if(step && !grow) [set removeAllocation:buf[windows[step-1]+i*8]];
                if(release && step) {
                    buf[windows[step-1]+i*8]=nil;
                    int k=w+i*8;
                    buf[k]=[dev newBufferWithBytesNoCopy:base+k*Words length:Span
                                options:MTLResourceStorageModeShared deallocator:nil];
                    CHECK(buf[k] && buf[k].contents==base+k*Words);
                }
                if(!grow || step<9) [set addAllocation:buf[w+i*8]];
            }
        }
        [set commit];
        uint64_t elapsed=now()-start;
        sample(mode,step,"commit",base,set,elapsed);
        for(int i=0;i<Active;i++) {
            int k=w+i*8;
            ((uint64_t *)pointers.contents)[i]=whole ? buf[0].gpuAddress+(uint64_t)k*Span : buf[k].gpuAddress;
        }
        uint32_t (*oracle)[2]=expected;
        pulse=^uint64_t(void) { @autoreleasepool {
            memset(results.contents,0xff,Active*8);
            id<MTLCommandBuffer> cb=[queue commandBuffer];
            id<MTLComputeCommandEncoder> e=[cb computeCommandEncoder];
            CHECK(e);
            [e setComputePipelineState:pso];
            [e setBuffer:pointers offset:0 atIndex:0];
            [e setBuffer:results offset:0 atIndex:1];
            [e dispatchThreadgroups:MTLSizeMake(1,1,1) threadsPerThreadgroup:MTLSizeMake(Active*2,1,1)];
            [e endEncoding];
            uint64_t start=now();
            [cb commit];
            [cb waitUntilCompleted];
            uint64_t duration=now()-start;
            if(cb.error) NSLog(@"%@",cb.error);
            CHECK(cb.status==MTLCommandBufferStatusCompleted);
            for(int i=0;i<Active;i++) for(int j=0;j<2;j++) {
                int k=w+i*8;
                CHECK(((uint32_t *)results.contents)[2*i+j]==oracle[k][j]);
                oracle[k][j]+=17;
                CHECK(base[k*Words+j*(Words-1)]==oracle[k][j]);
            }
            return duration;
        }};
        elapsed=pulse();
        sample(mode,step,"done",base,set,elapsed);
        pulse=nil;
    }
    [set removeAllAllocations];
    [set commit];
    [queue removeResidencySet:set];
    for(int k=0;k<Total/size;k++) buf[k]=nil;
    sample(mode,10,"removed",base,set,0);
    for(int k=0;k<N;k++) for(int j=0;j<2;j++)
        CHECK(base[k*Words+j*(Words-1)]==expected[k][j]);
    // Caller-owned anonymous mapping survives all wrappers until process exit.
    printf("# pass %s\n",mode);
 }
 return 0;
}
