#import "visibility.h"

#include <stdio.h>
#include <unistd.h>

static NSString *const source =
    @"#include <metal_stdlib>\n"
     "using namespace metal;\n"
     "kernel void visibility(device uint *words [[buffer(0)]],\n"
     "                       constant ulong *indices [[buffer(1)]],\n"
     "                       uint i [[thread_position_in_grid]]) {\n"
     "    words[indices[i]] = ~words[indices[i]];\n"
     "}\n";

BOOL check_visibility(id<MTLBuffer> buffer, size_t committed, unsigned repeats, size_t reservation) {
    const size_t page = getpagesize();
    if (!repeats || !committed || committed % page || committed > buffer.length ||
        buffer.storageMode != MTLStorageModeShared || !buffer.contents) {
        fprintf(stderr, "[RED] visibility requires shared memory, whole pages and repeats > 0\n");
        return NO;
    }

    // Word and 16-byte alignment, both sides of a page boundary, and the
    // final word. Keep indices unique even when only one page is backed.
    const size_t end = committed / sizeof(uint32_t);
    const size_t boundary = page / sizeof(uint32_t);
    uint64_t indices[] = {0, 1, 3, 4, end - 2, end - 1, boundary - 1, boundary};
    const NSUInteger count = committed > page ? 8 : 6;
    printf("visibility sync=shared+waitUntilCompleted repeats=%u byte_offsets=", repeats);
    for (NSUInteger i = 0; i < count; ++i)
        printf("%s%zu", i ? "," : "", (size_t)indices[i] * sizeof(uint32_t));
    printf("\n");

    id<MTLDevice> device = buffer.device;
    NSError *error = nil;
    id<MTLLibrary> library = [device newLibraryWithSource:source options:nil error:&error];
    id<MTLFunction> function = [library newFunctionWithName:@"visibility"];
    id<MTLComputePipelineState> pipeline = function ?
        [device newComputePipelineStateWithFunction:function error:&error] : nil;
    id<MTLCommandQueue> queue = [device newCommandQueue];
    if (!pipeline || !queue) {
        fprintf(stderr, "[RED] visibility setup failed: %s\n",
                error.localizedDescription.UTF8String ?: "missing pipeline or queue");
        return NO;
    }

    uint32_t *words = buffer.contents;
    for (unsigned round = 0; round < repeats; ++round) @autoreleasepool {
        uint32_t seed = 0x31415926u + round * 0x9e3779b9u;
        for (NSUInteger i = 0; i < count; ++i)
            words[indices[i]] = seed + (uint32_t)i;

        id<MTLCommandBuffer> command = [queue commandBuffer];
        id<MTLComputeCommandEncoder> encoder = [command computeCommandEncoder];
        if (!encoder) {
            fprintf(stderr, "[RED] visibility encoding failed round=%u\n", round);
            return NO;
        }
        [encoder setComputePipelineState:pipeline];
        [encoder setBuffer:buffer offset:0 atIndex:0];
        [encoder setBytes:indices length:count * sizeof(*indices) atIndex:1];
        MTLSize grid = MTLSizeMake(count, 1, 1);
        [encoder dispatchThreads:grid threadsPerThreadgroup:grid];
        [encoder endEncoding];
        if (!round) observe_mapping("encoded", buffer, reservation);
        [command commit];
        [command waitUntilCompleted];
        if (!round) observe_mapping("first_completion", buffer, reservation);
        if (command.status != MTLCommandBufferStatusCompleted) {
            fprintf(stderr, "[RED] visibility command failed round=%u: %s\n", round,
                    command.error.localizedDescription.UTF8String ?: "unknown error");
            return NO;
        }
        for (NSUInteger i = 0; i < count; ++i) {
            uint32_t expected = ~(seed + (uint32_t)i);
            uint32_t actual = words[indices[i]];
            if (actual != expected) {
                fprintf(stderr, "[RED] visibility round=%u byte_offset=%zu expected=%08x actual=%08x\n",
                        round, (size_t)indices[i] * sizeof(*words), expected, actual);
                return NO;
            }
        }
    }
    printf("visibility=pass\n");
    return YES;
}
