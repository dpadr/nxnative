"""Validate the per-snapshot direct guest-page counts and join to Metal totals."""
import re
import sys
from pathlib import Path

def decode(line):
    m=re.search(r'T349 pages (\w+) page=(\d+) total=(\d+) incore=(\d+) modified_incore=(\d+) unknown=(\d+)',line)
    if not m:
        raise ValueError('missing counters')
    pg,total,res,dirty,unknown=map(int,m.groups()[1:])
    if not pg or not dirty<=res<=total-unknown:
        raise ValueError('inconsistent counters')
    return m[1],tuple(x*pg/1048576 for x in (total,res,dirty,unknown))

def analyze(folder):
    markers=(folder/'census-frames.txt').read_text().splitlines()
    if len(markers)!=3:
        raise ValueError('expected three requests')
    snaps=[]
    with (folder/'game.log').open(errors='replace') as log:
        for line in log:
            if 'DM_CTL restop: the residency set holds' in line:
                snaps.append({})
            if 'T349 pages ' in line:
                key,vals=decode(line)
                if key in snaps[-1]:
                    raise ValueError('duplicate measurement')
                snaps[-1][key]=vals
            if 'DM_CTL restop census: double-held textures' in line:
                m=re.search(r'total (\d+) \(Metal ([\d.]+) MB, guest ([\d.]+) MB, wired ([\d.]+) MB',line)
                if not m or 'virtual/sparse whole 0 (' not in line:
                    raise ValueError('check for sparse storage')
                snaps[-1]['amounts']=tuple(map(float,m.groups()))
    if len(snaps)!=len(markers):
        raise ValueError('incomplete measurement')
    for mark,s in zip(markers,snaps):
        n,metal,guest,wired=s.pop('amounts')
        if set(s)!={'physical','noaccess','visible','compressed','astc5'}:
            raise ValueError('missing categories')
        if s['physical'][0]+0.051<guest or s['physical'][0]>guest+2*n/64+0.051:
            raise ValueError('page rounding out of bounds')
        for i in (0,1):
            if not s['physical'][i]>=s['compressed'][i]>=s['astc5'][i]:
                raise ValueError('subset mismatch')
        print(folder.name,mark.split()[1],'roots',int(n),'Metal',metal,'guest',guest,'pool overlap',wired)
        for k,v in s.items():
            print(k,'total resident modified_resident unknown MiB',*v)
if __name__=='__main__':
    for name in sys.argv[1:]:
        analyze(Path(name))
