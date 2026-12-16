from pathlib import Path
import re,sys,shader_lib
v=shader_lib.view('/Volumes/2TB/nxnative-external/OoT/libs/802d58183c87/b-802d58183c87.img')
keys=Path("t350/abk/keys-hot.txt").read_text().split()
assert len(set(keys))==len(keys)==21
for k in keys:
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
    if (page<{t}._m0[65538]) {{
        uint pairBits={t}._m0[65539+(uint(page)>>1)];
        uint entry=(pairBits>>((uint(page)&1)*16))&65535;
        if (entry) return int(entry);
    }}
"""
    for a,src in [('A',s),('B',s[:m.end()]+extra+s[m.end():])]:
        if '--apply' in sys.argv:
            out=Path('t349/b2/p4')/a
            out.mkdir(parents=True,exist_ok=True)
            (out/name).write_text(src)
print('validated',len(keys),'shader pairs')
