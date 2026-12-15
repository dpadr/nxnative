#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <unistd.h>
#include <fcntl.h>
#include <assert.h>
enum {N=32*1024*1024};
static void sample(int fd,void *p,const char *phase){
    int pg=getpagesize(),res=0,mod=0;
    char v[N/pg];
    assert(!mincore(p,N,v));
    for(int i=0;i<N/pg;i++){
        res+=!!(v[i]&MINCORE_INCORE);
        mod+=!!(v[i]&MINCORE_MODIFIED);
    }
    struct stat s;assert(!fstat(fd,&s));
    printf("%s resident=%d modified=%d disk_KiB=%lld\n",phase,res,mod,(long long)s.st_blocks/2);
}
int main(void){@autoreleasepool{
    id<MTLDevice> dev=MTLCreateSystemDefaultDevice();
    assert(dev.hasUnifiedMemory);
    printf("%s page=%d pages=%d\n",dev.name.UTF8String,getpagesize(),N/getpagesize());
    for(int rep=0;rep<2;rep++) for(int mode=0;mode<5;mode++) @autoreleasepool{
        char path[]="/private/tmp/t349wire.XXXXXX";
        int fd=mkstemp(path);assert(fd>=0 && !unlink(path) && !ftruncate(fd,N));
        void *p=mmap(NULL,N,PROT_READ|PROT_WRITE,MAP_SHARED,fd,0);assert(p!=MAP_FAILED);
        printf("trial=%d mode=%s\n",rep,(const char*[]){"cpu_read","cpu_zero","set_only","read4","set_only_wc"}[mode]);
        sample(fd,p,"fresh");
        if(mode<2){
            volatile unsigned char *b=p;
            for(int i=0;i<N;i+=getpagesize()){if(mode)b[i]=0;else assert(!b[i]);}
        }else @autoreleasepool{
            id<MTLCommandQueue> q=[dev newCommandQueue];
            id<MTLBuffer> src=[dev newBufferWithBytesNoCopy:p length:N options:mode==4?MTLResourceCPUCacheModeWriteCombined:MTLResourceStorageModeShared deallocator:nil];
            assert(src && src.contents==p);
            sample(fd,p,"wrap");
            id<MTLResidencySet> set=[dev newResidencySetWithDescriptor:[MTLResidencySetDescriptor new] error:NULL];
            assert(set);[q addResidencySet:set];[set addAllocation:src];[set commit];
            sample(fd,p,"commit");
            id<MTLBuffer> dst=[dev newBufferWithLength:4 options:MTLResourceStorageModeShared];
            *(uint32_t*)dst.contents=1;
            id<MTLCommandBuffer> cb=[q commandBuffer];
            id<MTLBlitCommandEncoder> enc=[cb blitCommandEncoder];
            if(mode==3)[enc copyFromBuffer:src sourceOffset:0 toBuffer:dst destinationOffset:0 size:4];
            else [enc fillBuffer:dst range:NSMakeRange(0,4) value:0];
            [enc endEncoding];[cb commit];[cb waitUntilCompleted];
            assert(cb.status==MTLCommandBufferStatusCompleted && !*(uint32_t*)dst.contents);
            sample(fd,p,"gpu_done");
            [set removeAllAllocations];[set commit];[q removeResidencySet:set];
        }
        sample(fd,p,"end");
        assert(!munmap(p,N));close(fd);
    }
}}
