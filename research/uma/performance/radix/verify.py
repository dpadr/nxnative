import struct
from array import array
from pathlib import Path
p=Path('t349/b2/p3')
t=list(struct.iter_unpack('<QQQQ',(p/'table').read_bytes()))
rows=[(k,a,b,d) for k,(a,b,d,h) in enumerate(t) if a<b]
assert all((a|b)%4096==0 and b<=1<<40 for k,a,b,d in rows)
for shift in (21,26):
    n=1<<(shift-12)
    zero=[None]*n
    table={}
    for k,a,b,d in rows:
        for ptr in range(a,b,4096):
            page=ptr>>shift
            if page not in table:table[page]=zero.copy()
            idx=(ptr>>12)&(n-1)
            assert table[page][idx] is None
            table[page][idx]=(ptr+d)&((1<<64)-1)
    print('shift',shift,'rows',len(rows),'leaves',len(table),'bytes',8*((1<<(40-shift))+1+(len(table)+1)*n))
    for label in ('edges','stream'):
        addresses=array('Q',(p/label).read_bytes())
        refs=array('I',(p/(label+'.ref')).read_bytes())
        assert len(addresses)==len(refs)
        for a,k in zip(addresses,refs):
            b=table.get(min(a>>shift,1<<(40-shift)),zero)[(a>>12)&(n-1)]
            if not k:assert b is None
            else:assert b is not None and b+(a&4095)==(a+t[k][2])&((1<<64)-1)
        print(label,len(refs),'start addresses OK')
