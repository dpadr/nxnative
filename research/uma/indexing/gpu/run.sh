#!/bin/bash
# T-354 synthetic lookup cost only. No game inputs, no translator changes.
set -euo pipefail
cd "$(dirname "$0")"
case "${1:-run}" in
  --smoke) count=512 ;;
  --offline|run) count=65536 ;;
  *) echo "usage: bash run.sh [--smoke|--offline]" >&2; exit 2 ;;
esac
out=$(mktemp -d "${TMPDIR:-/tmp}/t354.XXXXXX")
echo "T354 output $out"
python3 - "$count" "$out/input.bin" <<'PY'
import bisect, random, struct, sys
n=int(sys.argv[1])
rng=random.Random(354)
C=1<<21
S=8192
M=(1<<64)-1
rows=[(i*C,(i+1)*C) for i in range(10,2058)]
rows += [(4200*C,4200*C+4096),(4200*C+8192,4200*C+16384),
         (5000*C+4096,5000*C+8192),(6200*C,6201*C),
         ((6200+S)*C,(6201+S)*C),(1<<40,(1<<40)+4096)]
starts=[x for x,y in rows]
table=bytearray(64*S)
groups={}
for k,(x,y) in enumerate(rows,1):
    assert x//C==(y-1)//C
    d=(0x200000000+((k*47)%4096)*C-x)&M
    struct.pack_into('<QQQII',table,32*k,x,y,d,0,y-x)
    if x>>40==0:
        groups.setdefault(x//C,[]).append(k)
for i in range(len(rows)+1,S):
    struct.pack_into('<Q',table,32*i,M)
for tag,indices in groups.items():
    i=indices[-1]
    base=(tag%S)*32
    x,y,d=struct.unpack_from('<QQQ',table,i*32)
    struct.pack_into('<IIQQQ',table,S*32+base,tag,i,x,y,d)
    if len(indices)==1:
        struct.pack_into('<I',table,base+24,(tag<<13)|i)
def canonical(i,a):
    x,y,d=struct.unpack_from('<QQQ',table,32*i)
    if not i or not x<=a<y: return 0,0,0
    return i,(a+d)&M,y-a
def fallback(a):
    lo,hi=0,S
    while hi-lo>1:
        mid=(hi+lo)//2
        if struct.unpack_from('<Q',table,32*mid)[0]<=a: lo=mid
        else: hi=mid
    return canonical(lo,a)
edges=[0,10*C-1,1<<40,(1<<40)-1,((1<<32)+10)*C]
for x,y in rows[-6:]+rows[:2]+rows[2037:2039]:
    edges.extend((x-1,x,x+1,y-1,y))
with open(sys.argv[2],'wb') as f:
    f.write(struct.pack('<I',n))
    f.write(table)
    for scene in ['local','scattered','mixed']:
        addrs,expected=[],bytearray()
        fast=[0,0]
        for j in range(n):
            tag=10+(j//32)%16 if scene=='local' else rng.randrange(10,2058)
            a=tag*C+rng.randrange(C)
            if scene=='mixed' and j%2==0: a=edges[(j//2)%len(edges)]
            addrs.append(a)
            k=bisect.bisect_right(starts,a)
            if not k or a>=rows[k-1][1]: k=0
            target=(0x200000000+((k*47)%4096)*C+(a-rows[k-1][0])) if k else 0
            remaining=rows[k-1][1]-a if k else 0
            expected.extend(struct.pack('<IQI',k,target,remaining))
            # Decode packed bytes independently on both fast paths.
            offset=((a//C)%S)*32
            hint=struct.unpack_from('<I',table,offset+24)[0]
            if a>>40==0 and hint%S and hint>>13==a//C:
                x,y,d=struct.unpack_from('<QQQ',table,(hint%S)*32)
                assert (hint%S if x<=a<y else 0)==k
                if k: assert (a+d)&M==target
                fast[0]+=1
                b=canonical(hint%S,a)
            else: b=fallback(a)
            t,i,x,y,d=struct.unpack_from('<IIQQQ',table,S*32+offset)
            if a>>40==0 and t==a//C and i and x<=a<y:
                assert i==k and (a+d)&M==target and y-a==remaining
                fast[1]+=1
                direct=(i,(a+d)&M,y-a)
            else: direct=fallback(a)
            if b!=direct or direct!=(k,target,remaining):
                raise ValueError((a,b,direct,k,target,remaining))
        assert (fast==[n,n]) if scene!='mixed' else all(0<v<n for v in fast)
        print(scene,'CPU oracle',n,'B3/direct fast probes',fast)
        f.write(struct.pack('<%dQ'%n,*addrs))
        f.write(expected)
    assert f.tell()==4+64*S+3*24*n
PY
if [[ "${1:-}" == --* ]]; then exit 0; fi
xcrun --sdk macosx clang -O2 -fobjc-arc probe.m -framework Foundation -framework Metal -o "$out/probe"
"$out/probe" "$out/input.bin" verify
"$out/probe" "$out/input.bin" timed | tee "$out/samples.txt" samples.txt
python3 - "$out/samples.txt" <<'PY'
from statistics import median
import sys
data={}
for line in open(sys.argv[1]):
    s,r,a,u=line.split()
    data[int(s),int(r),int(a)]=float(u)
assert len(data)==162
for s,name in enumerate(['local','scattered','mixed']):
    b,d,c=[[data[s,r,a] for r in range(18)] for a in range(3)]
    delta=[100*(y/x-1) for x,y in zip(b,d)]
    noise=[abs(100*(y/x-1)) for x,y in zip(b,c)]
    print(f'{name} median us/65536 B3={median(b):.4f} direct={median(d):.4f} paired duration change={median(delta):+.2f}% A/A absolute median={median(noise):.2f}% max={max(noise):.2f}%')
PY
