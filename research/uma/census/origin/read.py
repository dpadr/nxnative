"""Summarize diagnostic scans without retaining guest data or addresses."""
import re
import sys
from pathlib import Path
from collections import defaultdict

def read(d):
    print(d.name)
    pairs=defaultdict(list)
    rows=[]
    scans=errors=files=pager=0
    groups=defaultdict(set)
    for line in (d/'game.log').open(errors='replace'):
        errors+='[RED]' in line
        files+='guest memory:' in line and 'files of' in line
        pager+='guest pager: on' in line
        if 'T349 origin ' in line:
            assert not rows
            pg,same,incore,host=map(int,re.findall(r'=(\d+)',line.split('T349 origin ')[1]))
            assert pg==16384
        if 'T349 pool ' in line:
            idx,*r=map(int,line.split('T349 pool ')[1].split())
            assert idx==len(rows) and len(r)==4
            rows.append(r)
        if 'guest file scan: dirty MB' in line:
            assert len(rows)==4
            scans+=1
            tot=sum(map(sum,rows))
            assert abs(tot/64-int(re.search(r'heap \d+ \((\d+)\)',line)[1]))<=0.51
            assert max(incore,same)<=tot
            print('scan',scans,'zero MiB',tot/64,'also previous',same/64,'incore',incore/64,'guest_zero cumulative MiB',host/256)
            print('first pool unseen/clean/modified/unknown',*[sum(c)/64 for c in zip(*rows)])
            print('pool absent/out of set/in set without direct lookup/in set with direct lookup',*[sum(row)/64 for row in rows])
            print('matrix MiB',[[v/64 for v in row] for row in rows])
            rows=[]
        if 'T349 pair ' in line:
            k,f,n,frame=map(int,re.findall(r'=(\d+)',line.split('T349 pair ')[1]))
            pairs[k,f].append((n,frame))
        if '[texlist]' in line and '4096x4096x1' in line:
            m=re.search(r'format (0x\w+).*storage (0x\w+) size (0x\w+)',line)
            if m: groups[m[2],m[3]].add(m[1])
    assert scans>=2 and not rows and files and not pager
    print('RED',errors,'same start and length',sorted(sorted(v) for v in groups.values() if len(v)>1))
    for (k,f),v in sorted(pairs.items()):
        print(['resolve NVN','depth Metal','color0 Metal'][k],hex(f) if not k else f,'first, last logged (count,frame)',min(v),max(v))

for arg in sys.argv[1:]:
    read(Path(arg))
