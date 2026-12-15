#!/usr/bin/env python3
# T-350 (author 12-14): flatten main/b3 libraries for the Air job (runs on the iMac in ~/kit/t350). Per game: keys whose _b.metallib differs between arms (+ force list),
# copy <key>_* files to flat/<game>/<arm>/, write flat/manifest.tsv: game key stage entry tg same|diff. flatten.py
import sys, os, glob, json, shutil, filecmp
sys.path.insert(0, os.path.expanduser("~/kit/t350/main/dm/tools")); import shader_lib
T = os.path.expanduser("~/kit/t350"); F = T + "/flat"; shutil.rmtree(F, ignore_errors=True); os.makedirs(F)
force = set(open(T + "/keys/force.txt").read().split())
src = {"oot": "out2/%s-oot", "prag": "out/%s-prag", "dk": "out2/%s-dk", "sr": "out2/%s-sr", "orb": "out2/%s-orb"}
M = open(F + ".manifest.tsv", "w")
for g, pat in src.items():
    V = {a: shader_lib.view(glob.glob(f"{T}/{pat % a}/lib/b-*.img")[0][:-4]) for a in ("main", "b3")}
    n = d = 0
    for p in sorted(V["main"].glob("*_b.metallib")):
        k = p.name[:16]; q = V["b3"] / p.name; n += 1
        if not q.exists(): print("missing b3", g, k); continue
        same = p.read_bytes() == q.read_bytes()
        if same and k not in force: continue
        d += not same
        j = json.loads((V["main"] / f"{k}_b.json").read_text()); tg = j.get("threadgroup_size") or ""
        if isinstance(tg, list): tg = "x".join(map(str, tg))
        M.write('\t'.join([g, k, str(j.get('stage')), j.get('entry') or '', str(tg), 'same' if same else 'diff']) + '\n')
        for a in ("main", "b3"):
            os.makedirs(f"{F}/{g}/{a}", exist_ok=True)
            for f in V[a].glob(k + "_*"): open(f"{F}/{g}/{a}/{f.name}", "wb").write(f.read_bytes())
    print(g, "keys", n, "differ", d)
