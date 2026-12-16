from pathlib import Path
import sys,re
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'b1'))
from check import validate,row,distance
p=Path('runs/t349flat-p5-B')
s=(p/'game.log').read_text(errors='replace')
assert not any((p/f).exists() for f in ('HANG','abort.txt'))
validate(s,'B1')
print('picture distance to p4 baseline',distance(row(Path('runs/t349flat-p4-A1')),row(p)))
keys=Path('t349/b2/p5/keys.txt').read_text().split()
loaded=set(re.findall(r'T349 p4 library .*/p5/B/([0-9a-f]{16})_b.metallib',s))
print('loaded',len(loaded))
assert len(keys)==45 and loaded<=set(keys) and set(keys[:21])<=loaded
d={1:{},2:{}}
for m in re.findall(r'T349 p5 counts (\d+) (\d+) (\d+) (\d+) (\d+)',s):
    n,i,*v=map(int,m)
    assert i not in d[n]
    d[n][i]=v
assert d[1]==d[2] and set(d[1])==set(range(135)),'incomplete or unstable GPU counts'
def report(label,indices):
    vals=[d[1][i] for i in indices]
    a,b,c=map(sum,zip(*vals))
    print(label,'direct',a,'inside fallback',b,'outside',c,'hit %',round(100*a/(a+b+c),3) if a+b+c else 'no calls')
    return a+b+c
for j in range(3):
    assert report(1850+100*j,range(j*45,(j+1)*45))
total=report('all',range(135))
hot=report('original',[i for i in range(135) if i%45<21])
print('original share of counted calls %',round(100*hot/total,3))
for i,k in enumerate(keys): report(k,range(i,135,45))
