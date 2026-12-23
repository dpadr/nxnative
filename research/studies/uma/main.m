#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#include <mach/mach.h>
#include <sys/sysctl.h>
#include <unistd.h>
#include <sys/mman.h>

static int pressure_level(void) {
    int level;
    size_t size = sizeof level;
    return sysctlbyname("kern.memorystatus_vm_pressure_level", &level, &size, NULL, 0)
        ? -1 : level;
}

static void residency(void *base, size_t length) {
    size_t page = getpagesize(), resident = 0;
    char vec[4096];
    for (size_t offset = 0; offset < length; offset += sizeof(vec) * page) {
        size_t bytes = MIN(length - offset, sizeof(vec) * page);
        if (mincore((char *)base + offset, bytes, vec)) {
            perror("mincore");
            exit(1);
        }
        for (size_t i = 0; i < bytes / page; i++)
            resident += !!(vec[i] & MINCORE_INCORE);
    }
    printf("mapping_resident_bytes=%zu\n", resident * page);
}
#include "region.h"
#import "visibility.h"

static void sample(const char *stage) {
    vm_statistics64_data_t stats;
    mach_msg_type_number_t entries = HOST_VM_INFO64_COUNT;
    mach_port_t host = mach_host_self();
    if (host_statistics64(host, HOST_VM_INFO64, (host_info64_t)&stats, &entries) == KERN_SUCCESS)
        printf("system_pages free=%u wired=%u active=%u inactive=%u compressed=%u zero_fills=%llu\n",
               stats.free_count, stats.wire_count, stats.active_count, stats.inactive_count,
               stats.compressor_page_count, (unsigned long long)stats.zero_fill_count);
    mach_port_deallocate(mach_task_self(), host);
    mach_task_basic_info_data_t info;
    mach_msg_type_number_t count = MACH_TASK_BASIC_INFO_COUNT;
    task_vm_info_data_t vm;
    mach_msg_type_number_t n = TASK_VM_INFO_COUNT;
    if (task_info(mach_task_self(), TASK_VM_INFO, (task_info_t)&vm, &n) == KERN_SUCCESS)
        printf("footprint_bytes=%llu ", (unsigned long long)vm.phys_footprint);
    printf("stage=%s ", stage);
    if (task_info(mach_task_self(), MACH_TASK_BASIC_INFO, (task_info_t)&info, &count) == KERN_SUCCESS)
        printf("resident_bytes=%llu ", (unsigned long long)info.resident_size);
    else
        printf("resident_bytes=unknown ");
    printf("pressure_level=%d\n", pressure_level());
}

void observe_mapping(const char *stage, id<MTLBuffer> buffer, size_t reservation) {
    sample(stage);
    residency(buffer.contents, reservation);
}

static int probe(id<MTLDevice> device, char which, size_t gib) {
    const size_t mib = 1024 * 1024, page = getpagesize();
    size_t length = (which == 'A' ? 1 : 256) * mib;
    if (gib) {
        if (pressure_level() != 1) {
            fprintf(stderr, "Skipping demand test without normal memory pressure\n");
            return 1;
        }
        length = gib << 30;
    }
    size_t committed = which == 'B' || gib ? mib : length;
    size_t wrapped = which == 'S' ? committed : length;
    printf("wrap_bytes=%zu\n", wrapped);
    printf("case=%c reserve_bytes=%zu touched_bytes=%zu page_bytes=%zu\n",
           which, length, committed, page);
    if (wrapped > device.maxBufferLength) {
        fprintf(stderr, "Requested length exceeds maxBufferLength\n");
        return 1;
    }
    sample("before");
    void *base = region_create(length, committed);
    if (!base) {
        perror("region_create");
        return 1;
    }
    if (gib && mprotect(base, length, PROT_READ | PROT_WRITE)) {
        perror("mprotect");
        region_destroy(base, length);
        return 1;
    }
    sample("allocated");
    residency(base, length);
    if ((uintptr_t)base % page || length % page || committed % page) {
        fprintf(stderr, "Unaligned region\n");
        region_destroy(base, length);
        return 1;
    }
    BOOL passed = NO;
    // Drain all Metal temporaries before releasing the caller-owned mapping.
    @autoreleasepool {
        printf("aligned=yes wrapping=shared\n");
        id<MTLBuffer> buffer = [device newBufferWithBytesNoCopy:base length:wrapped
                           options:MTLResourceStorageModeShared deallocator:nil];
        if (!buffer) {
            fprintf(stderr, "Metal returned nil for no-copy buffer\n");
        } else if (buffer.contents != base || buffer.length != wrapped) {
            fprintf(stderr, "Unexpected buffer address or length\n");
        } else {
            sample("wrapped");
            residency(base, length);
            passed = check_visibility(buffer, committed, 32, length);
            // Allow cached host VM counters to refresh while the buffer is live.
            if (gib) sleep(2);
            sample("tested");
            residency(base, length);
        }
    }
    region_destroy(base, length);
    if (gib) sleep(2);
    sample("released");
    printf("case=%c result=%s\n", which, passed ? "pass" : "fail");
    return passed ? 0 : 1;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        setbuf(stdout, NULL);
        BOOL demand = argc == 3 && (!strcmp(argv[1], "D") || !strcmp(argv[1], "S")) &&
                      strlen(argv[2]) == 1 && strchr("12468", argv[2][0]);
        if (!demand && (argc != 2 || strlen(argv[1]) != 1 || !strchr("ABC", argv[1][0]))) {
            fprintf(stderr, "Usage: %s A|B|C or D|S 1|2|4|6|8\n", argv[0]);
            return 2;
        }
        NSProcessInfo *host = NSProcessInfo.processInfo;
        printf("os=%s physical_bytes=%llu\n", host.operatingSystemVersionString.UTF8String,
               host.physicalMemory);
        id<MTLDevice> device = MTLCreateSystemDefaultDevice();
        if (!device) {
            fprintf(stderr, "No default Metal device\n");
            return 1;
        }
        printf("device=%s unified=%d maxBufferLength=%lu\n", device.name.UTF8String,
               device.hasUnifiedMemory, (unsigned long)device.maxBufferLength);
        return probe(device, argv[1][0], demand ? argv[2][0] - '0' : 0);
    }
}
