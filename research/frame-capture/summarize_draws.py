#!/usr/bin/env python3
"""T-363: Summarize per-draw vertex/instance counts from DM_NVN_CMDLOG draw rows.
Usage: summarize_draws.py <cmdlog.tsv> [label]
Computes p10/p50/p90 vertices/draw (and vertices*instances/draw) in MAIN pass,
indexed vs non-indexed vs indirect counts, and vertex share of vb1f06157 / ve9d9c742
vs lean 20-reg VS (v9b1e86f3, v9b85ce2e, va48dba2d) and top VS by vertex share.
"""
import sys, collections

def pct(v, q):
    if not v: return 0
    v = sorted(v)
    return v[min(len(v) - 1, int(q * len(v)))]

def main():
    if len(sys.argv) < 2:
        print("usage: summarize_draws.py <cmdlog.tsv> [label]", file=sys.stderr)
        sys.exit(2)
    path = sys.argv[1]
    label = sys.argv[2] if len(sys.argv) > 2 else path

    # Map eid -> (frame, label_ckey, full_label) from gpu_enc rows (kind == 'R')
    enc_info = {}
    draws_by_eid = collections.defaultdict(list)  # eid -> [(vtx, inst, indexed, indirect, vs)]
    total_draw_rows = 0

    with open(path, errors="replace") as f:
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
                    # e.g. "p75 1440x810 a1a56cf6 d943"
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
                inst = int(cols[8])
                vs = cols[7]
                draws_by_eid[eid].append((vtx, inst, indexed, indirect, vs))

    print(f"=== T-363 draw summary: {label} ===")
    print(f"render encoders (gpu_enc R): {len(enc_info)}, total draw rows: {total_draw_rows}")
    if total_draw_rows == 0:
        print("NO draw rows found (expected on pre-T-363 cmdlog).")
        return

    # Aggregate by ckey to identify MAIN pass
    ck_draws = collections.Counter()
    ck_vtx = collections.Counter()
    ck_eids = collections.defaultdict(list)
    for eid, (fr, ck, _) in enc_info.items():
        dl = draws_by_eid.get(eid)
        if not dl:
            continue
        ck_draws[ck] += len(dl)
        ck_vtx[ck] += sum(v * i for v, i, _, ind, _ in dl if not ind)
        ck_eids[ck].append(eid)

    print("Top 5 render passes by total vertices:")
    for ck, vt in ck_vtx.most_common(5):
        n_enc = len(ck_eids[ck])
        n_fr = len({enc_info[e][0] for e in ck_eids[ck]}) or 1
        print(f"  {ck:24s}  eids={n_enc:4d}  frames={n_fr:3d}  draws/f={ck_draws[ck]/n_fr:6.1f}  vtx/f={vt/n_fr:10.0f}")

    # Pick MAIN pass: prefer known MAIN ckeys (1440x810 a1a56cf6 / c7727299), else top 1440x810 non-prepass (not 00ce4088) by vertices
    main_ck = None
    for known in ("1440x810 a1a56cf6", "1440x810 c7727299"):
        if known in ck_eids:
            main_ck = known
            break
    if main_ck is None:
        for ck, _ in ck_vtx.most_common():
            if ck.startswith("1440x810 ") and "00ce4088" not in ck:
                main_ck = ck
                break
    if main_ck is None:
        main_ck = ck_vtx.most_common(1)[0][0]

    # Collect MAIN pass draws (all eids matching main_ck)
    main_eids = ck_eids[main_ck]
    main_frames = len({enc_info[e][0] for e in main_eids}) or 1
    main_draws = [d for e in main_eids for d in draws_by_eid[e]]

    v_direct = [v for v, i, ix, ind, vs in main_draws if not ind]
    vi_direct = [v * i for v, i, ix, ind, vs in main_draws if not ind]
    n_tot = len(main_draws)
    n_idx = sum(1 for _, _, ix, _, _ in main_draws if ix)
    n_ind = sum(1 for _, _, _, ind, _ in main_draws if ind)
    n_inst = sum(1 for _, i, _, ind, _ in main_draws if not ind and i > 1)
    tot_vtx = sum(vi_direct) or 1

    print(f"\nMAIN pass: {main_ck} ({main_frames} frames, {len(main_eids)} encoders)")
    print(f"  draws/f={n_tot/main_frames:.1f}  indexed={n_idx}/{n_tot} ({n_idx/n_tot:.1%})  indirect={n_ind} ({n_ind/n_tot:.1%})  instanced(>1)={n_inst}")
    print(f"  vertices/draw (count):        p10={pct(v_direct,0.10)}  p50={pct(v_direct,0.50)}  p90={pct(v_direct,0.90)}  mean={sum(v_direct)/max(1,len(v_direct)):.1f}  max={max(v_direct) if v_direct else 0}")
    print(f"  vertices*inst/draw (total):   p10={pct(vi_direct,0.10)}  p50={pct(vi_direct,0.50)}  p90={pct(vi_direct,0.90)}  mean={sum(vi_direct)/max(1,len(vi_direct)):.1f}  vtx/f={tot_vtx/main_frames:.0f}")

    # Per-VS breakdown
    vs_draws = collections.Counter()
    vs_vtx = collections.Counter()
    vs_vlist = collections.defaultdict(list)
    for v, i, ix, ind, vs in main_draws:
        vs_draws[vs] += 1
        if not ind:
            vs_vtx[vs] += v * i
            vs_vlist[vs].append(v * i)

    print("\nTop 10 VS in MAIN by vertex share:")
    print(f"  {'VS':12s} {'draws/f':>8s} {'draw%':>7s} {'vtx/f':>10s} {'vtx%':>7s} {'p10':>6s} {'p50':>6s} {'p90':>7s} {'mean':>8s}")
    for vs, vt in vs_vtx.most_common(10):
        vl = vs_vlist[vs]
        print(f"  {vs:12s} {vs_draws[vs]/main_frames:8.1f} {vs_draws[vs]/n_tot:7.1%} {vt/main_frames:10.0f} {vt/tot_vtx:7.1%} {pct(vl,0.1):6d} {pct(vl,0.5):6d} {pct(vl,0.9):7d} {vt/max(1,len(vl)):8.1f}")

    focus = ["vb1f06157", "ve9d9c742", "v9b1e86f3", "v9b85ce2e", "va48dba2d", "vdccc90ca"]
    print("\nFocus VS comparison (128-reg spilling vs lean 20-36-reg):")
    for vs in focus:
        vt = vs_vtx[vs]
        dr = vs_draws[vs]
        vl = vs_vlist[vs]
        print(f"  {vs:12s} {dr/main_frames:8.1f} {dr/n_tot:7.1%} {vt/main_frames:10.0f} {vt/tot_vtx:7.1%} p50={pct(vl,0.5):6d} p90={pct(vl,0.9):7d}")
    spill_v = vs_vtx["vb1f06157"] + vs_vtx["ve9d9c742"]
    spill_d = vs_draws["vb1f06157"] + vs_draws["ve9d9c742"]
    lean_v = vs_vtx["v9b1e86f3"] + vs_vtx["v9b85ce2e"] + vs_vtx["va48dba2d"]
    lean_d = vs_draws["v9b1e86f3"] + vs_draws["v9b85ce2e"] + vs_draws["va48dba2d"]
    print(f"  128-reg spill (vb1f06157+ve9d9c742): draw_share={spill_d/n_tot:.1%}, vtx_share={spill_v/tot_vtx:.1%} ({spill_v/main_frames:.0f} vtx/f)")
    print(f"  lean 20-reg (v9b1e86f3+v9b85ce2e+va48dba2d): draw_share={lean_d/n_tot:.1%}, vtx_share={lean_v/tot_vtx:.1%} ({lean_v/main_frames:.0f} vtx/f)")

if __name__ == "__main__":
    main()
