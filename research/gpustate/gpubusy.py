#!/usr/bin/env python3
"""GPU busy share from a Metal System Trace: metal-gpu-state-intervals (Active / Idle), plus the GPU performance state if recorded.
usage: gpubusy.py <trace.trace>  -> 'busy 78.4% of 5.98 s (active 4.69 s); perf state: ...'"""
import sys, subprocess, xml.etree.ElementTree as ET, collections
def table(tr, schema):
    x = subprocess.run(['xcrun', 'xctrace', 'export', '--input', tr, '--xpath', f'/trace-toc/run[@number="1"]/data/table[@schema="{schema}"]'], capture_output=True).stdout
    if not x.strip(): return []
    root = ET.fromstring(x); ids = {}
    def val(e):
        if 'ref' in e.attrib: e = ids[e.attrib['ref']]
        elif 'id' in e.attrib: ids[e.attrib['id']] = e
        for c in e.iter():
            if 'id' in c.attrib: ids.setdefault(c.attrib['id'], c)
        return e
    out = []
    for row in root.iter('row'):
        out.append([val(c) for c in row])
    return out
tr = sys.argv[1]
rows = table(tr, 'metal-gpu-state-intervals'); acc = collections.Counter()
t0 = t1 = None
for r in rows:
    start, dur, state = int(r[0].text), int(r[1].text), r[2].get('fmt') or r[2].text
    acc[state] += dur; t0 = start if t0 is None else min(t0, start); t1 = max(t1 or 0, start + dur)
if not rows: sys.exit('gpubusy: no metal-gpu-state-intervals in ' + tr)
span = (t1 - t0) / 1e9; act = acc.get('Active', 0) / 1e9
msg = f'busy {100 * act / span:.1f}% of {span:.2f} s (active {act:.2f} s)'
ps = table(tr, 'gpu-performance-state-intervals')
if ps:
    c = collections.Counter()
    for r in ps:
        try: c[r[2].get('fmt') or r[2].text] += int(r[1].text)
        except Exception: pass
    tot = sum(c.values()) or 1
    msg += '; perf state ' + ', '.join(f'{k} {100 * v / tot:.0f}%' for k, v in c.most_common(3))
print(msg)
