#!/usr/bin/env python3
"""buf_edges.py <run> (T-301 step 3B, author 2026-12-07): buffer and texture hazards from a cmdlog.tsv captured with DM_NVN_CMDLOG=...:pre=<n>:buf=on (host 3776281f+).

Encoders are taken in eid order (the main command buffer's encode order, one Metal queue on main). Per encoder the host logged merged buffer ranges
(buf rows: q = kind << 4 | access; kind 1 uniform 2 storage 3 vertex 4 index 5 indirect 6 command; access 1 r 2 w 3 rw, +8 merged) and texture reads
(tread rows, with the eid that last wrote the texture: render pass attachments, image writes, and from 3776281f copies and clears into textures).
Writes: buffer ranges with access 2 / 3 (storage 3 = the reflection does not call the binding read-only: an upper bound on writes).
Outputs (in <run>):
  buf_edges.tsv   frame, consumer eid, cons kind, producer eid, prod kind, hazard (raw / waw / war), buffer kinds (cons<-prod), overlap bytes; first edge per pair
  dd_pairs.tsv    consecutive game compute encoders (C, or B holding dispatches): frame, a, b, verdict (serial: b depends on a by buffer or texture; free: no hazard
                  between them; intra flags when a or b reads and writes one range itself), what
Step 3B2 (host after b6e58350, 2026-12-08): buf kind 7 = a step's textures by serial (access 1 r 2 w 3 rw), so same-encoder dispatch pairs are judged by textures and images too;
tread writers with bit 63 are not encoders: bit 62 = a CPU upload at frame (low 32 bits), else the texture's kind when no writer was seen (1 NvPkg = uploaded before the capture
opened, 2 GPU-owned, 3 other host texture, 4 nothing live, 5 other). Serial pairs are split by evidence: exact (a command's write range, a texture or image), or storage-range only
(the storage write side is the whole bound range of a binding the shader stores to: an upper bound on the bytes written).
Report lines: READS (texture reads by writer class: window / pre-window / unknown), BUFREADS (buffer read bytes with a GPU writer vs none = CPU-written),
DD (serial vs hazard-free share), and range counts / overflow / bindless storage.
"""
import collections, os, re, sys

PG = 1 << 16
KN = {1: 'u', 2: 's', 3: 'v', 4: 'i', 5: 'x', 6: 'c'}
TK = {1: 'static (uploaded before the capture opened)', 2: 'GPU-owned, writer not seen', 3: 'other host texture', 4: 'no live entry', 5: 'other object', 0: 'unknown (host before 3B2)'}


def main(run):
    path = os.path.join(run, 'cmdlog.tsv')
    if not os.path.exists(path): print(f'buf_edges: no {path}'); return 1
    hdr = None; enc_kind = {}; enc_fr = {}; bufs = collections.defaultdict(list); texs = collections.defaultdict(list); treads = []; ndisp = collections.Counter(); over = mem = 0; nbuf = 0
    for ln in open(path, errors='replace'):
        if ln.startswith('#'): continue
        f = ln.rstrip('\n').split('\t')
        if hdr is None: hdr = f; continue
        if len(f) < 10: continue
        fr, op, q, cb, fence, arg = int(f[3]), f[4], int(f[5]), int(f[6]), int(f[8]), int(f[9])
        if op == 'enc_begin' and arg >> 8: enc_kind[arg >> 8] = chr(arg & 0xff); enc_fr[arg >> 8] = fr
        elif op == 'buf':
            if q == 0: over += cb; mem += fence; continue
            st = (arg >> 8 & (1 << 40) - 1, arg >> 48)   # step = (eid, dispatch ordinal in it)
            if q >> 4 == 7: texs[st].append((q & 3, cb, cb + fence)); continue   # 3B2: textures by serial
            bufs[st].append((q >> 4, q & 7, cb, cb + fence)); nbuf += 1
        elif op == 'tread' and q != 3: treads.append((fr, arg >> 8, q, cb, fence))
        elif op == 'disp' and arg >> 8: ndisp[arg >> 8] += 1
    if not nbuf: print('buf_edges: no buf rows (capture without :buf=on, or host before 3776281f)')
    # texture reads by writer class
    rc = collections.Counter(); f0 = min(enc_fr.values()) if enc_fr else 0
    for fr, e, q, ser, w in treads:
        if w >> 63: rc[('upload_window' if (w & 0xffffffff) >= f0 else 'upload_pre') if w >> 62 & 1 else ('kind', w & 0xff)] += 1
        else: rc['self' if w == e else 'window' if w in enc_kind else 'pre' if w else ('kind', 0)] += 1
    nr = max(1, sum(rc.values())); P = lambda n: f'{100.0*n/nr:.1f} %'
    print(f"READS texture reads {sum(rc.values())}: GPU writer in window {P(rc['window']+rc['self'])} (self {rc['self']}), GPU writer before the window {P(rc['pre'])}, "
          f"CPU upload in window {P(rc['upload_window'])}, CPU upload in the pre-roll {P(rc['upload_pre'])}")
    print('READS no writer seen: ' + '; '.join(f'{TK[k]} {P(rc["kind", k])}' for k in sorted(TK) if rc['kind', k]))
    # buffer hazards, encoders in eid order
    wr = collections.defaultdict(list)   # page -> [(lo, hi, eid, kind)] writes
    rd = collections.defaultdict(list)   # page -> [(lo, hi, eid, kind)] reads since the page's last write
    pairs = {}; rb = collections.Counter(); intra = set(); exact = set()   # exact: (consumer, producer) with an edge whose write side is not a storage binding's range
    def pages(lo, hi): return range(lo // PG, (hi - 1) // PG + 1) if hi - lo < (1 << 30) else range(0)
    for e in sorted(bufs):   # e = (eid, ordinal): steps in command order
        rs = bufs[e]; mine_w = [(k, lo, hi) for k, a, lo, hi in rs if a & 2]; mine_r = [(k, lo, hi) for k, a, lo, hi in rs if a & 1]
        for k, lo, hi in mine_r:
            if any(lo < h2 and l2 < hi for _, l2, h2 in mine_w): intra.add(e)
            hit = 0
            for p in pages(lo, hi):
                for l2, h2, pe, pk in wr.get(p, ()):
                    ov = min(hi, h2) - max(lo, l2)
                    if ov > 0 and pe != e:
                        hit = 1; pairs.setdefault((e, pe, 'raw'), (KN.get(k, k), KN.get(pk, pk), ov))
                        if pk != 2: exact.add((e, pe))
            rb['gpu' if hit else 'none'] += hi - lo
        for k, lo, hi in mine_w:
            for p in pages(lo, hi):
                for l2, h2, pe, pk in wr.get(p, ()):
                    ov = min(hi, h2) - max(lo, l2)
                    if ov > 0 and pe != e:
                        pairs.setdefault((e, pe, 'waw'), (KN.get(k, k), KN.get(pk, pk), ov))
                        if k != 2 and pk != 2: exact.add((e, pe))
                for l2, h2, pe, pk in rd.get(p, ()):
                    ov = min(hi, h2) - max(lo, l2)
                    if ov > 0 and pe != e:
                        pairs.setdefault((e, pe, 'war'), (KN.get(k, k), KN.get(pk, pk), ov))
                        if k != 2: exact.add((e, pe))
        for k, lo, hi in mine_w:   # this encoder is now the last writer: older writes and reads it covers drop out
            for p in pages(lo, hi):
                wr[p] = [x for x in wr[p] if not (lo <= x[0] and x[1] <= hi)] + [(lo, hi, e, k)]
                rd[p] = [x for x in rd.get(p, ()) if not (lo <= x[0] and x[1] <= hi)]
        for k, lo, hi in mine_r:
            for p in pages(lo, hi):
                l = rd[p]; l.append((lo, hi, e, k))
                if len(l) > 256: del l[:128]   # bounded: the oldest reads of a hot page go (WAR edges to them are lost; counted below)
    with open(os.path.join(run, 'buf_edges.tsv'), 'w') as o:
        o.write('frame\tconsumer\tcons_kind\tproducer\tprod_kind\thazard\tkinds\toverlap_bytes\n')
        for (e, pe, h), (k, pk, ov) in sorted(pairs.items()):
            o.write(f"{enc_fr.get(e[0], '-')}\t{e[0]}.{e[1]}\t{enc_kind.get(e[0], '-')}\t{pe[0]}.{pe[1]}\t{enc_kind.get(pe[0], '-')}\t{h}\t{k}<-{pk}\t{ov}\n")
    hz = collections.Counter(h for _, _, h in pairs)
    tb = sum(rb.values()) or 1
    print(f"BUF ranges {nbuf} in {len(bufs)} encoders, merged on overflow {over}, storage from memory (unresolved) {mem}; edges raw {hz['raw']} waw {hz['waw']} war {hz['war']}; "
          f"encoders reading and writing one range (intra) {len(intra)}")
    print(f"BUFREADS read bytes with an earlier GPU writer in the capture {100.0*rb['gpu']/tb:.1f} %, none (CPU-written or before it) {100.0*rb['none']/tb:.1f} %")
    # consecutive game compute encoders: serial (b depends on a) or hazard-free
    tw = collections.defaultdict(set)   # consumer eid -> producer eids by texture
    for fr, e, q, ser, w in treads:
        if w and w != e and not w >> 63: tw[e].add(w)
    # steps: each game dispatch (eid, ordinal >= 1) of a copy encoder; a built-in compute encoder (C) is one step (eid, 0)
    comp = sorted(s for s in set(bufs) | set(texs) if (enc_kind.get(s[0]) == 'B' and s[1] >= 1) or (enc_kind.get(s[0]) == 'C' and s[1] == 0))
    v = collections.Counter(); vs = collections.Counter(); ev = collections.Counter()
    def tex_hz(a, b):   # b depends on a through a texture or image: a writes what b reads or writes, or b writes what a reads
        ta, tb = texs.get(a, ()), texs.get(b, ())
        return any(l1 < h2 and l2 < h1 and (x & 2 or y & 2) for x, l1, h1 in ta for y, l2, h2 in tb)
    with open(os.path.join(run, 'dd_pairs.tsv'), 'w') as o:
        o.write('frame\ta\tb\tverdict\twhat\tintra\n')
        byc = collections.defaultdict(set)
        for (c, p, h) in pairs: byc[c, p].add(h)
        for a, b in zip(comp, comp[1:]):
            if enc_fr.get(a[0]) != enc_fr.get(b[0]) or any(enc_kind.get(x) == 'R' for x in range(a[0] + 1, b[0])): continue   # D->D only: adjacent, no render pass between
            same = a[0] == b[0]
            why = sorted(byc.get((b, a), ())) + (['tex'] if tex_hz(a, b) or (not same and a[0] in tw[b[0]]) else [])   # tw: per-encoder treads (covers hosts before 3B2)
            vd = 'serial' if why else 'free'; v[vd] += 1; vs['same_enc' if same else 'cross_enc', vd] += 1
            if why: ev['tex' if 'tex' in why else 'exact_buf' if (b, a) in exact else 'storage_range'] += 1   # storage_range: only a storage binding's whole range says they touch
            o.write(f"{enc_fr.get(b[0])}\t{a[0]}.{a[1]}\t{b[0]}.{b[1]}\t{vd}\t{','.join(why) or '-'}\t{int(a in intra or b in intra)}\n")
    n = max(1, sum(v.values()))
    print(f"DD adjacent compute encoder pairs {sum(v.values())}: serial {v['serial']} ({100.0*v['serial']/n:.1f} %), hazard-free {v['free']} ({100.0*v['free']/n:.1f} %); "
          f"same encoder: serial {vs['same_enc','serial']} free {vs['same_enc','free']}; across encoders: serial {vs['cross_enc','serial']} free {vs['cross_enc','free']} "
          f"({'textures per step: same-encoder pairs judge textures and images too' if texs else 'no kind-7 rows: same-encoder pairs judge buffers only'})")
    ns = max(1, v['serial'])
    print(f"DDEVIDENCE serial pairs {v['serial']}: texture / image {ev['tex']} ({100.0*ev['tex']/ns:.1f} %), exact buffer range {ev['exact_buf']} ({100.0*ev['exact_buf']/ns:.1f} %), "
          f"storage range only (upper bound) {ev['storage_range']} ({100.0*ev['storage_range']/ns:.1f} %); steps with texture rows {len(texs)}")
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]) if len(sys.argv) > 1 else (print(__doc__) or 2))
