"""Check the packed word selection and full-width proof against the p3 map."""
from array import array
from pathlib import Path
import struct
p=Path('t349/b2/p3')
base,n=struct.unpack('<QQ',(p/'heap').read_bytes())
table=(p/'table').read_bytes()
pages=array('H',(p/'pages').read_bytes())
delta=struct.unpack_from('<Q',Path('runs/t349flat-p3-B1/trace.bin').read_bytes(),16)[0]
assert n==len(pages)
buf=table+struct.pack('<QIQ',base,n,delta)+pages.tobytes()+b'\0\0'
words=array('I',buf[:len(buf)//4*4])
assert words[65538]==n and words[65539]+(words[65540]<<32)==delta
mask=(1<<64)-1
for label in ['edges','stream']:
    inp=array('Q',(p/label).read_bytes())
    ref=array('I',(p/(label+'.ref')).read_bytes())
    assert len(inp)==len(ref)
    direct=0
    for a,expected in zip(inp,ref):
        off=(a-base)&mask
        pg=off>>14
        if pg>=n:continue
        k=(words[65541+pg//2]>>((pg&1)*16))&65535
        if k==0:continue
        assert k==expected
        lo,hi,d=struct.unpack_from('<QQQ',table,k*32)
        for width in (4,12,16,32):
            if (off&16383)+width<=16384:
                assert lo<=a and a+width<=hi and d==delta
                direct+=1
    print(label,len(inp),'addresses, verified direct cases',direct)
    assert direct
for w in (4,12,16,32):
    for i,k in enumerate(pages):
        if not k:continue
        lo,hi,d=struct.unpack_from('<QQQ',table,k*32)
        a=base+(i+1)*16384-w
        assert lo<=a and a+w<=hi and d==delta
        assert ((a+1-base)&16383)+w>16384
print('last valid and first crossing starts checked for every eligible page')
