#!/usr/bin/env python3
# mem9read.py <run folder> [census run]   (2026-11-15; the frame analysis bundle's memory section)
# Reads a run that took footprint snapshots (fp-<label>.txt, from the mem9 job) and the host's own lines: memstat.tsv (DM_MEMSTAT), vmstat.tsv (the Mac's
# counters each second), game.log's [mem] guest file / [nvn-mtl] memory / [nvn] residency set / [nvn] pool census lines. Each part is marked with what a 16 GB Mac can take
# back under pressure: DROP (clean file pages: dropped, read again later), WRITE+DROP (dirty file pages: written back first, the guest-file hitch), COMPRESS/SWAP
# (anonymous dirty memory), PINNED (wired: the residency set's memory, Metal's GPU allocations, mlock), PURGE (purgeable, reclaimable).
# [census run]: a second run of the same game whose game.log has the pool census, used when the first has none. Optional: runcond.py (RUNCOND_DIR).
import os, re, sys, glob, statistics as st
def _runcond():   # optional: the run-conditions helper (runcond.py) from RUNCOND_DIR or beside this script
    for d in (os.environ.get('RUNCOND_DIR'), os.path.dirname(os.path.abspath(__file__))):
        if d and d not in sys.path: sys.path.insert(0, d)
    import runcond
    return runcond
if len(sys.argv) < 2: sys.exit('usage: mem9read.py <run folder> [census run]')
r = sys.argv[1].rstrip('/'); cr = sys.argv[2].rstrip('/') if len(sys.argv) > 2 else None
try:
    print('conditions:', _runcond().line(r))
except Exception as e: print('conditions: not read', e)
G = 1024.0
def kb(x):
    m = re.match(r'([0-9.]+)\s*(B|KB|MB|GB)', x.strip()); 
    return float(m[1]) * {'B': 1 / 1048576, 'KB': 1 / 1024, 'MB': 1, 'GB': 1024}[m[2]] if m else 0.0
# --- footprint snapshots
CLASS = [(r'IOKit|IOAccelerator|IOSurface|Metal|GPU|AGX', 'Metal/IOKit (driver: wired while resident; PINNED in the residency set)'),
         (r'mapped file', 'mapped files (guest files, archive, romfs): dirty = WRITE+DROP, clean = DROP'),
         (r'Malloc|MALLOC|page table|Untagged|VM_ALLOCATE|Stack|__DATA|Activity|OS Alloc|Deferred|Performance|Kernel Alloc', 'anonymous (heap, VM_ALLOCATE, stacks): COMPRESS/SWAP'),
         (r'__TEXT|__LINKEDIT|__DATA_CONST|dyld|__AUTH|__OBJC|__TPRO', 'code and read-only images: DROP'),
         (r'.', 'other')]
print('--- footprint snapshots (footprint <pid>; MB: dirty = counted in the footprint, clean = droppable, reclaimable = purgeable)')
for f in sorted(glob.glob(os.path.join(r, 'fp-*.txt')), key=os.path.getmtime):
    lab = os.path.basename(f)[3:-4]; rows = []; tot = None; head = ''
    for l in open(f, errors='replace'):
        if 'Footprint:' in l: head = l.strip()
        m = re.match(r'\s*([0-9.]+ [KMG]?B)\s+([0-9.]+ [KMG]?B)\s+([0-9.]+ [KMG]?B)\s+(\d+)\s+(.+?)\s*$', l)
        if m:
            row = (kb(m[1]), kb(m[2]), kb(m[3]), m[5])
            if m[5] == 'TOTAL': tot = row
            else: rows.append(row)
    if not rows: print(f'  {lab}: no categories ({head or "empty"})'); continue
    print(f'  {lab}: {head}')
    rows.sort(key=lambda x: -(x[0] + x[1]))
    for d, c, rc, n in rows[:12]: print(f'    {d:9.0f} dirty {c:8.0f} clean {rc:7.0f} reclaim  {n}')
    cls = {}
    for d, c, rc, n in rows:
        k = next(lbl for pat, lbl in CLASS if re.search(pat, n)); a = cls.setdefault(k, [0, 0, 0]); a[0] += d; a[1] += c; a[2] += rc
    for k, (d, c, rc) in sorted(cls.items(), key=lambda x: -x[1][0]): print(f'    = {d:8.0f} dirty {c:8.0f} clean {rc:7.0f} reclaim: {k}')
    if tot: print(f'    TOTAL {tot[0]:.0f} dirty, {tot[1]:.0f} clean, {tot[2]:.0f} reclaimable')
# --- memstat.tsv
ms = []; hdr = None
try:
    for l in open(os.path.join(r, 'memstat.tsv')):
        if l.startswith('#'): continue
        p = l.rstrip('\n').split('\t')
        if hdr is None: hdr = p; continue
        if len(p) == len(hdr): ms.append(dict(zip(hdr, p)))
except OSError: pass
def num(x, i=0):
    try: return float(str(x).split('/')[i])
    except (ValueError, IndexError): return float('nan')
if ms:
    cols = [('phys_footprint', 0, 'footprint'), ('internal', 0, 'internal (anon: COMPRESS/SWAP)'), ('compressed', 0, 'compressed'), ('graphics', 0, 'graphics ledger (PINNED while resident)'),
            ('metal_alloc', 0, 'Metal allocated'), ('guest', 1, 'guest resident'), ('file', 1, 'file resident'), ('malloc', 2, 'malloc charged'), ('unattributed', 0, 'unattributed')]
    print(f'--- memstat.tsv ({len(ms)} rows, MiB) at 0 / 25 / 50 / 75 / 100 % of the run, then the peak')
    for c, i, nm in cols:
        if c not in hdr: continue
        v = [num(ms[min(int(q * (len(ms) - 1)), len(ms) - 1)].get(c, ''), i) for q in (0, .25, .5, .75, 1)]
        allv = [num(x.get(c, ''), i) for x in ms]; allv = [x for x in allv if x == x]
        print(f'  {nm:42s}' + ''.join(f'{x:9.0f}' for x in v) + f'   peak {max(allv) if allv else float("nan"):.0f}')
# --- vmstat.tsv: wired, compressor, swap rates (16 KB pages)
vv = []
try:
    for l in open(os.path.join(r, 'vmstat.tsv')).read().split('\n')[1:]:
        p = l.split('\t')
        if len(p) >= 9 and p[1].isdigit(): vv.append(p)
except OSError: pass
if len(vv) > 20:
    mb = lambda a, b, k: (int(vv[b][k]) - int(vv[a][k])) * 16 / 1024
    w = [int(x[8]) * 16 / 1024 for x in vv if x[8].isdigit()]; cp = [int(x[6]) * 16 / 1024 for x in vv if x[6].isdigit()]
    n = len(vv); win = [(mb(i, i + 60, 3) / 60, mb(i, i + 60, 4) / 60, vv[i][0]) for i in range(0, n - 60, 10)]
    print(f'--- the Mac ({n} s): wired {w[0]:.0f} -> {w[-1]:.0f} MB (peak {max(w):.0f}); compressor {cp[0]:.0f} -> {cp[-1]:.0f} MB (peak {max(cp):.0f}); swap used {vv[0][7]} -> {vv[-1][7]}')
    print(f'  swap-in {mb(0, -1, 3):.0f} MB, swap-out {mb(0, -1, 4):.0f} MB, pageouts {mb(0, -1, 2):.0f} MB, pageins {mb(0, -1, 1):.0f} MB; busiest 60 s swap-in {max(win)[0]:.2f} MB/s at {max(win)[2]}' if win else '')
# --- the host's lines
lines = open(os.path.join(r, 'game.log'), errors='replace').read().split('\n') if os.path.exists(os.path.join(r, 'game.log')) else []
def last(pat, k=1):
    m = [l for l in lines if pat in l]; return m[-k:] if m else []
print('--- guest file (DM_GUEST_FILE): first after the load, middle, last')
gf = [l for l in lines if '[mem] guest file:' in l]
for l in (gf[min(18, len(gf) - 1)], gf[len(gf) // 2], gf[-1]) if gf else []: print('  ' + l.split('guest file: ', 1)[1][:330])
print('  marks: dirty in memory = WRITE+DROP (written back before it can go: the 30-s hitch); allocated = disk; file pages mapped = DROP when clean')
for tag, pat in (('Metal memory', 'memory up to frame'), ('residency set', 'residency set up to frame'), ('upload staging', 'upload staging blocks'), ('render targets released', 'render targets drawn over and unused')):
    for l in last(pat): print(f'--- {tag}: ' + re.sub(r'^.*?up to frame', 'up to frame', l)[:520])
print('  marks: the residency set\'s allocations are PINNED (wired while resident: the Mac cannot page them); "GPU allocated" vs "resident" is allocated vs used')
cl = last('[nvn] pool census') or (open(os.path.join(cr, 'game.log'), errors='replace').read().split('\n') if cr else [])
cl = [l for l in cl if '[nvn] pool census' in l][-1:]
if cl: print('--- pool census by flags' + ('' if last('[nvn] pool census') else f' (from {cr}: this build has no census)') + ': ' + cl[0].split('pool census ', 1)[1][:700])
else: print('--- pool census: none in this build')
print('  marks: 0x24 CPU_CACHED pools = file pages under guest files (DROP clean / WRITE+DROP dirty), PINNED while in the residency set; 0x22/0x12 write-combined = dirty every frame')
