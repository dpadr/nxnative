"""Compile-only resource models. Never issue draws or dispatches with these libraries."""
from pathlib import Path
import re,shader_lib
v=shader_lib.view('/Volumes/2TB/nxnative-external/OoT/libs/802d58183c87/b-802d58183c87.img')
root=Path('t349/b3/compiler')
root.mkdir(parents=True,exist_ok=True)
def model(s,checked):
    start=s.index('static __attribute__((noinline))\nint dmsh_raw_find(')
    s=s[:start]+s[s.index('\n}',start)+2:]
    calls=0
    def transform(m):
        nonlocal calls
        head,name,body=m.groups()
        if 'dmsh_raw_find(' not in body: return m[0]
        calls+=1
        args=re.findall(r'& (\w+)',head)
        group=name=='dmsh_raw_base'
        lo,hi=args[:2]
        table=args[3 if group else 2]
        assert table+'._m0[' in body
        # Descriptor words 0:1 are delta, 2:3 guest start, 4:5 exclusive end.
        code=f"""
    const device ulong *desc349=reinterpret_cast<const device ulong*>(&{table});
    ulong guest349=as_type<ulong>(uint2(uint({lo}),uint({hi})));
    ulong gpu349=guest349+desc349[0];
"""
        if checked:
            code+="""
    ulong available349=guest349>=desc349[1] && guest349<desc349[2] ? desc349[2]-guest349 : 0ul;
"""
        if group:
            assert body.count('dmsh_raw_find(')==2
            a,b,c,d,e,f=args[-6:]
            for x in (a,b,c,d,e,f): assert x+' = ' in body
            code+=f"""    {a}=uint(gpu349); {b}=uint(gpu349>>32);
    {c}=0u; {d}=0u; {e}=uint({args[2]}); {f}=0u;
"""
            code+='    return int(min(available349,ulong(0xffffffffu)));' if checked else '    return -1;'
        else:
            assert body.count('dmsh_raw_find(')==1
            vec='spvUnsafeArray<uint, 3>' in head
            typ='uint4' if vec else 'uint'
            assert 'device '+typ+'*' in body
            expr=f'*(reinterpret_cast<const device {typ}*>(gpu349))'
            if checked: expr=f'available349 >= {16 if vec else 4}ul ? {expr} : {typ}(0u)'
            code+=f'    {typ} value349={expr};\n'
            if vec:
                out=args[-1]
                assert out+'[2]' in body
                code+=f'    {out}[0]=value349.y; {out}[1]=value349.z; {out}[2]=value349.w;\n    return as_type<int>(value349.x);'
            else: code+='    return as_type<int>(value349);'
        return head+code+'\n}'
    s=re.sub(r'^(int (\w+)\([^\n]+\)\n\{)(.*?)\n\}',transform,s,flags=re.M|re.S)
    assert calls in (2,3) and 'dmsh_raw_find(' not in s
    return s
for stage,key in [('cs','510c344f1b4e4e55'),('ps','5ad65c0eefd09c7f'),('vs','b1f06157308e3b22')]:
    name=key+'_b.metal'
    s=(v/name).read_bytes().decode()
    h=re.search(r'int dmsh_raw_find\([^\n]+\)\n\{',s)
    lo,hi,t=re.findall(r'& (\w+)',h[0])
    pages=s[:h.end()]+f"""
    ulong guest=(ulong(uint({hi}))<<32)|uint({lo});
    ulong base=(ulong({t}._m0[65537])<<32)|{t}._m0[65536];
    ulong page=(guest-base)>>14;
    if (page<{t}._m0[65538]) {{
        uint pairBits={t}._m0[65539+(uint(page)>>1)];
        uint entry=(pairBits>>((uint(page)&1)*16))&65535;
        if (entry) return int(entry);
    }}
"""+s[h.end():]
    if stage!='vs':
        for a,src in [('A',s),('B',pages)]: assert src==Path('t349/b2/p4',a,name).read_text()
    for tag,src in [('stock',s),('pages',pages),('range',model(s,True)),('direct',model(s,False))]:
        (root/f'{stage}_{tag}.metal').write_text(src)
        print(stage,key[:8],tag,len(src),src.count('dmsh_raw_find('))
