#pragma once

#include <stddef.h>

// Both sizes are page multiples. Only the first committed bytes are
// accessible. Returns NULL and sets errno on failure.
void *region_create(size_t length, size_t committed);

// Release the whole reservation after the last Metal reference is gone.
void region_destroy(void *base, size_t length);
