#!/usr/bin/env python3
# T-367: list an NVN shader image, or extract the files of chosen keys (by 8/16-hex prefix) into a folder.
# imgx.py ls <img> <out.txt> | imgx.py x <img> <prefixes.txt> <outdir>
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import romfs
cmd, img = sys.argv[1], sys.argv[2]
names = [n for n, k in romfs.Image(img).children(0)]
if cmd == 'ls':
    open(sys.argv[3], 'w').write('\n'.join(sorted(names)) + '\n'); print(len(names), 'names')
else:
    pre = [l.strip() for l in open(sys.argv[3]) if l.strip()]
    out = sys.argv[4]; os.makedirs(out, exist_ok=True)
    want = [n for n in names if any(n.startswith(p) for p in pre) and not n.endswith('_bp.metallib')]
    tot = 0
    for n in want:
        with romfs.open(os.path.join(img, n), 'rb') as f: b = f.read()
        open(os.path.join(out, n), 'wb').write(b); tot += len(b)
    print(len(want), 'files', tot, 'bytes')
