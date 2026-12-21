#!/usr/bin/env python3
"""Summarize per-draw vertex/instance counts from DM_NVN_CMDLOG draw rows.
Usage: summarize_draws.py <cmdlog.tsv> [label] [--focus]
Computes p10/p50/p90 vertices/draw (and vertices*instances/draw) in the primary
draw-heavy render pass (or the pass matching [label]), indexed vs non-indexed
vs indirect counts, and top VS by vertex share.
"""
import sys
import collections

OOT_FOCUS_VS = ["vb1f06157", "ve9d9c742", "v9b1e86f3", "v9b85ce2e", "va48dba2d", "vdccc90ca"]
OOT_SPILL_VS = ("vb1f06157", "ve9d9c742")
OOT_LEAN_VS = ("v9b1e86f3", "v9b85ce2e", "va48dba2d")


def pct(v, q):
    if not v:
        return 0
    v = sorted(v)
    return v[min(len(v) - 1, int(q * len(v)))]


def summarize(cmdlog_path, label=None, top_n=10):
    """Parse cmdlog draw rows and return a structured summary dict."""
    enc_info = {}
    draws_by_eid = collections.defaultdict(list)
    total_draw_rows = 0
    has_deltas = False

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
                if (fence >> 32) != 0:
                    has_deltas = True
                inst = fence & 0xffffffff
                vs = cols[7]
                draws_by_eid[eid].append((vtx, inst, indexed, indirect, vs))

    if total_draw_rows == 0:
        return {
            "label": label or cmdlog_path,
            "render_encoders": len(enc_info),
            "total_draws": 0,
            "total_vtx": 0,
            "has_deltas": False,
            "passes_top": [],
            "primary_pass": None,
            "draw_stats": None,
            "top_vs": [],
            "focus_vs": None,
        }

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

    if not ck_eids:
        return {
            "label": label or cmdlog_path,
            "render_encoders": len(enc_info),
            "total_draws": total_draw_rows,
            "total_vtx": 0,
            "has_deltas": has_deltas,
            "passes_top": [],
            "primary_pass": None,
            "draw_stats": None,
            "top_vs": [],
            "focus_vs": None,
        }

    # Build top passes ranked by total draws, then total vertices
    passes_top = []
    for ck in sorted(ck_eids, key=lambda c: (-ck_draws[c], -ck_vtx[c]))[:5]:
        n_enc = len(ck_eids[ck])
        n_fr = len({enc_info[e][0] for e in ck_eids[ck]}) or 1
        passes_top.append({
            "ckey": ck,
            "eids": n_enc,
            "frames": n_fr,
            "draws": ck_draws[ck],
            "draws_per_frame": ck_draws[ck] / n_fr,
            "vtx": ck_vtx[ck],
            "vtx_per_frame": ck_vtx[ck] / n_fr,
        })

    # Select primary pass: match explicit label if it matches a ckey, else auto-detect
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

    v_direct = [v for v, i, ix, ind, vs in main_draws if not ind]
    vi_direct = [v * i for v, i, ix, ind, vs in main_draws if not ind]
    n_tot = len(main_draws)
    n_idx = sum(1 for _, _, ix, _, _ in main_draws if ix)
    n_ind = sum(1 for _, _, _, ind, _ in main_draws if ind)
    n_inst = sum(1 for _, i, _, ind, _ in main_draws if not ind and i > 1)
    tot_vtx_raw = sum(vi_direct)
    tot_vtx = tot_vtx_raw or 1

    draw_stats = {
        "ckey": main_ck,
        "frames": main_frames,
        "encoders": len(main_eids),
        "total_draws": n_tot,
        "draws_per_frame": n_tot / main_frames,
        "indexed": n_idx,
        "indexed_pct": n_idx / max(1, n_tot),
        "indirect": n_ind,
        "indirect_pct": n_ind / max(1, n_tot),
        "instanced": n_inst,
        "vtx_p10": pct(v_direct, 0.10),
        "vtx_p50": pct(v_direct, 0.50),
        "vtx_p90": pct(v_direct, 0.90),
        "vtx_mean": sum(v_direct) / max(1, len(v_direct)),
        "vtx_max": max(v_direct) if v_direct else 0,
        "vi_p10": pct(vi_direct, 0.10),
        "vi_p50": pct(vi_direct, 0.50),
        "vi_p90": pct(vi_direct, 0.90),
        "vi_mean": sum(vi_direct) / max(1, len(vi_direct)),
        "vtx_per_frame": tot_vtx_raw / main_frames,
    }

    vs_draws = collections.Counter()
    vs_vtx = collections.Counter()
    vs_vlist = collections.defaultdict(list)
    for v, i, ix, ind, vs in main_draws:
        vs_draws[vs] += 1
        if not ind:
            vs_vtx[vs] += v * i
            vs_vlist[vs].append(v * i)

    top_vs = []
    for vs, vt in vs_vtx.most_common(top_n):
        vl = vs_vlist[vs]
        top_vs.append({
            "vs": vs,
            "draws": vs_draws[vs],
            "draws_per_frame": vs_draws[vs] / main_frames,
            "draw_share": vs_draws[vs] / max(1, n_tot),
            "vtx": vt,
            "vtx_per_frame": vt / main_frames,
            "vtx_share": vt / tot_vtx,
            "p10": pct(vl, 0.10),
            "p50": pct(vl, 0.50),
            "p90": pct(vl, 0.90),
            "mean": vt / max(1, len(vl)),
        })

    focus_vs = None
    if any(k in vs_draws for k in OOT_FOCUS_VS):
        rows = []
        for vs in OOT_FOCUS_VS:
            vt = vs_vtx[vs]
            dr = vs_draws[vs]
            vl = vs_vlist[vs]
            rows.append({
                "vs": vs,
                "draws_per_frame": dr / main_frames,
                "draw_share": dr / max(1, n_tot),
                "vtx_per_frame": vt / main_frames,
                "vtx_share": vt / tot_vtx,
                "p50": pct(vl, 0.50),
                "p90": pct(vl, 0.90),
            })
        spill_v = sum(vs_vtx[k] for k in OOT_SPILL_VS)
        spill_d = sum(vs_draws[k] for k in OOT_SPILL_VS)
        lean_v = sum(vs_vtx[k] for k in OOT_LEAN_VS)
        lean_d = sum(vs_draws[k] for k in OOT_LEAN_VS)
        focus_vs = {
            "rows": rows,
            "spill_draw_share": spill_d / max(1, n_tot),
            "spill_vtx_share": spill_v / tot_vtx,
            "spill_vtx_per_frame": spill_v / main_frames,
            "lean_draw_share": lean_d / max(1, n_tot),
            "lean_vtx_share": lean_v / tot_vtx,
            "lean_vtx_per_frame": lean_v / main_frames,
        }

    return {
        "label": label or cmdlog_path,
        "render_encoders": len(enc_info),
        "total_draws": total_draw_rows,
        "total_vtx": sum(ck_vtx.values()),
        "has_deltas": has_deltas,
        "passes_top": passes_top,
        "primary_pass": main_ck,
        "draw_stats": draw_stats,
        "top_vs": top_vs,
        "focus_vs": focus_vs,
    }


def main():
    args = [a for a in sys.argv[1:] if a != "--focus"]
    force_focus = "--focus" in sys.argv[1:]
    if not args:
        print("usage: summarize_draws.py <cmdlog.tsv> [label] [--focus]", file=sys.stderr)
        sys.exit(2)
    path = args[0]
    label = args[1] if len(args) > 1 else None
    res = summarize(path, label=label)

    print(f"=== T-363 draw summary: {res['label']} ===")
    print(f"render encoders (gpu_enc R): {res['render_encoders']}, total draw rows: {res['total_draws']}, has_deltas: {res['has_deltas']}")
    if res["total_draws"] == 0 or not res["draw_stats"]:
        print("NO draw rows found (expected on pre-T-363 cmdlog).")
        return

    print("Top 5 render passes by draw count:")
    for p in res["passes_top"]:
        print(f"  {p['ckey']:24s}  eids={p['eids']:4d}  frames={p['frames']:3d}  draws/f={p['draws_per_frame']:6.1f}  vtx/f={p['vtx_per_frame']:10.0f}")

    ds = res["draw_stats"]
    print(f"\nPrimary pass: {ds['ckey']} ({ds['frames']} frames, {ds['encoders']} encoders)")
    print(f"  draws/f={ds['draws_per_frame']:.1f}  indexed={ds['indexed']}/{ds['total_draws']} ({ds['indexed_pct']:.1%})  indirect={ds['indirect']} ({ds['indirect_pct']:.1%})  instanced(>1)={ds['instanced']}")
    print(f"  vertices/draw (count):        p10={ds['vtx_p10']}  p50={ds['vtx_p50']}  p90={ds['vtx_p90']}  mean={ds['vtx_mean']:.1f}  max={ds['vtx_max']}")
    print(f"  vertices*inst/draw (total):   p10={ds['vi_p10']}  p50={ds['vi_p50']}  p90={ds['vi_p90']}  mean={ds['vi_mean']:.1f}  vtx/f={ds['vtx_per_frame']:.0f}")

    print(f"\nTop {len(res['top_vs'])} VS in primary pass by vertex share:")
    print(f"  {'VS':12s} {'draws/f':>8s} {'draw%':>7s} {'vtx/f':>10s} {'vtx%':>7s} {'p10':>6s} {'p50':>6s} {'p90':>7s} {'mean':>8s}")
    for r in res["top_vs"]:
        print(f"  {r['vs']:12s} {r['draws_per_frame']:8.1f} {r['draw_share']:7.1%} {r['vtx_per_frame']:10.0f} {r['vtx_share']:7.1%} {r['p10']:6d} {r['p50']:6d} {r['p90']:7d} {r['mean']:8.1f}")

    if res["focus_vs"] and (force_focus or True):
        fv = res["focus_vs"]
        print("\nFocus VS comparison (128-reg spilling vs lean 20-36-reg):")
        for r in fv["rows"]:
            print(f"  {r['vs']:12s} {r['draws_per_frame']:8.1f} {r['draw_share']:7.1%} {r['vtx_per_frame']:10.0f} {r['vtx_share']:7.1%} p50={r['p50']:6d} p90={r['p90']:7d}")
        print(f"  128-reg spill (vb1f06157+ve9d9c742): draw_share={fv['spill_draw_share']:.1%}, vtx_share={fv['spill_vtx_share']:.1%} ({fv['spill_vtx_per_frame']:.0f} vtx/f)")
        print(f"  lean 20-reg (v9b1e86f3+v9b85ce2e+va48dba2d): draw_share={fv['lean_draw_share']:.1%}, vtx_share={fv['lean_vtx_share']:.1%} ({fv['lean_vtx_per_frame']:.0f} vtx/f)")


if __name__ == "__main__":
    main()
