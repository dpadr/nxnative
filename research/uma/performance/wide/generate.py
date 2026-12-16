"""Build audit and physically bounded direct-load variants for scratch P9."""
from pathlib import Path
import re,shader_lib
v=shader_lib.view('/Volumes/2TB/nxnative-external/OoT/libs/802d58183c87/b-802d58183c87.img')
def model(s,checked):
    start=re.search(r"^static (?:inline __attribute__\(\(always_inline\)\)|__attribute__\(\(noinline\)\))\nint dmsh_raw_find\(",s,re.M)
    assert start,"unsupported lookup"
    start=start.start()
    s=s[:start]+s[s.index('\n}',start)+2:]
    calls=0
    def transform(m):
        nonlocal calls
        head,name,body=m.groups()
        if 'dmsh_raw_find(' not in body: return m[0]
        calls+=1
        assert "atomic_" not in body and not re.search(r"\*\(reinterpret_cast.*?\)\s*=(?!=)",body)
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
    assert calls in (1,2,3) and 'dmsh_raw_find(' not in s
    return s
import sys,json,subprocess,dmsh_chain,hashlib
scene,mode=sys.argv[1:]
root=Path('t349/b3/p9')/scene
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'b1'))
from check import validate
keys=set(Path('t349/b2/p5/keys.txt').read_text().split()) if scene=='kk' else set()
if mode=='build':
    p=Path('runs/t349p9-'+scene+'-scan')
    assert not any((p/x).exists() for x in ['HANG','abort.txt'])
    log=(p/'game.log').read_text(errors='replace')
    validate(log,'B1')
    fresh=set(re.findall(r'T349 p9 bind \d+ ([0-9a-f]{16})_b alt=0',log))
    assert fresh and (p/'f2360.png').exists()
    keys.update(fresh)
    root.mkdir(parents=True)
assert 0<len(keys)<=256
def generate(j,key):
    name=key+'_b.metal'
    stock=(v/name).read_bytes().decode()
    assert b'gmem_log' not in (v/(key+'_b.json')).read_bytes(),'raw writes'
    widths=re.findall(r'= dmsh_raw_base\([^,]+, [^,]+, (\w+),',stock)
    for w in set(widths):
        defs=re.findall(r'\b'+w+r' = ([^;\n]+);',stock)
        assert defs and all(x.isdigit() and 0<int(x)<=32 for x in defs),'unsupported width'
    assert len(widths)==stock.count('dmsh_raw_base(')-int('int dmsh_raw_base(' in stock)
    direct=model(stock,False)
    n=direct.count('ulong guest349=')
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
    assert audit.count('uint fail349=0;')==n and timed.count('desc349[3]')==n and timed.count('+32768;')==n
    assert 'dmsh_raw_find(' not in timed and 'fail349' not in timed
    if key in ('5ad65c0eefd09c7f','b1f06157308e3b22'):
        assert timed==(root.parent.parent/'p7/B'/name).read_text()
    return {'V':audit,'B':timed}
cmd=list(dmsh_chain.MAC_METAL)+['-fbracket-depth=1024','-Wno-unused-variable','-Wno-unused-function']
ok={}; skipped={}
for j,key in enumerate(sorted(keys)):
    try:
        pair=generate(j,key)
        if mode=='build':
            stage=root/'stage'/key
            stage.mkdir(parents=True)
            for a,s in pair.items():
                src=stage/(a+'.metal')
                src.write_text(s)
                air=str(src)+'.air'
                subprocess.run(cmd+[str(src),'-o',air],check=True)
                subprocess.run(['xcrun','-sdk','macosx','metallib',air,'-o',str(src)+'lib'],check=True)
            for a in pair:
                out=root/a
                out.mkdir(exist_ok=True)
                (stage/(a+'.metallib')).rename(out/(key+'_b.metallib'))
                for x in v.glob(key+'_b?*.metallib'):
                    (out/x.name).write_bytes(x.read_bytes())
        ok[key]=j
    except (AssertionError,ValueError,FileNotFoundError,subprocess.CalledProcessError) as e:
        import traceback
        skipped[key]=str(e) or str(traceback.extract_tb(e.__traceback__)[-1].lineno)
print('eligible',len(ok),'of',len(keys),'excluded',skipped)
assert ok and (scene!='kk' or 'b1f06157308e3b22' in ok)
if mode=='build':
    (root/'manifest.json').write_text(json.dumps(dict(ok=ok,skipped=skipped),indent=2))
    with (root/'audit.sha').open('w') as o:
        for f in [root/'manifest.json',*root.glob('[BV]/*.metallib')]:
            print(hashlib.sha256(f.read_bytes()).hexdigest(),f.relative_to(root),sep='  ',file=o)
