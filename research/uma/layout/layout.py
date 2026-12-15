"""Offline T-349. Read local metadata only. Report no captured addresses or contents."""
from collections import defaultdict
import ctypes
import csv
from pathlib import Path
import re
import struct
import sys

M = 1 << 20
LIMIT = 9534832640


def merge(ranges, unit=1):
    result = []
    for lo, hi in sorted(ranges):
        if hi <= lo:
            raise ValueError('empty range')
        lo, hi = lo // unit * unit, (hi + unit - 1) // unit * unit
        if result and result[-1][1] >= lo:
            result[-1] = result[-1][0], max(hi, result[-1][1])
        else:
            result.append((lo, hi))
    return result


def size(ranges, unit=1):
    return sum(b-a for a,b in merge(ranges, unit))


def report(label, ranges):
    pages = merge(ranges, 16384)
    gaps = sorted((b[0]-a[1] for a,b in zip(pages,pages[1:])),reverse=True)
    span = pages[-1][1]-pages[0][0]
    values = [size(ranges), size(pages), span, span-sum(gaps[:3]), span-sum(gaps[:15])]
    values += [size(ranges,m*M) for m in (1,4,16,64)]
    print(label, len(ranges), len(pages), *[round(v/M,3) for v in values], sep='\t')


def frame(folder, keys, number=2400):
    if number==2400 and 'DM_NVN_PASSDUMP_ALL=1' not in (folder/'run.env').read_text():
        raise ValueError('partial dump')
    groups = defaultdict(list)
    passes = defaultdict(list)
    bindings = defaultdict(list)
    writable = defaultdict(list)
    current = {}
    for line in (folder/'game.log').open(errors='replace'):
        if line.startswith(f'[pass] F{number} K '):
            parts=line.split()
            current[parts[3],parts[4]]=parts[5].split('=')[1][:16]
        if not line.startswith(f'[pass] F{number} B '):
            continue
        words = line.split()
        if words[5] not in ('cb','sbufp') or ' dummy ' in line:
            continue
        addr, length = re.search(r'addr=(\w+) size=(\d+)',line).groups()
        lo, length = int(addr,0),int(length)
        if not lo or not length:
            continue
        span = lo, lo+length
        key=current.get((words[3],words[4]))
        if key in keys and words[4]=='st1' and words[5]=='sbufp':
            bindings[key].append(span)
        groups[words[5]].append(span)
        passes[words[3]].append(span)
        if words[5]=='sbufp' and ' rw' in line:
            groups['rw'].append(span)
            writable[words[4]].append(span)
    all_ranges = groups['cb']+groups['sbufp']
    if not all_ranges:
        raise ValueError('no decoded bindings')
    if bindings:
        hot=[interval for intervals in bindings.values() for interval in intervals]
        report(folder.name+'-hot',hot)
        print('hot key count',len(bindings),'distinct storage ranges',len(set(hot)),
              'overlap with recorded writable storage MiB',
              round((size(hot)+size(groups['rw'])-size(hot+groups['rw']))/M,3))
        for stage,ranges in sorted(writable.items()):
            intersect=size(hot)+size(ranges)-size(hot+ranges)
            if intersect: print(stage,'writable overlap MiB',round(intersect/M,3))
        for k,v in sorted(bindings.items()):
            report(folder.name+'-'+k,v)
    for label, intervals in [('all',all_ranges),('cb',groups['cb']),('sb',groups['sbufp']),('rw',groups['rw'])]:
        if intervals: report(folder.name+'-'+label,intervals)
    print('peak single pass page union MiB',round(max(size(v,16384) for v in passes.values())/M,3))


def capture(path):
    # Format 1. Read only the region headers and submit pool lists.
    decode=ctypes.CDLL('/usr/lib/libcompression.dylib').compression_decode_buffer
    decode.restype=ctypes.c_size_t
    decode.argtypes=[ctypes.c_void_p,ctypes.c_size_t,ctypes.c_char_p,ctypes.c_size_t,ctypes.c_void_p,ctypes.c_int]
    regions, submits = {},{}
    with path.open('rb') as f:
        if f.read(12)!=b'NVNCAP\x00\x00\x01\x00\x00\x00':
            raise ValueError('expected NVNCAP v1')
        f.seek(16)
        while True:
            tag,codec,raw,n,idx,_=struct.unpack('<4sIQQII',f.read(32))
            if tag==b'END ': break
            end=f.tell()+n
            if tag in (b'REGN',b'PADD'):
                want = 24 if tag==b'REGN' else raw
                if want>16*M or codec not in (0,1): raise ValueError('bad record')
                if codec:
                    buf=ctypes.create_string_buffer(want)
                    payload=f.read(min(n,2*M))
                    if decode(buf,want,payload,len(payload),None,0x801)!=want:
                        raise ValueError('failed to read compressed metadata')
                    data=buf.raw
                else:
                    data=f.read(want)
                if tag==b'REGN':
                    rid,kind,lo,length=struct.unpack('<IIQQ',data)
                    if kind==0: regions[rid]=lo,length
                else:
                    submits[idx]=list(struct.iter_unpack('<QQ',data))
            f.seek(end)
    counts=[]
    if not submits: raise ValueError("missing pool lists")
    for entries in submits.values():
        intervals=[]
        for addr,n in entries:
            rid=(addr>>36)&0xfffff
            offset=addr&((1<<36)-1)
            lo,length=regions[rid]
            if addr>>56!=0xca or offset+n>length: raise ValueError('bad region reference')
            intervals.append((lo+offset,lo+offset+n))
        counts.append((len(entries),size(intervals,16384)))
    print('submit count, min/max pool count and page union MiB',len(counts),
          *[(min(v)/scale,max(v)/scale) for v,scale in zip(zip(*counts),(1,M))])
    report('registered-pools',[(a,a+n) for a,n in regions.values()])


def snapshots(name,log):
    pattern=r'memory up to frame (\d+): resident (\d+) MB, GPU allocated (\d+) MB,.*?memory pools (\d+) '
    rows=[tuple(map(int,m.groups())) for l in log.open(errors='replace') if (m:=re.search(pattern,l))]
    source=log.read_text(errors='replace')
    vm=[(int(end,16),int(n)) for end,n in re.findall(r'virtual pool \S+: mapped up to (0x[0-9a-f]+) \((\d+) runs',source)]
    pools=[int(m) for m in re.findall(r'memory pool \S+\+(\d+) MB: in chunks',source)]
    if vm: print(name,'largest logged virtual end MiB and max runs',max(end for end,n in vm)/M,max(n for end,n in vm))
    if pools: print(name,'largest logged chunked pool MiB',max(pools))
    if rows: print(name,'last frame, resident MiB, GPU allocation MiB, pool count',*rows[-1])


if __name__=='__main__':
    root=Path(sys.argv[1])
    print('M2 limit MiB',LIMIT/M)
    print('source records runs16K unionMiB pageMiB spanMiB best4MiB best16MiB grid1MiB grid4MiB grid16MiB grid64MiB')
    with (root/'t349/inventory.tsv').open() as f:
        keys={row['key'] for row in csv.DictReader(f,delimiter='\t')}
    for loc in ['kokiri','town','zora','dodongo','house']:
        frame(root/'runs'/('t191sc2-'+loc),keys)
    prag=root/'runs/t349-prag-f4200'
    if (prag/'pass-times.tsv').exists(): frame(prag,keys,4200)
    if len(sys.argv)>2: capture(Path(sys.argv[2]))
    for loc in ('kk','ct'):
        snapshots(loc,root/'runs'/('t301-43-'+loc)/'game.log')
    for name,title in [('Pragmata','0400C76024710000'),('Cyberpunk','0400DDB020648000')]:
        log=Path.home()/'Library/Logs/nxnative'/(title+'.log')
        if log.exists(): snapshots(name,log)
