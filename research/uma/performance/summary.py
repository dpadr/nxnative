"""Matched windows only. GPUPROF range summaries aggregate multiple frames."""
from pathlib import Path
from check import row,distance
from statistics import mean
import csv,re,sys
for arg in sys.argv[1:]:
    base=Path('runs/t349flat-'+arg+'-A')
    for d in sorted(base.parent.glob('t349flat-'+arg+'-*')):
        t=row(d)
        l=(d/'game.log').read_text(errors='replace')
        m=[tuple(map(int,x)) for x in re.findall(r'T349 rebuild=(\d+) entries=(\d+) eligible=(\d+) flat=(\d+) total=(\d+) overflow=(\d+)',l)]
        frames={}
        with (d/'frames.tsv').open() as f:
            for line in f:
                v=line.split()
                if len(v)==3 and v[0].isdigit() and 1800<=int(v[0])<2100 and v[1] in ('@frame_ms','@gpu_ms','@nvn_ms','@draws','@t_s'):
                    frames.setdefault(v[1],[]).append(float(v[2]))
        print(d.name,'new pipelines',t[12],'image distance vs first',distance(row(base),t))
        for k,v in sorted(frames.items()):
            assert len(v)==300,(k,len(v))
            if k=='@t_s': continue
            v.sort()
            print(k,'mean p50 p95 p99',*[round(x,3) for x in (mean(v),v[150],v[285],v[297])])
        print('GPU MHz, Mcycles/frame, mJ/frame',t[7],t[10],t[11])
        print('wired MiB at 1200',re.findall(r'system memory at frame 1200: free \d+ MB, wired (\d+) MB',l))
        print('slow commits ms',re.findall(r'slow residency commit: ([0-9.]+) ms',l))
        print('largest sampled table by bytes',max(m,key=lambda x:x[4]))
        print('peak recorded flat MiB',max(x[3] for x in m)/1048576)
        print('submit near 2100',re.findall(r'translation up to frame 2100: .*?submit per frame ([^,]+)',l))
