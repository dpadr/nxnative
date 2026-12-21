#!/usr/bin/env python3
"""T-364: Summarize per-draw state deltas between consecutive same-(VS,FS) PSO draws
in DM_NVN_CMDLOG draw rows (fence >> 32 = 10-bit delta mask).

Usage: summarize_draw_deltas.py <cmdlog.tsv> [label]

Delta bitmask (in fence >> 32 when same_pso == 1):
  bit 0 (0x001): same_pso    - previous draw in this encoder had same VS+FS+PSO
  bit 1 (0x002): diff_ib_buf - index buffer MTLBuffer/pool or index type changed
  bit 2 (0x004): diff_ib_off - index buffer offset changed (same buffer)
  bit 3 (0x008): diff_vb_buf - any bound vertex buffer MTLBuffer/pool changed
  bit 4 (0x010): diff_vb_off - vertex buffer offset changed (same buffers)
  bit 5 (0x020): diff_vs_ubo - any VS uniform buffer binding/offset changed
  bit 6 (0x040): diff_fs_ubo - any FS uniform buffer binding/offset changed
  bit 7 (0x080): diff_tex    - any texture/sampler binding changed (VS or FS)
  bit 8 (0x100): diff_state  - depth/stencil, blend, cull/raster, vp/scissor, or prim changed
  bit 9 (0x200): mid_upd     - UpdateUniformBuffer / copy / clear happened between draws
"""
import sys
import collections

BIT_SAME_PSO    = 1 << 0
BIT_DIFF_IB_BUF = 1 << 1
BIT_DIFF_IB_OFF = 1 << 2
BIT_DIFF_VB_BUF = 1 << 3
BIT_DIFF_VB_OFF = 1 << 4
BIT_DIFF_VS_UBO = 1 << 5
BIT_DIFF_FS_UBO = 1 << 6
BIT_DIFF_TEX    = 1 << 7
BIT_DIFF_STATE  = 1 << 8
BIT_MID_UPD     = 1 << 9

BIT_NAMES = [
    (BIT_DIFF_IB_BUF, "ib_buf"),
    (BIT_DIFF_IB_OFF, "ib_off"),
    (BIT_DIFF_VB_BUF, "vb_buf"),
    (BIT_DIFF_VB_OFF, "vb_off"),
    (BIT_DIFF_VS_UBO, "vs_ubo"),
    (BIT_DIFF_FS_UBO, "fs_ubo"),
    (BIT_DIFF_TEX,    "tex"),
    (BIT_DIFF_STATE,  "state"),
    (BIT_MID_UPD,     "mid_upd"),
]

MASK_OFFSET_ONLY = BIT_DIFF_IB_OFF | BIT_DIFF_VB_OFF
MASK_BLOCKERS    = BIT_DIFF_IB_BUF | BIT_DIFF_VB_BUF | BIT_DIFF_TEX | BIT_DIFF_STATE | BIT_MID_UPD


def fmt_mask(m):
    parts = [name for bit, name in BIT_NAMES if m & bit]
    return "+".join(parts) if parts else "identical"


def classify(m):
    """Mutually exclusive classification of a consecutive same-PSO draw's delta mask."""
    if m & BIT_MID_UPD:
        return "mid_upd"
    if m & BIT_DIFF_STATE:
        return "state_changed"
    if m & BIT_DIFF_TEX:
        return "tex_changed"
    if m & (BIT_DIFF_IB_BUF | BIT_DIFF_VB_BUF):
        return "buf_changed"
    has_vs = bool(m & BIT_DIFF_VS_UBO)
    has_fs = bool(m & BIT_DIFF_FS_UBO)
    if not has_vs and not has_fs:
        return "offset_only"
    if has_vs and not has_fs:
        return "offset_plus_vs_ubo"
    return "offset_plus_vs_fs_ubo"


def summarize(cmdlog_path, label=None, quiet=False):
    """Summarize draw state deltas for the primary (or label-matched) render pass."""
    disp_label = label or cmdlog_path
    enc_info = {}
    draws_by_eid = collections.defaultdict(list)
    total_draw_rows = 0

    with open(cmdlog_path, errors="replace") as f:
        for line in f:
            if not line or line[0] == "#":
                continue
            cols = line.rstrip("\n").split("\t")
            if len(cols) < 10:
                continue
            op = cols[4]
            if op == "gpu_enc":
                arg = int(cols[9])
                kind = chr(arg & 0xff)
                eid = (arg >> 8) & ((1 << 40) - 1)
                if kind == "R" and eid:
                    w = cols[7].split()
                    ckey = " ".join(w[1:3]) if len(w) >= 3 else cols[7]
                    enc_info[eid] = (int(cols[3]), ckey, cols[7])
            elif op == "draw":
                total_draw_rows += 1
                arg = int(cols[9])
                kind = chr(arg & 0xff)
                eid = (arg >> 8) & ((1 << 40) - 1)
                if kind != "R" or not eid:
                    continue
                q = int(cols[5])
                indexed = q & 1
                indirect = (q >> 1) & 1
                vtx = int(cols[6])
                fence = int(cols[8])
                inst = fence & 0xffffffff
                delta = (fence >> 32) & 0x3ff
                prog = cols[7]
                draws_by_eid[eid].append((vtx, inst, indexed, indirect, prog, delta))

    if not quiet:
        print(f"=== T-364 draw state-delta summary: {disp_label} ===")
        print(f"render encoders (gpu_enc R): {len(enc_info)}, total draw rows: {total_draw_rows}")

    empty = {
        "pass_label": None,
        "total_draws": 0,
        "same_pso_pct": 0.0,
        "bit_rates": {},
        "buckets": {},
        "tiers": {},
        "top_masks": [],
        "top_progs": [],
    }
    if total_draw_rows == 0:
        if not quiet:
            print("NO draw rows found.")
        return empty

    ck_draws = collections.Counter()
    ck_vtx = collections.Counter()
    ck_eids = collections.defaultdict(list)
    for eid, (fr, ck, _) in enc_info.items():
        dl = draws_by_eid.get(eid)
        if not dl:
            continue
        ck_draws[ck] += len(dl)
        ck_vtx[ck] += sum(v * i for v, i, _, ind, _, _ in dl if not ind)
        ck_eids[ck].append(eid)

    if not ck_eids:
        if not quiet:
            print("NO render-pass draw rows found.")
        return empty

    # Match explicit label if it matches a ckey, else auto-detect highest draw count pass
    main_ck = None
    if label:
        if label in ck_eids:
            main_ck = label
        else:
            matches = [ck for ck in ck_eids if label in ck]
            if matches:
                main_ck = max(matches, key=lambda c: (ck_draws[c], ck_vtx[c]))
    if main_ck is None:
        main_ck = max(ck_eids, key=lambda c: (ck_draws[c], ck_vtx[c]))

    main_eids = ck_eids[main_ck]
    main_frames = len({enc_info[e][0] for e in main_eids}) or 1
    main_draws = [d for e in main_eids for d in draws_by_eid[e]]

    n_tot = len(main_draws)
    same_draws = [d for d in main_draws if d[5] & BIT_SAME_PSO]
    n_same = len(same_draws)
    n_diff_pso = n_tot - n_same
    same_pso_pct = n_same / max(1, n_tot)

    if not quiet:
        print(f"\nPrimary pass: {main_ck} ({main_frames} frames, {len(main_eids)} encoders)")
        print(f"  total draws: {n_tot} ({n_tot/main_frames:.1f}/f)")
        print(f"  consecutive same-PSO draws: {n_same} ({same_pso_pct:.1%} of all draws, {n_same/main_frames:.1f}/f)")
        print(f"  PSO transitions (first/changed): {n_diff_pso} ({n_diff_pso/max(1,n_tot):.1%}, {n_diff_pso/main_frames:.1f}/f)")

    if n_same == 0:
        if not quiet:
            print("  No same-PSO consecutive draws recorded.")
        return {
            "pass_label": main_ck,
            "frames": main_frames,
            "encoders": len(main_eids),
            "total_draws": n_tot,
            "same_pso_draws": 0,
            "same_pso_pct": 0.0,
            "bit_rates": {},
            "buckets": {},
            "tiers": {},
            "top_masks": [],
            "top_progs": [],
        }

    # Individual bit frequencies among same-PSO draws
    bit_rates = {}
    if not quiet:
        print("\nPer-bit delta rates (among consecutive same-PSO draws):")
    for bit, name in BIT_NAMES:
        c = sum(1 for d in same_draws if d[5] & bit)
        bit_rates[name] = c / n_same
        if not quiet:
            print(f"  {name:10s}: {c:7d} / {n_same} ({bit_rates[name]:6.1%})")

    # Mutually exclusive coalescing buckets
    buckets_ctr = collections.Counter(classify(d[5]) for d in same_draws)
    order = [
        ("offset_only",           "pure offset-only (or identical) [coalesce w/o UBO table]"),
        ("offset_plus_vs_ubo",    "offset + VS_UBO only            [coalesce w/ VS_UBO index]"),
        ("offset_plus_vs_fs_ubo", "offset + VS/FS_UBO only         [coalesce w/ VS+FS UBO index]"),
        ("buf_changed",           "IB/VB buffer changed (no tex/state/mid_upd)"),
        ("tex_changed",           "texture/sampler changed (no state/mid_upd)"),
        ("state_changed",         "render state changed (no mid_upd)"),
        ("mid_upd",               "mid_upd (UpdateUB/copy/clear between draws)"),
    ]
    buckets = {}
    if not quiet:
        print("\nMutually exclusive breakdown of consecutive same-PSO draws:")
    for key, desc in order:
        c = buckets_ctr[key]
        buckets[key] = {"count": c, "pct_same_pso": c / n_same, "pct_total": c / n_tot}
        if not quiet:
            print(f"  {c:7d} ({c/n_same:6.1%} of same-PSO | {c/n_tot:5.1%} of pass)  {desc}")

    # Coalescable draw reduction estimates (draws eliminated per frame)
    c_off = buckets_ctr["offset_only"]
    c_vsubo = c_off + buckets_ctr["offset_plus_vs_ubo"]
    c_allubo = c_vsubo + buckets_ctr["offset_plus_vs_fs_ubo"]
    c_allubo_buf = c_allubo + buckets_ctr["buf_changed"]
    tier_defs = [
        ("tier1_offset_only", "Tier 1 (pure offset-only)",                 c_off),
        ("tier2_vs_ubo",      "Tier 2 (offset + VS_UBO)",                  c_vsubo),
        ("tier3_all_ubo",     "Tier 3 (offset + VS/FS_UBO)",               c_allubo),
        ("tier4_buf_switch",  "Tier 4 (+ IB/VB buffer switch, no tex/st)", c_allubo_buf),
    ]
    tiers = {}
    if not quiet:
        print("\nCoalescable draw reduction in primary pass (draws eliminated / remaining):")
    for tkey, name, elim in tier_defs:
        rem = n_tot - elim
        tiers[tkey] = {
            "eliminated": elim,
            "eliminated_per_frame": elim / main_frames,
            "remaining_per_frame": rem / main_frames,
            "pct_reduction": elim / n_tot,
        }
        if not quiet:
            print(f"  {name:44s}: -{elim/main_frames:6.1f}/f  ({n_tot/main_frames:6.1f} -> {rem/main_frames:6.1f}/f, -{elim/n_tot:5.1%})")

    # Top exact delta bitmask combinations
    mask_counts = collections.Counter(d[5] & ~BIT_SAME_PSO for d in same_draws)
    top_masks = [
        {"mask": f"0x{m:03x}", "count": c, "pct": c / n_same, "names": fmt_mask(m)}
        for m, c in mask_counts.most_common(12)
    ]
    if not quiet:
        print("\nTop 12 exact delta bitmasks (among same-PSO draws):")
        for item in top_masks:
            print(f"  {item['mask']}  {item['count']:7d} ({item['pct']:5.1%})  {item['names']}")

    # Top programs by consecutive same-PSO draws
    prog_same = collections.Counter()
    prog_off = collections.Counter()
    prog_ubo = collections.Counter()
    prog_tex = collections.Counter()
    prog_mid = collections.Counter()
    for d in same_draws:
        p = d[4]
        prog_same[p] += 1
        cls = classify(d[5])
        if cls == "offset_only":
            prog_off[p] += 1
        elif cls in ("offset_plus_vs_ubo", "offset_plus_vs_fs_ubo"):
            prog_ubo[p] += 1
        elif cls == "tex_changed":
            prog_tex[p] += 1
        elif cls == "mid_upd":
            prog_mid[p] += 1

    top_progs = [
        {
            "program": p,
            "same_per_frame": c / main_frames,
            "off_pct": prog_off[p] / c,
            "ubo_pct": prog_ubo[p] / c,
            "tex_pct": prog_tex[p] / c,
            "mid_pct": prog_mid[p] / c,
        }
        for p, c in prog_same.most_common(10)
    ]
    if not quiet:
        print("\nTop 10 programs by consecutive same-PSO draws:")
        print(f"  {'program':20s} {'same/f':>7s} {'off%':>6s} {'ubo%':>6s} {'tex%':>6s} {'mid%':>6s}")
        for item in top_progs:
            print(f"  {item['program']:20s} {item['same_per_frame']:7.1f} {item['off_pct']:6.1%} {item['ubo_pct']:6.1%} {item['tex_pct']:6.1%} {item['mid_pct']:6.1%}")

    return {
        "pass_label": main_ck,
        "frames": main_frames,
        "encoders": len(main_eids),
        "total_draws": n_tot,
        "same_pso_draws": n_same,
        "same_pso_pct": same_pso_pct,
        "bit_rates": bit_rates,
        "buckets": buckets,
        "tiers": tiers,
        "top_masks": top_masks,
        "top_progs": top_progs,
    }


def main():
    if len(sys.argv) < 2:
        print("usage: summarize_draw_deltas.py <cmdlog.tsv> [label]", file=sys.stderr)
        sys.exit(2)
    summarize(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None)


if __name__ == "__main__":
    main()
