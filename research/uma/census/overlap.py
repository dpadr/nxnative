"""Descriptor span coverage, with bounds from coarse guest VM regions."""
import csv
from pathlib import Path
import re
import sys
from report import M,union

P=16384

def merge_pages(spans):
    out=[]
    for a,b in sorted(spans):
        a,b=a//P*P,(b+P-1)//P*P
        if out and a<=out[-1][1]:
            out[-1]=(out[-1][0],max(out[-1][1],b))
        else:
            out.append((a,b))
    return out

def clip(spans,lo,hi):
    return sum(max(0,min(b,hi)-max(a,lo)) for a,b in spans)

def bounds(spans,regions):
    covered=low=high=0
    end=0
    for start,size,res in sorted(regions):
        if start<end or not 0<=res<=size: raise ValueError('invalid region')
        end=start+size
        n=clip(spans,start,end)
        covered+=n
        # Region length and resident bytes independently floor to MiB.
        low+=max(0,res-(size+M-P-n))
        high+=min(n,res+M-P)
    return covered,low,high

def read(folder):
    groups=[]
    compressed=[]
    types=[]
    pools=set()
    heap=alias=None
    with (folder/'game.log').open(errors='replace') as f:
        for line in f:
            if 'guest AS ' in line:
                m=re.search(r'heap (0x[0-9a-f]+).*?alias (0x[0-9a-f]+)',line)
                if m: heap,alias=int(m[1],16),int(m[2],16)
            if 'memory pool ' in line:
                m=re.search(r'memory pool (0x[0-9a-f]+)\+2432 MB',line)
                if m: pools.add(int(m[1],16))
            if 'DM_CTL restop: the residency set holds' in line:
                groups.append(set())
                compressed.append(set())
                types.append({})
            if '[texlist]' in line:
                m=re.search(r'storage (0x[0-9a-f]+|0) size (0x[0-9a-f]+|0)',line)
                a,n=int(m[1],16),int(m[2],16)
                if a and n:
                    groups[-1].add((a,a+n))
                    fmt=int(re.search(r'format (0x[0-9a-f]+|0) levels',line)[1],0)
                    if 0x41<=fmt<=0x50 or 0x79<=fmt<=0x94:
                        compressed[-1].add((a,a+n))
                    types[-1].setdefault(fmt,set()).add((a,a+n))
    if len(groups)!=3 or not all(groups) or not heap or not alias:
        raise ValueError('incomplete census')
    print(folder.name,'registered descriptor page unions MiB')
    for spans in groups:
        pages=merge_pages(spans)
        print('total, heap region, alias region, 2432 pool(s)',union(pages)/M,
              clip(pages,heap,heap+8192*M)/M,clip(pages,alias,alias+131072*M)/M,
              [clip(pages,a,a+2432*M)/M for a in sorted(pools)])
    path=folder/'memstat.tsv.regions'
    if not path.exists():
        print('No VM region file')
        return
    with path.open() as f:
        regions=[(int(r['start'],16),int(r['size MiB'])*M,int(r['resident MiB'])*M)
                 for r in csv.DictReader(f,delimiter='\t') if r['class']=='guest']
    for pool in sorted(pools):
        desc=[(pool,pool+2432*M)]
        print('2432 pool covered, resident low/high MiB',*(n/M for n in bounds(desc,regions)))
    for label,sets in [('BC/ASTC',compressed),('ASTC5x5',[t.get(0x7b,set()) for t in types])]:
        common=merge_pages(set.intersection(*sets))
        print(label,'common extent pages, covered, resident low/high MiB',union(common)/M,
              *(n/M for n in bounds(common,regions)))
    common=merge_pages(set.intersection(*groups))
    print('Common descriptor extent pages, covered by VM dump, lower and upper resident within covered MiB',
          union(common)/M,*(n/M for n in bounds(common,regions)))

if __name__=='__main__':
    for name in sys.argv[1:]:
        read(Path(name))
