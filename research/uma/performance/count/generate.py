from pathlib import Path
import re,sys,shader_lib
v=shader_lib.view('/Volumes/2TB/nxnative-external/OoT/libs/802d58183c87/b-802d58183c87.img')
hot=Path('t350/abk/keys-hot.txt').read_text().split()
seen=set()
for a in ['A1','B1','B2','A2']:
    seen.update(re.findall(r'T349 p4 bound ([0-9a-f]{16})_b',Path('runs/t349flat-p4-'+a+'/game.log').read_text()))
keys=hot+sorted(seen-set(hot))
assert len(keys)==45 and set(keys)==seen
out=Path('t349/b2/p5/B')
if '--apply' in sys.argv:
    out.mkdir(parents=True,exist_ok=True)
    (out.parent/'keys.txt').write_text('\n'.join(keys)+'\n')
for i,k in enumerate(keys):
    name=k+'_b.metal'
    s=(v/name).read_bytes().decode()
    m=re.search(r'int dmsh_raw_find\(thread const int& (\w+), thread const int& (\w+), (?:const )?device (\w+)& (\w+)\)\s*\{',s)
    lo,hi,typ,t=m.groups()
    assert 'struct '+typ+'\n{\n    uint _m0[1];' in s
    body=s[m.end():s.index('\n}',m.end())]
    assert hi+' << 11' in body and lo+') >> uint(21)' in body and ' & 8191;' in body and ' * 8;' in body
    extra=f"""
    ulong guest=(ulong(uint({hi}))<<32)|uint({lo});
    ulong base=(ulong({t}._m0[65537])<<32)|{t}._m0[65536];
    ulong page=(guest-base)>>14;
    uint selected349=0;
    if (page<{t}._m0[65538]) {{
        uint pairBits={t}._m0[65541+(uint(page)>>1)];
        selected349=(pairBits>>((uint(page)&1)*16))&65535;
    }}
    ulong addr349=ulong({t}._m0[65539])|(ulong({t}._m0[65540])<<32);
    if (addr349!=0) {{
        uint bucket349=selected349 ? 0u : (page<{t}._m0[65538] ? 1u : 2u);
        uint slot349=({i}u*3u+bucket349)*64u+((uint(guest)>>2)&63u);
        atomic_fetch_add_explicit(reinterpret_cast<device atomic_uint*>(addr349)+slot349,1u,memory_order_relaxed);
    }}
    if (selected349) return int(selected349);
"""
    if '--apply' in sys.argv: (out/name).write_text(s[:m.end()]+extra+s[m.end():])
print('validated',len(keys),'counter shaders')
