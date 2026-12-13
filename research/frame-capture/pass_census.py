#!/usr/bin/env python3
"""Render-pass census of one frame_capture.py run (T-330): passes.tsv, edges.tsv, reads.tsv in the run folder.
usage: pass_census.py <run dir> [sum]                       per-frame encoder counts, render passes by whole-time bucket, and split / same_att / idle_class / role / kind / alias shares
       pass_census.py <run dir> tiny [limit_us=20] [top=18]  render passes under limit_us grouped by label / loadstore / split / same_att, with their neighbours and hazards"""
import csv, sys, re, os, collections as C
if len(sys.argv) < 2: sys.exit(__doc__)
W = os.path.join(os.path.abspath(sys.argv[1]), "")
run = ""
mode = sys.argv[2] if len(sys.argv) > 2 else "sum"

def rows(f):
    with open(W + f) as fh:
        return list(csv.DictReader((l for l in fh if not l.startswith("#")), delimiter="\t"))

P = rows("passes.tsv")
frames = sorted({r["frame"] for r in P})
NF = len(frames)
byf = C.defaultdict(list)
for r in P:
    byf[r["frame"]].append(r)
for f in byf:
    byf[f].sort(key=lambda r: int(r["eid"]))

def fl(x):
    try: return float(x)
    except: return 0.0

def whole(r):
    return fl(r["vertex_ms"]) + fl(r["frag_ms"]) + fl(r["ls_ms"])

def bucket(us):
    return "<20" if us < 20 else "20-50" if us < 50 else "50-200" if us < 200 else ">200"

E = C.defaultdict(list)
for e in rows("edges.tsv"):
    E[(e["frame"], e["consumer"])].append(e)
RD = C.defaultdict(set)
for x in rows("reads.tsv"):
    RD[(x["frame"], x["consumer"])].add(x["writer"])

def norm(l):
    return re.sub(r" d\d+$", "", re.sub(r"^p\d+ ", "", l))

print(os.path.basename(W.rstrip("/")), "frames", NF, "R/f", sum(r["kind"] == "R" for r in P) / NF,
      "all enc/f", len(P) / NF)
if mode == "sum":
    B = C.defaultdict(lambda: [0, 0.0, 0.0])
    for r in P:
        if r["kind"] != "R": continue
        w = whole(r); b = bucket(w * 1000)
        B[b][0] += 1; B[b][1] += fl(r["vertex_ms"]); B[b][2] += w
    for b in ["<20", "20-50", "50-200", ">200"]:
        n, a, w = B[b]
        print(f"bucket {b}: n/f {n/NF:.1f} stage_a ms/f {a/NF:.3f} whole ms/f {w/NF:.3f}")
    for col in ["split", "same_att", "idle_class", "role", "kind", "alias"]:
        c = C.Counter(r[col] for r in P if r["kind"] == "R")
        print(col, [(k, round(v / NF, 1)) for k, v in c.most_common(8)])
if mode == "tiny":
    lim = float(sys.argv[3]) if len(sys.argv) > 3 else 20
    G = C.defaultdict(lambda: [0, 0.0, 0.0, C.Counter(), C.Counter(), C.Counter(), C.Counter(), C.Counter()])
    for f in frames:
        L = byf[f]
        for i, r in enumerate(L):
            if r["kind"] != "R" or whole(r) * 1000 >= lim: continue
            prv = L[i - 1] if i else None
            nxt = L[i + 1] if i + 1 < len(L) else None
            k = (norm(r["label"]), r["loadstore"], r["split"], r["same_att"])
            g = G[k]
            g[0] += 1; g[1] += fl(r["vertex_ms"]); g[2] += whole(r)
            g[3][(prv["kind"] + ":" + norm(prv["label"])[:22]) if prv else "-"] += 1
            g[4][(nxt["kind"] + ":" + norm(nxt["label"])[:22]) if nxt else "-"] += 1
            hz = sorted({e["hazard"] for e in E[(f, r["eid"])] if prv and e["producer"] == prv["eid"]})
            g[5]["/".join(hz) or "none"] += 1
            g[6]["rd_prev" if prv and prv["eid"] in RD[(f, r["eid"])] else "no_rd"] += 1
            rn = nxt and r["eid"] in RD[(f, nxt["eid"])]
            g[7]["next_rds" if rn else "-"] += 1
    tot = sum(g[0] for g in G.values())
    print("tiny n/f", tot / NF, "stage_a", sum(g[1] for g in G.values()) / NF, "whole", sum(g[2] for g in G.values()) / NF)
    for k, g in sorted(G.items(), key=lambda kv: -kv[1][0])[:int(sys.argv[4]) if len(sys.argv) > 4 else 18]:
        print(f"{g[0]/NF:5.1f}/f a={g[1]/NF:.3f} w={g[2]/NF:.3f} {k}")
        print("   prev", g[3].most_common(2), "next", g[4].most_common(2))
        print("   hz", g[5].most_common(3), g[6].most_common(2), g[7].most_common(2))
