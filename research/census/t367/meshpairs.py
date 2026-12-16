import sys,json
sys.path.insert(0,'/Users/d/Games/OOT/0400486024DEC000-work/t323')
import stats_chain as sc
S=sys.argv[1]
class P:
    def __init__(s,k,j): s.name=k+'_b.json'; s.j=j
    def read_text(s): return json.dumps(s.j)
rows=[l.rstrip('\n').split('\t') for l in open(S+'/stages.tsv')]
items=[P(r[0],dict(stage=r[1],pc_paired=None if r[2]=='-' else r[2],mesh_stage=json.loads(r[3]))) for r in rows]
class V:
    def glob(s,pat): return iter(items)
mp=sc.mesh_pairs(V(),S+'/prof/shader_facts.tsv')
p10=['17c8ab6419068d4b','3439aaa071d868ae','3fa631a86435d3e8','4c7d6be5a7717c8d','604134a5262ff670','65a079a285d693a0','73dc0b90c4082e43','99280b7b8aae78df','eb021183bf9b0092','ecead5cd0569091f','edeefae4c37b0257','eed1add7c89f5d34','fed302d791a4ba43']
json.dump({k:mp.get(k) for k in p10},open(S+'/meshpairs.json','w'),indent=1)
extra=set(p10)
for k in p10:
    v=mp.get(k); print(k,v)
    if isinstance(v,dict): extra|={x for x in v.values() if isinstance(x,str) and len(x)==16}
    elif isinstance(v,(list,tuple)): extra|={x for x in v if isinstance(x,str) and len(x)==16}
open(S+'/extra.txt','w').write('\n'.join(sorted(extra))+'\n'); print(len(extra))
