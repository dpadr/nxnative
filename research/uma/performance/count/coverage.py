from pathlib import Path
import csv,re,shader_lib
v=shader_lib.view('/Volumes/2TB/nxnative-external/OoT/libs/802d58183c87/b-802d58183c87.img')
hot=set(Path('t350/abk/keys-hot.txt').read_text().split())
seen=[set(re.findall(r'T349 p4 bound (\w{16})',Path('runs/t349flat-p4-'+a+'/game.log').read_text())) for a in ['A1','B1','B2','A2']]
keys=set.union(*seen)
print('bound',len(keys),len(set.intersection(*seen)))
raw=set()
for k in sorted(keys):
 s=(v/(k+'_b.metal')).read_bytes().decode()
 if 'int dmsh_raw_find(' in s:raw.add(k)
 else:print('no find',k[:8])
print(len(raw),len(raw&hot))
rows=list(csv.DictReader(open('runs/t301-42-kk/layer1_passes.tsv'),delimiter='\t'))
def ids(r):return set(re.findall('[cvf]([0-9a-f]{8})',r['prog_keys']+' '+(r['ckey'] if r['ckey'].startswith('B ') else '')))
for group in [hot,raw,set(Path('t350/ab/keys-kk-all.txt').read_text().split())]:
 g={k[:8] for k in group}
 for col in ['gpu_ms','compute_ms','frag_ms']:
  print(len(g),col,[round(sum(float(r[col]) for r in rows if f(ids(r))),3) for f in [lambda x:True,lambda x:x&g,lambda x:x and x<=g]])
print('top10',[(r['gpu_ms'],len(ids(r)&{k[:8] for k in hot})) for r in rows[:10]])
