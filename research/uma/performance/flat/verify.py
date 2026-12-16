from audit import readback
from contextlib import redirect_stdout
import io,struct
from pathlib import Path
from array import array
base,end,delta=struct.unpack('<QQQ',Path('runs/t349flat-p3-B1/trace.bin').read_bytes()[:24])
p=Path('t349/b2/p3')
entries=list(struct.iter_unpack('<QQQQ',(p/'table').read_bytes()))
pages=array('H',(p/'pages').read_bytes())
mask=(1<<64)-1
for label in ['edges','stream']:
    a=array('Q',(p/label).read_bytes())
    refs=array('I',(p/(label+'.ref')).read_bytes())
    checked=0
    assert len(a)==len(refs)
    for addr,k in zip(a,refs):
        off=(addr-base)&mask
        for w in (4,12,16,32):
            inside=off<=end-base-w
            assert inside==(base<=addr and addr+w<=end)
            if not inside:continue
            row=pages[off>>14]
            if row and (off&16383)+w<=16384:
                lo,hi,d,_=entries[row]
                assert k==row and lo<=addr and addr+w<=hi and d==delta
                checked+=1
    print('verified',label,len(a),'addresses and',checked,'page proofs')
    assert checked
good={(n,i):int(i%7<3) for n in (1,2) for i in range(42)}
def parse(d):
    with redirect_stdout(io.StringIO()):
        readback('\n'.join(f'T349 p7 audit {n} {i} {v}' for (n,i),v in d.items()))
parse(good)
for fail in [{},dict(good,**{})|{(1,0):2}]+[good|{(1,i):val,(2,i):val} for i,val in [(0,0),(3,1),(4,1),(5,1),(6,1)]]:
    try:parse(fail)
    except ValueError:continue
    raise AssertionError('bad audit passed')
print('audit rejection tests passed')
