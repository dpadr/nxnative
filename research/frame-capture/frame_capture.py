#!/usr/bin/env python3
"""frame_capture.py <run dir> (T-301 (frame-capture), 2026-12-05, author): join one DM_NVN_CMDLOG capture (058d42f6, lineage main) per encoder on (frame, eid).

Writes beside cmdlog.tsv:
  timeline.tsv    (v5, T-301 step 3A) the attribution sweep's slices: t0, t1 (GPU ns), frame, owning eid ('-' in gaps), stage a/b/c/d/f or gap class, active count
  passes.tsv      one row per encoder: frame, eid, kind, label, NVN q, Metal q, cb serial, cpu_enc b/e, record b/e, gpu b/e, load/store summary,
                  attachment bytes, barrier, alias, split reason, hash_struct, hash_shape (not built in v1: '-'), gate flag
  frames_cap.tsv  one row per frame: CPU ms, GPU busy = union of encoder intervals, span, idle gaps by class (they sum to idle_ms), hole_ms
  CPU: cpu_ms = the replay thread's span for the frame (first enc_begin -> last enc_end of its encoders), enc_busy_ms = the encode thread's
       sum of cpu_enc end - begin, enc_span_ms = its first begin -> last end; checks from frames.tsv: sub_cpu_ms (@sub_cpu_ms, the submit /
       replay thread's CPU time) and present_cpu_ms (@cpu_ms: the CPU time of the thread that presents, NOT the replay; v1 printed it as cpu_ms)
  Idle classes (T-301 v2, 12-05): each gap of the GPU union is attributed from the rows that bound it, in this order:
    gate        the next encoder was recorded after a gate_exec that came after the gap began (replay held at the main thread's gate)
    wait        the replay recorded it after the gap began and waited on an nq_wait (a cross-queue GPU signal) inside the gap
    cpu_encode  the CPU was still recording (enc_begin) or Metal-encoding (cpu_enc end) the next encoder when the GPU ran out
    commit      encoded in time, but its command buffer was committed after the gap began (late commit)
    present     between command buffers, a present row inside the gap
    cb_seam     between command buffers, committed in time: Metal's command-buffer handoff (+ vertex time when the next one is a render pass)
    render_ub   inside one command buffer, before a render pass with draws: an UPPER BOUND (render start stamps come after the vertex stage)
    host_pass   inside one command buffer, before a render pass the host inserted (no label; pass why=host): start also after-vertex
    barrier     inside one command buffer, before a compute / blit / empty pass with a barrier row
    gpu_other   the rest
  hole_ms keeps v1's rule: a gap beside a command buffer with an unstamped encoder that has work is not idle.
  passes.tsv gets idle_before_ms and idle_class (the gap just before the encoder in the union; 0 / '-' when it overlaps).
  v3 (T-301 step 2, 12-06; d5499132 rows gpu_mid, rkey, barrier prod=/hazard=/ld=, H: labels, kind M MetalFX rows; older captures still join):
  frames_attr.tsv one row per frame: its window = its first GPU start -> the next frame's first GPU start (the last frame: its last end), every ns in exactly
                  one class by a sweep over the encoders' stage segments (overlap goes to the earlier-starting encoder, once):
                    a_vertex [b, mid] of a game render pass; b_fragment [mid, e] minus f (no usable mid: [b, e] minus f, counted in b_unsplit);
                    c_compute compute / copy encoders of game records; d_host H: encoders (host-made: uploads, snapshots, UB landing, present, MetalFX gaps,
                    host passes); e_barrier in-buffer gaps before an encoder whose entry barrier waits on all queue stages; f_loadstore attachment
                    load + store bytes / M2_GBPS (100) per render pass, capped at its fragment segment (an estimate); g_idle the other gaps (sub-columns:
                    gate, wait, cpu_encode, commit, present, cb_seam, in_buffer = before a relaxed-barrier render pass inside one buffer, other); unclassed = gaps beside a command buffer with an unstamped encoder that has work.
                  overlap_ms = per-encoder time - union (counted once); err_ms = (a+b+c+d+f - union busy) + (e+g+unclassed - union gaps) + (sum - window),
                  two independent computations; the sum check is |err| < 0.1 ms on 95 % of frames.
  v4 (T-301 step 2b, 12-06; f053dd7f rows disp, prog, tread, nq_prod, store, barrier gbits=, B labels :c<n>d<n>): game dispatches run in the copy encoder
                  (kind B); before f053dd7f those opened by a dispatch were labelled H:op27 (OP_DISPATCH) and are read as game work (class c) here too.
  dispatches.tsv  frame, eid (the encoder it went into), compute key, grid x y z (0 0 0 = indirect), flags (indirect/game_barrier/host_engine/builtin), guest barrier bits
  progs.tsv       frame, eid, kind, label, program key (v<vs>/f<fs> or c<cs>), draws or dispatches
  reads.tsv       frame, consumer eid, consumer label, texture serial, how (sampled/image/image_rw), writer eid (0 unknown), writer label, writer kind: the per-read edges
  waits.tsv       each nq_wait: word, value, the last nq_prod of that word before it (producer eid / kind, open|last), its label
  stores: the real store action of S4 attachments (store rows) replaces "S4 = counted" in f_loadstore; game_full barriers report their guest bits (gbits=)
  edges.tsv       producer eid -> consumer eid: hazard full (entry barrier after all queue stages; producer = last encoder with work), relaxed_end
                  (fragments after the previous render pass), load (an attachment the consumer loads, stored by the producer), gate (replay held
                  at a CPU gate); enforcing barrier, producer end, consumer start (relaxed: consumer mid), slack_ms = consumer - producer.
and prints a join report (% of rows joined per key). GPU idle is the gaps of the union, never 1 - sum; rows are never filtered by process.
v6 (T-301 phase 4, 12-08; 7609d15d rows gpu_pre, disp fence bits 16-31 = NVN queue): a render encoder with gpu_pre (the command buffer's stamp just before it was created:
                  when the work before it had completed) starts at min(pre, after-vertex b), so its vertex time is no longer idle (render_ub 0; the gap before it is barrier or
                  in_buffer). passes.tsv adds gpu_pre, vertex/frag/ls/compute/host_ms (the sweep's exclusive time), role (game_render|game_compute|blit|game_other|host_*), ndisp,
                  disp_keys, disp_nq ('~q': older capture, the pass row's queue); layer1_passes.tsv = game render + game compute encoders by within-run key, per-frame means;
                  STAGE_C_RECON: stage c of the timeline split by role.
v7 (T-301 phase 4.3 fix, 12-08, README.md "gpu_pre"): gpu_pre is a ~20 us-late "prior work drained by" stamp: a render pass starts at the max end of the
                  encoders before it in its CB (stage a = [prior_e, b)); pre > e is dropped (gap keeps its hazard class). Gates: GATE pre >= prior_e 99 %,
                  GATE render_ub <= 0.05 ms/f; OPEN line: bad share and its lag; STAGE_A line: a/b/e/g ms per frame.
Times are CLOCK_UPTIME_RAW ns throughout (the clock of frames.tsv, gpustate.tsv and thermlog.tsv).
"""
import bisect, collections, os, re, sys

def has_work(kind, lbl):   # the encoder's label says it drew, dispatched or copied (R: 'd<draws>' last; C: ':d<n>u<n>c<n>'; B: ':c<n>'); unknown label: assume work
    m = re.search(r'd(\d+)$', lbl or '') if kind == 'R' else re.search(r':d(\d+)u\d+c(\d+)$', lbl or '') if kind == 'C' else re.search(r':c(\d+)(?:d(\d+))?$', lbl or '')
    return True if not m else any(int(x) for x in m.groups() if x is not None)

def main(run):
    path = os.path.join(run, 'cmdlog.tsv')
    if not os.path.exists(path): print(f'frame_capture: no {path}'); return 1
    rows = []; hdr = None; W0, W1 = 0, 1 << 62
    for ln in open(path, errors='replace'):
        if ln.startswith('#'):
            m = re.match(r'# DM_NVN_CMDLOG frames (\d+)-(\d+)', ln)
            if m: W0, W1 = int(m[1]), int(m[2])
            continue
        f = ln.rstrip('\n').split('\t')
        if hdr is None: hdr = f; continue
        if len(f) < 10: continue
        rows.append((int(f[0]), int(f[1]), f[2], int(f[3]), f[4], int(f[5]), int(f[6]), f[7], int(f[8]), int(f[9])))
    ops = collections.Counter(r[4] for r in rows)
    enc = {}                      # eid -> dict
    E = lambda e: enc.setdefault(e, {'eid': e})
    open_by_tid = {}; gen2ser = {}; commits_by_tid = collections.defaultdict(list); gates_by_tid = collections.defaultdict(list)
    waits = []; disps = []; progs = []; treads = []; nqprod = collections.defaultdict(list)
    gate_sig_t = []; present_t = []; cpu_unjoined = 0; nqwait_by_tid = collections.defaultdict(list); mfx_t = []; mid_mode = None
    for t, tid, th, fr, op, q, cb, lbl, fence, arg in rows:
        if op == 'enc_begin' and chr(arg & 0xff) == 'M': mfx_t.append(t); open_by_tid[tid] = 0; continue
        if op == 'enc_begin':
            eid = arg >> 8
            if eid: d = E(eid); d.update(frame=fr, kind=chr(arg & 0xff), rec_b=t, gen=cb, tid=tid)
            open_by_tid[tid] = eid
        elif op == 'enc_end':
            eid = open_by_tid.pop(tid, 0)
            if eid: E(eid)['rec_e'] = t
        elif op == 'pass':
            eid = arg >> 8
            if eid: d = E(eid); d['nq'] = fence; d['pass'] = lbl; d.setdefault('kind', chr(arg & 0xff))
        elif op == 'barrier':
            eid = arg >> 8
            if eid: E(eid)['barrier'] = lbl
        elif op == 'cpu_enc':
            eid = arg >> 8
            if eid: E(eid)['cpu_e' if fence else 'cpu_b'] = t
            else: cpu_unjoined += 1
        elif op == 'gpu_enc':
            eid = arg >> 8; d = E(eid); d['gpu_rows'] = d.get('gpu_rows', 0) + 1; d['ser'] = cb; d['gpu_b'] = t if t > 1 else 0; d['gpu_e'] = fence if fence >= d['gpu_b'] else 0; d['label'] = lbl; d['mq'] = q   # an end before the start is a stale slot (d0 passes): missing
        elif op == 'gpu_mid':
            eid = arg >> 8; E(eid)['gpu_mid'] = t if fence and t > 1 else 0
        elif op == 'gpu_pre':   # v6 (T-301 phase 4.3): the command buffer's timestamp written just before the render encoder began (after the work before it completed)
            eid = arg >> 8; E(eid)['gpu_pre'] = t if fence and t > 1 else 0
        elif op == 'rkey':
            eid = arg >> 8; d = E(eid); d['hs'] = f'{cb:016x}'; d['hp'] = f'{fence:016x}'; d['nrec'] = lbl
        elif op == 'commit':
            commits_by_tid[tid].append(t)
            if fence:
                for i in range(arg): gen2ser[fence - 1 + i] = cb + i
        elif op == 'gate_exec': gates_by_tid[tid].append(t)
        elif op == 'gate_sig': gate_sig_t.append(t)
        elif op == 'present': present_t.append(t)
        elif op == 'nq_wait': nqwait_by_tid[tid].append(t); waits.append((t, fr, cb, fence, arg, lbl))
        elif op == 'disp': disps.append((fr, arg >> 8, chr(arg & 0xff) if arg else '-', lbl, cb, fence))   # v6: fence bits 16-31 = the NVN queue tag (0: older host)
        elif op == 'prog': progs.append((fr, arg >> 8, lbl, cb, fence))
        elif op == 'tread': treads.append((fr, arg >> 8, q, cb, fence, lbl))
        elif op == 'nq_prod': nqprod[cb].append((t, fence, arg, lbl, q))
        elif op == 'store': E(arg >> 8)['store'] = (cb, fence)
    gate_sig_t.sort(); present_t.sort()
    # v7 (phase 4.3 fix, README.md "gpu_pre"): gpu_pre is the command buffer's completion stamp, "the work before it in its buffer had drained by":
    # an upper bound ~20 us late, not the encoder's start, and the next pass does not wait for it. A render encoder whose pre lands within PRE_LAG of the max
    # end of the encoders before it in its buffer (prior_e) and whose after-vertex b >= prior_e starts at prior_e: [prior_e, b) is its own vertex / launch
    # time (stage a), not idle. pre > e (bad: it waited on something the capture does not stamp; cause open) is dropped: the gap keeps its hazard class
    # (barrier / in_buffer), never render_ub. First in its buffer (no prior_e): min(pre, b) as v6. gpu_b_raw keeps the after-vertex stamp.
    PRE_LAG = 100_000
    pre_stat = collections.Counter(); pre_lag = collections.defaultdict(list); pre_ge = [0, 0]
    byser_ = collections.defaultdict(list)
    for d in enc.values():
        if 'gpu_b' in d and d.get('ser'): byser_[d['ser']].append(d)
    for l_ in byser_.values():
        pm = 0
        for d in sorted(l_, key=lambda x: x['eid']):
            d['prior_e'] = pm
            if (d.get('gpu_e') or 0) > pm: pm = d['gpu_e']
    for d in enc.values():
        if d.get('kind') != 'R' or not d.get('gpu_b') or not d.get('gpu_e'): continue
        p = d.get('gpu_pre')
        if p is None: continue
        if not p: pre_stat['none'] += 1; continue
        d['pre_seen'] = 1; pe = d.get('prior_e') or 0; b, e = d['gpu_b'], d['gpu_e']
        if pe: pre_ge[0] += p >= pe; pre_ge[1] += 1
        cls = 'bad' if p > e else 'gt_b' if p > b else 'ok'
        if pe: pre_lag[cls].append(p - pe)
        if cls == 'bad': pre_stat['bad'] += 1; d['gpu_pre'] = 0; continue
        d['gpu_b_raw'] = b
        if not pe: pre_stat[cls + '_first'] += 1; d['gpu_b'] = min(p, b); continue
        if p - pe < PRE_LAG and b >= pe: pre_stat[cls] += 1; d['gpu_b'] = pe
        else: pre_stat[cls + '_lag'] += 1   # pre long after prior_e, or b before it: keep b, the gap keeps its hazard class
    dagg = collections.defaultdict(lambda: {'n': 0, 'keys': collections.Counter(), 'nq': collections.Counter()})   # v6 (phase 4.4): game dispatches per encoder
    for fr_, e_, k_, key_, g_, fl_ in disps:
        if not e_: continue
        a_ = dagg[e_]; a_['n'] += 1; a_['keys']['c' + key_] += 1
        if fl_ >> 16 & 0xffff: a_['nq'][fl_ >> 16 & 0xffff] += 1
    for d in enc.values():   # gate flag: the encoder was recorded between a gate_exec and the next commit on its thread
        tid, rb = d.get('tid'), d.get('rec_b')
        d['gate'] = 0
        if tid is None or rb is None: continue
        g = gates_by_tid.get(tid, []); i = bisect.bisect_right(g, rb) - 1
        if i < 0: continue
        c = commits_by_tid.get(tid, []); j = bisect.bisect_right(c, g[i])
        if j >= len(c) or rb < c[j]: d['gate'] = 1
        if 'ser' not in d and d.get('gen') in gen2ser: d['ser'] = gen2ser[d['gen']]
    # unjoinable gpu_enc rows (not 'outside'): no enc_begin in the window, serial 0 or not a commit's, a serial other than the one its g_cbgen was committed as
    # (a pre-fix host reused the serial map slot past the window), or the eid resolved twice; they are left out of passes' GPU times and of frames
    unj = collections.Counter()
    for d in enc.values():
        if 'gpu_b' not in d: continue
        why = ('no_enc_begin' if 'frame' not in d else 'past_window' if not W0 <= d['frame'] <= W1 else 'no_serial' if not d.get('ser') else 'twice' if d.get('gpu_rows', 1) > 1
               else 'no_commit' if d.get('gen') not in gen2ser else 'stale_serial' if gen2ser[d['gen']] != d['ser'] else None)
        if why: unj[why] += 1; d['unjoinable'] = why
    # missing stamps: an encoder with work and a stamp 0 makes its command buffer a hole (its time is not idle); no work: expected (an empty pass passes no stamp point)
    hole_ser = set(); miss = collections.Counter()
    for d in enc.values():
        if 'gpu_b' in d and not d.get('unjoinable') and (not d['gpu_b'] or not d['gpu_e']):
            w = has_work(d.get('kind'), d.get('label')); miss['work' if w else 'nowork'] += 1
            if w: hole_ser.add(d.get('ser'))
    for d in enc.values():   # the gate_exec that released the replay for this encoder (its last one before enc_begin), and its draw count
        tid, rb = d.get('tid'), d.get('rec_b'); g = gates_by_tid.get(tid, [])
        i = bisect.bisect_right(g, rb) - 1 if rb is not None else -1
        d['gate_t'] = g[i] if i >= 0 else 0
        m = re.search(r' d(\d+)$', d.get('label') or '')
        d['draws'] = int(m[1]) if m else 0
    for v in nqwait_by_tid.values(): v.sort()
    commit_t = {}   # serial -> commit time
    for t, tid, th, fr, op, q, cb, lbl, fence, arg in rows:
        if op == 'commit':
            for i in range(arg): commit_t[cb + i] = t

    def kv(s):
        out = {}
        for p in (s or '').split(';'):
            if '=' in p: k, v = p.split('=', 1); out[k] = v
        return out
    def hazard(d):   # the entry barrier: full (after all queue stages, before all / blit caller) or relaxed_end (none / before=fragment); from the row's own text in older captures
        b = d.get('barrier') or ''; h = kv(b).get('hazard')
        if h: return h
        if not b: return '-'
        return 'relaxed_end' if b.startswith('none') or 'before=fragment' in b else 'full'
    cols = ['frame', 'eid', 'kind', 'label', 'nvn_q', 'metal_q', 'cb_serial', 'cpu_enc_b', 'cpu_enc_e', 'record_b', 'record_e', 'gpu_b', 'gpu_e',
            'loadstore', 'att_bytes', 'barrier', 'alias', 'split', 'same_att', 'hash_struct', 'hash_shape', 'gate', 'idle_before_ms', 'idle_class']
    lst = sorted((d for d in enc.values() if 'frame' in d or 'gpu_b' in d), key=lambda d: d['eid'])
    # frames: GPU busy = union of the encoders' [gpu_b, gpu_e]; idle gaps inside [first start, last end] with what the next encoder waited for
    frames_tsv = collections.defaultdict(dict)
    fp = os.path.join(run, 'frames.tsv')
    if os.path.exists(fp):
        for ln in open(fp, errors='replace'):
            f = ln.rstrip('\n').split('\t')
            if len(f) >= 3 and f[1].startswith('@'):
                try: frames_tsv[int(f[0])][f[1]] = float(f[2])
                except ValueError: pass
    byf = collections.defaultdict(list)
    for d in lst:
        if d.get('gpu_b') and d.get('gpu_e') and 'frame' in d and not d.get('unjoinable'): byf[d['frame']].append(d)
    WHY = ['gate', 'wait', 'cpu_encode', 'commit', 'present', 'cb_seam', 'render_ub', 'host_pass', 'barrier', 'in_buffer', 'gpu_other']
    allf = collections.defaultdict(list)   # every encoder recorded in the frame (CPU side), stamped or not
    for d in lst:
        if 'frame' in d: allf[d['frame']].append(d)
    def classify(g0, g1, last, d):
        same = last.get('ser') is not None and last.get('ser') == d.get('ser')
        rb, ce = d.get('rec_b') or 0, d.get('cpu_e') or d.get('cpu_b') or 0
        if d['gate'] and d['gate_t'] > g0: return 'gate'
        if rb > g0:
            v = nqwait_by_tid.get(d.get('tid'), []); k = bisect.bisect_right(v, g0)
            if k < len(v) and v[k] <= rb: return 'wait'
        if rb > g0 or ce > g0: return 'cpu_encode'
        if commit_t.get(d.get('ser'), 0) > g0: return 'commit'
        if not same:
            k = bisect.bisect_right(present_t, g0)
            return 'present' if k < len(present_t) and present_t[k] < g1 else 'cb_seam'
        if d.get('kind') == 'R' and d.get('pre_seen'): return 'barrier' if hazard(d) == 'full' else 'in_buffer'   # v7: start = prior_e (or b kept, or pre dropped as bad): the gap is not this pass's vertex time
        if d.get('kind') == 'R' and not d.get('label'): return 'host_pass'
        if d.get('kind') == 'R' and d['draws'] > 0: return 'render_ub'
        return 'barrier' if d.get('barrier') else 'gpu_other'
    worst = 0.0; ub_tot = collections.Counter()
    with open(os.path.join(run, 'frames_cap.tsv'), 'w') as o:
        o.write('frame\tcpu_ms\tenc_busy_ms\tenc_span_ms\tsub_cpu_ms\tpresent_cpu_ms\tgpu_busy_ms\tgpu_span_ms\tidle_ms\t' + '\t'.join(f'idle_{w}_ms' for w in WHY) + '\thole_ms\tencoders\n')
        for fr in sorted(byf):
            ds = sorted(byf[fr], key=lambda d: d['gpu_b']); busy = 0; idle = dict.fromkeys(WHY, 0.0); hole = 0.0; tot = 0.0
            cs, ce = ds[0]['gpu_b'], ds[0]['gpu_e']; last = ds[0]   # last: the encoder that ends the current busy stretch
            ds[0]['idle_b'] = 0.0
            for d in ds[1:]:
                if d['gpu_b'] > ce:
                    busy += ce - cs; g0, g1 = ce, d['gpu_b']; d['idle_b'] = (g1 - g0) / 1e6
                    if last.get('ser') in hole_ser or d.get('ser') in hole_ser:   # beside a command buffer with an unstamped encoder that has work: not idle
                        hole += (g1 - g0) / 1e6; d['idle_c'] = 'hole'; cs, ce, last = d['gpu_b'], d['gpu_e'], d; continue
                    w = classify(g0, g1, last, d); d['idle_c'] = w
                    idle[w] += (g1 - g0) / 1e6; tot += (g1 - g0) / 1e6; cs, ce, last = d['gpu_b'], d['gpu_e'], d
                else:
                    d['idle_b'] = 0.0
                    if d['gpu_e'] > ce: ce, last = d['gpu_e'], d
            busy += ce - cs; span = max(d['gpu_e'] for d in ds) - ds[0]['gpu_b']; ub_tot.update(idle); ub_tot['n'] += 1
            worst = max(worst, abs(sum(idle.values()) - tot), abs((span - busy) / 1e6 - tot - hole))
            a = allf.get(fr, ds); rb = [d['rec_b'] for d in a if d.get('rec_b')]; re_ = [d['rec_e'] for d in a if d.get('rec_e')]
            cb = [d['cpu_b'] for d in a if d.get('cpu_b')]; cen = [d['cpu_e'] for d in a if d.get('cpu_e')]
            cpu = (max(re_) - min(rb)) / 1e6 if rb and re_ else float('nan')
            eb = sum(d['cpu_e'] - d['cpu_b'] for d in a if d.get('cpu_b') and d.get('cpu_e') and d['cpu_e'] >= d['cpu_b']) / 1e6
            es = (max(cen) - min(cb)) / 1e6 if cb and cen else float('nan'); ft = frames_tsv.get(fr, {})
            o.write(f"{fr}\t{cpu:.3f}\t{eb:.3f}\t{es:.3f}\t{ft.get('@sub_cpu_ms', float('nan')):.3f}\t{ft.get('@cpu_ms', float('nan')):.3f}\t{busy/1e6:.3f}\t{span/1e6:.3f}\t{tot:.3f}\t"
                    + '\t'.join(f'{idle[w]:.3f}' for w in WHY) + f'\t{hole:.3f}\t{len(ds)}\n')
    print(f'CHECK idle classes sum to idle_ms and span - busy = idle + hole: worst deviation {worst:.6f} ms')
    print(f"IDLE ms/f: render_ub {ub_tot['render_ub']/max(1,ub_tot['n']):.3f} (gate 0 with gpu_pre), in_buffer {ub_tot['in_buffer']/max(1,ub_tot['n']):.3f}, barrier {ub_tot['barrier']/max(1,ub_tot['n']):.3f}, host_pass {ub_tot['host_pass']/max(1,ub_tot['n']):.3f}, cb_seam {ub_tot['cb_seam']/max(1,ub_tot['n']):.3f}")
    npre_r = sum(1 for d in enc.values() if d.get('kind') == 'R' and d.get('gpu_b') and d.get('gpu_e') and has_work('R', d.get('label')))
    if pre_stat or ops.get('gpu_pre'):
        wp = [d for d in enc.values() if d.get('kind') == 'R' and d.get('gpu_pre') and d.get('gpu_e') and has_work('R', d.get('label'))]; nwp = len(wp)
        q_ = lambda v, f: sorted(v)[int(f * (len(v) - 1))] / 1e3 if v else float('nan')
        g1 = 100.0 * pre_ge[0] / max(1, pre_ge[1]); rub = ub_tot['render_ub'] / max(1, ub_tot['n'])
        print(f"GATE pre >= max prior end in its CB on {g1:.2f} % of {pre_ge[1]} render encoders with pre and a prior (gate 99 %): {'PASS' if g1 >= 99 else 'FAIL'}")
        print(f"GATE render_ub {rub:.4f} ms/f after reclassification (gate <= 0.05): {'PASS' if rub <= 0.05 else 'FAIL'}")
        npr = sum(v for k, v in pre_stat.items() if k != 'none'); bl = pre_lag['bad']
        print(f"OPEN pre bad (pre > e, dropped; cause open): {pre_stat['bad']} = {100.0*pre_stat['bad']/max(1,npr):.2f} % of {npr} with pre; lag pre - prior_e p10/p50/p90 "
              f"{q_(bl,.1):.1f}/{q_(bl,.5):.1f}/{q_(bl,.9):.1f} us (ok {q_(pre_lag['ok'],.5):.1f}, gt_b {q_(pre_lag['gt_b'],.5):.1f} us p50)")
        print(f"PRE gpu_pre on {100.0*nwp/max(1,npre_r):.2f} % of {npre_r} stamped render encoders with work; " + ', '.join(f'{k} {v}' for k, v in sorted(pre_stat.items()))
              + f' (ok / gt_b: start = prior_e; _first: first in CB, min(pre, b); _lag: pre - prior_e >= {PRE_LAG/1e3:.0f} us or b < prior_e, b kept; bad: pre > e, dropped)')
    # ---- v3 (T-301 step 2): attribution sweep, frames_attr.tsv, edges.tsv ----
    M2_GBPS = float(os.environ.get('M2_GBPS', '100'))
    GAME_H = {'op27', 'clear_tex', 'clear_batch', 'clear_tri', 'copy_draw', 'copy_t2t', 'draw_tex', 'fam_clear', 'clear_own', 'pending_clear', 'lazy_clear'}
    mfx_t.sort()
    def hkind(d):   # host kind of an H: label, or None (old captures: an unlabelled render pass is host-made)
        l = d.get('label') or ''
        if l.startswith('H:'): return l[2:].split(':', 1)[0]
        if d.get('kind') == 'R' and not l: return 'host'
        return None
    def is_host(d):
        h = hkind(d); return h is not None and h not in GAME_H
    def ls_ns(d):   # load + store bytes of a render pass's attachments / M2_GBPS, in ns
        p = kv(d.get('pass')); atts = [(k, v.split(',')) for k, v in p.items() if k[:1] in 'cds' and k[1:].isdigit()]
        atts = [(k, v) for k, v in atts if 'mless' not in v]
        if not atts: return 0.0
        try: tot = float(p.get('bytes', 0))
        except ValueError: tot = 0.0
        per = tot / len(atts); n = 0; st = d.get('store')
        for k, v in atts:
            L = next((x[1:] for x in v if x[:1] == 'L' and x[1:].isdigit()), '0'); S = next((x[1:] for x in v if x[:1] == 'S' and x[1:].isdigit()), '0')
            if S == '4' and st:   # v4: the store action it got at the end (store row): bit c0-7, 8 depth, 9 stencil
                bit = 8 if k[0] == 'd' else 9 if k[0] == 's' else int(k[1:])
                S = '1' if st[0] >> bit & 1 else '0' if st[1] >> bit & 1 else S
            n += (L == '1') + (S not in ('0',))   # load = Load; store = anything but DontCare (4 = decided at the end: counted)
        return per * n / (M2_GBPS * 1e9) * 1e9
    good = [d for d in lst if d.get('gpu_b') and d.get('gpu_e') and 'frame' in d and not d.get('unjoinable')]
    segs = []; mid_stat = collections.Counter(); per_enc = 0
    for d in good:
        b, e = d['gpu_b'], d['gpu_e']; per_enc += e - b
        if d.get('kind') == 'R' and not is_host(d):
            m = d.get('gpu_mid') or 0; f = min(ls_ns(d), e - b)
            ok = b < m < e
            mid_stat['ok' if ok else 'at_end' if m and m >= e else 'at_start' if m and m <= b else 'none'] += 1
            if ok:
                f = min(f, e - m); segs.append((b, m, 'a', d)); segs.append((m, e - f, 'b', d))
            else:
                segs.append((b, e - f, 'bu', d))
            if f > 0: segs.append((e - f, e, 'f', d))
        else:
            segs.append((b, e, 'd' if is_host(d) else 'c', d))
    segs = [x for x in segs if x[1] > x[0]]
    ev = []
    for i, (s0, s1, c, d) in enumerate(segs): ev.append((s0, 1, i)); ev.append((s1, 0, i))
    ev.sort(key=lambda x: (x[0], x[1]))
    # frame windows
    fb = {}
    for d in good: fb[d['frame']] = min(fb.get(d['frame'], 1 << 62), d['gpu_b'])
    fl = {}
    for d in good: fl[d['frame']] = max(fl.get(d['frame'], 0), d['gpu_e'])
    frs = sorted(fb); win = []
    for i, fr in enumerate(frs):
        w1 = fb[frs[i + 1]] if i + 1 < len(frs) and frs[i + 1] == fr + 1 else fl[fr]
        win.append((fb[fr], max(w1, fb[fr]), fr))
    GSUB = ['gate', 'wait', 'cpu_encode', 'commit', 'present', 'cb_seam', 'in_buffer', 'other']
    COLS = ['a_vertex', 'b_fragment', 'c_compute', 'd_host', 'e_barrier', 'f_loadstore', 'g_idle', 'unclassed']
    acc = {fr: collections.Counter() for fr in frs}
    wi = 0
    def put(t0, t1, key):   # add [t0, t1) to the frame windows it falls in
        nonlocal wi
        while wi < len(win) and win[wi][1] <= t0: wi += 1
        j = wi
        while j < len(win) and win[j][0] < t1:
            a0, a1 = max(t0, win[j][0]), min(t1, win[j][1])
            if a1 > a0: acc[win[j][2]][key] += a1 - a0
            j += 1
    import heapq
    active = {}; hp_ = []; last_end = None; prev_t = None
    tl = []   # v5 (T-301 step 3A): the sweep's own slices: t0, t1, frame, eid (owner; '-' in a gap), stage a/b/c/d/f or gap class, active encoders
    def gap_class(g0, g1, last, d):
        if last is None or d is None: return 'g', 'other'
        if last.get('ser') in hole_ser or d.get('ser') in hole_ser: return 'unclassed', None
        w = classify(g0, g1, last, d)
        if w in ('gate', 'wait', 'cpu_encode', 'commit', 'present'): return 'g', w
        lo = min(last.get('rec_e') or 0, last.get('cpu_e') or 1 << 62); hi = max(d.get('rec_b') or 0, d.get('cpu_b') or 0)
        k = bisect.bisect_left(mfx_t, lo)
        if k < len(mfx_t) and mfx_t[k] <= hi: return 'd', 'mfx'
        if w == 'cb_seam': return 'g', 'cb_seam'
        if is_host(d): return 'd', 'host_pass'
        return ('e', None) if hazard(d) == 'full' else ('g', 'in_buffer')
    gapsub = {fr: collections.Counter() for fr in frs}; dsub = {fr: collections.Counter() for fr in frs}
    for t, typ, i in ev:
        if prev_t is not None and t > prev_t:
            if active:
                while hp_ and hp_[0][2] not in active: heapq.heappop(hp_)
                c = segs[hp_[0][2]][2]; c = 'b' if c == 'bu' else c
                put(prev_t, t, {'a': 'a_vertex', 'b': 'b_fragment', 'c': 'c_compute', 'd': 'd_host', 'f': 'f_loadstore'}[c])
                od = segs[hp_[0][2]][3]; tl.append((prev_t, t, od['frame'], od['eid'], c, len(active)))
                if segs[hp_[0][2]][2] == 'bu': put(prev_t, t, 'b_unsplit')
                if len(active) > 1: put(prev_t, t, 'overlap')
            elif last_end is not None:
                d = segs[i][3] if typ == 1 else None
                cls, sub = gap_class(prev_t, t, last_end, d)
                key = {'g': 'g_idle', 'e': 'e_barrier', 'd': 'd_host', 'unclassed': 'unclassed'}[cls]
                put(prev_t, t, key)
                if sub: put(prev_t, t, ('g:' if cls == 'g' else 'd:') + sub)
                od = d or last_end; tl.append((prev_t, t, od['frame'], od['eid'] if d else '-', key[0] + (':' + sub if sub else ''), 0))
        if typ == 1:
            active[i] = 1; heapq.heappush(hp_, (segs[i][3]['gpu_b'], segs[i][3]['eid'], i))
        else:
            active.pop(i, None); last_end = segs[i][3]   # a gap can only begin at an end: this encoder bounds it
        prev_t = t
    with open(os.path.join(run, 'timeline.tsv'), 'w') as o:   # v5: the counter joiner splits GPU samples over these slices
        o.write('t0\tt1\tframe\teid\tstage\tactive\n')
        for x in tl: o.write('\t'.join(map(str, (round(x[0]), round(x[1])) + tuple(x[2:]))) + '\n')
    # ---- v6 (T-301 phase 4.3/4.4): per-encoder stage time from the sweep (each busy ns once, so the rows sum to the timeline), role, dispatches; passes.tsv; layer1 ----
    est = collections.defaultdict(collections.Counter); stc = collections.Counter()
    for t0, t1, fr_, e_, c_, act in tl:
        if act > 0: est[e_][c_] += t1 - t0; stc[c_] += t1 - t0
    pprog = collections.defaultdict(collections.Counter)
    for fr_, e_, key_, n_, ov_ in progs: pprog[e_][key_] += n_
    def role(d):
        k = d.get('kind'); n = dagg[d['eid']]['n'] if d['eid'] in dagg else 0
        if is_host(d): return {'R': 'host_render', 'C': 'host_compute', 'B': 'host_blit'}.get(k, 'host_' + str(k))
        if k == 'R': return 'game_render'
        if k in ('B', 'C') and n > 0: return 'game_compute'
        return 'blit' if k == 'B' else 'game_other'
    def dnq(d):   # the dispatches' NVN queue tags (v6 host), else '~' + the pass row's queue (older captures: the queue the encoder opened under)
        a_ = dagg.get(d['eid'])
        if a_ and a_['nq']: return ','.join(str(q) for q, _ in a_['nq'].most_common())
        return '~' + str(d.get('nq', '-')) if a_ and a_['n'] else '-'
    for d in lst: d['role'] = role(d)
    cols += ['gpu_pre', 'vertex_ms', 'frag_ms', 'ls_ms', 'compute_ms', 'host_ms', 'role', 'ndisp', 'disp_keys', 'disp_nq']
    with open(os.path.join(run, 'passes.tsv'), 'w') as o:
        o.write('\t'.join(cols) + '\n')
        for d in lst:
            p = kv(d.get('pass')); b = kv(d.get('barrier')); s = est.get(d['eid'], {}); a_ = dagg.get(d['eid'])
            ls = ','.join(f"{k}:{v.split(',')[2]}/{v.split(',')[3]}" for k, v in p.items() if k[:1] in 'cds' and k[1:].isdigit() and v.count(',') >= 3)
            bar = (d.get('barrier') or '-').split(';why=')[0].split(';vis=')[0]
            o.write('\t'.join(str(x) for x in [d.get('frame', '-'), d['eid'], d.get('kind', '-'), d.get('label', '-'), d.get('nq', '-'), d.get('mq', '-'), d.get('ser', '-'),
                    d.get('cpu_b', '-'), d.get('cpu_e', '-'), d.get('rec_b', '-'), d.get('rec_e', '-'), d.get('gpu_b_raw', d.get('gpu_b', '-')) or '-', d.get('gpu_e', '-') or '-',
                    ls or '-', p.get('bytes', '-'), bar + ('/' + b.get('why', '') if b else ''), b.get('alias', '-'), p.get('why', '-'), p.get('same', '-'), '-', '-', d['gate'], f"{d['idle_b']:.4f}" if 'idle_b' in d else '-', d.get('idle_c', '-'),
                    d.get('gpu_pre') or '-', f"{s.get('a', 0)/1e6:.4f}", f"{s.get('b', 0)/1e6:.4f}", f"{s.get('f', 0)/1e6:.4f}", f"{s.get('c', 0)/1e6:.4f}", f"{s.get('d', 0)/1e6:.4f}",
                    d['role'], a_['n'] if a_ else 0, ','.join(k for k, _ in a_['keys'].most_common()) if a_ else '-', dnq(d)]) + '\n')
    # layer1_passes.tsv: every game_render and game_compute encoder grouped by a within-run key (label without p<n>, draw / dispatch counts; compute: + its kernels;
    # + its ordinal among same-key encoders of the frame), per-frame means over the frames with a window
    nwin = max(1, len(frs)); L1 = collections.OrderedDict()
    def base(d):
        l = d.get('label') or '-'
        if d.get('kind') == 'R': l = re.sub(r'^p\d+\s+', '', l); l = re.sub(r'\s+d\d+$', '', l)
        else: l = re.sub(r'^(H:[^:]+:)?[BC]:p\d+:', '', l); l = re.sub(r':(c\d+d\d+|d\d+u\d+c\d+)$', '', l)
        if d['role'] == 'game_compute': l += ' ' + '+'.join(sorted(dagg[d['eid']]['keys']))
        return d.get('kind', '-') + ' ' + l
    ordn = collections.Counter()
    for d in sorted(good, key=lambda d: (d['frame'], d['gpu_b'])):
        if d['role'] not in ('game_render', 'game_compute'): continue
        bk = base(d); ordn[(d['frame'], bk)] += 1; ck = f"{bk} #{ordn[(d['frame'], bk)]}"
        g = L1.setdefault(ck, {'role': d['role'], 'n': 0, 'nq': collections.Counter(), 'ndisp': 0, 'draws': 0, 'st': collections.Counter(), 'span': 0, 'pk': collections.Counter()})
        s = est.get(d['eid'], {}); g['n'] += 1; g['nq'][d.get('nq', '-')] += 1; g['draws'] += d['draws']; g['span'] += d['gpu_e'] - d['gpu_b']
        g['ndisp'] += dagg[d['eid']]['n'] if d['eid'] in dagg else 0; g['st'].update(s); g['pk'].update(pprog.get(d['eid'], {}))
        if d['eid'] in dagg: g['pk'].update(dagg[d['eid']]['keys'])
    with open(os.path.join(run, 'layer1_passes.tsv'), 'w') as o:
        o.write('ckey\trole\tframes\tnvn_q\tndisp_f\tdraws_f\tgpu_ms\tspan_ms\tvertex_ms\tfrag_ms\tls_ms\tcompute_ms\tprog_keys\n')
        for ck, g in sorted(L1.items(), key=lambda x: -sum(x[1]['st'].values())):
            st = g['st']; o.write(f"{ck}\t{g['role']}\t{g['n']}\t{','.join(str(q) for q, _ in g['nq'].most_common())}\t{g['ndisp']/nwin:.2f}\t{g['draws']/nwin:.1f}\t"
                                  f"{sum(st.values())/1e6/nwin:.4f}\t{g['span']/1e6/nwin:.4f}\t{st['a']/1e6/nwin:.4f}\t{(st['b'])/1e6/nwin:.4f}\t{st['f']/1e6/nwin:.4f}\t{st['c']/1e6/nwin:.4f}\t"
                                  f"{','.join(k for k, _ in g['pk'].most_common(4)) or '-'}\n")
    rc_ = collections.Counter()
    for d in lst: rc_[d['role']] += est.get(d['eid'], {}).get('c', 0)
    l1c = sum(g['st']['c'] for g in L1.values() if g['role'] == 'game_compute')
    tot_c = stc['c']; dl = (tot_c - sum(rc_.values())) / 1e6 / nwin
    print(f"STAGE_C_RECON timeline c {tot_c/1e6/nwin:.4f} ms/f over {len(frs)} frames = " + ' + '.join(f'{k} {v/1e6/nwin:.4f}' for k, v in rc_.most_common() if v)
          + f" (passes.tsv delta {dl:.4f} ms/f); layer1 game_compute {l1c/1e6/nwin:.4f} ms/f = {100.0*l1c/max(1,tot_c):.1f} % of c in {sum(1 for g in L1.values() if g['role']=='game_compute')} keys; "
          f"game_compute encoders {sum(1 for d in good if d['role']=='game_compute')}, with dispatches but host-labelled {sum(1 for d in good if d['role'].startswith('host') and d['eid'] in dagg)}")
    print('LAYER1 top: ' + '; '.join(f"{ck[:40]} {g['role'][5]} {sum(g['st'].values())/1e6/nwin:.3f}" for ck, g in sorted(L1.items(), key=lambda x: -sum(x[1]['st'].values()))[:8]))
    # independent check: union busy and gaps per window (v2's merge)
    ub = {}   # frame -> (union busy, union gaps) inside its window
    iv = sorted((d['gpu_b'], d['gpu_e']) for d in good); merged = []
    for b, e in iv:
        if merged and b <= merged[-1][1]: merged[-1][1] = max(merged[-1][1], e)
        else: merged.append([b, e])
    ends = [m[1] for m in merged]
    for b0, b1, fr in win:
        k = bisect.bisect_right(ends, b0); busy = 0
        while k < len(merged) and merged[k][0] < b1:
            busy += max(0, min(b1, merged[k][1]) - max(b0, merged[k][0])); k += 1
        ub[fr] = (busy, (b1 - b0) - busy)
    errs = []
    with open(os.path.join(run, 'frames_attr.tsv'), 'w') as o:
        o.write('frame\twindow_ms\t' + '\t'.join(f'{c}_ms' for c in COLS) + '\toverlap_ms\terr_ms\tb_unsplit_ms\t' + '\t'.join(f'g_{g}_ms' for g in GSUB) + '\td_mfx_ms\td_host_pass_ms\n')
        for b0, b1, fr in win:
            a = acc[fr]; busy, gaps = ub[fr]; W = b1 - b0
            sb = a['a_vertex'] + a['b_fragment'] + a['c_compute'] + a['d_host'] - a['d:mfx'] - a['d:host_pass'] + a['f_loadstore']
            sg = a['e_barrier'] + a['g_idle'] + a['unclassed'] + a['d:mfx'] + a['d:host_pass']
            tot = sum(a[c] for c in COLS)
            err = ((sb - busy) + (sg - gaps) + (tot - W)) / 1e6; errs.append(abs(err))
            o.write(f'{fr}\t{W/1e6:.4f}\t' + '\t'.join(f'{a[c]/1e6:.4f}' for c in COLS) + f"\t{a['overlap']/1e6:.4f}\t{err:.4f}\t{a['b_unsplit']/1e6:.4f}\t"
                    + '\t'.join(f"{a['g:'+g]/1e6:.4f}" for g in GSUB) + f"\t{a['d:mfx']/1e6:.4f}\t{a['d:host_pass']/1e6:.4f}\n")
    n_ok = sum(1 for x in errs if x < 0.1)
    print(f"SUMCHECK frames {len(errs)}: |err| < 0.1 ms on {100.0*n_ok/max(1,len(errs)):.1f} % (target 95 %); max |err| {max(errs) if errs else 0:.4f} ms; "
          f"mid stamps: " + ', '.join(f'{k} {v}' for k, v in sorted(mid_stat.items())) + f" (game render passes; at_end = Relaxed collapsed onto the end)")
    nw_ = max(1, len(win)); sa_ = lambda k: sum(acc[fr][k] for fr in frs) / 1e6 / nw_
    print(f"STAGE_A vertex/launch {sa_('a_vertex'):.4f} ms/f, b_fragment {sa_('b_fragment'):.4f}, e_barrier {sa_('e_barrier'):.4f}, g_idle {sa_('g_idle'):.4f} "
          f"(g in_buffer {sa_('g:in_buffer'):.4f}) over {len(win)} frames")
    # edges.tsv
    byeid = {d['eid']: d for d in good}
    prev_work = None; prev_r = None; last_gate = None; nedge = collections.Counter()
    with open(os.path.join(run, 'edges.tsv'), 'w') as o:
        o.write('frame\tproducer\tconsumer\thazard\tenforcing\tprod_kind\tcons_kind\tprod_end_ns\tcons_start_ns\tslack_ms\n')
        for d in sorted(good, key=lambda d: d['eid']):
            bar = kv(d.get('barrier')); why = bar.get('why', '-'); outs = []
            if 'prod' in bar:
                p = int(bar['prod'] or 0)
                if p: outs.append((p, bar.get('hazard', 'full'), 'entry:' + why if bar.get('hazard') != 'relaxed_end' else 'prev_end:relaxed'))
                for x in (bar.get('ld', '-') or '-').split(','):
                    if x.isdigit(): outs.append((int(x), 'load', 'attachment_load+' + why))
            elif prev_work is not None:
                hz = hazard(d); outs.append(((prev_r if hz == 'relaxed_end' and prev_r else prev_work)['eid'], hz + '?', 'inferred:' + why))
            if d.get('gate_t') and d['gate_t'] != last_gate: outs.append((0, 'gate', 'gate_exec'))   # the first encoder the replay recorded after a gate released it
            last_gate = d.get('gate_t'); prev_r = d if d.get('kind') == 'R' else prev_r
            for p, hz, enf in outs:
                pd = byeid.get(p); pe = pd['gpu_e'] if pd else 0
                cs = (d.get('gpu_mid') or d['gpu_b']) if hz == 'relaxed_end' else d['gpu_b']
                sl = f'{(cs - pe)/1e6:.4f}' if pe else '-'
                o.write(f"{d['frame']}\t{p}\t{d['eid']}\t{hz}\t{enf}\t{pd.get('kind','-') if pd else '-'}\t{d.get('kind','-')}\t{pe or '-'}\t{cs}\t{sl}\n"); nedge[hz] += 1
            if has_work(d.get('kind'), (d.get('label') or '').split(':', 1)[1] if (d.get('label') or '').startswith('H:') and ':' in d.get('label', '')[2:] else d.get('label')): prev_work = d
    print('EDGES ' + ', '.join(f'{k} {v}' for k, v in sorted(nedge.items())) + f'; producer joined {100.0*sum(1 for d in good if "prod" in kv(d.get("barrier")))/max(1,len(good)):.1f} % of encoders (0: pre-step-2 capture, inferred)')
    hk = collections.Counter(hkind(d) for d in good if hkind(d)); print('HOST labels: ' + ', '.join(f'{k} {v}' for k, v in hk.most_common(14)))
    print(f"JOIN v3: eid->pass {100.0*sum(1 for d in good if d.get('pass'))/max(1,len(good)):.1f} %, rkey {100.0*sum(1 for d in good if d.get('hs'))/max(1,len(good)):.1f} %, "
          f"gpu_mid on game render {100.0*sum(1 for d in good if d.get('kind')=='R' and not is_host(d) and 'gpu_mid' in d)/max(1,sum(1 for d in good if d.get('kind')=='R' and not is_host(d))):.1f} %, "
          f"MetalFX rows {len(mfx_t)}")
    if frs:   # one frame table (the middle frame)
        fr = frs[len(frs) // 2]; print(f'ATTR frame {fr}:')
        for ln in open(os.path.join(run, 'frames_attr.tsv')):
            if ln.split('\t')[0] in ('frame', str(fr)): print('  ' + ln.rstrip())

    # ---- v4 (T-301 step 2b): dispatches, programs, per-read edges, wait producers, stores, guest barrier bits ----
    lab = lambda e: (enc.get(e) or {}).get('label') or '-'
    if disps or progs or treads or waits:
        FL = ['indirect', 'game_barrier', 'host_engine', 'builtin']
        with open(os.path.join(run, 'dispatches.tsv'), 'w') as o:
            o.write('frame\teid\tkind\tlabel\tkey\tx\ty\tz\tflags\tgbits\n')
            for fr, e, k, key, g, fl in disps:
                o.write(f"{fr}\t{e}\t{k}\t{lab(e)}\t{key}\t{g & 0x1fffff}\t{g >> 21 & 0x1fffff}\t{g >> 42 & 0x1fffff}\t{','.join(n for i, n in enumerate(FL) if fl >> i & 1) or '-'}\t{fl >> 32:#x}\n")
        with open(os.path.join(run, 'progs.tsv'), 'w') as o:
            o.write('frame\teid\tkind\tlabel\tprogram\tcount\n')
            for fr, e, key, n, over in progs: o.write(f"{fr}\t{e}\t{(enc.get(e) or {}).get('kind', '-')}\t{lab(e)}\t{key}\t{n}\n")
        HOW = {0: 'sampled', 1: 'image', 2: 'image_rw'}; rd = collections.Counter(); bindless = 0; over = 0
        with open(os.path.join(run, 'reads.tsv'), 'w') as o:
            o.write('frame\tconsumer\tcons_label\ttexture\thow\twriter\twriter_label\twriter_kind\n')
            for fr, e, q, ser, w, l in treads:
                if q == 3: over += ser; bindless += w; continue
                o.write(f"{fr}\t{e}\t{lab(e)}\t{ser}\t{HOW.get(q, q)}\t{w}\t{lab(w) if w else '-'}\t{(enc.get(w) or {}).get('kind', '-') if w else '-'}\n")
                rd['self' if w == e else 'writer' if w else 'unknown'] += 1
        for v in nqprod.values(): v.sort()
        wj = collections.Counter()
        with open(os.path.join(run, 'waits.tsv'), 'w') as o:
            o.write('frame\twait_ns\tnq\tword\tvalue\twhat\tproducer\tprod_kind\tprod_when\tprod_label\n')
            for t, fr, q, val, word, l in waits:
                v = nqprod.get(word, []); i = bisect.bisect_right(v, (t, 1 << 64)) - 1
                if i < 0: o.write(f"{fr}\t{t}\t{q}\t{word:#x}\t{val}\t{l}\t-\t-\t-\t-\n"); wj['none'] += 1; continue
                pt, pv, pa, pl, mode = v[i]; e = pa >> 8; wj['joined'] += 1
                o.write(f"{fr}\t{t}\t{q}\t{word:#x}\t{val}\t{l}\t{e}\t{chr(pa & 0xff) if pa & 0xff else '-'}\t{pl}\t{lab(e)}\n")
        nd = collections.Counter(d[2] for d in disps); gd = [d for d in good if d.get('kind') == 'B' and re.search(r'd([1-9]\d*)$', d.get('label') or '')]
        nfr = max(1, len({d[0] for d in disps}))
        print(f"V4 dispatches {len(disps)} ({len(disps)/nfr:.1f}/frame; into kind " + ', '.join(f'{k} {v}' for k, v in nd.items()) +
              f"), copy encoders holding dispatches {len(gd)} ({sum((d['gpu_e']-d['gpu_b']) for d in gd)/1e6/nfr:.3f} ms GPU/frame); prog rows {len(progs)}; "
              f"reads {sum(rd.values())} (writer known {100.0*(rd['writer']+rd['self'])/max(1,sum(rd.values())):.1f} %, self {rd['self']}), bindless bindings {bindless}, read overflow {over}; "
              f"nq_wait producer joined {wj['joined']}/{sum(wj.values())}; store rows {sum(1 for d in enc.values() if 'store' in d)}")
        gb = collections.Counter(kv(d.get('barrier')).get('gbits', '-') for d in good if kv(d.get('barrier')).get('why') == 'game_full')
        print('V4 game_full guest bits: ' + (', '.join(f'{k} {v}' for k, v in gb.most_common(8)) or 'none'))
    # join report
    print(f'UNJOINABLE gpu_enc {sum(unj.values())}: ' + (', '.join(f'{k} {v}' for k, v in sorted(unj.items())) or 'none') +
          f"; MISSING stamp: with work {miss['work']} (command buffers left out of idle: {len(hole_ser)}), no work {miss['nowork']}")
    g = [d for d in enc.values() if 'gpu_b' in d and not d.get('unjoinable')]; n = len(g) or 1
    pct = lambda k: 100.0 * sum(1 for d in g if d.get(k) is not None) / n
    print(f'frame_capture {run}: {len(rows)} rows; per op: ' + ', '.join(f'{k} {v}' for k, v in sorted(ops.items())))
    print(f'JOIN gpu_enc {len(g)}: pass {pct("pass"):.1f} %, barrier {pct("barrier"):.1f} %, enc_begin {pct("rec_b"):.1f} %, cpu_enc begin {pct("cpu_b"):.1f} % end {pct("cpu_e"):.1f} %, '
          f'cb serial {100.0*sum(1 for d in g if d.get("ser"))/n:.1f} %, gen->serial {100.0*sum(1 for d in g if d.get("gen") in gen2ser)/n:.1f} %, rkey n/a (v1: not built); '
          f'cpu_enc rows without eid {cpu_unjoined}; gated encoders {sum(d["gate"] for d in g)}')
    if byf:   # one frame's pass table and idle breakdown (the middle frame)
        fr = sorted(byf)[len(byf) // 2]; print(f'FRAME {fr}:')
        for d in sorted(byf[fr], key=lambda d: d['gpu_b'])[:40]:
            print(f"  e{d['eid']} {d.get('kind','-')} {d.get('label','-')[:28]:28} gpu {(d['gpu_e']-d['gpu_b'])/1e3:7.1f} us cpu_enc {((d.get('cpu_e') or 0)-(d.get('cpu_b') or 0))/1e3 if d.get('cpu_b') and d.get('cpu_e') else float('nan'):6.1f} us "
                  f"why={kv(d.get('pass')).get('why','-')} same={kv(d.get('pass')).get('same','-')} gate={d['gate']}")
        for ln in open(os.path.join(run, 'frames_cap.tsv')):
            if ln.split('\t')[0] in ('frame', str(fr)): print('  ' + ln.rstrip())
    return 0

if __name__ == '__main__':
    sys.exit(main(sys.argv[1]) if len(sys.argv) > 1 else (print(__doc__) or 2))
