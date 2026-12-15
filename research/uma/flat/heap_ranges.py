"""Read historical OoT metadata. Emit only aggregates."""
from pathlib import Path
import re
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'residency'))
from windows import read, count, M

G = 1024*M
PAGE = 16384

def classify(groups, base, length, alias):
    result={}
    for group in groups:
        for a,b in group:
            if base<=a<b<=base+length:
                key='heap'
            elif alias<=a<b<=alias+64*G:
                key='alias'
            elif a<base+length and b>base:
                key='crossing'
            else:
                key='other'
            result.setdefault(key,set()).add((a,b))
    return result

def summary(folder):
    raw=set()
    bounds=set()
    sizes=set()
    with (folder/'game.log').open(errors='replace') as f:
        for line in f:
            if 'guest AS ' in line:
                m=re.search(r'heap (0x[0-9a-f]+) alias (0x[0-9a-f]+) stack',line)
                if m:
                    bounds.add(tuple(int(x,16) for x in m.groups()))
            if '[mem] heap ' in line:
                sizes.add(line.split('[mem] heap ')[1].split()[0])
            if 'raw global memory: stores reach' in line:
                m=re.search(r'reach (0x[0-9a-f]+)\.\.(0x[0-9a-f]+)',line)
                if m:
                    raw.add(tuple(int(x,16) for x in m.groups()))
    (base,alias),=bounds
    assert sizes=={'6.20'}
    for label,groups in [('cb_storage',read(folder,False)[1]),
                         ('plus_vertex',read(folder,True)[1]),('store_rows',[raw])]:
        result=classify(groups,base,6343*M,alias)
        if result!=classify(groups,base,6354*M,alias):
            raise ValueError('sensitive to heap rounding')
        print(folder.name,label,'groups',len(groups))
        for key,spans in sorted(result.items()):
            pages=count([spans],PAGE)[2]
            high=sum(b>base+4*G for a,b in spans) if key=='heap' else '-'
            if key=='alias':
                start=min(a for a,b in spans)-alias
                end=max(b for a,b in spans)-alias
                print('  alias_start_end_span_MiB',start//M,(end+M-1)//M,((end+M-1)//M-start//M))
            print(' ',key,'extents',len(spans),'MiB',pages/64,'above4GiB',high)
        if label!='store_rows':
            heap=result.get('heap',set())
            print('  groups only_heap',sum(set(g)<=heap for g in groups),
                  'mixed',sum(bool(set(g)&heap) and bool(set(g)-heap) for g in groups))

if __name__=='__main__':
    for folder in sys.argv[1:]:
        summary(Path(folder))
