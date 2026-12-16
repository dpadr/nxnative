"""Use the scratch checkout's exact Mac shader flags for both arms."""
from pathlib import Path
import subprocess, sys
import dmsh_chain
check=sys.argv[1]=='--check'
cmd=list(dmsh_chain.MAC_METAL)+['-fbracket-depth=1024','-Wno-unused-variable','-Wno-unused-function']
if check: cmd[cmd.index('-c')]='-fsyntax-only'
sources=sorted(Path('.').glob('[AB]/*.metal'))
assert len(sources)==42 and {p.name for p in sources[:21]}=={p.name for p in sources[21:]}
for src in sources:
    air=str(src)+'.air'
    subprocess.run(cmd+[str(src)]+([] if check else ['-o',air]),check=True)
    if not check:
        subprocess.run(['xcrun','-sdk','macosx','metallib',air,'-o',str(src)+'lib'],check=True)
print('Checked' if check else 'Built',len(sources),'shaders')
