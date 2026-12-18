// Host unit test for Production Phase 1 GPU UMA (T-349): dm/gfx/nvn/nvn_uma_mode.h
// Verifies env parsing, Mode 1 single-pool descriptor, Mode 2 2-level 4 KiB page table
// (L1 1 MiB directory -> L2 4 KiB leaf {delta, hi}), zero collisions on PRAGMATA's colliding
// 64 KiB pool pairs, CP2077 & OoT 4 KiB-aligned NVN pools, multi-page pools crossing 1 MiB L1 boundaries,
// unmapped 1 MiB / 4 KiB holes, non-4 KiB-aligned fallback, and uint64 wraparound / underflow-safe bounds invariants.
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include "../../gfx/nvn/nvn_uma_mode.h"

// Reference C implementation of MSL dm_uma_resolve (mirrors dmsh_rewrite.py UMA_MODE_DECL bit-for-bit).
static uint64_t nvn_uma_resolve_ref(uint32_t mode, const nvn_uma_hdr_t *hdr,
                                    const uint32_t *l1, const nvn_uma_leaf_t *l2,
                                    uint64_t guest, uint64_t span, int *out_in_bounds) {
    int ok = 0;
    uint64_t res = hdr->zero_bank;
    if (mode == 1u) {
        uint64_t lo = hdr->m1_lo, hi = hdr->m1_hi;
        ok = (hi > lo) && (guest >= lo) && (hi >= span) && (guest <= hi - span);
        res = ok ? (guest + hdr->m1_delta) : hdr->zero_bank;
    } else if (mode == 2u && l1 && l2) {
        uint64_t rel = guest - hdr->l1_base;
        uint32_t l1_idx = (rel < hdr->l1_span) ? (uint32_t)(rel >> 20) : 0u;
        uint32_t l2_blk = (rel < hdr->l1_span) ? l1[l1_idx] : 0u;
        nvn_uma_leaf_t leaf = l2[((uint64_t)l2_blk << 8) | ((rel >> 12) & 255ull)];
        ok = (guest < leaf.hi) && (span <= leaf.hi - guest);
        res = ok ? (guest + leaf.delta) : hdr->zero_bank;
    }
    if (out_in_bounds) *out_in_bounds = ok;
    return res;
}

static void test_env_parse(void) {
    assert(nvn_uma_parse_env(NULL) == NVN_UMA_CFG_OFF);
    assert(nvn_uma_parse_env("") == NVN_UMA_CFG_OFF);
    assert(nvn_uma_parse_env("0") == NVN_UMA_CFG_OFF);
    assert(nvn_uma_parse_env("off") == NVN_UMA_CFG_OFF);
    assert(nvn_uma_parse_env("1") == NVN_UMA_CFG_M1);
    assert(nvn_uma_parse_env("2") == NVN_UMA_CFG_M2);
    assert(nvn_uma_parse_env("auto") == NVN_UMA_CFG_AUTO);
    assert(nvn_uma_parse_env("bogus") == NVN_UMA_CFG_OFF);
}

static void test_mode1_single_pool(void) {
    const uint64_t zero_bank = 0x900000000ull;
    const nvn_uma_range_t r = {
        .lo = 0x100000000ull,
        .hi = 0x109590000ull,   // ~149.56 MiB (64 KiB aligned)
        .delta = 0x500000000ull - 0x100000000ull,
    };
    nvn_uma_hdr_t hdr;
    nvn_uma_m2_plan_t plan;

    // Default off -> Mode 0
    assert(nvn_uma_select_mode(NVN_UMA_CFG_OFF, &r, 1, 0, zero_bank, &plan, &hdr) == 0u);

    // Explicit Mode 1 -> Mode 1
    assert(nvn_uma_select_mode(NVN_UMA_CFG_M1, &r, 1, 0, zero_bank, &plan, &hdr) == 1u);
    assert(hdr.m1_lo == r.lo && hdr.m1_hi == r.hi && hdr.m1_delta == r.delta && hdr.zero_bank == zero_bank);

    // auto prefers Mode 2 when valid
    assert(nvn_uma_select_mode(NVN_UMA_CFG_AUTO, &r, 1, 0, zero_bank, &plan, &hdr) == 2u);
    assert(plan.l1_ncells == 150u && plan.l2_blocks == 150u);

    // auto falls back to Mode 1 on single pool when span exceeds NVN_UMA_MAX_L1_CELLS (1 TiB)
    const nvn_uma_range_t huge = {
        .lo = 0x100000000ull,
        .hi = 0x100000000ull + (1ull << 41),   // 2 TiB > 1 TiB L1 ceiling
        .delta = 0x200000000ull,
    };
    assert(nvn_uma_select_mode(NVN_UMA_CFG_AUTO, &huge, 1, 0, zero_bank, &plan, &hdr) == 1u);
    assert(hdr.m1_lo == huge.lo && hdr.m1_hi == huge.hi && hdr.m1_delta == huge.delta);

    // Bounds & 948 B span resolution
    assert(nvn_uma_select_mode(NVN_UMA_CFG_M1, &r, 1, 0, zero_bank, &plan, &hdr) == 1u);
    int ok = 0;
    uint64_t p = nvn_uma_resolve_ref(1u, &hdr, NULL, NULL, r.lo, 948, &ok);
    assert(ok == 1 && p == r.lo + r.delta);
    p = nvn_uma_resolve_ref(1u, &hdr, NULL, NULL, r.hi - 948, 948, &ok);
    assert(ok == 1 && p == (r.hi - 948) + r.delta);
    // Straddling pool end by 1 byte -> OOB -> zero_bank
    p = nvn_uma_resolve_ref(1u, &hdr, NULL, NULL, r.hi - 947, 948, &ok);
    assert(ok == 0 && p == zero_bank);
    // Below lo -> OOB -> zero_bank
    p = nvn_uma_resolve_ref(1u, &hdr, NULL, NULL, r.lo - 4, 4, &ok);
    assert(ok == 0 && p == zero_bank);
    // Underflow check when hi < span
    nvn_uma_hdr_t tiny = hdr;
    tiny.m1_lo = 0; tiny.m1_hi = 16;
    p = nvn_uma_resolve_ref(1u, &tiny, NULL, NULL, 0, 948, &ok);
    assert(ok == 0 && p == zero_bank);

    // Sparse/overflow flag -> forced Mode 0 fallback
    assert(nvn_uma_select_mode(NVN_UMA_CFG_AUTO, &r, 1, 1, zero_bank, &plan, &hdr) == 0u);
    assert(nvn_uma_select_mode(NVN_UMA_CFG_M1, &r, 1, 1, zero_bank, &plan, &hdr) == 0u);
}

static void test_mode2_two_level_4k(void) {
    const uint64_t zero_bank = 0x900000000ull;
    const uint64_t m1 = 1ull << 20;   // 1 MiB
    const uint64_t k4 = 1ull << 12;   // 4 KiB
    nvn_uma_hdr_t hdr;
    nvn_uma_m2_plan_t plan;
    int ok = 0;

    // 1. Multi-pool Mode 2 with multi-page pool crossing 1 MiB L1 boundary + unmapped 1 MiB hole + unmapped 4 KiB hole
    const nvn_uma_range_t pools[3] = {
        { .lo = 0x200001000ull,          .hi = 0x200102000ull,          .delta = 0x300000000ull }, // crosses 0x200100000 L1 boundary
        { .lo = 0x200104000ull,          .hi = 0x200106000ull,          .delta = 0x380000000ull }, // same L1 block as tail of pool 0, 8 KiB hole at 0x200102000..0x200104000
        { .lo = 0x200000000ull + 4 * m1, .hi = 0x200000000ull + 5 * m1, .delta = 0x400000000ull }, // unmapped L1 slots 2 and 3 in between
    };
    assert(nvn_uma_select_mode(NVN_UMA_CFG_M2, pools, 3, 0, zero_bank, &plan, &hdr) == 2u);
    assert(plan.l1_base == 0x200000000ull);
    assert(plan.l1_ncells == 5u);
    assert(plan.l2_blocks == 3u);   // L1 slots 0, 1, 4 populated; slots 2, 3 unmapped
    assert((plan.l2_off & 15u) == 0);

    void *buf = malloc(plan.total_bytes);
    assert(buf != NULL);
    assert(nvn_uma_fill_mode2_tables(pools, 3, &plan, buf) == 1);
    const uint32_t *l1 = (const uint32_t *)buf;
    const nvn_uma_leaf_t *l2 = (const nvn_uma_leaf_t *)((const uint8_t *)buf + plan.l2_off);
    assert(l1[0] == 1u && l1[1] == 2u && l1[2] == 0u && l1[3] == 0u && l1[4] == 3u);
    // Block 0 of L2 must remain all zeros
    for (uint32_t j = 0; j < NVN_UMA_L2_ENTRIES; j++) assert(l2[j].delta == 0 && l2[j].hi == 0);

    hdr.l1_base = plan.l1_base;
    hdr.l1_span = (uint64_t)plan.l1_ncells << DMSH_UMA_L1_SHIFT;

    // 948 B access crossing a 4 KiB boundary AND crossing the 1 MiB L1 boundary inside pool 0 -> PASS
    uint64_t cross_4k = 0x200002000ull - 128;
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, cross_4k, 948, &ok) == cross_4k + pools[0].delta && ok == 1);
    uint64_t cross_1m = 0x200100000ull - 128;
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, cross_1m, 948, &ok) == cross_1m + pools[0].delta && ok == 1);
    // Exact end of pool 0 (valid vs 1 byte over)
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, pools[0].hi - 948, 948, &ok) == pools[0].hi - 948 + pools[0].delta && ok == 1);
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, pools[0].hi - 947, 948, &ok) == zero_bank && ok == 0);
    // Unmapped 4 KiB hole before pool 0 (0x200000000..0x200001000) in populated L1 block 0 -> zero_bank
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, 0x200000100ull, 4, &ok) == zero_bank && ok == 0);
    // Unmapped 4 KiB hole between pool 0 and pool 1 (0x200102000..0x200104000) in populated L1 block 1 -> zero_bank
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, 0x200102800ull, 4, &ok) == zero_bank && ok == 0);
    // Unmapped 1 MiB L1 region (slot 2 -> l1[2]==0 -> L2 block 0) -> zero_bank
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, plan.l1_base + 2 * m1 + 64, 948, &ok) == zero_bank && ok == 0);
    // Below l1_base (uint64 wraparound of rel) -> zero_bank
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, plan.l1_base - 4096, 4, &ok) == zero_bank && ok == 0);
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, 0ull, 4, &ok) == zero_bank && ok == 0);
    // At/above l1_base + l1_span -> zero_bank
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, plan.l1_base + hdr.l1_span, 4, &ok) == zero_bank && ok == 0);
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, UINT64_MAX - 16, 4, &ok) == zero_bank && ok == 0);
    // va + elem_b uint64 wraparound check -> zero_bank
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, pools[0].lo, UINT64_MAX, &ok) == zero_bank && ok == 0);
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, pools[0].lo, UINT64_MAX - pools[0].lo + 16, &ok) == zero_bank && ok == 0);
    free(buf);

    // 2. PRAGMATA's exact colliding pairs (including adjacent 64 KiB pools inside the same 256 KiB cell):
    //    - 0x73715e0000..0x73715f0000 & 0x7371600000..0x7371660000
    //    - 0x760f400000..0x760f410000 & 0x760f410000..0x760f420000 & 0x760f680000..0x760f690000
    //    - Plus far pool at +73 GiB to verify PRAGMATA's full 73 GiB span fits in < 400 KB
    const nvn_uma_range_t prag[6] = {
        { .lo = 0x73715e0000ull, .hi = 0x73715f0000ull, .delta = 0x100000000ull },
        { .lo = 0x7371600000ull, .hi = 0x7371660000ull, .delta = 0x200000000ull },
        { .lo = 0x760f400000ull, .hi = 0x760f410000ull, .delta = 0x300000000ull },
        { .lo = 0x760f410000ull, .hi = 0x760f420000ull, .delta = 0x350000000ull }, // immediately adjacent 64 KiB pool!
        { .lo = 0x760f680000ull, .hi = 0x760f690000ull, .delta = 0x400000000ull },
        { .lo = 0x85b0000000ull, .hi = 0x85b0400000ull, .delta = 0x500000000ull }, // ~73 GiB span
    };
    assert(nvn_uma_select_mode(NVN_UMA_CFG_AUTO, prag, 6, 0, zero_bank, &plan, &hdr) == 2u);
    assert(plan.l2_blocks == 8u);   // 8 distinct 1 MiB L1 blocks populated across 73 GiB
    assert(plan.total_bytes < 400u * 1024u);
    buf = malloc(plan.total_bytes);
    assert(buf != NULL);
    assert(nvn_uma_fill_mode2_tables(prag, 6, &plan, buf) == 1);
    l1 = (const uint32_t *)buf;
    l2 = (const nvn_uma_leaf_t *)((const uint8_t *)buf + plan.l2_off);
    hdr.l1_base = plan.l1_base;
    hdr.l1_span = (uint64_t)plan.l1_ncells << DMSH_UMA_L1_SHIFT;

    for (int i = 0; i < 6; i++) {
        assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, prag[i].lo + 64, 948, &ok) == prag[i].lo + 64 + prag[i].delta && ok == 1);
        assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, prag[i].hi - 948, 948, &ok) == prag[i].hi - 948 + prag[i].delta && ok == 1);
        // Crossing from prag[2] into adjacent prag[3] must be rejected (different delta!)
        assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, prag[i].hi - 947, 948, &ok) == zero_bank && ok == 0);
    }
    // 64 KiB gap between prag[0] and prag[1] (0x73715f0000..0x7371600000) -> zero_bank
    assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, 0x73715f0000ull, 4, &ok) == zero_bank && ok == 0);
    free(buf);

    // 2b. CP2077 & OoT exact 4 KiB-aligned NVN pool ranges -> Mode 2 activates cleanly
    const nvn_uma_range_t cp_oot[2] = {
        { .lo = 0x7d24e3a000ull, .hi = 0x7d24f3b000ull, .delta = 0x110000000ull }, // OoT 4 KiB-aligned range
        { .lo = 0x7e43266000ull, .hi = 0x7e432a6000ull, .delta = 0x220000000ull }, // CP2077 4 KiB-aligned range
    };
    assert(nvn_uma_select_mode(NVN_UMA_CFG_M2, cp_oot, 2, 0, zero_bank, &plan, &hdr) == 2u);
    assert(plan.l2_blocks == 3u); // OoT spans 0x7d24e00000 & 0x7d24f00000 (2 blocks); CP2077 in 0x7e43200000 (1 block)
    buf = malloc(plan.total_bytes);
    assert(buf != NULL);
    assert(nvn_uma_fill_mode2_tables(cp_oot, 2, &plan, buf) == 1);
    l1 = (const uint32_t *)buf;
    l2 = (const nvn_uma_leaf_t *)((const uint8_t *)buf + plan.l2_off);
    hdr.l1_base = plan.l1_base;
    hdr.l1_span = (uint64_t)plan.l1_ncells << DMSH_UMA_L1_SHIFT;
    for (int i = 0; i < 2; i++) {
        assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, cp_oot[i].lo, 16, &ok) == cp_oot[i].lo + cp_oot[i].delta && ok == 1);
        assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, cp_oot[i].hi - 16, 16, &ok) == cp_oot[i].hi - 16 + cp_oot[i].delta && ok == 1);
        assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, cp_oot[i].lo - 4, 4, &ok) == zero_bank && ok == 0);
        assert(nvn_uma_resolve_ref(2u, &hdr, l1, l2, cp_oot[i].hi - 15, 16, &ok) == zero_bank && ok == 0);
    }
    free(buf);

    // 3. Sub-4 KiB unaligned range -> Mode 0 fallback (or Mode 1 in auto when n == 1)
    const nvn_uma_range_t unaligned[2] = {
        { .lo = 0x7e43266800ull, .hi = 0x7e432a6000ull, .delta = 0x100000000ull },
        { .lo = 0x7e432c0000ull, .hi = 0x7e432d0000ull, .delta = 0x200000000ull },
    };
    assert(nvn_uma_build_mode2_plan(unaligned, 2, &plan) == 0);
    assert(plan.fail_reason != NULL && strcmp(plan.fail_reason, "unaligned") == 0);
    assert(plan.fail_lo == unaligned[0].lo && plan.fail_hi == unaligned[0].hi);
    assert(nvn_uma_select_mode(NVN_UMA_CFG_M2, unaligned, 2, 0, zero_bank, &plan, &hdr) == 0u);
    assert(plan.fail_reason != NULL && strcmp(plan.fail_reason, "unaligned") == 0);
    assert(nvn_uma_select_mode(NVN_UMA_CFG_AUTO, unaligned, 2, 0, zero_bank, &plan, &hdr) == 0u);
    // Single unaligned range in auto -> falls back cleanly to Mode 1
    assert(nvn_uma_select_mode(NVN_UMA_CFG_AUTO, unaligned, 1, 0, zero_bank, &plan, &hdr) == 1u);

    // 4. Overlapping or unsorted ranges -> Mode 0 fallback
    const nvn_uma_range_t overlap[2] = {
        { .lo = 0x200000000ull, .hi = 0x200002000ull, .delta = 0x100000000ull },
        { .lo = 0x200001000ull, .hi = 0x200003000ull, .delta = 0x200000000ull },
    };
    assert(nvn_uma_build_mode2_plan(overlap, 2, &plan) == 0);
    assert(plan.fail_reason != NULL && strcmp(plan.fail_reason, "overlap") == 0);
    assert(plan.fail_lo == overlap[1].lo && plan.fail_hi == overlap[0].hi);
    const nvn_uma_range_t unsorted[2] = {
        { .lo = 0x200002000ull, .hi = 0x200003000ull, .delta = 0x200000000ull },
        { .lo = 0x200000000ull, .hi = 0x200001000ull, .delta = 0x100000000ull },
    };
    assert(nvn_uma_build_mode2_plan(unsorted, 2, &plan) == 0);
    assert(plan.fail_reason != NULL && strcmp(plan.fail_reason, "overlap") == 0);

    // 5. > 1 TiB span (exceeds NVN_UMA_MAX_L1_CELLS = 1048576) -> Mode 0 fallback
    const nvn_uma_range_t overspan[2] = {
        { .lo = 0x200000000ull,                   .hi = 0x200000000ull + k4,                   .delta = 0x100000000ull },
        { .lo = 0x200000000ull + (1100ull << 30), .hi = 0x200000000ull + (1100ull << 30) + k4, .delta = 0x200000000ull },
    };
    assert(nvn_uma_build_mode2_plan(overspan, 2, &plan) == 0);
    assert(plan.fail_reason != NULL && strcmp(plan.fail_reason, "l1_cap") == 0);
    assert(plan.fail_lo == overspan[0].lo && plan.fail_hi == overspan[1].hi);
    assert(nvn_uma_select_mode(NVN_UMA_CFG_M2, overspan, 2, 0, zero_bank, &plan, &hdr) == 0u);
    assert(nvn_uma_select_mode(NVN_UMA_CFG_AUTO, overspan, 2, 0, zero_bank, &plan, &hdr) == 0u);
}

int main(void) {
    assert(DMSH_UMA_ZERO_BYTES == 16384);
    assert(DMSH_UMA_HDR_OFF == DMSH_GMEM_MAP_ENTRIES * DMSH_GMEM_MAP_ENTRY);
    assert(NVN_UMA_MAX_L1_CELLS == 1048576u);
    assert(NVN_UMA_MAX_L2_BLOCKS == 16384u);
    test_env_parse();
    test_mode1_single_pool();
    test_mode2_two_level_4k();
    printf("t_uma_mode: all passed\n");
    return 0;
}
