from pathlib import Path
import re,shader_lib
v=shader_lib.view('/Volumes/2TB/nxnative-external/OoT/libs/802d58183c87/b-802d58183c87.img')
root=Path('t349/b3/p6')
for stage,key in [('ps','5ad65c0eefd09c7f'),('vs','b1f06157308e3b22')]:
    name=key+'_b.metal'
    src=(v/name).read_bytes().decode()
    assert src==Path('t349/b3/compiler',stage+'_stock.metal').read_text()
    kinds=[]
    def guard(m):
        head,fn,body=m.groups()
        if 'dmsh_raw_find(' not in body:return m[0]
        base=fn=='dmsh_raw_base'
        vec='spvUnsafeArray<uint, 3>' in head
        kinds.append('base' if base else 'vector' if vec else 'word')
        args=re.findall(r'& (\w+)',head)
        lo,hi=args[:2]
        t=args[3 if base else 2]
        n=args[2] if base else ('16' if vec else '4')
        assert len(args)==(20 if base else 14 if vec else 13)
        assert t+'._m0[' in body and body.count('dmsh_raw_find(')==(2 if base else 1)
        # All state passed through the original cache is reset locally on a miss.
        fresh=[f'c349_{i}' for i in range(10)]
        call=args[:4 if base else 3]+fresh+args[4+10 if base else 3+10:]
        slow=head.replace('static inline __attribute__((always_inline))','static __attribute__((noinline))').replace('int '+fn+'(','int slow349'+fn+'(')
        code=f"""
    ulong guest349=as_type<ulong>(uint2(uint({lo}),uint({hi})));
    ulong start349=as_type<ulong>(uint2({t}._m0[65536],{t}._m0[65537]));
    ulong off349=guest349-start349;
    ulong pg349=off349>>14;
    if (pg349<ulong({t}._m0[65538]) && uint(off349&16383ul)+uint({n})<=16384u) {{
        uint packed349={t}._m0[65541+(uint(pg349)>>1)];
        if (((packed349>>((uint(pg349)&1u)*16u))&65535u)!=0u) {{
            ulong addr349=guest349+as_type<ulong>(uint2({t}._m0[65539],{t}._m0[65540]));
"""
        if base:
            a,b,c,d,e,f=args[-6:]
            code+=f'''            {a}=uint(addr349); {b}=uint(addr349>>32);
            {c}=0u; {d}=0u; {e}=uint({n}); {f}=0u;
            return {n};
'''
        elif vec:
            out=args[-1]
            code+=f'''            uint4 v349=*reinterpret_cast<const device uint4*>(addr349);
            {out}[0]=v349.y; {out}[1]=v349.z; {out}[2]=v349.w;
            return as_type<int>(v349.x);
'''
        else:
            code+='            return as_type<int>(*reinterpret_cast<const device uint*>(addr349));\n'
        code+='        }\n    }\n    uint '+','.join(x+'=0u' for x in fresh)+';\n    return slow349'+fn+'('+','.join(call)+');\n}'
        return slow+body+'\n}\n\n'+head+code
    result=re.sub(r'^(static inline __attribute__\(\(always_inline\)\)\nint (\w+)\([^\n]+\)\n\{)(.*?)\n\}',guard,src,flags=re.M|re.S)
    assert sorted(kinds)==['base','vector','word'] and result.count('slow349')==6
    for arm,code in [('A',src),('B',result)]:
        (root/arm).mkdir(parents=True,exist_ok=True)
        (root/arm/name).write_text(code)
    print(stage,key,kinds)
