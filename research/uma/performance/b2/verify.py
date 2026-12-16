from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent.parent/'b1'))
from check import validate,row,distance
v,a=sys.argv[1:]
p=Path('runs')/f't349flat-{v}-{a}'
assert not any((p/f).exists() for f in ('HANG','abort.txt'))
validate((p/'game.log').read_text(errors='replace'),a)
r=row(p)
print('new pipelines',r[12],'picture distance to p2 B1',distance(row(Path('runs/t349flat-p2-B1')),r))
assert (p/'trace.bin').stat().st_size>24+8192*32
