from pathlib import Path
import re,shader_lib
v=shader_lib.view('/Volumes/2TB/nxnative-external/OoT/libs/802d58183c87/b-802d58183c87.img')
root=Path('t349/b3/p7')
for j,(stage,key) in enumerate([('ps','5ad65c0eefd09c7f'),('vs','b1f06157308e3b22')]):
    name=key+'_b.metal'
    stock=(v/name).read_bytes().decode()
    assert stock==Path('t349/b3/compiler',stage+'_stock.metal').read_text()
    direct=Path('t349/b3/compiler',stage+'_direct.metal').read_text()
    assert 'dmsh_raw_find(' not in direct
    def edit(m):
        head,fn,body=m.groups()
        if 'dmsh_raw_find(' not in body and 'guest349=' not in body:return m[0]
        args=re.findall(r'& (\w+)',head)
        base=fn=='dmsh_raw_base'
        vec='spvUnsafeArray<uint, 3>' in head
        lo,hi=args[:2]
        table=args[3 if base else 2]
        width=args[2] if base else ('16' if vec else '4')
        bucket=j*3+(0 if base else 1 if vec else 2)
        desc=f'const device ulong *desc349=reinterpret_cast<const device ulong*>(&{table})+32768;'
        if 'guest349=' in body:
            # Physical containment only. Out-of-heap reads select a dedicated 32-byte zero block.
            body=re.sub(r'const device ulong [*]desc349=.*?;',lambda m:desc,body)
            body=body.replace('ulong gpu349=guest349+desc349[0];',f'''ulong gpu349=(guest349-desc349[1]<=desc349[2]-ulong({width})) ?
        guest349+desc349[0] : desc349[3];''')
            assert 'desc349[3]' in body
            return head+body+'\n}'
        audit=f"""
    {desc}
    ulong guest349=as_type<ulong>(uint2(uint({lo}),uint({hi})));
    ulong width349=ulong({width});
    ulong off349=guest349-desc349[1];
    uint fail349=0;
    if (off349>desc349[2]-width349) fail349=1;
    else {{
        ulong pg349=off349>>14;
        uint packed349={table}._m0[65552+(uint(pg349)>>1)];
        uint row349=(packed349>>((uint(pg349)&1u)*16u))&65535u;
        if (!row349 || (off349&16383ul)+width349>16384ul) {{
            int ix349=dmsh_raw_find({lo},{hi},{table});
            const device ulong *r349=reinterpret_cast<const device ulong*>(&{table})+4*ix349;
            if (ix349==0) fail349=2;
            else if (r349[2]!=desc349[0]) fail349=3;
            else if (r349[1]-guest349<width349) fail349=4;
        }}
    }}
    if (fail349 || desc349[5]) {{
        uint bin349=fail349 ? 3u+fail349-1u : uint(desc349[5])-1u;
        uint idx349=({bucket}u*7u+bin349)*128u+((uint(guest349)>>2)&127u);
        device atomic_uint *p349=reinterpret_cast<device atomic_uint*>(desc349[4])+idx349;
        if (fail349) atomic_store_explicit(p349,1u,memory_order_relaxed);
        else atomic_fetch_add_explicit(p349,1u,memory_order_relaxed);
    }}
"""
        return head+audit+body+'\n}'
    def transform(s):
        return re.sub(r'^(int (\w+)\([^\n]+\)\n\{)(.*?)\n\}',edit,s,flags=re.M|re.S)
    audit=transform(stock)
    timed=transform(direct)
    assert audit.count('uint fail349=0;')==3 and timed.count('desc349[3]')==3 and timed.count('+32768;')==3
    assert 'dmsh_raw_find(' not in timed and 'fail349' not in timed
    for a,code in [('A',stock),('V',audit),('B',timed)]:
        (root/a).mkdir(parents=True,exist_ok=True)
        (root/a/name).write_text(code)
    print(stage,key,'ok')
