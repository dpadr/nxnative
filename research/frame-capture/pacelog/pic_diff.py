#!/usr/bin/env python3
"""pic_diff.py <shots dir> <even-arm frames> <odd-arm frames>  (T-326 vertex-stage-stall, author 2026-12-13; no PIL: sips -> BMP, parsed here)
Frames are comma lists; files <dir>/shot-<f>.png (DM_NVN_SHOT=...:<dir>/shot-%d.png). Every pair of pictures is compared: dHash distance (9x8 grey, 64 bits),
mean |RGB| difference (0-255) and % of pixels whose largest channel difference is > 8. Pairs within an arm are the null (the still's own animation);
pairs across arms are the test. A cross-arm distribution above the within-arm one is a visual difference (report it, not a win)."""
import os, struct, subprocess, sys, tempfile, itertools, statistics as S

D = sys.argv[1]; EV = [int(x) for x in sys.argv[2].split(',') if x]; OD = [int(x) for x in sys.argv[3].split(',') if x]
TMP = tempfile.mkdtemp(prefix='t326pic-')
def bmp(png, size=None):
    out = os.path.join(TMP, os.path.basename(png) + ('-%dx%d' % size if size else '') + '.bmp')
    cmd = ['sips', '-s', 'format', 'bmp'] + (['-z', str(size[1]), str(size[0])] if size else []) + [png, '--out', out]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    b = open(out, 'rb').read(); off, = struct.unpack_from('<I', b, 10); w, h = struct.unpack_from('<ii', b, 18); bpp, = struct.unpack_from('<H', b, 28)
    bp = bpp // 8; stride = (w * bp + 3) & ~3; h = abs(h)
    rows = [b[off + y * stride: off + y * stride + w * bp] for y in range(h)]
    return w, h, bp, rows
def dhash(png):
    w, h, bp, rows = bmp(png, (9, 8)); bits = 0
    for r in rows:
        g = [0.114 * r[i] + 0.587 * r[i + 1] + 0.299 * r[i + 2] for i in range(0, 9 * bp, bp)]   # BMP is BGR(A)
        for x in range(8): bits = bits << 1 | (g[x] > g[x + 1])
    return bits
full = {}
def pix(f):
    if f not in full: full[f] = bmp(os.path.join(D, 'shot-%d.png' % f))
    return full[f]
def cmp(a, b):
    wa, ha, bp, ra = pix(a); wb, hb, bq, rb = pix(b)
    if (wa, ha, bp) != (wb, hb, bq): return None
    tot = 0; big = 0; n = 0
    for x, y in zip(ra, rb):
        for i in range(0, wa * bp, bp):
            d0 = abs(x[i] - y[i]); d1 = abs(x[i + 1] - y[i + 1]); d2 = abs(x[i + 2] - y[i + 2])
            tot += d0 + d1 + d2; n += 1
            if max(d0, d1, d2) > 8: big += 1
    return tot / (3 * n), 100 * big / n
hs = {f: dhash(os.path.join(D, 'shot-%d.png' % f)) for f in EV + OD}
res = {'within A': [], 'within B': [], 'across': []}
for a, b in itertools.combinations(sorted(EV + OD), 2):
    kind = 'within A' if a in EV and b in EV else 'within B' if a in OD and b in OD else 'across'
    c = cmp(a, b)
    if c is None: print('size differs %d %d' % (a, b)); continue
    res[kind].append((bin(hs[a] ^ hs[b]).count('1'), c[0], c[1]))
    print('%-8s f%-6d f%-6d dhash %2d  mean|RGB| %.3f  px>8 %.3f %%' % (kind, a, b, res[kind][-1][0], c[0], c[1]))
for k, v in res.items():
    if v: print('%-8s n %2d  dhash med %.1f max %d  mean|RGB| med %.3f max %.3f  px>8 med %.3f %% max %.3f %%' % (k, len(v), S.median(x[0] for x in v), max(x[0] for x in v),
          S.median(x[1] for x in v), max(x[1] for x in v), S.median(x[2] for x in v), max(x[2] for x in v)))
