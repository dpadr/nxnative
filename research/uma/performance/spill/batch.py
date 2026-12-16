"""P10 offline reflection only. Never bind the dense models in gameplay."""
from pathlib import Path
import json,re,sys,collections,subprocess,os
from storage import storage
import shader_lib,dmsh_chain
lib=Path('/Volumes/2TB/nxnative-external/OoT/libs/802d58183c87')
v=shader_lib.view(str(lib/'b-802d58183c87.img'))
p=Path('t349/b3/p9/kk')
root=Path('t349/b3/p10')
full=collections.defaultdict(list)
for x in v.glob('*_b.json'):full[x.name[:8]].append(x.name[:-7])
pairs=collections.Counter()
seen=set()
for line in open('runs/t333-kk4/progs.tsv'):
    f,_,_,_,pr,n=line.strip().split('\t')
    if not f.isdigit():continue
    keys=re.findall(r'[vfc]([0-9a-f]{8})',pr)
    seen.update(keys)
    if len(keys)==2 and pr.startswith('v'):pairs[tuple(keys)]+=int(n)
selected=set((p/'selected.txt').read_text().split())
raw=set(json.loads((p/'manifest.json').read_text())['ok'])
extra=set(re.findall(r'T349 p9 bind \d+ (\w{16})_b',Path('runs/t349p9-kk-baab/game.log').read_text()))
keys={full[k][0] for k in seen if len(full[k])==1}|extra|raw
print('trace',len(seen),'missing/ambiguous',[k for k in seen if len(full[k])!=1],'combined',len(keys),flush=True)
check=sys.argv[1]=='check'
if not check:root.mkdir(exist_ok=True)
models={}
cmd=list(dmsh_chain.MAC_METAL)+['-fbracket-depth=1024','-Wno-unused-variable','-Wno-unused-function']
for k in sorted(keys):
    j=json.loads((v/(k+'_b.json')).read_bytes())
    src=(v/(k+'_b.metal')).read_bytes().decode()
    info=models[k]=dict(stage=j['stage'],trace=k[:8] in seen,selected=k in selected,raw='dmsh_raw_find(' in src,p9=k in raw,loads=src.count('dmsh_sparse_storage_load(')>1)
    if info['loads']:
        try:
            test=storage(src)
            if test!=src:info['dense']=True
        except AssertionError:info['unsupported']=True
    if check:continue
    for tag in ['stock']+(['direct'] if k in raw else [])+(['dense'] if info.get('dense') else []):
        folder=root/tag
        folder.mkdir(exist_ok=True)
        target=folder/(k+'_b.metallib')
        if target.exists():continue
        m=target.with_suffix('.metal')
        m.write_text(src if tag=='stock' else test if tag=='dense' else (p/'stage'/k/'B.metal').read_text())
        if tag=='stock':target.write_bytes((v/target.name).read_bytes())
        elif tag=='direct':target.write_bytes((p/'B'/target.name).read_bytes())
        else:
            try:
                air=str(m)+'.air'
                subprocess.run(cmd+[str(m),'-o',air],check=True,stderr=subprocess.PIPE)
                subprocess.run(['xcrun','-sdk','macosx','metallib',air,'-o',str(target)],check=True,stderr=subprocess.PIPE)
            except subprocess.CalledProcessError as e:
                info['failure']=e.stderr.decode()[:250]
for st in sorted(set(x['stage'] for x in models.values())):
    rows=[x for x in models.values() if x['stage']==st]
    print(st,len(rows),{t:sum(bool(x.get(t)) for x in rows) for t in ['raw','p9','selected','loads','dense','unsupported','failure']},flush=True)
if not check:
    (root/'index.json').write_text(json.dumps(models,indent=1))
    (root/'pairs.json').write_text(json.dumps([(full[a][0],full[b][0],n) for (a,b),n in pairs.most_common() if len(full[a])==len(full[b])==1]))
