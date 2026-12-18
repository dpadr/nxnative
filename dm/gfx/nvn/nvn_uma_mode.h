// Production Phase 1 GPU UMA (T-349): pure-C helpers for DM_NVN_UMA_MODE selection,
// Mode 1 (single already-resident hot pool) descriptor, and Mode 2 (2-level 4 KiB page table:
// L1 1 MiB directory -> L2 4 KiB leaf {delta, hi}) construction.
#pragma once
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "dmsh_abi.h"

enum {
    NVN_UMA_CFG_OFF  = 0,   // default: Mode 0 (stock gmem_map fallback)
    NVN_UMA_CFG_M1   = 1,   // Mode 1: 1-entry va + delta over a single hot pool
    NVN_UMA_CFG_M2   = 2,   // Mode 2: 2-level 4 KiB page table (L1 1 MiB -> L2 4 KiB) over per-pool MTLBuffers
    NVN_UMA_CFG_AUTO = 3,   // auto: Mode 2 (2-level 4 KiB) -> Mode 1 (n == 1 only) -> Mode 0
};

#define NVN_UMA_PAGE_BYTES      (1ull << DMSH_UMA_L2_SHIFT)    // 4 KiB NVN pool granularity
#define NVN_UMA_L1_BYTES        (1ull << DMSH_UMA_L1_SHIFT)    // 1 MiB per L1 directory slot
#define NVN_UMA_L2_ENTRIES      (1u << (DMSH_UMA_L1_SHIFT - DMSH_UMA_L2_SHIFT))   // 256 leaves per L2 block (4 KiB)
#define NVN_UMA_MAX_L1_CELLS    1048576u  // 4 MiB max L1 covering the entire 40-bit 1 TiB Switch GPU VA space
#define NVN_UMA_MAX_L2_BLOCKS   16384u    // 64 MiB max L2 covering up to 16 GiB of active 1 MiB blocks
#define NVN_UMA_HI_BITS         48u       // Switch GPU VAs are 40-bit (< 1 << 48); top 16 bits of leaf.y carry gmem_map index k
#define NVN_UMA_HI_MASK         ((1ull << NVN_UMA_HI_BITS) - 1ull)
#define NVN_UMA_LEAF_HI(y)      ((y) & NVN_UMA_HI_MASK)
#define NVN_UMA_LEAF_IDX(y)     ((uint32_t)((y) >> NVN_UMA_HI_BITS))
#define NVN_UMA_PACK_LEAF_Y(hi, k) (((hi) & NVN_UMA_HI_MASK) | ((uint64_t)((k) & 0xFFFFu) << NVN_UMA_HI_BITS))

typedef struct {
    uint64_t lo;                    // guest VA start (4 KiB-aligned for Mode 2)
    uint64_t hi;                    // guest VA end, exclusive (4 KiB-aligned for Mode 2; < 1 << 48)
    uint64_t delta;                 // pool_gpu - pool_va
    uint32_t map_idx;               // exact gmem_map entry index k (1..DMSH_GMEM_MAP_ENTRIES-1) for gmem_log
} nvn_uma_range_t;

typedef struct {
    uint64_t delta;                 // pool_gpu - pool_va
    uint64_t hi;                    // bits [47:0]: pool guest VA end (exclusive, 0 = unmapped); bits [63:48]: gmem_map index k
} nvn_uma_leaf_t;

typedef struct {
    uint64_t m1_delta;              // hdr[0]
    uint64_t m1_lo;                 // hdr[1]
    uint64_t m1_hi;                 // hdr[2]
    uint64_t zero_bank;             // hdr[3]: GPU address of DMSH_UMA_ZERO_BYTES (16 KiB) zero buffer
    uint64_t l1_base;               // hdr[4]: 1 MiB-aligned base VA
    uint64_t l1_ptr;                // hdr[5]: GPU address of uint32_t l1[l1_ncells]
    uint64_t l1_span;               // hdr[6]: uint64_t(l1_ncells) << 20 (bytes covered by L1)
    uint64_t l2_ptr;                // hdr[7]: GPU address of nvn_uma_leaf_t[(1 + l2_blocks) * 256]
} nvn_uma_hdr_t;

typedef struct {
    uint64_t l1_base;               // 1 MiB-aligned base VA
    uint32_t l1_ncells;             // number of 1 MiB L1 directory entries
    uint32_t l2_blocks;             // number of populated 4 KiB L2 blocks (excluding zero block 0)
    size_t   l2_off;                // 16-byte aligned byte offset of L2 in the single MTLBuffer
    size_t   total_bytes;           // total buffer bytes: l2_off + (1 + l2_blocks) * 256 * 16
    const char *fail_reason;        // non-NULL diagnostic reason when nvn_uma_build_mode2_plan returns 0
    uint64_t fail_lo;               // offending range lo (or span min_lo) on failure
    uint64_t fail_hi;               // offending range hi (or span max_hi) on failure
} nvn_uma_m2_plan_t;

_Static_assert(sizeof(nvn_uma_leaf_t) == 16, "nvn_uma_leaf_t must match MSL ulong2 (16 B)");
_Static_assert(sizeof(nvn_uma_hdr_t) == DMSH_UMA_HDR_BYTES, "nvn_uma_hdr_t must match DMSH_UMA_HDR_BYTES");
_Static_assert(DMSH_UMA_ZERO_BYTES >= 16384, "zero_bank must be at least 16 KiB");
_Static_assert(DMSH_GMEM_MAP_ENTRIES * DMSH_GMEM_MAP_ENTRY <= DMSH_UMA_HDR_OFF, "gmem_map overlaps UMA header");

static inline int nvn_uma_parse_env(const char *s) {
    if (!s || !*s) return NVN_UMA_CFG_OFF;
    if (!strcmp(s, "0") || !strcmp(s, "off")) return NVN_UMA_CFG_OFF;
    if (!strcmp(s, "1")) return NVN_UMA_CFG_M1;
    if (!strcmp(s, "2")) return NVN_UMA_CFG_M2;
    if (!strcmp(s, "auto")) return NVN_UMA_CFG_AUTO;
    return NVN_UMA_CFG_OFF;
}

// Plan a 2-level 4 KiB page table (L1 1 MiB directory -> L2 4 KiB leaf {delta, hi}) over
// sorted, non-overlapping, 4 KiB-aligned pool ranges.
// Returns 1 on success, or 0 if any range fails alignment/order/bounds or exceeds L1/L2 caps.
static inline int nvn_uma_build_mode2_plan(const nvn_uma_range_t *ranges, int n, nvn_uma_m2_plan_t *out) {
    if (!out) return 0;
    memset(out, 0, sizeof *out);
    if (!ranges || n <= 0) { out->fail_reason = "no_ranges"; return 0; }
    const uint64_t pg_mask = NVN_UMA_PAGE_BYTES - 1ull;
    const uint64_t l1_mask = NVN_UMA_L1_BYTES - 1ull;
    for (int i = 0; i < n; i++) {
        if (ranges[i].hi <= ranges[i].lo) {
            out->fail_reason = "empty"; out->fail_lo = ranges[i].lo; out->fail_hi = ranges[i].hi;
            return 0;
        }
        if (ranges[i].hi >= (1ull << NVN_UMA_HI_BITS)) {
            out->fail_reason = "hi_48bit"; out->fail_lo = ranges[i].lo; out->fail_hi = ranges[i].hi;
            return 0;
        }
        if (ranges[i].map_idx >= DMSH_GMEM_MAP_ENTRIES) {
            out->fail_reason = "map_idx"; out->fail_lo = ranges[i].lo; out->fail_hi = ranges[i].hi;
            return 0;
        }
        if ((ranges[i].lo & pg_mask) != 0 || (ranges[i].hi & pg_mask) != 0) {
            out->fail_reason = "unaligned"; out->fail_lo = ranges[i].lo; out->fail_hi = ranges[i].hi;
            return 0;
        }
        if (i > 0 && ranges[i].lo < ranges[i - 1].hi) {
            out->fail_reason = "overlap"; out->fail_lo = ranges[i].lo; out->fail_hi = ranges[i - 1].hi;
            return 0;
        }
    }
    uint64_t min_lo = ranges[0].lo;
    uint64_t max_hi = ranges[n - 1].hi;
    uint64_t l1_base = min_lo & ~l1_mask;
    uint64_t l1_ncells = ((max_hi - 1ull - l1_base) >> DMSH_UMA_L1_SHIFT) + 1ull;
    if (l1_ncells == 0 || l1_ncells > NVN_UMA_MAX_L1_CELLS) {
        out->fail_reason = "l1_cap"; out->fail_lo = min_lo; out->fail_hi = max_hi;
        return 0;
    }
    uint64_t l1_span = l1_ncells << DMSH_UMA_L1_SHIFT;
    // Ensure l1_base + l1_span does not wrap uint64_t so (va - l1_base) < l1_span is exact for all 64-bit VAs.
    if (l1_span > UINT64_MAX - l1_base) {
        out->fail_reason = "l1_wrap"; out->fail_lo = min_lo; out->fail_hi = max_hi;
        return 0;
    }

    uint64_t l2_blocks = 0;
    uint64_t prev_c1 = UINT64_MAX;
    for (int i = 0; i < n; i++) {
        uint64_t c0 = (ranges[i].lo - l1_base) >> DMSH_UMA_L1_SHIFT;
        uint64_t c1 = (ranges[i].hi - 1ull - l1_base) >> DMSH_UMA_L1_SHIFT;
        if (prev_c1 != UINT64_MAX && c0 <= prev_c1) c0 = prev_c1 + 1ull;
        if (c0 <= c1) l2_blocks += (c1 - c0 + 1ull);
        if (prev_c1 == UINT64_MAX || c1 > prev_c1) prev_c1 = c1;
    }
    if (l2_blocks == 0 || l2_blocks > NVN_UMA_MAX_L2_BLOCKS) {
        out->fail_reason = "l2_cap"; out->fail_lo = min_lo; out->fail_hi = max_hi;
        return 0;
    }

    size_t l1_bytes = (size_t)l1_ncells * sizeof(uint32_t);
    size_t l2_off = (l1_bytes + 15u) & ~(size_t)15u;
    size_t l2_bytes = (size_t)(1u + (uint32_t)l2_blocks) * NVN_UMA_L2_ENTRIES * sizeof(nvn_uma_leaf_t);
    out->l1_base = l1_base;
    out->l1_ncells = (uint32_t)l1_ncells;
    out->l2_blocks = (uint32_t)l2_blocks;
    out->l2_off = l2_off;
    out->total_bytes = l2_off + l2_bytes;
    return 1;
}

// Populate the single-buffer 2-level Mode 2 table (L1 directory at offset 0, L2 blocks at plan->l2_off).
// Block 0 of L2 stays all zeros ({0, 0}) so unmapped L1 slots (0u) require no branch in MSL.
// Returns 1 on success, 0 on any validation or collision error.
static inline int nvn_uma_fill_mode2_tables(const nvn_uma_range_t *ranges, int n,
                                            const nvn_uma_m2_plan_t *plan, void *buf) {
    if (!ranges || n <= 0 || !plan || !buf) return 0;
    if (plan->l1_ncells == 0 || plan->l1_ncells > NVN_UMA_MAX_L1_CELLS) return 0;
    if (plan->l2_blocks == 0 || plan->l2_blocks > NVN_UMA_MAX_L2_BLOCKS) return 0;
    if ((plan->l2_off & 15u) != 0 || plan->total_bytes < plan->l2_off) return 0;
    memset(buf, 0, plan->total_bytes);

    uint32_t *l1 = (uint32_t *)buf;
    nvn_uma_leaf_t *l2 = (nvn_uma_leaf_t *)((uint8_t *)buf + plan->l2_off);
    const uint64_t pg_mask = NVN_UMA_PAGE_BYTES - 1ull;
    uint32_t next_blk = 1u;

    for (int i = 0; i < n; i++) {
        uint64_t lo = ranges[i].lo, hi = ranges[i].hi, delta = ranges[i].delta;
        uint32_t k = ranges[i].map_idx;
        if (hi <= lo || (lo & pg_mask) != 0 || (hi & pg_mask) != 0) return 0;
        if (hi >= (1ull << NVN_UMA_HI_BITS) || k >= DMSH_GMEM_MAP_ENTRIES) return 0;
        if (lo < plan->l1_base) return 0;
        if (i > 0 && lo < ranges[i - 1].hi) return 0;
        uint64_t packed_y = NVN_UMA_PACK_LEAF_Y(hi, k);
        for (uint64_t pg = lo; pg < hi; pg += NVN_UMA_PAGE_BYTES) {
            uint64_t rel = pg - plan->l1_base;
            uint64_t l1_idx = rel >> DMSH_UMA_L1_SHIFT;
            if (l1_idx >= plan->l1_ncells) return 0;
            uint32_t blk = l1[l1_idx];
            if (blk == 0u) {
                if (next_blk > plan->l2_blocks) return 0;
                blk = next_blk++;
                l1[l1_idx] = blk;
            }
            uint32_t l2_idx = (uint32_t)((rel >> DMSH_UMA_L2_SHIFT) & (NVN_UMA_L2_ENTRIES - 1u));
            nvn_uma_leaf_t *leaf = &l2[((size_t)blk << (DMSH_UMA_L1_SHIFT - DMSH_UMA_L2_SHIFT)) | l2_idx];
            if (leaf->hi != 0) return 0;
            leaf->delta = delta;
            leaf->hi = packed_y;
        }
    }
    return 1;
}

typedef struct {
    uint64_t wrap_lo;               // page-aligned start of bounded g_heap wrap
    uint64_t wrap_hi;               // page-aligned end (exclusive) of bounded g_heap wrap
    uint64_t wrap_size;             // wrap_hi - wrap_lo
    int      covered;               // count of ranges inside [heap_base, heap_base + heap_size)
    int      outside;               // count of ranges outside [heap_base, heap_base + heap_size)
    const char *fail_reason;        // non-NULL diagnostic reason on failure
} nvn_uma_heap_span_t;

// Compute the tight page-aligned GPU-mapped span [wrap_lo, wrap_hi) across all g_heap ranges,
// unioned with an optional prior wrap [prev_lo, prev_hi) for monotonic dynamic expansion,
// clamped within [heap_base, heap_base + heap_size), and checked against max_buf_len.
// Returns 1 on success, or 0 with out->fail_reason set.
static inline int nvn_uma_compute_heap_span(const nvn_uma_range_t *ranges, int n,
                                            uint64_t heap_base, uint64_t heap_size,
                                            uint64_t prev_lo, uint64_t prev_hi,
                                            uint64_t page_bytes, uint64_t max_buf_len,
                                            nvn_uma_heap_span_t *out) {
    if (!out) return 0;
    memset(out, 0, sizeof *out);
    if (!ranges || n <= 0) { out->fail_reason = "no_ranges"; return 0; }
    if (!heap_base || !heap_size || heap_size > UINT64_MAX - heap_base) {
        out->fail_reason = "heap_bounds";
        return 0;
    }
    if (page_bytes < NVN_UMA_PAGE_BYTES || (page_bytes & (page_bytes - 1ull)) != 0) {
        out->fail_reason = "bad_page";
        return 0;
    }
    const uint64_t pg_mask = page_bytes - 1ull;
    if (((heap_base | heap_size) & pg_mask) != 0) {
        out->fail_reason = "heap_unaligned";
        return 0;
    }
    const uint64_t heap_end = heap_base + heap_size;
    uint64_t min_lo = UINT64_MAX, max_hi = 0;
    int covered = 0, outside = 0;
    for (int i = 0; i < n; i++) {
        uint64_t lo = ranges[i].lo, hi = ranges[i].hi;
        if (hi <= lo) continue;
        if (lo >= heap_base && hi <= heap_end) {
            covered++;
            if (lo < min_lo) min_lo = lo;
            if (hi > max_hi) max_hi = hi;
        } else {
            outside++;
        }
    }
    out->covered = covered;
    out->outside = outside;
    if (covered == 0) {
        out->fail_reason = "no_heap_pools";
        return 0;
    }
    if (prev_hi > prev_lo && prev_lo >= heap_base && prev_hi <= heap_end) {
        if (prev_lo < min_lo) min_lo = prev_lo;
        if (prev_hi > max_hi) max_hi = prev_hi;
    }
    uint64_t wrap_lo = min_lo & ~pg_mask;
    uint64_t wrap_hi = (max_hi <= UINT64_MAX - pg_mask) ? ((max_hi + pg_mask) & ~pg_mask) : heap_end;
    if (wrap_lo < heap_base) wrap_lo = heap_base;
    if (wrap_hi > heap_end) wrap_hi = heap_end;
    if (wrap_hi <= wrap_lo) {
        out->fail_reason = "empty_span";
        return 0;
    }
    uint64_t wrap_size = wrap_hi - wrap_lo;
    out->wrap_lo = wrap_lo;
    out->wrap_hi = wrap_hi;
    out->wrap_size = wrap_size;
    if (wrap_size > max_buf_len) {
        out->fail_reason = "exceeds_max_buf";
        return 0;
    }
    return 1;
}

static inline void nvn_uma_set_mode1_hdr(nvn_uma_hdr_t *hdr, uint64_t wrap_lo, uint64_t wrap_hi,
                                         uint64_t buf_gpu_addr, uint64_t zero_bank) {
    memset(hdr, 0, sizeof *hdr);
    hdr->m1_delta = buf_gpu_addr - wrap_lo;
    hdr->m1_lo = wrap_lo;
    hdr->m1_hi = wrap_hi;
    hdr->zero_bank = zero_bank;
}

// Choose active UMA mode (0, 1, or 2) from config and resident pool ranges.
// auto prefers Mode 2 (2-level 4 KiB page table), else Mode 1 only when n == 1, else Mode 0.
// Explicit Mode 1 allows dominant-pool selection across multiple pools for testing.
static inline uint32_t nvn_uma_select_mode(int cfg, const nvn_uma_range_t *ranges, int n,
                                           int has_overflow_or_sparse, uint64_t zero_bank,
                                           nvn_uma_m2_plan_t *out_plan, nvn_uma_hdr_t *hdr) {
    if (hdr) { memset(hdr, 0, sizeof *hdr); hdr->zero_bank = zero_bank; }
    if (out_plan) memset(out_plan, 0, sizeof *out_plan);
    if (cfg == NVN_UMA_CFG_OFF || has_overflow_or_sparse || !ranges || n <= 0 || !zero_bank || !hdr) return 0u;
    if (cfg == NVN_UMA_CFG_M2 || cfg == NVN_UMA_CFG_AUTO) {
        nvn_uma_m2_plan_t plan;
        if (nvn_uma_build_mode2_plan(ranges, n, &plan)) {
            if (out_plan) *out_plan = plan;
            return 2u;
        }
        if (out_plan) *out_plan = plan;
        if (cfg == NVN_UMA_CFG_M2 || n != 1 || ranges[0].hi <= ranges[0].lo) return 0u;
        hdr->m1_delta = ranges[0].delta;
        hdr->m1_lo = ranges[0].lo;
        hdr->m1_hi = ranges[0].hi;
        hdr->l2_ptr = ranges[0].map_idx;
        return 1u;
    }
    if (cfg == NVN_UMA_CFG_M1) {
        int best = 0;
        for (int i = 0; i < n; i++) {
            if (ranges[i].hi <= ranges[i].lo) return 0u;
            if (ranges[i].hi - ranges[i].lo > ranges[best].hi - ranges[best].lo) best = i;
        }
        hdr->m1_delta = ranges[best].delta;
        hdr->m1_lo = ranges[best].lo;
        hdr->m1_hi = ranges[best].hi;
        hdr->l2_ptr = ranges[best].map_idx;
        return 1u;
    }
    return 0u;
}
