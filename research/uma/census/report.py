"""Read saved host diagnostics. Only emit counts and sizes, never addresses."""
from pathlib import Path
import csv
import re
import sys
from statistics import median

M=1048576
def union(spans):
    end=total=0
    for a,b in sorted(spans):
        if b<=a:
            raise ValueError('bad range')
        total+=max(0,b-max(a,end))
        end=max(end,b)
    return total

def pager(folder):
    hot=[]
    cold=[]
    zeros=[]
    again=[]
    heap=[]
    with (folder/'game.log').open(errors='replace') as f:
        for line in f:
            m=re.search(r'guest census pools at (\d+) s, frame \d+: eligible hot (\d+) MB, cold (\d+) .*?re-touched long (\d+)',line)
            if m and int(m[1])>=120:
                hot.append(int(m[2]))
                cold.append(int(m[3]))
                again.append(int(m[4]))
            m=re.search(r'guest census zeros at (\d+) s, frame \d+: eligible cold \d+ MB, sampled pages in memory (\d+) %',line)
            if m and int(m[1])>=120:
                zeros.append(int(m[2]))
            m=re.search(r'guest census aging at (\d+) s .*?heap hot (\d+) MB',line)
            if m and int(m[1])>=120:
                heap.append(int(m[2]))
    if not hot or len({len(x) for x in [hot,cold,again,zeros,heap]})!=1:
        raise ValueError('incomplete aging data')
    print(folder.name,len(hot),'windows from 120s. Median eligible hot/cold MiB',median(hot),median(cold),
          'heap hot MiB',median(heap),'median/maximum sampled cold resident %',median(zeros),max(zeros),
          'peak long retouch MiB',max(again))

def number(line,expr):
    m=re.search(expr,line)
    if not m:
        raise ValueError(expr)
    return float(m[1])

def parse(folder):
    snapshots=[]
    scans=[]
    errors=0
    with (folder/'game.log').open(errors='replace') as f:
        for line in f:
            if '[RED]' in line:
                errors+=1
            if 'guest file scan: dirty MB' in line:
                pairs=re.findall(r'(heap|alias|stack|bss|other) (\d+) \((\d+)\)',line)
                if len(pairs)!=5:
                    raise ValueError('unexpected scan')
                scans.append((sum(int(d) for _,d,z in pairs),sum(int(z) for _,d,z in pairs),int(pairs[0][2])))
            if 'DM_CTL restop: the residency set holds' in line:
                s={'descs':[], 'raw':[]}
                snapshots.append(s)
                s['set']=number(line,r'objects, (\d+) MB')
                s['metal']=number(line,r'GPU allocated (\d+) MB')
                for k in ('textures','heaps','shared buffers','private buffers'):
                    s[k]=number(line,k+r' \d+, (\d+) MB')
            if 'DM_CTL restop census:' in line:
                text=line.split('DM_CTL restop census: ',1)[1].strip()
                if text.startswith(('textures named','double-held','single-stored','resident memory pools','host extras','textures by Metal format')):
                    s['raw'].append(text)
                if text.startswith('double-held'):
                    for label,k in [('CPU_NO_ACCESS','noaccess'),('CPU-visible','visible'),('virtual/sparse whole','virtual'),('total','both')]:
                        m=re.search(re.escape(label)+r' (\d+) \(Metal ([\d.]+) MB, guest ([\d.]+) MB(?:, wired ([\d.]+) MB)?',text)
                        if not m:
                            raise ValueError(label)
                        s[k]=float(m[2])
                        s[k+'_count']=int(m[1])
                        s[k+'_guest']=float(m[3])
                        if m[4]: s[k+'_wired']=float(m[4])
                    s['init']=sum(float(v) for v in re.findall(r'init-fill \d+, ([\d.]+) MB',text))
                elif text.startswith('textures named'):
                    s['extra']=number(text,r'extra textures, (\d+) MB beyond')
                    s['nreg']=number(text,r'descriptors (\d+)')
                elif text.startswith('single-stored'):
                    s['zero_copy']=number(text,r'zero-copy linear/buffer \d+ \(guest ([\d.]+) MB')
                elif text.startswith('resident memory pools'):
                    s['map_only']=number(text,r'gmem_map-only \d+ \((\d+) MB')
            if '[texlist]' in line:
                m=re.search(r'tid=(\d+) ser=(\d+).*?flags (0x[0-9a-f]+|0) storage (0x[0-9a-f]+|0) size (0x[0-9a-f]+|0)',line)
                if not m: raise ValueError('texlist')
                tid,ser,flags,a,n=[int(v,0) for v in m.groups()]
                if a and n:
                    s['descs'].append((a,a+n,flags,ser))
    mark=[list(map(float,row.split())) for row in (folder/'census-frames.txt').read_text().splitlines()]
    if len(mark)!=3 or len(snapshots)!=3 or not scans:
        raise ValueError('incomplete capture')
    with (folder/'memstat.tsv').open() as f:
        mem=list(csv.DictReader((line for line in f if not line.startswith('#')),delimiter='\t'))
    print(folder.name,'RED lines',errors,'memstat samples',len(mem))
    print('Peak sampled MiB', {k:max(int(row[k]) for row in mem) for k in ('phys_footprint','metal_alloc','graphics','internal','compressed')})
    print('Guest resident max MiB',max(int(row['guest'].split('/')[1]) for row in mem))
    print('Guest file scans (dirty, zero, heap zero) MiB',scans)
    prev=set()
    for (target,frame,t),s in zip(mark,snapshots):
        row=min(mem,key=lambda r:abs(float(r['seconds'])-t))
        print('Frame',int(frame),'t_s',t,'nearest memstat',row['seconds'],'MiB')
        print('Process', {k:row[k] for k in ('phys_footprint','graphics','internal','compressed','guest','malloc','file')})
        descs=s.pop('descs')
        raw=s.pop('raw')
        if not descs or len(raw)!=6 or abs(sum(s[k] for k in ('noaccess','visible','virtual'))-s['both'])>0.21:
            raise ValueError('snapshot incomplete')
        spans={(a,b) for a,b,_,_ in descs}
        linear={(a,b) for a,b,flags,_ in descs if flags&16}
        print('Residency',s)
        print('Descriptors',len(descs),'unique storage intervals',len(spans),'union MiB',round(union(spans)/M,2),
              'linear flagged MiB',round(union(linear)/M,2),'same extents as previous MiB',round(union(spans&prev)/M,2))
        prev=spans
        for line in raw:
            print(' ',line)

if __name__=='__main__':
    for name in sys.argv[1:]:
        folder=Path(name)
        (pager if 't155c-census' in folder.name else parse)(folder)
