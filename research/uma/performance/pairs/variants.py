"""Compile-only resource models. Never issue draws or dispatches with these libraries."""
from pathlib import Path
import re,shader_lib
v=shader_lib.view('/Volumes/2TB/nxnative-external/OoT/libs/802d58183c87/b-802d58183c87.img')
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
def storage(src):
    # Compile-only ordinary dense bindings. Replace guarded reads by the logical index.
    lines=[]
    for line in src.splitlines(True):
        if 'dmsh_sparse_storage_load(' in line and 'spvDescriptorSet0' in line:
            m=re.search(r'dmsh_sparse_storage_load\(\w+, uint\((\w+)\), .*?spvDescriptorSet0\.([vf]p)_c27\)._m0\[(\d+)\], ',line)
            assert m,line[:100]
            index,stage,slot=m.groups()
            var=stage+'_s'+str(int(slot)-16)
            if '._m0[' in line[m.end():]:
                assert 'spvDescriptorSet0.'+var+')' in line[m.end():]
            depth=1
            for pos in range(line.index('(',m.start())+1,len(line)):
                depth+=(line[pos]=='(')-(line[pos]==')')
                if not depth:break
            assert not depth
            line=line[:m.start()]+f'(*spvDescriptorSet0.{var})._m0[{index}]'+line[pos+1:]
        lines.append(line)
    return ''.join(lines)
root=Path('t349/b3/paired')
root.mkdir(parents=True,exist_ok=True)
for tag,key in [('terrain','9b1e86f3733415da'),('terrainFS','1e4d2630d24846d0'),('raw','b1f06157308e3b22'),('sibling','e9d9c742fbde9072'),('rawFS','5684f5e658eda176')]:
    name=key+'_b.metal'
    s=(v/name).read_bytes().decode()
    variants={'stock':s,'storage':storage(s)}
    if 'dmsh_raw_find(' in s:
        variants.update(direct=model(s,False),bounded=model(s,True),both=storage(model(s,False)))
    if tag=='raw': variants['guard']=Path('t349/b3/p6/B',name).read_text()
    print(tag,key[:8],list(variants),s.count('dmsh_sparse_storage_load(')-1)
    for kind,code in variants.items():
        (root/f'{tag}_{kind}.metal').write_text(code)
