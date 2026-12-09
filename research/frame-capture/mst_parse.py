# Parse xctrace metal-gpu-intervals export (id/ref compressed) into TSV.
import sys, xml.etree.ElementTree as ET
src, out = sys.argv[1], sys.argv[2]
ids = {}
def val(e):
    r = e.get('ref')
    if r is not None: return ids.get(r, '')
    v = e.get('fmt') if e.tag in ('formatted-label','gpu-channel-name','gpu-state','process','metal-device-name','metal-object-label') else (e.text or '')
    if e.tag == 'formatted-label':
        s = e.find('string'); v = (s.text if s is not None and s.text else (s.get('fmt') if s is not None else e.get('fmt','')))
        if s is not None and s.get('ref'): v = ids.get(s.get('ref'), '')
        if s is not None and s.get('id'): ids[s.get('id')] = v
    if e.get('id'): ids[e.get('id')] = v
    return v
cols = None
with open(out, 'w') as f:
    for ev, e in ET.iterparse(src, events=('end',)):
        if e.tag == 'schema':
            cols = [c.findtext('mnemonic') for c in e.findall('col')]
            f.write('\t'.join(cols) + '\n')
        elif e.tag == 'row':
            vals = []
            for c in list(e):
                vals.append(str(val(c)).replace('\t', ' ').replace('\n', ' '))
                # register nested ids
                for sub in c.iter():
                    if sub is not c and sub.get('id') and sub.get('id') not in ids:
                        ids[sub.get('id')] = sub.text or sub.get('fmt', '')
            f.write('\t'.join(vals) + '\n')
            e.clear()
