#pragma once

#import <Metal/Metal.h>

// Overwrites selected words in the shared buffer's committed prefix.
BOOL check_visibility(id<MTLBuffer> buffer, size_t committed, unsigned repeats, size_t reservation);

void observe_mapping(const char *stage, id<MTLBuffer> buffer, size_t reservation);
