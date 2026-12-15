"""Count uniform cells for declared constant, storage and optional vertex ranges and overlaps with logged pools."""
import re
import sys
from pathlib import Path

M = 1 << 20

POOL = re.compile(r'memory pool (0x[0-9a-f]+)\+(2432|305|288) MB: in chunks')
BIND = re.compile(r'^\[pass\] F2400 B (\d+) st\d+ (cb|sbufp) .*?addr=(0x[0-9a-f]+) size=(\d+)')

def read(folder, vertices):
    if 'DM_NVN_PASSDUMP_ALL=1' not in (folder/'run.env').read_text():
        raise ValueError('partial pass dump')
    pools = set()
    passes = {}
    with (folder/'game.log').open(errors='replace') as log:
        for line in log:
            if 'memory pool ' in line:
                pool = POOL.search(line)
                if pool:
                    pools.add((int(pool[1],16),int(pool[2])))
            if vertices and line.startswith('[pass] F2400 v '):
                pid = int(line.split()[3])
                for addr,length in re.findall(r'vb=(0x[0-9a-f]+)/(\d+)',line):
                    if int(length):
                        start = int(addr,16)
                        passes.setdefault(pid,set()).add((start,start+int(length)))
            if not line.startswith('[pass] F2400 B ') or ' dummy ' in line:
                continue
            match = BIND.match(line)
            if not match:
                continue
            start = int(match[3],16)
            end = start+int(match[4])
            if start and end>start:
                passes.setdefault(int(match[1]),set()).add((start,end))
    if not passes or not any(size==2432 for _,size in pools):
        raise ValueError(folder)
    return pools,list(passes.values())

def count(groups, unit):
    seen = set()
    prev = set()
    peak = adds = changes = active = 0
    for spans in groups:
        current = set()
        for lo,hi in spans:
            current.update(range(lo//unit, (hi-1)//unit+1))
        active += bool(current)
        changes += bool(current-prev)
        adds += len(current-prev)
        peak = max(len(current),peak)
        seen.update(current)
        prev = current
    return active,peak,len(seen),adds,changes

if __name__=='__main__':
    print('scene groups intersecting page_MiB cell_MiB max_group_MiB union_MiB added_MiB groups_adding')
    vertices = '--vertices' in sys.argv
    for name in sys.argv[1:]:
        if name=='--vertices':
            continue
        pools,groups = read(Path(name),vertices)
        for base,size in sorted(pools):
            clipped = [[(max(a,base),min(b,base+size*M)) for a,b in spans
                        if b>base and a<base+size*M] for spans in groups]
            active,_,pages,_,_ = count(clipped,16384)
            print('# pool',Path(name).name,size,'groups',active,'pages_MiB',pages/64)
        pages = count(groups,16384)[2]/64
        for size in (1,4,16,64):
            n,peak,union,adds,changes = count(groups,size*M)
            print(Path(name).name,len(groups),n,pages,size,peak*size,union*size,adds*size,changes)
