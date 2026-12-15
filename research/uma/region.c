#include "region.h"

#include <errno.h>
#include <sys/mman.h>
#include <unistd.h>

void *region_create(size_t length, size_t committed)
{
    const size_t page = getpagesize();
    if (!length || committed > length || length % page || committed % page) {
        errno = EINVAL;
        return NULL;
    }

    // mmap supplies a page-aligned reservation. Leave the tail at PROT_NONE.
    void *base = mmap(NULL, length, PROT_NONE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (base == MAP_FAILED)
        return NULL;
    if (committed && mprotect(base, committed, PROT_READ | PROT_WRITE) != 0) {
        int error = errno;
        munmap(base, length);
        errno = error;
        return NULL;
    }

    // Fault in private backing with a write per page. This does not pin it.
    volatile unsigned char *bytes = base;
    for (size_t i = 0; i < committed; i += page)
        bytes[i] = 0;
    return base;
}

void region_destroy(void *base, size_t length)
{
    munmap(base, length);
}
