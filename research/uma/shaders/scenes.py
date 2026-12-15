"""Run in a fresh game work directory. Arguments are T-279 full, T-310 MSL and fsbench."""
import hashlib
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys

full, prag, fb = map(Path, sys.argv[1:])
os.environ.update(FSBENCH_FC='216=1', FSBENCH_R='8')
sdk = subprocess.check_output(['xcrun','--sdk','macosx','--show-sdk-path'], text=True).strip()

def checked(path, digest):
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != digest:
        sys.exit(f'unexpected input {path}')
    return data.decode()

def compile_pair(prefix, a, b):
    for suffix, src in [('A',a), ('B',b)]:
        name = prefix+suffix
        Path(name+'.metal').write_text(src)
        subprocess.run(['metal','-isysroot',sdk,'-O1','-fpreserve-invariance','-c',name+'.metal','-o',name+'.air'], check=True)
        subprocess.run(['metallib',name+'.air','-o',name+'.metallib'], check=True)
        subprocess.run([fb,'stats',name+'.metallib'],check=True)

a = checked(prag, '22c0d19153a957859a36320a059db141a075b6aad0785dcd327196bdc94c17ba')
# Compiler-only model of a read-only aligned span with a 16-byte header.
start = a.index('{',a.index('int _90('))
end = a.index('\n}',start)
b = a[:start] + '''{
    const device ulong* header = reinterpret_cast<const device ulong*>(&fp_s3);
    ulong addr = (ulong(uint(_1902)) << 32) | uint(_1901);
    ulong offset = addr - header[0];
    if ((offset & 3ul) || offset >= header[1]) return 0;
    return as_type<int>(reinterpret_cast<const device uint*>(header + 2)[offset >> 2]);''' + a[end:]
compile_pair('prag',a,b)

for location in ('kokiri','town'):
    root = full / location / '1e4d2630'
    a = checked(next((root/'A').glob('*.metal')), 'ea2a2eff69e464627ff202a3d10ef161a97fe4944dacdf7e5bdc28d0c7528bcc')
    scene = json.loads((root/'scene.json').read_text())
    args = {item['id']:item for item in scene['args']}
    b = a
    packed = bytearray()
    for i,size in enumerate([5767200,192,9961472,98368]):
        arg = args[9+i]
        data = Path(arg['file']).read_bytes()
        if len(data)!=size or arg['size']!=size:
            sys.exit('unexpected storage layout')
        if i:
            b = re.sub(r'    constant _46\* fp_s%d .*?;'%i,f'    ulong padding{i} [[id({9+i})]];',b)
            b = b.replace('(*spvDescriptorSet0.fp_s%d)._m0['%i,
                          '((*spvDescriptorSet0.fp_s0)._m0 + %du)['%(len(packed)//4))
            if 'fp_s%d'%i in b:
                sys.exit('unhandled reference')
        packed.extend(data)
    if location=='kokiri':
        compile_pair('oot',a,b)
    path = Path(location+'.bin').resolve()
    path.write_bytes(packed)
    # Keep slots 10-12 for A. Slot 9 starts with the original s0 for both.
    args[9].update(file=str(path),size=len(packed))
    scene['msl']=str(Path('ootA.metal').resolve())
    scene_path = Path(location+'.json')
    scene_path.write_text(json.dumps(scene))
    times=[]
    for rep in range(4):
        order='AB' if rep%2==0 else 'BA'
        out = subprocess.check_output([fb,'run',scene_path,location,*['oot'+x+'.metallib@spec' for x in order]],text=True)
        Path(location+str(rep)+'.log').write_text(out)
        diffs=[l for l in out.splitlines() if l.startswith('diff\t')]
        if not diffs or any('bit-exact' not in l for l in diffs):
            sys.exit(out[-1000:])
        t=[float(l.split('\t')[3]) for l in out.splitlines() if l.startswith('time\toot')]
        if len(t)!=2 or min(t)<=0:
            sys.exit(out[-1000:])
        pair=dict(zip(order,t))
        print(location,rep,order,pair['A'],pair['B'],'bit-exact',flush=True)
        times.append(pair['B']/pair['A'])
    print(location,'median B/A',statistics.median(times))
