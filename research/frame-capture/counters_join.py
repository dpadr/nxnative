#!/usr/bin/env python3
"""counters_join.py (T-301 step 3A, author 2026-12-07): split GPU-wide counter samples and shader-profiler time over the capture's own
timeline (frame_capture.py v5 timeline.tsv: every GPU ns in one slice = frame, eid, stage a/b/c/d/f or a gap class), clock from mst_join.py.

  join <run> [cnt dir]      run = a capture_e.sh run (cmdlog.tsv, timeline.tsv, passes.tsv, progs.tsv) with <run>/cnt/*.tsv (cnt_export.sh).
                            Writes <run>/counters_pass.tsv, <run>/counters_slices.tsv (per stage/gap class), <run>/programs.tsv, <run>/cnt_summary.txt
  aa <runA> <runB> [out]    counter A/A: top-30 passes by GPU ms with every column's spread |A-B| / mean, f_est vs f_meas per class (out: a .md table)
  ratio <cnt run> <step-2c run>   per-pass GPU ms in the counter run / the step-2c capture of the same still (median, p10-p90) [spec: perturbation]

Counters: metal-gpu-counter-intervals (start, duration, name, value, is-percentage), times in trace ns; t_capture = t_trace + offset (mst_join's
median, constant). Each interval's time is split over the slices it overlaps (time share). Percent counters: time-weighted mean per slice key.
Bandwidth counters (name has 'Bandwidth'): value in GB/s (BW_SCALE env multiplies it if the export says MB/s); bytes = GB/s x overlap ns.
Groups for the split of shader work (a+b+c): ALU = ALU limiter; texture = texture sample / filter / cache limiters; bandwidth = buffer read /
write, LLC, MMU limiters and DRAM GB/s as % of BW_PEAK (100); a sample's time goes to the largest group if it is >= STALL_TH (30) %, else 'stalled'
(busy, no unit near its limit: dependency / latency). The proportional split is printed beside it.
Shader profiler: metal-shader-profiler-intervals (per shader 'main0 (<id>)' with time) if present, else gpu-shader-profiler-sample PCs looked up in
metal-shader-profiler-shader-list PC ranges (dmhost only). Shader ids are anonymous (the host labels no pipelines), so each id resolves to the
program key its samples' eids share in progs.tsv (v<hash> for Vertex, f<hash> for Fragment, c<key> for Compute): time-weighted vote, with its share.
"""
import sys, os, re, csv, bisect, subprocess, statistics as st, collections as C

D = os.path.dirname(os.path.abspath(__file__))
STALL_TH = float(os.environ.get('STALL_TH', '30')); BW_PEAK = float(os.environ.get('BW_PEAK', '100')); BW_SCALE = float(os.environ.get('BW_SCALE', '1'))
SHORT_NS = 75_000

def rows(p):
    with open(p, errors='replace') as f: yield from csv.DictReader(f, delimiter='\t')

def num(x, d=0.0):
    try: return float(str(x).replace(',', '').rstrip('%').strip())
    except ValueError: return d

def offset_ns(run, cnt):
    if os.environ.get('CNT_OFFSET_NS'): return int(os.environ['CNT_OFFSET_NS']), 0.0, ['offset from CNT_OFFSET_NS (test only)']
    out = subprocess.run([sys.executable, os.path.join(D, 'mst_join.py'), os.path.join(cnt, 'metal-gpu-intervals.tsv'), os.path.join(run, 'cmdlog.tsv')],
                         capture_output=True, text=True)
    out, err = out.stdout, out.stderr
    m = re.search(r'clock offset \(capture start - MST start\) median ([-0-9.]+) ms, p10..p90 spread ([0-9.]+) us', out)
    if not m:   # a run whose trace has no labeled encoder cannot be joined; exit 3 so a batch job reports it and goes on
        print(f'[RED] counters_join: {run}: no clock offset from mst_join.py: ' + (err.strip().splitlines() or ['(no stderr)'])[-1] + ('\n' + out[-800:] if out else ''))
        sys.exit(3)
    j = re.search(r'joined \d+ = ([0-9.]+) % of capture, ([0-9.]+) % of MST', out)
    return round(float(m.group(1)) * 1e6), float(m.group(2)), out.strip().splitlines()[:2]

def clock(run, cnt):   # GPU clock over the trace's recording window: gpustate.tsv (1 Hz) rows in [toc start-date, + duration]
    import datetime as dt
    try:
        toc = open(os.path.join(cnt, 'toc.xml')).read()
        t0 = dt.datetime.fromisoformat(re.search(r'<start-date>([^<]+)', toc).group(1)).timestamp(); t1 = t0 + float(re.search(r'<duration>([^<]+)', toc).group(1))
    except (OSError, AttributeError, ValueError) as e: return f'[RED] CLOCK: no recording window in {cnt}/toc.xml ({e})'
    gs = [r for r in rows(os.path.join(run, 'gpustate.tsv')) if t0 - 0.5 <= num(r['epoch_s']) <= t1 + 1.0] if os.path.exists(os.path.join(run, 'gpustate.tsv')) else []
    if not gs: return f'[RED] CLOCK: no gpustate.tsv rows in the recording window {t0:.1f}-{t1:.1f}'
    pz = sum(r['pwrctrl'] == 'PWR_ZONE' for r in gs); th = ''
    tl = [r for r in rows(os.path.join(run, 'thermlog.tsv')) if t0 - 2 <= num(r.get('epoch_s', r.get('epoch', 0))) <= t1 + 2] if os.path.exists(os.path.join(run, 'thermlog.tsv')) else []
    tk = 'tdie_max' if tl and 'tdie_max' in tl[0] else None
    if tk: th = f', die max {st.mean(num(r[tk]) for r in tl):.1f} C'
    ga = [r for r in rows(os.path.join(run, 'gpustate.tsv')) if num(r['active']) > 0.5]   # whole run, GPU busy seconds: the run's clock regime
    whole = f"; whole run (active > 50 %, {len(ga)} rows) {st.mean(num(r['mhz']) for r in ga):.0f} MHz, PWR_ZONE {100*sum(r['pwrctrl'] == 'PWR_ZONE' for r in ga)/len(ga):.0f} %" if ga else ''
    return f"CLOCK in the recording window ({len(gs)} gpustate rows): GPU {st.mean(num(r['mhz']) for r in gs):.0f} MHz mean, active {100*st.mean(num(r['active']) for r in gs):.0f} %, PWR_ZONE {100*pz/len(gs):.0f} %{th}{whole}"

def group(name):
    n = name.lower()
    if 'bandwidth' in n: return 'bw_gbps'
    if 'limiter' not in n: return None
    if 'alu' in n: return 'alu'
    if 'texture' in n or 'sample' in n or 'filter' in n: return 'texture'
    if any(k in n for k in ('buffer', 'last level', 'llc', 'mmu', 'memory')): return 'bandwidth'
    return 'other'

def col(name): return re.sub(r'[^a-z0-9]+', '_', name.lower()).strip('_')

def load_timeline(run):
    tl = [(int(r['t0']), int(r['t1']), r['frame'], r['eid'], r['stage']) for r in rows(os.path.join(run, 'timeline.tsv'))]
    tl.sort(); return tl, [x[0] for x in tl]

def load_passes(run):
    # rkey (old): kind|label|ordinal. The label holds the per-frame pass number p<N> and the first draw's fragment key (nvn_mtl.m g_el_key),
    # both of which shift between runs of one still, so A/A dropped the mega passes (12-08: 54 % CT / 63 % KK busy ms matched).
    # ckey (process-stable, Phase 4.1): kind|WxH|loadstore|ordinal of that triple in the frame; host passes: H label|ordinal.
    # hash_shape is '-' in v1 captures; when a build fills it, it joins the triple. prog = the encoder's top program (info only: keying on it
    # splits the 128x128 shadow passes whose first draw changes, 96.9 % CT).
    p = {}; ordn = C.Counter(); cord = C.Counter(); pr = C.defaultdict(C.Counter)
    if os.path.exists(os.path.join(run, 'progs.tsv')):
        for r in rows(os.path.join(run, 'progs.tsv')): pr[(r['frame'], r['eid'])][r['program']] += int(r['count'] or 1)
    for r in rows(os.path.join(run, 'passes.tsv')):
        k = (r['frame'], r['eid']); lab = re.sub(r'(\s+d\d+|:c\d+d\d+)$', '', r['label']); ordn[(r['frame'], r['kind'], lab)] += 1
        if lab.startswith('H:'): base = f"H|{re.sub(r'[0-9a-f]{8}', '#', lab)}"
        else:
            m = re.search(r'\d+x\d+', lab); hs = r.get('hash_shape', '-')
            base = f"{r['kind']}|{m.group(0) if m else '-'}|{r['loadstore']}" + (f"|{hs}" if hs not in ('-', '0', '', None) else '')
        cord[(r['frame'], base)] += 1
        top = min(pr.get(k, {}).items(), key=lambda x: (-x[1], x[0]), default=('-', 0))[0]
        p[k] = dict(kind=r['kind'], label=lab, rkey=f"{r['kind']}|{lab}|{ordn[(r['frame'], r['kind'], lab)]}", ckey=f"{base}|{cord[(r['frame'], base)]}",
                    prog=top, att=r['att_bytes'], ls=r['loadstore'])
    return p

def pclass(d):
    if d['label'].startswith('H:') or d['kind'] != 'R': return 'host' if d['label'].startswith('H:') else d['kind']
    m = re.search(r'(\d+)x(\d+)', d['label']); px = int(m.group(1)) * int(m.group(2)) if m else 0
    return 'full' if px >= 1_000_000 else 'mid' if px >= 100_000 else 'small'

def join(run, cnt=None):
    cnt = cnt or os.path.join(run, 'cnt')
    off, spread, mj = offset_ns(run, cnt)
    tl, t0s = load_timeline(run); passes = load_passes(run)
    ci = os.path.join(cnt, 'metal-gpu-counter-intervals.tsv')
    ivs = [r for r in rows(ci)] if os.path.exists(ci) else []
    if not ivs: sys.exit('counters_join: metal-gpu-counter-intervals.tsv empty or missing')
    names = sorted({r['name'] for r in ivs}); grp = {n: group(n) for n in names}
    # per slice index: per counter (sum value*ns, sum ns); bw bytes
    acc = C.defaultdict(lambda: C.defaultdict(lambda: [0.0, 0]))
    cov_lo, cov_hi = 1 << 62, 0; cstat = C.defaultdict(list)
    for r in ivs:
        s = int(num(r['start'])) + off; e = s + int(num(r['duration'])); v = num(r['value'])
        if grp[r['name']] == 'bw_gbps': v *= BW_SCALE
        cstat[r['name']].append(v); cov_lo = min(cov_lo, s); cov_hi = max(cov_hi, e)
        i = max(bisect.bisect_right(t0s, s) - 1, 0)
        while i < len(tl) and tl[i][0] < e:
            a0, a1 = max(s, tl[i][0]), min(e, tl[i][1])
            if a1 > a0: x = acc[i][r['name']]; x[0] += v * (a1 - a0); x[1] += a1 - a0
            i += 1
    # coverage: busy slices inside the counter span with any counter time
    busy = [i for i, x in enumerate(tl) if x[4] in 'abcdf' and x[0] >= cov_lo and x[1] <= cov_hi]
    bns = sum(tl[i][1] - tl[i][0] for i in busy); cns = sum(tl[i][1] - tl[i][0] for i in busy if acc.get(i))
    frames_in = sorted({tl[i][2] for i in busy}, key=int)
    # per (frame, eid, stage)
    key = C.OrderedDict(); bw_names = [n for n in names if grp[n] == 'bw_gbps']
    for i, (t0, t1, fr, eid, stg) in enumerate(tl):
        if not (t0 >= cov_lo and t1 <= cov_hi): continue
        k = (fr, eid, stg) if stg in 'abcdf' else (fr, '-', stg)
        d = key.setdefault(k, dict(ns=0, cv=C.defaultdict(lambda: [0.0, 0])))
        d['ns'] += t1 - t0
        for n, (vs, ns) in acc.get(i, {}).items(): d['cv'][n][0] += vs; d['cv'][n][1] += ns
    rd = next((n for n in bw_names if 'read' in n.lower()), None); wr = next((n for n in bw_names if 'write' in n.lower()), None)
    pcols = [n for n in names if grp[n] != 'bw_gbps']
    with open(os.path.join(run, 'counters_pass.tsv'), 'w') as o:
        o.write('\t'.join(['frame', 'eid', 'stage', 'kind', 'class', 'rkey', 'ms', 'rd_B', 'wr_B', 'cov'] + [col(n) for n in pcols] + ['short', 'ckey', 'prog']) + '\n')
        for (fr, eid, stg), d in key.items():
            pd = passes.get((fr, eid), dict(kind='-', label='-', rkey='-', ckey='-', prog='-'))
            cv = d['cv']; byt = lambda n: cv[n][0] if n and n in cv else 0.0   # GB/s * ns = bytes
            covd = max((cv[n][1] for n in cv), default=0) / d['ns'] if d['ns'] else 0
            o.write('\t'.join([fr, eid, stg, pd['kind'], pclass(pd) if eid != '-' else '-', pd['rkey'], f"{d['ns']/1e6:.4f}", f"{byt(rd):.0f}", f"{byt(wr):.0f}", f"{covd:.2f}"]
                              + [f"{cv[n][0]/cv[n][1]:.2f}" if cv[n][1] else '-' for n in pcols] + ['1' if d['ns'] < SHORT_NS else '0', pd['ckey'], pd['prog']]) + '\n')
    # split of a+b+c into ALU / texture / bandwidth / stalled (per sample overlap: dominant group, and proportional)
    dom = C.Counter(); prop = C.Counter(); tot = C.Counter(); per_stage = C.defaultdict(C.Counter)
    for i in busy:
        stg = tl[i][4]
        if stg not in 'abc': continue
        ns = tl[i][1] - tl[i][0]; a = acc.get(i)
        if not a: tot['uncovered'] += ns; continue
        g = C.Counter()
        for n, (vs, cns_) in a.items():
            if not cns_: continue
            gg = grp[n]
            if gg in ('alu', 'texture', 'bandwidth'): g[gg] = max(g[gg], vs / cns_)   # a group's value = its most-limited unit
        bwp = sum(a[n][0] / a[n][1] for n in bw_names if n in a and a[n][1]) / BW_PEAK * 100
        g['bandwidth'] = max(g['bandwidth'], bwp)
        top = max(('alu', 'texture', 'bandwidth'), key=lambda x: g[x])
        cls = top if g[top] >= STALL_TH else 'stalled'
        dom[cls] += ns; per_stage[stg][cls] += ns; tot['covered'] += ns
        s3 = sum(min(g[x], 100) for x in ('alu', 'texture', 'bandwidth'))
        for x in ('alu', 'texture', 'bandwidth'): prop[x] += ns * min(g[x], 100) / max(s3, 100)
        prop['stalled'] += ns * (1 - min(s3, 100) / 100)
    nf = max(len(frames_in), 1)
    # shader profiler -> programs.tsv
    prog_lines = programs(run, cnt, off, tl, t0s, acc, grp, bw_names)
    lines = [f"run {run}; clock offset {off} ns (mst_join p10-p90 spread {spread} us); " + ' | '.join(mj),
             f"counters: {len(names)} names, {len(ivs)} intervals; span {(cov_hi-cov_lo)/1e9:.2f} s, frames {frames_in[0] if frames_in else '-'}-{frames_in[-1] if frames_in else '-'} ({len(frames_in)})",
             f"COVERAGE busy ns in span with counter time: {100*cns/max(bns,1):.1f} % (done needs >= 90 %)",
             clock(run, cnt),
             '']
    rdB = sum(acc[i][rd][0] for i in busy if rd in acc.get(i, {})) if rd else 0; wrB = sum(acc[i][wr][0] for i in busy if wr in acc.get(i, {})) if wr else 0
    lines[-1] = f"DRAM per frame in busy slices: read {rdB/nf/1e6:.1f} MB, write {wrB/nf/1e6:.1f} MB, total {(rdB+wrB)/nf/1e6:.1f} MB (T-208 Castle Town: 567 MB)"
    lines.append('counters (name | group | mean | max): ' + '; '.join(f"{n} | {grp[n]} | {st.mean(cstat[n]):.2f} | {max(cstat[n]):.2f}" for n in names))
    lines.append(f"SPLIT a+b+c per frame, dominant group (>= {STALL_TH:.0f} % else stalled): " + ', '.join(f"{k} {v/nf/1e6:.2f} ms" for k, v in dom.most_common()) + f"; uncovered {tot['uncovered']/nf/1e6:.2f} ms")
    lines.append('SPLIT a+b+c per frame, proportional: ' + ', '.join(f"{k} {prop[k]/nf/1e6:.2f} ms" for k in ('alu', 'texture', 'bandwidth', 'stalled')))
    for s_ in 'abc': lines.append(f"  stage {s_}: " + ', '.join(f"{k} {v/nf/1e6:.2f} ms" for k, v in per_stage[s_].most_common()))
    lines += prog_lines
    open(os.path.join(run, 'cnt_summary.txt'), 'w').write('\n'.join(lines) + '\n'); print('\n'.join(lines))

_LABEL_KEY_RE = re.compile(r'(?:^|\s)([vfcmo]):([0-9a-f]{8})')
_ENTRY_KEY_RE = re.compile(r'main0_([vfcmo])([0-9a-f]{8})(?:\b|_)')
_TRAIL_ID_RE = re.compile(r'\((0x[0-9a-fA-F]+|\d+)\)')

def _id_forms(raw):
    """Return normalized lookup keys for an object/shader ID (raw, decimal, hex)."""
    s = (raw or '').strip()
    if not s: return []
    out = [s]
    try:
        iv = int(s, 16) if s.lower().startswith('0x') else int(s)
        ds = str(iv); hs = hex(iv).lower()
        if ds not in out: out.append(ds)
        if hs not in out: out.append(hs)
    except ValueError:
        pass
    return out

def _parse_label_keys(text, stage_hint=''):
    """Extract ({stage: key8}, source) from a pipeline label or entry-point name."""
    t = text or ''
    if not t: return {}, None
    dm = _LABEL_KEY_RE.findall(t)
    if dm:
        keys = {st: k for st, k in dm}
        if not stage_hint or stage_hint in keys: return keys, 'direct'
        return keys, 'direct'
    em = _ENTRY_KEY_RE.findall(t)
    if em:
        keys = {st: k for st, k in em}
        if not stage_hint or stage_hint in keys: return keys, 'entry'
        return keys, 'entry'
    return {}, None

def _load_object_labels(cnt_dir):
    """Read cnt/metal-object-label.tsv -> (id_to_label, total_rows, keyed_rows)."""
    path = os.path.join(cnt_dir, 'metal-object-label.tsv')
    if not os.path.exists(path): return {}, 0, 0
    labels = {}; total = 0; keyed = 0
    for r in rows(path):
        total += 1
        lk = {k.lower(): k for k in r}
        id_col = next((lk[c] for c in ('object-id', 'id', 'object', 'handle', 'address', 'object_id') if c in lk), None)
        lbl_col = next((lk[c] for c in ('label', 'name', 'object-label', 'object_label') if c in lk), None)
        if not id_col or not lbl_col: continue
        raw_id = (r.get(id_col) or '').strip()
        lbl = (r.get(lbl_col) or '').strip()
        if not raw_id or not lbl: continue
        is_keyed = bool(_LABEL_KEY_RE.search(lbl))
        if is_keyed: keyed += 1
        for k in _id_forms(raw_id):
            prev = labels.get(k)
            if not prev or (is_keyed and not _LABEL_KEY_RE.search(prev)):
                labels[k] = lbl
    return labels, total, keyed

def _extract_obj_id(r, label_text=''):
    for c in ('object-id', 'pso-id', 'shader-id'):
        v = (r.get(c) or '').strip()
        if v: return v
    for field in (r.get('pso-label', ''), r.get('pso-name', ''), r.get('name', ''), label_text):
        m = _TRAIL_ID_RE.search(field or '')
        if m: return m.group(1)
    return ''

def programs(run, cnt, off, tl, t0s, acc, grp, bw_names):
    # samples: (t_capture, ns weight, shader id, type, label_text, obj_id)
    smp = []; src = '-'
    obj_labels, ol_rows, ol_keyed = _load_object_labels(cnt)
    spi = os.path.join(cnt, 'metal-shader-profiler-intervals.tsv')
    if os.path.exists(spi):
        for r in rows(spi):
            if not r.get('process', '').startswith('dmhost'): continue
            # T-333: check label, pso-label, pso-name, and name for direct pipeline keys or entry-point keys
            lab = ' '.join(x for x in (r.get('label', ''), r.get('pso-label', ''), r.get('pso-name', ''), r.get('name', '')) if x).strip()
            obj_id = _extract_obj_id(r, lab)
            m = _TRAIL_ID_RE.search(r.get('name', '') or lab)
            sid = m.group(1) if m else (obj_id or '')
            if not sid and _parse_label_keys(lab)[0]: sid = '0'
            if sid:
                smp.append((int(num(r['start'])) + off, int(num(r['duration'])), sid, r.get('shader-type', '-'), lab, obj_id))
                src = 'metal-shader-profiler-intervals'
    nsl = 0
    if not smp:   # Phase 4.2: the shader list is a snapshot ~1 s into a recording and can be empty; capture_e SHADER_PROF=1 takes a second one (cnt/sl/)
        sl = []
        for d_ in (cnt, os.path.join(cnt, 'sl')):
            f_ = os.path.join(d_, 'metal-shader-profiler-shader-list.tsv')
            if os.path.exists(f_):
                for r in rows(f_):
                    if not r.get('process', '').startswith('dmhost'): continue
                    lab = ' '.join(x for x in (r.get('label', ''), r.get('pso-label', ''), r.get('pso-name', ''), r.get('name', '')) if x).strip()
                    obj_id = _extract_obj_id(r, lab) or r.get('id', '')
                    sl.append((int(num(r['pc-start'])), int(num(r['pc-end'])), r['id'], r['shader-type'], lab, obj_id))
                sl.sort()
            if sl: nsl = len(sl); src_sl = os.path.relpath(f_, cnt); break
        starts = [x[0] for x in sl]; gs = os.path.join(cnt, 'gpu-shader-profiler-sample.tsv')
        if sl and os.path.exists(gs):
            for r in rows(gs):
                for pc in re.findall(r'\d+', r.get('pcs', '')):
                    pc = int(pc); k = bisect.bisect_right(starts, pc) - 1
                    if k >= 0 and pc < sl[k][1]: smp.append((int(num(r['timestamp'])) + off, 1, sl[k][2], sl[k][3], sl[k][4], sl[k][5]))
            src = f'gpu-shader-profiler-sample (sample counts; list {src_sl}, {nsl} dmhost rows)'
    if not smp and os.environ.get('SHADER_PROF_REQ', '0') == '1':
        open(os.path.join(run, 'programs.tsv'), 'w').write('program\tstage\n')
        print(f'[RED] PROGRAMS: 0 shader-list rows for dmhost (no shader-profiler samples resolved; the list snapshot came out empty)'); sys.exit(5)
    if not smp: open(os.path.join(run, 'programs.tsv'), 'w').write('program\tstage\n'); return ['PROGRAMS: no shader-profiler rows (profiler off in the template?)']
    progs = C.defaultdict(C.Counter)
    for r in rows(os.path.join(run, 'progs.tsv')):
        for part in r['program'].split('/'): progs[(r['frame'], r['eid'])][part] += int(r['count'] or 1)
    vote = C.defaultdict(C.Counter); sid_w = C.Counter(); sid_t = {}; sid_eids = C.defaultdict(set); unj = 0
    pre = {'Vertex': 'v', 'Fragment': 'f', 'Compute': 'c', 'Mesh': 'm', 'Object': 'o'}
    labw = 0.0; nlab = sum(1 for x in smp if _LABEL_KEY_RE.search(x[4] or '')); fn_form = sum(1 for x in smp if re.fullmatch(r'\S+ \(\d+\)', x[4] or ''))
    src_w = C.Counter()
    sid_fr = C.defaultdict(set); frs = set()
    for t, w, sid, typ, lab, obj_id in smp:
        i = bisect.bisect_right(t0s, t) - 1
        if i < 0 or t >= tl[i][1] or tl[i][4] not in 'abcf': unj += w; continue
        fr, eid = tl[i][2], tl[i][3]
        st = pre.get(typ, '')
        # T-333 3-tier resolution: (1) direct label or keyed entry point, (2) metal-object-label.tsv join, (3) eid vote in progs.tsv
        rkey = None; rsrc = 'vote'
        if st:
            keys, ksrc = _parse_label_keys(lab, st)
            if st in keys: rkey = keys[st]; rsrc = ksrc
            elif obj_labels:
                for cand_id in (obj_id, sid):
                    ol = next((obj_labels[k] for k in _id_forms(cand_id) if k in obj_labels), None)
                    if ol:
                        okeys, _ = _parse_label_keys(ol, st)
                        if st in okeys: rkey = okeys[st]; rsrc = 'objlabel'; break
        if rkey:
            sid = f"L{st}{rkey}"; vote[sid][st + rkey] += w; labw += w
        src_w[rsrc] += w
        sid_w[sid] += w; sid_t[sid] = typ; sid_eids[sid].add((fr, eid)); frs.add(fr)
        if rkey: continue
        cands = [p for p in progs.get((fr, eid), {}) if p[:1] == (st or '?')]
        for p in cands: vote[sid][p] += w / len(cands)
    # program rows: profiler weight, its eids' limiter means (time-weighted over the eids' busy slices)
    eidlim = C.defaultdict(lambda: C.defaultdict(lambda: [0.0, 0]))
    for i, (t0, t1, fr, eid, stg) in enumerate(tl):
        if stg not in 'abcf' or i not in acc: continue
        for n, (vs, ns) in acc[i].items():
            g = grp[n]
            if g in ('alu', 'texture', 'bandwidth', 'bw_gbps'): x = eidlim[(fr, eid)][g]; x[0] += vs; x[1] += ns
    P = C.defaultdict(lambda: dict(w=0.0, sids=set(), eids=set(), conf=[]))
    for sid, w in sid_w.items():
        if vote[sid]:
            p, pv = vote[sid].most_common(1)[0]; conf = pv / sum(vote[sid].values())
        else: p, conf = f"?{sid_t[sid][:1].lower()}{sid}", 0.0
        d = P[p]; d['w'] += w; d['sids'].add(sid); d['eids'] |= sid_eids[sid]; d['conf'].append(conf); d['type'] = sid_t[sid]
    totw = sum(d['w'] for d in P.values()) or 1
    with open(os.path.join(run, 'programs.tsv'), 'w') as o:
        o.write('program\tstage\tshare_pct\tprofiler_ms_or_samples\tshader_ids\tpasses\tid_conf\talu_lim\ttex_lim\tbuf_lim\tdram_gbps\tbound\n')
        for p, d in sorted(P.items(), key=lambda x: -x[1]['w']):
            lim = C.defaultdict(lambda: [0.0, 0])
            for k in d['eids']:
                for g, (vs, ns) in eidlim.get(k, {}).items(): lim[g][0] += vs; lim[g][1] += ns
            m = {g: (lim[g][0] / lim[g][1] if lim[g][1] else float('nan')) for g in ('alu', 'texture', 'bandwidth', 'bw_gbps')}
            gb = {'alu': m['alu'], 'texture': m['texture'], 'bandwidth': max(m['bandwidth'] if m['bandwidth'] == m['bandwidth'] else 0, 100 * (m['bw_gbps'] if m['bw_gbps'] == m['bw_gbps'] else 0) / BW_PEAK)}
            top = max(gb, key=lambda x: gb[x] if gb[x] == gb[x] else -1); bound = top if (gb[top] == gb[top] and gb[top] >= STALL_TH) else 'stalled'
            wv = d['w'] / 1e6 if src.startswith('metal') else d['w']
            o.write(f"{p}\t{d['type']}\t{100*d['w']/totw:.2f}\t{wv:.3f}\t{','.join(sorted(d['sids'])[:6])}\t{len(d['eids'])}\t{min(d['conf']):.2f}\t"
                    + '\t'.join(f"{m[g]:.1f}" for g in ('alu', 'texture', 'bandwidth', 'bw_gbps')) + f"\t{bound}\n")
    lowc = sum(1 for d in P.values() if min(d['conf']) < 0.5)
    resw = 100 * sum(d['w'] for p, d in P.items() if not p.startswith('?')) / totw   # Phase 4.2: weight on a named v/f/c program key
    resc = 100 * sum(d['w'] for p, d in P.items() if not p.startswith('?') and min(d['conf']) >= 0.5) / totw
    # T-333: both paths' shares in one line, printed before the gate; LABELS says what the profiler's label columns hold (a key, or Instruments' '<function> (<id>)')
    pipeline_ms(run, P, progs, frs, src)
    labp = 100 * labw / totw; votp = resw - labp
    ln = (f"RESOLVED_WEIGHT_PCT {resw:.1f} % of dmhost shader-profiler weight in busy slices on a named v/f/c key ({resc:.1f} % with id_conf >= 0.5; gate >= 80 %)"
          f"; by pipeline label {labp:.1f} %; by eid vote {votp:.1f} %")
    lab_ln = f"LABELS: {nlab} of {len(smp)} profiler rows carry a v:/f:/c:/m:/o: key; {fn_form} are Instruments' '<function> (<id>)' form (no pipeline label exported)"
    tot_sw = sum(src_w.values()) or 1
    ls_parts = [f"{k}={100 * src_w[k] / tot_sw:.1f}%" for k in ('direct', 'objlabel', 'entry', 'vote')]
    ol_note = f" (metal-object-label: {ol_rows} rows, {ol_keyed} keyed)" if ol_rows else ""
    ls_ln = f"LABEL_SOURCES {' '.join(ls_parts)}{ol_note}"
    if os.environ.get('SHADER_PROF_REQ', '0') == '1' and resw < 80: print(lab_ln); print(ls_ln); print('[RED] ' + ln); sys.exit(5)
    if nlab == 0 and fn_form: ln += ' [labels absent: ' + lab_ln[8:] + ']'
    return [ln, lab_ln, ls_ln, f"PROGRAMS from {src}: {len(sid_w)} shader ids -> {len(P)} programs; samples outside busy slices {unj}; ids resolved with vote share < 0.5: {lowc}"]

def pipeline_ms(run, P, progs, frs, src):   # T-333: per-pipeline shader ms a frame keyed by its FS / CS key with the VS keys beside it (T-323's input), and the real VS-FS pairs
    nf = max(len(frs), 1); ms = src.startswith('metal')
    pair = C.Counter()   # (v, f) -> draws, from progs.tsv's 'v<key>/f<key>' programs
    for r in rows(os.path.join(run, 'progs.tsv')):   # each row's program is one real pipeline; an eid's programs are not crossed
        pp = r['program'].split('/'); v = [x for x in pp if x[:1] == 'v']; f = [x for x in pp if x[:1] == 'f']
        if v and f: pair[(v[0], f[0])] += int(r['count'] or 1)
    with open(os.path.join(run, 'vs_fs_pairs.tsv'), 'w') as o:
        o.write('vs\tfs\tdraws\n')
        for (v, f), n in pair.most_common(): o.write(f"{v}\t{f}\t{n}\n")
    vby = C.defaultdict(C.Counter)
    for (v, f), n in pair.items(): vby[f][v] += n
    with open(os.path.join(run, 'pipeline_ms.tsv'), 'w') as o:
        o.write('key\tstage\tms_per_frame\tshare_pct\tid_conf\tvs_keys\tvs_ms_per_frame\tpasses\tframes\n')
        tot = sum(d['w'] for d in P.values()) or 1
        for p, d in sorted(P.items(), key=lambda x: -x[1]['w']):
            if p[:1] not in 'fcm': continue
            vk = [v for v, _ in vby.get(p, C.Counter()).most_common(4)]
            vms = sum(P[v]['w'] for v in vk if v in P)
            sc = (lambda w: w / 1e6 / nf) if ms else (lambda w: w / nf)
            o.write(f"{p}\t{d['type']}\t{sc(d['w']):.4f}\t{100*d['w']/tot:.2f}\t{min(d['conf']):.2f}\t{','.join(vk) or '-'}\t{sc(vms):.4f}\t{len(d['eids'])}\t{nf}\n")

def per_rkey(run, progs=None):   # ckey|stage|class -> mean per frame of each counters_pass column (rkey on files from before Phase 4.1)
    agg = C.defaultdict(lambda: C.defaultdict(list)); frames = set(); pg = C.defaultdict(C.Counter)
    for r in rows(os.path.join(run, 'counters_pass.tsv')):
        if r['eid'] == '-': continue
        frames.add(r['frame']); k = (r.get('ckey') or r['rkey'], r['stage'], r['class']); pg[k][r.get('prog', '-')] += 1
        for c_, v in r.items():
            if c_ not in ('frame', 'eid', 'stage', 'kind', 'class', 'rkey', 'ckey', 'prog', 'short') and v not in ('-', ''): agg[k][c_].append(float(v))
    n = max(len(frames), 1)
    if progs is not None: progs.update({k: c.most_common(1)[0][0] for k, c in pg.items()})
    return {k: {c_: (sum(v) / n if c_ in ('ms', 'rd_B', 'wr_B') else st.mean(v)) for c_, v in d.items()} for k, d in agg.items()}, n

def f_by_class(run):   # f_est (the joiner's estimate slice) vs f_meas (bytes in the f slice / BW_PEAK) per class, ms per frame
    est = C.Counter(); meas = C.Counter(); n = set()
    for r in rows(os.path.join(run, 'counters_pass.tsv')):
        if r['stage'] != 'f': continue
        n.add(r['frame']); est[r['class']] += float(r['ms']); meas[r['class']] += (float(r['rd_B']) + float(r['wr_B'])) / (BW_PEAK * 1e9) * 1e3
    k = max(len(n), 1); return {c_: (est[c_] / k, meas[c_] / k) for c_ in est}

def aa(ra, rb, out=None):
    pga = {}; A, na = per_rkey(ra, pga); B, nb = per_rkey(rb)
    both = set(A) & set(B)
    keys = sorted(both, key=lambda k: -(A[k].get('ms', 0) + B[k].get('ms', 0)))[:30]
    cols = ['ms', 'rd_B', 'wr_B'] + [c_ for c_ in (A[keys[0]] if keys else {}) if c_ not in ('ms', 'rd_B', 'wr_B', 'cov')]
    hd = [{'rd_B': 'rd_MB', 'wr_B': 'wr_MB'}.get(c_, c_) for c_ in cols]
    # Phase 4.1 gate: share of each run's busy ms (pass-stage ms per frame) whose key the other run also has; heavy unmatched pass-stages
    tA = sum(d.get('ms', 0) for d in A.values()) or 1; tB = sum(d.get('ms', 0) for d in B.values()) or 1
    mA = 100 * sum(A[k].get('ms', 0) for k in both) / tA; mB = 100 * sum(B[k].get('ms', 0) for k in both) / tB
    un = sorted(((max(A.get(k, {}).get('ms', 0), B.get(k, {}).get('ms', 0)), 'A' if k in A else 'B', k) for k in set(A) ^ set(B)), reverse=True)
    heavy = [x for x in un if x[0] >= 0.20]; fail = mA < 95.0 or mB < 95.0 or any(x[0] >= 1.0 for x in heavy)
    G = [f"MATCHED_BUSY_MS A {mA:.1f} % of {tA:.2f} ms/f, B {mB:.1f} % of {tB:.2f} ms/f (key ckey|stage|class; gate >= 95 %, no unmatched pass-stage >= 1.0 ms/f): {'FAIL' if fail else 'PASS'}"]
    G += [f"[RED] UNMATCHED_HEAVY only in {w}: {k[0]} stage {k[1]} {v:.2f} ms/f" for v, w, k in heavy]
    L = [f"# counter A/A: {ra} ({na} frames) vs {rb} ({nb} frames); top 30 pass-stages by GPU ms/frame; cell = mean of A,B (spread |A-B|/mean %)"] + G + [
         '| pass (ckey) | top program (A) | stage | class | ' + ' | '.join(hd) + ' |', '|' + '---|' * (4 + len(cols))]
    spreads = C.defaultdict(list)
    for k in keys:
        cells = []
        for c_ in cols:
            a, b = A[k].get(c_), B[k].get(c_)
            if a is None or b is None: cells.append('-'); continue
            m = (a + b) / 2; sp = abs(a - b) / m * 100 if m else 0; spreads[c_].append(sp)
            sc = 1e6 if c_ in ('rd_B', 'wr_B') else 1
            cells.append(f"{m/sc:.2f} ({sp:.0f} %)")
        L.append(f"| {k[0][:60]} | {pga.get(k, '-')} | {k[1]} | {k[2]} | " + ' | '.join(cells) + ' |')
    L.append('median spread per column: ' + ', '.join(f"{c_} {st.median(v):.0f} %" for c_, v in spreads.items() if v))
    L.append('\n# f_est vs f_meas per class (ms per frame; f_meas = DRAM bytes in the f slice / %.0f GB/s)' % BW_PEAK)
    L.append('| class | f_est A | f_meas A | f_est B | f_meas B |'); L.append('|---|---|---|---|---|')
    fa, fb = f_by_class(ra), f_by_class(rb)
    for c_ in sorted(set(fa) | set(fb)): L.append(f"| {c_} | {fa.get(c_, (0, 0))[0]:.2f} | {fa.get(c_, (0, 0))[1]:.2f} | {fb.get(c_, (0, 0))[0]:.2f} | {fb.get(c_, (0, 0))[1]:.2f} |")
    s = '\n'.join(L) + '\n'
    if out: open(out, 'w').write(s)
    print(s)
    if fail: sys.exit(4)

def ratio(rc, r2):
    def ms(run, frames=None):
        a = C.defaultdict(float); fs = set()
        for r in rows(os.path.join(run, 'timeline.tsv')):
            if r['stage'] not in 'abcf': continue
            if frames is not None and r['frame'] not in frames: continue
            fs.add(r['frame']); a[r['eid'], r['frame']] += (int(r['t1']) - int(r['t0'])) / 1e6
        return a, fs
    pc = {(r['frame'], r['eid']): r.get('ckey') or r['rkey'] for r in rows(os.path.join(rc, 'counters_pass.tsv'))}
    cf = sorted({f for f, _ in pc}, key=int)[1:-1]; cf = set(cf)   # edge frames are partly outside the counter span
    ca, _ = ms(rc, cf); pa = load_passes(r2); sa, sf = ms(r2)
    def by(a, keyf, nf):
        o = C.defaultdict(float)
        for (eid, fr), v in a.items():
            k = keyf(fr, eid)
            if k: o[k] += v / nf
        return o
    pc = {(r['frame'], r['eid']): r.get('ckey') or r['rkey'] for r in rows(os.path.join(rc, 'counters_pass.tsv')) if r['frame'] in cf}
    kk = 'ckey' if any(r.get('ckey') for r in rows(os.path.join(rc, 'counters_pass.tsv'))) else 'rkey'   # same key on both sides
    cm = by(ca, lambda fr, eid: pc.get((fr, eid)), max(len(cf), 1)); sm = by(sa, lambda fr, eid: pa.get((fr, eid), {}).get(kk), max(len(sf), 1))
    rs = [cm[k] / sm[k] for k in cm if k in sm and sm[k] > 0.02]
    q = st.quantiles(rs, n=10) if len(rs) > 10 else [float('nan')] * 9
    print(f"per-pass GPU ms counter run / step-2c ({len(rs)} passes >= 20 us): median {st.median(rs):.2f}, p10 {q[0]:.2f}, p90 {q[8]:.2f}; "
          f"frame sum {sum(cm.values()):.2f} vs {sum(sm.values()):.2f} ms")

def _merge_intervals(ivs):
    if not ivs:
        return []
    ivs = sorted(ivs)
    out = [list(ivs[0])]
    for s, e in ivs[1:]:
        if s <= out[-1][1]:
            if e > out[-1][1]:
                out[-1][1] = e
        else:
            out.append([s, e])
    return [(a, b) for a, b in out]


def _in_intervals(t, starts, merged):
    i = bisect.bisect_right(starts, t) - 1
    return i >= 0 and t < merged[i][1]


def standalone_summary(cnt_dir, frames_tsv=None, gpustate_tsv=None, thermlog_tsv=None,
                       bw_peak=100.0, bw_scale=1.0, stall_th=30.0):
    """Compute a hardware counter summary directly from cnt/gpu-counter-value.tsv and
    cnt/metal-gpu-intervals.tsv when CMDLOG overlap is 0 (e.g. live captures)."""
    import datetime as dt

    info_path = os.path.join(cnt_dir, 'gpu-counter-info.tsv')
    val_path = os.path.join(cnt_dir, 'gpu-counter-value.tsv')
    iv_path = os.path.join(cnt_dir, 'metal-gpu-intervals.tsv')
    if not os.path.exists(val_path):
        raise FileNotFoundError(f'missing {val_path}')

    id_to_name = {}
    if os.path.exists(info_path):
        for r in rows(info_path):
            cid = r.get('counter-id', '').strip()
            name = r.get('name', '').strip()
            if cid and name:
                id_to_name[cid] = name

    raw_ivs = []
    if os.path.exists(iv_path):
        with open(iv_path, errors='replace') as f:
            rd = csv.reader(f, delimiter='\t')
            hdr = next(rd, [])
            si = hdr.index('start') if 'start' in hdr else -1
            di = hdr.index('duration') if 'duration' in hdr else -1
            if si >= 0 and di >= 0:
                for row in rd:
                    if len(row) <= max(si, di):
                        continue
                    try:
                        s = int(float(row[si]))
                        d = int(float(row[di]))
                    except ValueError:
                        continue
                    if d > 0:
                        raw_ivs.append((s, s + d))
    merged = _merge_intervals(raw_ivs)
    iv_starts = [a for a, _ in merged]
    active_gpu_ns = sum(b - a for a, b in merged)

    # Stream gpu-counter-value.tsv quickly via csv.reader
    c_sum = C.defaultdict(float)
    c_cnt = C.defaultdict(int)
    c_sum_all = C.defaultdict(float)
    c_cnt_all = C.defaultdict(int)
    partial_renders_sum = 0.0
    has_partial = False

    ts_min, ts_max = 1 << 62, 0
    seen_cids = set()
    cur_ts = None
    cur_vals = {}
    grp_cache = {}

    n_active_ts = 0
    n_stalled_ts = 0
    alu_grp_sum = 0.0
    tex_grp_sum = 0.0
    bw_grp_sum = 0.0

    def flush_ts(ts, vals):
        nonlocal n_active_ts, n_stalled_ts, alu_grp_sum, tex_grp_sum, bw_grp_sum
        if not vals:
            return
        is_act = _in_intervals(ts, iv_starts, merged) if merged else True
        if not is_act:
            return
        n_active_ts += 1
        alu_v = 0.0
        tex_v = 0.0
        bw_v = 0.0
        rd_bw = 0.0
        wr_bw = 0.0
        has_grp = False
        for name, v in vals.items():
            c_sum[name] += v
            c_cnt[name] += 1
            g = grp_cache.get(name)
            if g is None and name not in grp_cache:
                g = group(name)
                grp_cache[name] = g
            if g == 'alu':
                alu_v = max(alu_v, v); has_grp = True
            elif g == 'texture':
                tex_v = max(tex_v, v); has_grp = True
            elif g == 'bandwidth':
                bw_v = max(bw_v, v); has_grp = True
            elif g == 'bw_gbps':
                nl = name.lower()
                if 'read' in nl:
                    rd_bw += v * bw_scale
                elif 'write' in nl:
                    wr_bw += v * bw_scale
                else:
                    rd_bw += v * bw_scale
                has_grp = True
        if bw_peak > 0:
            bw_v = max(bw_v, (rd_bw + wr_bw) / bw_peak * 100.0)
        if has_grp:
            alu_grp_sum += alu_v
            tex_grp_sum += tex_v
            bw_grp_sum += bw_v
            if max(alu_v, tex_v, bw_v) < stall_th:
                n_stalled_ts += 1

    with open(val_path, errors='replace') as f:
        rd = csv.reader(f, delimiter='\t')
        hdr = next(rd, [])
        ti = hdr.index('timestamp') if 'timestamp' in hdr else 0
        ci = hdr.index('counter-id') if 'counter-id' in hdr else 1
        vi = hdr.index('value') if 'value' in hdr else 2
        need = max(ti, ci, vi) + 1
        for row in rd:
            if len(row) < need:
                continue
            try:
                ts = int(row[ti])
                v = float(row[vi])
            except ValueError:
                continue
            cid = row[ci]
            seen_cids.add(cid)
            name = id_to_name.get(cid, cid)
            if ts < ts_min:
                ts_min = ts
            if ts > ts_max:
                ts_max = ts
            c_sum_all[name] += v
            c_cnt_all[name] += 1
            if 'partial render' in name.lower():
                partial_renders_sum += v
                has_partial = True
            if cur_ts is None:
                cur_ts = ts
            elif ts != cur_ts:
                flush_ts(cur_ts, cur_vals)
                cur_ts = ts
                cur_vals = {}
            cur_vals[name] = v
        if cur_ts is not None:
            flush_ts(cur_ts, cur_vals)

    span_ns = max(0, ts_max - ts_min) if ts_max >= ts_min else 0
    if merged:
        iv_span_ns = merged[-1][1] - merged[0][0]
        if span_ns == 0:
            span_ns = iv_span_ns
    span_s = span_ns / 1e9 if span_ns > 0 else None
    active_gpu_ms_per_s = (active_gpu_ns / 1e6) / span_s if (merged and span_s and span_s > 0) else None

    use_sum = c_sum if n_active_ts > 0 else c_sum_all
    use_cnt = c_cnt if n_active_ts > 0 else c_cnt_all
    counter_names = sorted(use_cnt.keys())
    metrics = {n: use_sum[n] / use_cnt[n] for n in counter_names if use_cnt[n] > 0}

    def pick_metric(predicate):
        for n in counter_names:
            if predicate(n.lower()):
                return metrics.get(n)
        return None

    rd_val = pick_metric(lambda n: 'bandwidth' in n and 'read' in n)
    wr_val = pick_metric(lambda n: 'bandwidth' in n and 'write' in n)
    dram_read_gb_s = rd_val * bw_scale if rd_val is not None else None
    dram_write_gb_s = wr_val * bw_scale if wr_val is not None else None
    if dram_read_gb_s is not None or dram_write_gb_s is not None:
        dram_total_gb_s = (dram_read_gb_s or 0.0) + (dram_write_gb_s or 0.0)
    else:
        dram_total_gb_s = None

    alu_pct = (alu_grp_sum / n_active_ts) if n_active_ts > 0 else pick_metric(lambda n: 'alu limiter' in n)
    tex_pct = (tex_grp_sum / n_active_ts) if n_active_ts > 0 else pick_metric(lambda n: 'texture sample limiter' in n)
    bw_pct = (bw_grp_sum / n_active_ts) if n_active_ts > 0 else None
    stalled_pct = (100.0 * n_stalled_ts / n_active_ts) if n_active_ts > 0 else None

    occ_vals = [metrics[n] for n in counter_names if 'occupancy' in n.lower()]
    occupancy_pct = st.mean(occ_vals) if occ_vals else None
    f16_pct = pick_metric(lambda n: 'f16' in n and 'utilization' in n)
    f32_pct = pick_metric(lambda n: 'f32' in n and 'utilization' in n)
    partial_renders = partial_renders_sum if has_partial else None

    # Optional recording window from toc.xml
    t0 = t1 = None
    toc_path = os.path.join(cnt_dir, 'toc.xml')
    if os.path.exists(toc_path):
        try:
            toc = open(toc_path, errors='replace').read()
            m0 = re.search(r'<start-date>([^<]+)', toc)
            md = re.search(r'<duration>([^<]+)', toc)
            if m0 and md:
                t0 = dt.datetime.fromisoformat(m0.group(1)).timestamp()
                t1 = t0 + float(md.group(1))
        except (OSError, ValueError):
            t0 = t1 = None

    gpu_mhz = None
    pwr_zone_pct = None
    if gpustate_tsv and os.path.exists(gpustate_tsv):
        gs = list(rows(gpustate_tsv))
        if t0 is not None and t1 is not None:
            gs_win = [r for r in gs if t0 - 0.5 <= num(r.get('epoch_s', 0)) <= t1 + 1.0]
            if gs_win:
                gs = gs_win
        else:
            gs_act = [r for r in gs if num(r.get('active', 0)) > 0.5]
            if gs_act:
                gs = gs_act
        if gs:
            if 'mhz' in gs[0]:
                gpu_mhz = st.mean(num(r['mhz']) for r in gs)
            if 'pwrctrl' in gs[0]:
                pwr_zone_pct = 100.0 * sum(r['pwrctrl'] == 'PWR_ZONE' for r in gs) / len(gs)

    die_max_c = None
    if thermlog_tsv and os.path.exists(thermlog_tsv):
        tl = list(rows(thermlog_tsv))
        if t0 is not None and t1 is not None:
            tl_win = [r for r in tl if t0 - 2.0 <= num(r.get('epoch_s', r.get('epoch', 0))) <= t1 + 2.0]
            if tl_win:
                tl = tl_win
        if tl and 'tdie_max' in tl[0]:
            die_max_c = max(num(r['tdie_max']) for r in tl)

    return {
        'mode': 'standalone',
        'counter_names': counter_names,
        'span_s': span_s,
        'active_gpu_ms_per_s': active_gpu_ms_per_s,
        'dram_read_gb_s': dram_read_gb_s,
        'dram_write_gb_s': dram_write_gb_s,
        'dram_total_gb_s': dram_total_gb_s,
        'alu_pct': alu_pct,
        'tex_pct': tex_pct,
        'bw_pct': bw_pct,
        'stalled_pct': stalled_pct,
        'occupancy_pct': occupancy_pct,
        'f16_pct': f16_pct,
        'f32_pct': f32_pct,
        'partial_renders': partial_renders,
        'gpu_mhz': gpu_mhz,
        'pwr_zone_pct': pwr_zone_pct,
        'die_max_c': die_max_c,
        'metrics': metrics,
    }


if __name__ == '__main__':
    a = sys.argv[1:]
    if not a: print(__doc__); sys.exit(2)
    {'join': lambda: join(*a[1:3]), 'aa': lambda: aa(*a[1:4]), 'ratio': lambda: ratio(a[1], a[2])}[a[0]]()
