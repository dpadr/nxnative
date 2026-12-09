# T-301 Q2: join MST metal-gpu-intervals to the capture's gpu_enc rows.
# Key: (commit serial c<N>, encoder label, ordinal within that pair). MST encoder = rows grouped by encoder-id.
import sys, csv, statistics as st, collections as C
mst_tsv, cmdlog = sys.argv[1], sys.argv[2]
enc = {}
for r in csv.DictReader(open(mst_tsv), delimiter='\t'):
    if not r['process'].startswith('dmhost'): continue
    lab = r['event-label'].split(' & ')[0]
    if ':' not in lab or not lab.startswith('f'): continue
    fc, el = lab.split(':', 1)
    f, c = fc[1:].split('.c')
    s = int(r['start']); e = s + int(r['duration'])
    k = r['encoder-id']
    if k not in enc: enc[k] = [int(f), int(c), el, s, e, set()]
    else: enc[k][3] = min(enc[k][3], s); enc[k][4] = max(enc[k][4], e)
    enc[k][5].add(r['channel-name'])
mst = C.defaultdict(list)
for k, (f, c, el, s, e, ch) in enc.items(): mst[(c, el)].append((s, e, f, ch))
for v in mst.values(): v.sort()
mframes = {v[2] for vs in mst.values() for v in vs}
if not mframes:   # the trace holds no encoder the capture labeled: it recorded outside the DM_NVN_CMDLOG window (12-07 dk)
    sys.exit(f"[RED] mst_join: no dmhost encoder labeled f<frame>.c<serial> in {mst_tsv}: the trace recorded outside the CMDLOG window, no clock offset")
cap = C.defaultdict(list)
for line in open(cmdlog):
    if line.startswith('#') or line.startswith('t_ns'): continue
    p = line.rstrip('\n').split('\t')
    if len(p) < 10 or p[4] != 'gpu_enc': continue
    fr = int(p[3])
    if fr not in mframes: continue
    t, fe = int(p[0]), int(p[8])
    cap[(int(p[6]), p[7])].append((t, fe, fr, int(p[9]) >> 8))
for v in cap.values(): v.sort(key=lambda x: (x[3]))
ncap = sum(len(v) for v in cap.values()); nmst = sum(1 for vs in mst.values() for v in vs if v[2] in mframes)
joined, offs, ends, durd = 0, [], [], []
mst_busy = C.defaultdict(list); cap_busy = C.defaultdict(list); jns = tns = 0   # capture encoder GPU ns: joined / all (Phase 4.1)
for key, cv in cap.items():
    mv = mst.get(key, [])
    for i, (t, fe, fr, eid) in enumerate(cv):
        if t > 1 and fe > 1: cap_busy[fr].append((t, fe)); tns += fe - t
        if i < len(mv):
            joined += 1
            if t > 1 and fe > 1: jns += fe - t
            s, e, _, _ = mv[i]
            if t > 1: offs.append(t - s)
            if fe > 1: ends.append(fe - e)
            if t > 1 and fe > 1: durd.append(((fe - t) - (e - s)) / 1e3)
for vs in mst.values():
    for s, e, f, ch in vs: mst_busy[f].append((s, e))
def union(iv):
    iv = sorted(iv); tot = 0; cs = ce = None
    for s, e in iv:
        if cs is None or s > ce:
            if cs is not None: tot += ce - cs
            cs, ce = s, e
        else: ce = max(ce, e)
    return tot + ((ce - cs) if cs is not None else 0)
fr = sorted(set(mst_busy) & set(cap_busy))[1:-1]  # drop edge frames
mb = [union(mst_busy[f]) / 1e6 for f in fr]; cb = [union(cap_busy[f]) / 1e6 for f in fr]
med = st.median(offs) if offs else 0
print(f"frames {min(mframes)}-{max(mframes)} ({len(mframes)}); capture encoders in those frames {ncap}, MST encoders {nmst}; joined {joined} = {100*joined/max(ncap,1):.1f} % of capture, {100*joined/max(nmst,1):.1f} % of MST; "
      f"busy ms {100*jns/max(tns,1):.1f} % of capture encoder GPU time [clock-anchor join (for offset only; counter coverage is in counters_join: "
      f"COVERAGE and MATCHED_BUSY_MS); MST labels only some encoders]")
print(f"clock offset (capture start - MST start) median {med/1e6:.6f} ms, p10..p90 spread {(st.quantiles(offs,n=10)[8]-st.quantiles(offs,n=10)[0])/1e3:.1f} us, end offset median {st.median(ends)/1e6:.6f} ms (n {len(offs)})")
print(f"per-encoder duration capture - MST: median {st.median(durd):+.2f} us, p10 {st.quantiles(durd,n=10)[0]:+.2f} p90 {st.quantiles(durd,n=10)[8]:+.2f} us")
print(f"busy union per frame over {len(fr)} frames: MST {st.mean(mb):.2f} ms, capture {st.mean(cb):.2f} ms, capture/MST {100*st.mean(cb)/st.mean(mb):.1f} %")
um = C.Counter(k[1].split(':')[0] if k[1].startswith('H:') else k[1][:1] for k, vs in mst.items() for v in vs[len(cap.get(k, [])):] if v[2] in mframes)
print("MST encoders not joined, by label head:", dict(um.most_common(8)))
