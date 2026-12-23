import os,sys,json
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
import romfs
img=sys.argv[1]; out=open(sys.argv[2],'w')
for n,k in romfs.Image(img).children(0):
    if not n.endswith('_b.json'): continue
    with romfs.open(os.path.join(img,n),'rb') as f: j=json.loads(f.read())
    out.write('\t'.join([n[:16],j.get('stage') or '-',j.get('pc_paired') or '-',json.dumps(j.get('mesh_stage') or {}),str(j.get('threadgroup_size'))])+'\n')
