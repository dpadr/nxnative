#!/usr/bin/env python3
"""Render-pass census of one frame_capture.py run (T-330): passes.tsv, edges.tsv, reads.tsv in the run folder.
usage: pass_census.py <run dir> [sum]                       per-frame encoder counts, render passes by whole-time bucket, and split / same_att / idle_class / role / kind / alias shares
       pass_census.py <run dir> tiny [limit_us=20] [top=18]  render passes under limit_us grouped by label / loadstore / split / same_att, with their neighbours and hazards"""
import csv
import sys
import re
import os
import collections as C


def _rows(run_dir, fname):
    path = os.path.join(os.path.abspath(run_dir), fname)
    with open(path) as fh:
        return list(csv.DictReader((l for l in fh if not l.startswith("#")), delimiter="\t"))


def _fl(x):
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def _whole(r):
    if "vertex_ms" in r or "frag_ms" in r or "ls_ms" in r:
        return _fl(r.get("vertex_ms")) + _fl(r.get("frag_ms")) + _fl(r.get("ls_ms"))
    if "gpu_b" in r and "gpu_e" in r:
        gb, ge = _fl(r["gpu_b"]), _fl(r["gpu_e"])
        return (ge - gb) / 1e6 if (gb > 0 and ge >= gb) else 0.0
    return 0.0


def _bucket(us):
    return "<20" if us < 20 else "20-50" if us < 50 else "50-200" if us < 200 else ">200"


def _norm(l):
    return re.sub(r" d\d+$", "", re.sub(r"^p\d+ ", "", l))


def census_summary(run_dir):
    """Return structured render-pass census summary for one frame_capture.py run directory."""
    run_abs = os.path.abspath(run_dir)
    P = _rows(run_abs, "passes.tsv")
    frames = sorted({r["frame"] for r in P})
    nf = len(frames) or 1
    n_render = sum(r["kind"] == "R" for r in P)
    B = C.defaultdict(lambda: [0, 0.0, 0.0])
    for r in P:
        if r["kind"] != "R":
            continue
        w = _whole(r)
        b = _bucket(w * 1000)
        B[b][0] += 1
        B[b][1] += _fl(r.get("vertex_ms"))
        B[b][2] += w

    buckets = {}
    for b in ["<20", "20-50", "50-200", ">200"]:
        n, a, w = B[b]
        buckets[b] = {
            "count_per_frame": n / nf,
            "stage_a_ms_per_frame": a / nf,
            "whole_ms_per_frame": w / nf,
        }

    columns = {}
    for col in ["split", "same_att", "idle_class", "role", "kind", "alias"]:
        c = C.Counter(r.get(col, "-") for r in P if r["kind"] == "R")
        columns[col] = [(k, round(v / nf, 1)) for k, v in c.most_common(8)]

    return {
        "run_name": os.path.basename(run_abs),
        "frames": len(frames),
        "r_per_frame": n_render / nf,
        "all_enc_per_frame": len(P) / nf,
        "buckets": buckets,
        "columns": columns,
    }


def census_tiny(run_dir, limit_us=20.0, top=18):
    """Return structured summary of render passes under limit_us with neighbours and hazards."""
    run_abs = os.path.abspath(run_dir)
    P = _rows(run_abs, "passes.tsv")
    frames = sorted({r["frame"] for r in P})
    nf = len(frames) or 1
    byf = C.defaultdict(list)
    for r in P:
        byf[r["frame"]].append(r)
    for f in byf:
        byf[f].sort(key=lambda r: int(r["eid"]))

    E = C.defaultdict(list)
    for e in _rows(run_abs, "edges.tsv"):
        E[(e["frame"], e["consumer"])].append(e)
    RD = C.defaultdict(set)
    for x in _rows(run_abs, "reads.tsv"):
        RD[(x["frame"], x["consumer"])].add(x["writer"])

    G = C.defaultdict(lambda: [0, 0.0, 0.0, C.Counter(), C.Counter(), C.Counter(), C.Counter(), C.Counter()])
    for f in frames:
        L = byf[f]
        for i, r in enumerate(L):
            if r["kind"] != "R" or _whole(r) * 1000 >= limit_us:
                continue
            prv = L[i - 1] if i else None
            nxt = L[i + 1] if i + 1 < len(L) else None
            k = (_norm(r["label"]), r["loadstore"], r["split"], r["same_att"])
            g = G[k]
            g[0] += 1
            g[1] += _fl(r.get("vertex_ms"))
            g[2] += _whole(r)
            g[3][(prv["kind"] + ":" + _norm(prv["label"])[:22]) if prv else "-"] += 1
            g[4][(nxt["kind"] + ":" + _norm(nxt["label"])[:22]) if nxt else "-"] += 1
            hz = sorted({e["hazard"] for e in E[(f, r["eid"])] if prv and e["producer"] == prv["eid"]})
            g[5]["/".join(hz) or "none"] += 1
            g[6]["rd_prev" if prv and prv["eid"] in RD[(f, r["eid"])] else "no_rd"] += 1
            rn = nxt and r["eid"] in RD[(f, nxt["eid"])]
            g[7]["next_rds" if rn else "-"] += 1

    tot = sum(g[0] for g in G.values())
    groups = []
    for k, g in sorted(G.items(), key=lambda kv: -kv[1][0])[:top]:
        groups.append({
            "key": k,
            "count_per_frame": g[0] / nf,
            "stage_a_ms_per_frame": g[1] / nf,
            "whole_ms_per_frame": g[2] / nf,
            "prev": g[3].most_common(2),
            "next": g[4].most_common(2),
            "hazards": g[5].most_common(3),
            "rd_prev": g[6].most_common(2),
            "next_rds": g[7].most_common(2),
        })

    return {
        "run_name": os.path.basename(run_abs),
        "frames": len(frames),
        "r_per_frame": sum(r["kind"] == "R" for r in P) / nf,
        "all_enc_per_frame": len(P) / nf,
        "limit_us": limit_us,
        "tiny_per_frame": tot / nf,
        "stage_a_ms_per_frame": sum(g[1] for g in G.values()) / nf,
        "whole_ms_per_frame": sum(g[2] for g in G.values()) / nf,
        "groups": groups,
    }


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    run_dir = sys.argv[1]
    mode = sys.argv[2] if len(sys.argv) > 2 else "sum"
    if mode == "sum":
        s = census_summary(run_dir)
        print(s["run_name"], "frames", s["frames"], "R/f", s["r_per_frame"], "all enc/f", s["all_enc_per_frame"])
        for b in ["<20", "20-50", "50-200", ">200"]:
            d = s["buckets"][b]
            print(f"bucket {b}: n/f {d['count_per_frame']:.1f} stage_a ms/f {d['stage_a_ms_per_frame']:.3f} whole ms/f {d['whole_ms_per_frame']:.3f}")
        for col, vals in s["columns"].items():
            print(col, vals)
    elif mode == "tiny":
        lim = float(sys.argv[3]) if len(sys.argv) > 3 else 20.0
        top = int(sys.argv[4]) if len(sys.argv) > 4 else 18
        s = census_tiny(run_dir, limit_us=lim, top=top)
        print(s["run_name"], "frames", s["frames"], "R/f", s["r_per_frame"], "all enc/f", s["all_enc_per_frame"])
        print("tiny n/f", s["tiny_per_frame"], "stage_a", s["stage_a_ms_per_frame"], "whole", s["whole_ms_per_frame"])
        for g in s["groups"]:
            print(f"{g['count_per_frame']:5.1f}/f a={g['stage_a_ms_per_frame']:.3f} w={g['whole_ms_per_frame']:.3f} {g['key']}")
            print("   prev", g["prev"], "next", g["next"])
            print("   hz", g["hazards"], g["rd_prev"], g["next_rds"])
    else:
        s = census_summary(run_dir)
        print(s["run_name"], "frames", s["frames"], "R/f", s["r_per_frame"], "all enc/f", s["all_enc_per_frame"])


if __name__ == "__main__":
    main()
