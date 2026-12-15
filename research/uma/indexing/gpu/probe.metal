#include <metal_stdlib>
using namespace metal;

// Synthetic row selection only. Translate to a number, never dereference it.
struct Row { ulong lo, hi, delta; uint hint, span; };
struct Side { uint tag, index; ulong lo, hi, delta; };
struct Table { Row rows[8192]; Side side[8192]; };

__attribute__((noinline)) static uint exact(device const Table *map, ulong addr) {
    uint low=0, high=8192;
    while (high-low>1) {
        uint mid=(high+low)>>1;
        if (map->rows[mid].lo<=addr) low=mid;
        else high=mid;
    }
    return addr<map->rows[low].hi ? low : 0u;
}

static inline uint4 result(uint index, ulong addr, ulong hi, ulong delta) {
    ulong translated = addr + delta;
    return uint4(index,uint(translated),uint(translated>>32),uint(hi-addr));
}
static inline uint4 canonical(device const Table *map, uint index, ulong addr) {
    Row row=map->rows[index];
    if (!index || addr<row.lo || addr>=row.hi) return uint4(0u);
    return result(index,addr,row.hi,row.delta);
}

kernel void b3(device const Table *map [[buffer(0)]], device const ulong *src [[buffer(1)]],
               device uint4 *out [[buffer(2)]], uint tid [[thread_position_in_grid]]) {
    ulong a=src[tid];
    uint tag=uint(a>>21);
    uint hint=map->rows[tag&8191u].hint;
    uint idx=hint&8191u;
    if (!(idx && (hint>>13)==tag && (a>>40)==0)) idx=exact(map,a);
    out[tid]=canonical(map,idx,a);
}

kernel void direct354(device const Table *map [[buffer(0)]], device const ulong *src [[buffer(1)]],
                      device uint4 *out [[buffer(2)]], uint tid [[thread_position_in_grid]]) {
    ulong a=src[tid];
    uint tag=uint(a>>21);
    Side s=map->side[tag&8191u];
    if (s.index && s.tag==tag && (a>>40)==0 && a>=s.lo && a<s.hi)
        out[tid]=result(s.index,a,s.hi,s.delta);
    else
        out[tid]=canonical(map,exact(map,a),a);
}
