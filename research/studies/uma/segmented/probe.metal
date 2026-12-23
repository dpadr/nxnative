#include <metal_stdlib>
using namespace metal;
struct Entry { uint tag; ulong gpu; };
inline device const uint *resolve(device const ulong *rows, uint addr,
                                  thread Entry &first, thread Entry &second) {
    uint tag = addr >> 16;
    ulong base;
    if (first.tag == tag) base = first.gpu;
    else if (second.tag == tag) base = second.gpu;
    else {
        base = rows[tag];
        second = first;
        first = Entry{tag,base};
    }
    return reinterpret_cast<device const uint *>(base + (addr & 65535u));
}

kernel void gather(device const ulong *rows [[buffer(0)]],
                   device const uint *starts [[buffer(1)]],
                   device uint4 *out [[buffer(2)]],
                   uint t [[thread_position_in_grid]]) {
    Entry first = {~0u,0}, second = first;
    uint s = starts[t];
    uint v = *resolve(rows,s+48,first,second);
    uint d = *resolve(rows,(s & 0xff000000u)+32+4*(v&65535u),first,second);
    uint4 sum = uint4(v,d,v,d);
    for (int i=2;i>=0;--i) {
        device const uint *p = resolve(rows,s+16*i,first,second);
        sum = sum * 33u + *reinterpret_cast<device const uint4 *>(p);
    }
    out[t] = sum;
}
