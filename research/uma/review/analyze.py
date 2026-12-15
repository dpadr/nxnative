"""T-349 offline review. Run with the OoT work root. Prints aggregate and per-key results."""
import argparse
import csv
import json
import math
from pathlib import Path
import re
from statistics import median
import sys


def require(ok, msg):
    if not ok:
        raise ValueError(msg)


def read_scene(path, stacked, fc):
    # The sweep stops before writing verified.json on a failed comparison.
    # Surface the failed arms even if a stale summary survives a prior run.
    for log in sorted(path.glob('[0-4].log')):
        bad = []
        for line in log.read_text().splitlines():
            if line.startswith('diff\t'):
                fields = line.split('\t')
                if len(fields) < 3 or fields[2] != 'bit-exact':
                    bad.append(' '.join(fields[1:])[:160])
        require(not bad, f'{log.name} output mismatch: ' + ' | '.join(bad))
    result = json.loads((path/'verified.json').read_text())
    require(result['fc'] == fc, 'function constants changed')
    require((result['key'],result['scene']) == (path.parent.name,path.name), 'identity mismatch')
    arms = 'ABCDE' if stacked else 'AB'
    pairs = result['pairs_ms']
    require(len(pairs)==4, 'incomplete pairs')
    for i in range(5):
        lines=(path/f'{i}.log').read_text().splitlines()
        diffs=[line.split('\t') for line in lines if line.startswith('diff\t')]
        require(len(diffs)==len(arms)-1 and all(d[2]=='bit-exact' for d in diffs),
                'output comparison failed')
        order=(['ABCDE','ABCDE','EDCBA','CDABE','EBADC'] if stacked else
               ['AB','AB','BA','BA','AB'])[i]
        require([d[1] for d in diffs]==[arm+'@spec' for arm in order[1:]],'wrong arms')
        if i:
            times=pairs[i-1]
            require(set(times)==set(arms) and all(math.isfinite(x) and x>0 for x in times.values()),
                    'bad timing')
            raw={v[1].split('@')[0]:float(v[3]) for v in map(lambda s:s.split('\t'),lines)
                 if len(v)>=4 and v[0]=='time' and v[1].endswith('@spec')}
            require(raw==times,'log disagrees with timing summary')
    ratios = ('BA','CA','DA','DC','EA') if stacked else ('BA',)
    changes={r:[100*(p[r[0]]/p[r[1]]-1) for p in pairs] for r in ratios}
    return {k:median(v) for k,v in changes.items()}, max(map(abs,changes.get('EA',[0])))


def control(folder):
    groups={0:[],1:[]}
    for i in range(4):
        log=(folder/f'control{i}.txt').read_text().splitlines()
        require(all(f'verified hit={h} variant={v}' in log for h in groups for v in groups),
                'missing CPU check')
        rows={}
        for line in log:
            if not line[:1].isdigit():
                continue
            h,p,v,x=line.split()
            key=int(h),int(p),int(v)
            require(key not in rows and 0<float(x)<math.inf,'invalid control timing')
            rows[key]=float(x)
        require(len(rows)==96,'missing control pairs')
        for h in groups:
            groups[h].extend(rows[h,p,0]/rows[h,p,1] for p in range(24))
    return [median(groups[h]) for h in (1,0)]


def stats(path,fc):
    header,body=path.read_text().split('\n',1)
    require(header=='FSBENCH_FC='+fc,'stats FC mismatch')
    values=dict(re.findall(r'\b(regs|spill|instr)=(\d+)\b',body))
    return tuple(int(values[name]) for name in ('regs','spill','instr'))


def passes(path,hot):
    seen=set()
    with path.open() as f:
        for r in csv.DictReader(f,delimiter='\t'):
            identity=r['frame'],r['pass']
            require(identity not in seen and identity[0]=='4200','duplicate or wrong pass')
            seen.add(identity)
            if not r['encoder_us']:
                print('unmatched pass',r['pass'])
                continue
            keys=set(r['all_keys'].split(',')) - {'-', ''}
            require(keys & hot == set(r['hot_keys'].split(',')), 'wrong hot keys')
            require(int(r['draw_rows'])==int(r['gpu_draws'])>0 and int(r['encoders'])>0,
                    'draw count mismatch')
            require(0<float(r['encoder_us'])<math.inf,'invalid duration')
            yield r['pass'],r['encoder_us'],len(keys),r['hot_keys']


def review(root,fc):
    work=root/'t349'
    with (work/'inventory.tsv').open() as f:
        items=list(csv.DictReader(f,delimiter='\t'))
    scenes=[(r['key'],s) for r in items if r['game']=='oot'
            for s in r['replay_scenes'].split(',') if s!='-']
    tags=sorted({r['lookup_class'] for r in items}-{'-'})
    with Path(__file__).with_name('audit.tsv').open() as f:
        hashes={r['key']:r['source_sha256'] for r in csv.DictReader(f,delimiter='\t')}
    require(len(hashes)==52,'Pragmata manifest incomplete')
    source_ids={}
    print('Expected function constants',fc)
    failed=False
    incomplete=False
    for name in ('results','stack-results'):
        base=work/name
        stacked=name=='stack-results'
        marker=base/'failures.json'
        if not marker.exists():
            incomplete=True
            print(name,'incomplete' if base.exists() else 'no output yet')
            continue
        errors=json.loads(marker.read_text())
        print(name,'job errors',len(errors))
        failed |= bool(errors)
        print('OoT median paired duration changes (%) and max absolute A/A change')
        for key,scene in scenes:
            try:
                d,noise=read_scene(base/key/scene,stacked,fc)
                print(key,scene,*[f'{x[0]}/{x[1]} {y:+.2f}' for x,y in d.items()],
                      f'max |E/A| {noise:.2f}' if stacked else '')
            except (OSError, ValueError, KeyError, IndexError, TypeError) as e:
                print('excluded',key,scene,str(e))
                failed=True
        for tag in tags:
            try:
                hit,miss=control(base/tag)
                print('controlled kernel',tag,f'hit {hit:.2f}x fallback {miss:.2f}x')
            except (OSError,ValueError,KeyError) as e:
                print('excluded',tag,str(e))
                failed=True
        print('Compiler only. Register, spill byte, instruction deltas relative to A')
        for r in items:
            if r['game']=='oot' or not (int(r['storage_slots'])>=2 if stacked else int(r['raw_calls'])):
                continue
            d=base/r['key']
            try:
                digest=(d/'source.sha256').read_text().strip()
                require(re.fullmatch(r'[a-f0-9]{64}',digest),'missing source fingerprint')
                if r['game']=='pragmata':
                    require(digest==hashes[d.name],'source differs from replay app')
                a=stats(d/'A.stats',fc)
                require(source_ids.setdefault(d.name,(digest,a))==(digest,a),
                        'baseline changed between jobs')
                b=stats(d/('D.stats' if stacked else 'B.stats'),fc)
                print(r['game'],d.name,*[y-x for x,y in zip(a,b)])
            except (OSError,ValueError,KeyError) as e:
                print('excluded',d.name,str(e))
                failed=True
    path=root/'runs/t349-prag-f4200/pass-times.tsv'
    if path.exists():
        rows=list(passes(path,{r['key'] for r in items if r['game']=='pragmata'}))
        print('Pragmata pass, encoder us, unique fragment keys, hot keys')
        for row in rows: print(*row)
        failed |= not rows
    else:
        print('Pragmata pass capture unavailable')
        incomplete=True
    return 1 if failed else 2 if incomplete else 0


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root',type=Path)
    args=parser.parse_args()
    sys.path.insert(0,str(args.root/'harness'))
    from fsbench_fc import IN_GAME_FC
    sys.exit(review(args.root,IN_GAME_FC))
