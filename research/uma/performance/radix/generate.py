"""Offline compiler models. No host table binding or dispatch."""
import re
from pathlib import Path
d=Path('t349/b3/compiler')
out=Path('t349/b3/radix')
out.mkdir(exist_ok=True)
def helper(src,name):
    start=src.index('int '+name+'(')
    return src[start:src.index('\n}',start)+2]
s=(d/'vs_stock.metal').read_text()
direct=(d/'vs_direct.metal').read_text()
main=s.split('vertex main0_out main0(')[1].split('vertex main0_out main0_z(')[0]
sites=re.findall(r'int (_\d+) = (_12[78]|dmsh_raw_base)\(',main)
assert len(sites)==69 and [f for k,f in sites[:5]]==['dmsh_raw_base']*2+['_128']*3
assert sum(f=='_127' for k,f in sites[5:])==8
for tag in ('stock','direct','palette_direct','other_direct','radix','palette_radix','small_root','flat_index'):
    code=s
    for fn in ('dmsh_raw_base','_127','_128'):
        h=helper(direct,fn)
        if tag=='stock' or (fn=='dmsh_raw_base' and tag not in ('direct','other_direct')):continue
        if tag in ('radix','palette_radix','small_root','flat_index'):
            # 40-bit addresses, 4 KiB data pages. First sentinel sends high addresses to zero.
            shift=26 if tag=='small_root' else 21
            mask=(1<<(shift-12))-1
            addr=f"""    ulong root349=min(guest349>>{shift}, {1<<(40-shift)}ul);
    const device ulong *leaf349=reinterpret_cast<const device ulong*>(desc349[32768ul+root349]);
    ulong gpu349=leaf349[(guest349>>12)&{mask}ul]+(guest349&4095ul);"""
            if tag=='flat_index':
                addr='    ulong gpu349=desc349[32768ul+min(guest349>>12,268435456ul)]+(guest349&4095ul);'
            h=h.replace('    ulong gpu349=guest349+desc349[0];',addr)
            assert 'guest349+desc349' not in h
        new='probe349'+fn
        code=code.replace(helper(code,fn),h.replace('int '+fn+'(', 'int '+new+'(')+'\n\nstatic inline __attribute__((always_inline))\n'+helper(code,fn))
        ids=[k for i,(k,f) in enumerate(sites) if f==fn and (i>=5 if tag.startswith('palette') else i<5 if tag=='other_direct' else True)]
        for k in ids:
            a='int '+k+' = '+fn+'('
            assert code.count(a)==3
            code=code.replace(a,'int '+k+' = '+new+'(')
    (out/(tag+'.metal')).write_text(code)
    print(tag,code.count(' = probe349')//3)
