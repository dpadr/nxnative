"""Offline T-349 pressure analysis on the verified T-337 Pragmata app."""
import collections
import csv
import json
from pathlib import Path
import re
import statistics
import sys

sys.dont_write_bytecode=True
root=Path(sys.argv[1]).resolve()
sys.path[:0]=[str(root/d) for d in ['t315','harness','t337/tree/dm/tools']]
import sm86_audit_ext as guest
import shader_lib
from fsbench_fc import IN_GAME_FC

drive=Path('/Volumes/2TB/nxnative-external')
app=drive/'PRAGMATA/t337/apps/PRAGMATA t337-hint.app/Contents/PlugIns/ShaderLibraries.bundle/Contents/Resources/msl'
ref=drive/'t323-pragmata'
lib='b-97977ce15a1e.img'
image=shader_lib.view(str(app/lib))
base=shader_lib.view(str(ref/'base'/lib))
blobs=root/'runs/t301-hot-shaders-agx/nvn/pragmata/blobs'
tables=guest.load_tables()
with (root/'t349/hot.tsv').open() as f:
    hot={r['key']:r for r in csv.DictReader(f,delimiter='\t') if r['game']=='pragmata'}
if len(hot)!=52: sys.exit('Unexpected T-301 sample')

def load(arm):
    with (ref/arm/'stats-fcA-pscs/stats.jsonl').open() as f:
        records=[r for r in map(json.loads,f) if r['stage']=='ps' and r['ok'] and r['fc']==IN_GAME_FC and r['key'] in hot]
    stats={r['key']:r['kv'] for r in records}
    if len(records)!=52 or stats.keys()!=hot.keys():
        sys.exit('Mismatched '+arm)
    return stats

arms={k:load(k) for k in ['base','t319','t321','t326','t317','stack']}
data=[]
for k,row in hot.items():
    name=k+'_b.metallib'
    if (image/name).read_bytes()!=(base/name).read_bytes(): sys.exit('Not the measured binary')
    src=(image/(k+'_b.metal')).read_bytes().decode()
    sm=guest.decode_nvn_blob_ext((blobs/(k+'.nvn')).read_bytes(),'ps',*tables)
    a=arms['base'][k]
    d=dict(key=k,scene=row['pass_set'],draws=float(row['events_per_frame']))
    for name in ['find','base']:
        matches=re.findall(r'\bdmsh_raw_'+name+r'\w*\(',src)
        d[name]=max(0,len(matches)-1)
    d['slots']=len(re.findall(r'\* fp_s\d+ \[\[id',src))
    for col in ['sm86_regs','insts','ldg','stg','lmem_ops','warp','unknown']:
        d[col]=sm[col]
    for col in ['regs','spill','instr','ld','br','tex','atom','ureg']:
        d[col]=int(a[col])
    for name,b in arms.items():
        d[name+'_spill']=int(b[k]['spill'])
        d[name+'_regs']=int(b[k]['regs'])
        d[name+'_instr']=int(b[k]['instr'])
    data.append(d)

print('FC', IN_GAME_FC,'bundle',lib,'sample',len(data))
cols='find base slots sm86_regs insts ldg stg lmem_ops warp regs spill instr ld br tex atom ureg'.split()
print('cohort  keys  draws/frame  medians',*cols)
for name,subset in [
    ('all',data),('frequent',[d for d in data if d['draws']>=10]),
    ('raw_low',[d for d in data if d['find'] and d['spill']<=32]),
    ('raw_high',[d for d in data if d['find'] and d['spill']>32]),
    ('no_raw',[d for d in data if not d['find']]),
    ('high_all',[d for d in data if d['spill']>32])]:
    print(name,len(subset),round(sum(d['draws'] for d in subset),2),
          *[statistics.median(d[k] for d in subset) for k in cols])
print('unknown guest ops',sum(d['unknown'] for d in data),'of',sum(d['insts'] for d in data))
print('keys with guest local ops',sum(d['lmem_ops']>0 for d in data))
print('count by (128 registers, spill>32, raw lookup)')
print(sorted(collections.Counter((d['regs']==128,d['spill']>32,bool(d['find'])) for d in data).items()))
print('Historical T-323 arms. Entries count keys with smaller/equal/larger values vs base.')
for arm in list(arms)[1:]:
    for m in ['spill','regs','instr']:
        diff=[d[arm+'_'+m]-d[m] for d in data]
        print(arm,m,sum(v<0 for v in diff),diff.count(0),sum(v>0 for v in diff))
print('Selected key prefixes and static metrics')
print('prefix pass draws/frame',*cols,'t326_spill stack_spill')
for d in sorted(data,key=lambda d:-d['draws']):
    if d['draws']>=25 or d['spill']>=128 or d['t326_spill']!=d['spill']:
        print(d['key'][:8],d['scene'],d['draws'],*[d[c] for c in cols],d['t326_spill'],d['stack_spill'])
