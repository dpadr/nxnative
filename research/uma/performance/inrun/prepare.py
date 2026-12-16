import sys,shader_lib,shutil
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'flat'))
from audit import readback
readback(Path('runs/t349flat-p7-Vw/game.log').read_text(errors='replace'))
v=shader_lib.view('/Volumes/2TB/nxnative-external/OoT/libs/802d58183c87/b-802d58183c87.img')
out=Path('t349/b3/p8/variants')
for key in ['b1f06157308e3b22','5ad65c0eefd09c7f']:
    for x in v.glob(key+'*.metallib'):
        b=Path('t349/b3/p7/B',x.name)
        data=b.read_bytes() if x.name==key+'_b.metallib' else x.read_bytes()
        assert data[:4]==b'MTLB'
        if '--apply' in sys.argv:
            out.mkdir(exist_ok=True,parents=True)
            (out/x.name).write_bytes(data)
        print(x.name,len(data))
