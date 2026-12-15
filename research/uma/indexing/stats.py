"""T-354 offline dry run or rq-only AGX stats. Run from OoT work root."""
import hashlib, json, os, re, subprocess, sys
from pathlib import Path
from variant import transform
W=Path.cwd()
S=W/'t354'
P=Path('/Volumes/2TB/nxnative-external/PRAGMATA/0400C76024710000-work/t354')
V=W/'scratch/t326/vpair_stats'
F=W/'nutmeg/t230/rps/fsbench-t230p'
sys.path.insert(0,str(W/'harness'))
from fsbench_fc import IN_GAME_FC
os.environ['FSBENCH_FC']=IN_GAME_FC

def cmd(*args):
    r=subprocess.run(args,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,timeout=45)
    if r.returncode: raise RuntimeError(r.stdout[-600:])
    return r.stdout

def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()

def parse(out,stage):
    lines=[l for l in out.splitlines() if 'regs=' in l and (stage!='vs' or 'Vertex Shader' in l)]
    if stage=='ps' and any('Fragment Shader' in l for l in lines):
        lines=[l for l in lines if 'Fragment Shader' in l]
    if len(lines)!=1: raise ValueError(out[:500])
    vals=dict((k,int(v)) for k,v in re.findall(r'\b(\w+)=(\d+)',lines[0]))
    if not {'regs','spill','instr'}<=vals.keys(): raise ValueError(lines[0])
    return vals

def prepare():
    for tool in (V,F):
        if not os.access(tool,os.X_OK): raise ValueError(str(tool))
    jobs=[]
    for root,key,stage in [(S,'5684f5e6','pair'),(S,'b1f06157','vs'),(S,'77e64b1d','cs'),(S,'1e4d2630','ps'),(P,'8e182922','ps'),(P,'49360958','ps')]:
        for arm in ('main','b3','direct'):
            control=key in ('1e4d2630','5684f5e6')
            if control and arm=='direct': continue
            path,=(root/'inputs'/('b3' if arm=='direct' else arm)).glob(key+'*_b.metal')
            src=path.read_text()
            if arm=='direct':
                new=transform(src)
                if new==src: raise ValueError(key+' unchanged')
                src=new
            jobs.append((root,key,stage,arm,src))
    return jobs

def main(run):
    jobs=prepare()
    metadata={k+'-'+a:digest(src) for _,k,_,a,src in jobs}
    pin=S/'pins.json'
    if not run:
        assert parse('Vertex Shader regs=128 spill=736 instr=4154','vs')['spill']==736
        assert parse('regs=128 spill=0 instr=12','cs')['instr']==12
        pin.write_text(json.dumps(metadata,indent=2)+'\n')
        print('dry pass',len(jobs),'inputs',IN_GAME_FC)
        return
    if json.loads(pin.read_text())!=metadata: raise ValueError('input drift')
    sdk=cmd('xcrun','--sdk','macosx','--show-sdk-path').strip()
    tc=sorted(Path('/private/var/run/com.apple.security.cryptexd/mnt').glob('com.apple.MobileAsset.MetalToolchain*/Metal.xctoolchain/usr/bin'))
    if tc: os.environ['PATH']=str(tc[-1])+':'+os.environ['PATH']
    rows=[]; errors=[]; pairs={}
    for root,k,stage,a,src in jobs:
        d=root/'stats'/k/a
        d.mkdir(parents=True,exist_ok=True)
        try:
            path=d/'test.metal'
            path.write_text(src)
            air=d/'test.air'
            lib=d/'test.metallib'
            cmd('metal','-isysroot',sdk,'-O1','-fpreserve-invariance','-c',path,'-o',air)
            cmd('metallib',air,'-o',lib)
            if stage=='pair':
                pairs[a]=lib
                continue
            if stage=='vs':
                out=cmd(V,lib,pairs['main' if a=='main' else 'b3'],'rg11b10','d32f',k+'_'+a)
            else:
                out=cmd(F,'cstats' if stage=='cs' else 'stats',lib)
            (d/'output.txt').write_text(out)
            row=dict(key=k,stage=stage,arm=a,**parse(out,stage))
            rows.append(row)
            print(k,a,row['regs'],row['spill'],row['instr'],flush=True)
        except Exception as e:
            errors.append([k,a,str(e)[:500]])
            print(errors[-1],flush=True)
    (S/'results.json').write_text(json.dumps(dict(fc=IN_GAME_FC,inputs=metadata,rows=rows,errors=errors),indent=2)+'\n')
    if errors or len(rows)!=14: raise SystemExit(1)

if __name__=='__main__':
    if sys.argv[1:] not in (['dry'],['run']): raise SystemExit('dry or run')
    main(sys.argv[1]=='run')
