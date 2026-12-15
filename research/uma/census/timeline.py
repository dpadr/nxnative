"""Print process and VM counters at actual VM walks. No summation across ledgers."""
import sys
from pathlib import Path
import re
import csv
from statistics import median

def analyze(folder):
    with (folder/'frames.tsv').open() as f:
        frames=[]
        for line in f:
            parts=line.split()
            if len(parts)==3 and parts[1]=='@t_s' and parts[2].replace('.','',1).isdigit():
                frames.append((int(parts[0]),float(parts[2])))
    with (folder/'memstat.tsv').open() as f:
        rows=list(csv.DictReader((line for line in f if not line.startswith('#')),delimiter='\t'))
    walk=int(re.search(r'DM_MEMSTAT_WALK=(\d+)',(folder/'run.env').read_text())[1])
    print(folder.name, 'walk interval',walk,'samples')
    keys=['phys_footprint','metal_alloc','internal','compressed','graphics']
    print('seconds nearest_frame',*keys,'guest_resident malloc_resident gpu_resident file_resident')
    for r in rows[::walk]:
        sec=int(r['seconds'])
        fr,t=min(frames,key=lambda pair:abs(pair[1]-sec))
        print(sec,fr if abs(t-sec)<2 else '-',*(r[k] for k in keys),
              *(r[k].split('/')[1] for k in ['guest','malloc','gpu','file']))
    start=next(t for fr,t in frames if fr>=1500)
    end=next(t for fr,t in frames if fr>=4700)
    steady=[r for r in rows if start<=float(r['seconds'])<=end]
    print('Frames 1500-4700 approximate elapsed seconds',start,end,'samples',len(steady))
    for k in keys:
        data=[int(r[k]) for r in steady]
        print(k,'min median max',min(data),median(data),max(data))

if __name__=='__main__':
    for folder in sys.argv[1:]:
        analyze(Path(folder))
