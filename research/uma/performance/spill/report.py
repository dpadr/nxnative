from pathlib import Path
import json,collections,re
p=Path('t349/b3/p10')
info=json.loads((p/'index.json').read_text())
def coverage():
    total=collections.Counter()
    sets={t:{k[:8] for k,x in info.items() if x.get(t)} for t in ('selected','raw','p9','dense')}
    sets['union']=sets['raw']|sets['dense']
    for line in open('runs/t333-kk4/progs.tsv'):
        f,_,_,_,pr,n=line.strip().split('\t')
        if not pr.startswith('v'):continue
        keys=set(re.findall(r'[vf]([a-f0-9]{8})',pr))
        total['all']+=int(n)
        for t,s in sets.items():
            if keys&s:total[t]+=int(n)
    print('trace draw coverage',[(t,len(s),round(total[t]*100/total['all'],2)) for t,s in sets.items()])
coverage()
def compare(rows):
    for name,data in rows.items():
        a,b=zip(*data)
        print(name,len(a),'spilling',sum(x>0 for x in a),sum(x>0 for x in b),'spill',sum(a),sum(b),'improve/regress',sum(x>y for x,y in data),sum(x<y for x,y in data))
def load(name):
    f=p/(name+'.jsonl')
    if not f.exists():return []
    rows=[json.loads(l) for l in f.open() if l.endswith('\n')]
    # fsbench stats (fragment only) emits a single unlabeled counter row.
    for r in rows:
        if r.get('stage')=='ps' and r['rc']==0 and not r['ok'] and r['raw'].count('\t')==1:
            kv=dict(re.findall(r'(\w+)=(\d+)',r['raw'].split('\t')[1]))
            if {'instr','regs','spill'}<=kv.keys():
                r.update(kv=kv,ok=True)
    print(name,len(rows),'failures',sum(not r['ok'] for r in rows))
    return [r for r in rows if r['ok']]
stats={}
changes=collections.defaultdict(list)
for r in load('stats'):
    k,t=r['id']
    if not r['kv'].get('spill','').isdigit():continue
    s=int(r['kv']['spill'])
    stats[k,t]=s
    if t!='stock' and (k,'stock') in stats:
        for group in [r['stage'],'all']+(['selected'] if info[k]['selected'] else []):
            changes[t,group].append((stats[k,'stock'],s))
compare(changes)
changes.clear()
for r in load('pairs'):
    a,b,t,st,n=r['id']
    for stage in ('vs','ps') if st=='both' else (st,):
        s=int(r['stages'][stage]['spill'])
        if t=='stock':stats[a,b,stage]=s
        elif (a,b,stage) in stats:
            changes[t,stage].append((stats[a,b,stage],s))
compare(changes)
