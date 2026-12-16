import sys, struct, bisect
from pathlib import Path
from array import array
W=Path.cwd()
sys.path.insert(0,str(W/'t349/flat-main/dm/tools'))
import shader_lib
v=shader_lib.view('/Volumes/2TB/nxnative-external/OoT/libs/802d58183c87/b-802d58183c87.img')
s=(v/'5ad65c0eefd09c7f_b.metal').read_bytes().decode()
i=s.index('int dmsh_raw_find(')
fn=s[i:s.index('\n}',i)+2]
assert 'const device _34&' in fn and 'uint _m0[1]' in s and '_18564 * 8' in fn
msl='#include <metal_stdlib>\nusing namespace metal;\nstruct _34 { uint _m0[65536]; };\n'+fn
for name in ('stock','pages'):
    msl+='\nkernel void '+name+'''(const device _34& t [[buffer(0)]],const device ulong* input [[buffer(1)]],
    const device ushort* directory [[buffer(2)]],constant ulong2& heap [[buffer(3)]],
    device uint* result [[buffer(4)]], uint i [[thread_position_in_grid]]) {
    ulong a=input[i];
'''
    if name=='pages':
        msl+='''    ulong page=(a-heap.x)>>14;
    if (page<heap.y) {
        uint k=directory[page];
        if (k) { result[i]=k; return; }
    }
'''
    msl+='''    int lo=as_type<int>(uint(a)), hi=as_type<int>(uint(a>>32));
    result[i]=uint(dmsh_raw_find(lo,hi,t));
}
'''
N=8192
mask=(1<<64)-1
if sys.argv[1]=='test':
    base=0xffff8000
    end=base+0x40000
    delta=123
    table=bytearray(N*32)
    for k in range(1,N): struct.pack_into('<Q',table,k*32,mask)
    for k,(lo,hi,d) in enumerate([(base,base+0x7fff,delta),(base+0x8000,base+0x10000,delta),(base+0x10000,base+0x18000,17),(base+0x19000,end,delta)],1):
        struct.pack_into('<QQQII',table,k*32,lo,hi,d,0,hi-lo)
    samples=list(range(base-1,end+1,7))
else:
    data=Path(sys.argv[1]).read_bytes()
    base,end,delta=struct.unpack_from('<QQQ',data)
    table=data[24:24+32*N]
    samples=array('Q',data[24+32*N:])
assert samples and 0<end-base<=16<<30
pages=array('H',[0])*((end-base)//16384)
starts=[0]
ends=[0]
edges=[0,mask,base-1,base,end-1,end]
for k in range(1,N):
    lo,hi,d,hint,span=struct.unpack_from('<QQQII',table,k*32)
    if lo==mask: break
    assert ends[-1]<=lo<hi and hi-lo==span
    starts.append(lo)
    ends.append(hi)
    edges.extend([lo-1,lo,hi-1,hi])
    if d==delta and base<=lo<hi<=end:
        for p in range((lo-base+16383)>>14,(hi-base)>>14):
            pages[p]=k
for p in range(len(pages)+1):
    a=base+(p<<14)
    edges.extend([a-1,a])
def index(a):
    k=bisect.bisect_right(starts,a)-1
    return k if a<ends[k] else 0
def direct(a):
    p=(a-base)>>14
    return pages[p] if 0<=p<len(pages) else 0
print('ranges',len(starts)-1,'samples',len(samples),'distinct',len(set(samples)),'direct',sum(bool(direct(a)) for a in samples),'directory bytes',2*len(pages))
out=W/'t349/b2'/sys.argv[2]
out.mkdir(parents=True,exist_ok=True)
(out/'probe.metal').write_text(msl)
(out/'table').write_bytes(table)
(out/'heap').write_bytes(struct.pack('<QQ',base,len(pages)))
(out/'pages').write_bytes(pages.tobytes())
for label,x in [('edges',edges),('stream',samples)]:
    x=array('Q',(a&mask for a in x))
    expected=array('I',map(index,x))
    assert all(not direct(a) or direct(a)==k for a,k in zip(x,expected))
    (out/label).write_bytes(x.tobytes())
    (out/(label+'.ref')).write_bytes(expected.tobytes())
