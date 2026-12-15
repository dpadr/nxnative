"""Build a matched pair for the ac98a711 compute probe in a game work directory."""
import hashlib
from pathlib import Path
import subprocess
import sys

src = Path(sys.argv[1]).read_bytes()
if hashlib.sha256(src).hexdigest() != '89aa0f20c8ac9117ca225f32d1ce8502ea5e369dc22f6265f34623ba4d0f3aa4':
    sys.exit("Expected ac98a7118f294869_b from chain 678ec29da40b")
original = src.decode()
# Keep the descriptor slot and the complete tile-write kernel.
single = original[:original.index('static __attribute__((noinline))')]
single = single.replace('struct spvDescriptorSetBuffer0', '''
struct Guest { ulong base; ulong length; uint data[64]; };
struct spvDescriptorSetBuffer0''').replace('_28* cp_s2', 'Guest* cp_s2')
single += original[original.index('kernel void main0'):]
start = single.index('    int _223 =')
single = single[:start] + '''
    const device Guest& mem = *spvDescriptorSet0.cp_s2;
    ulong addr = (ulong(uint(_103)) << 32) | uint(_101);
    ulong off = addr - mem.base;
    int _223 = ((off & 3ul) == 0 && off < min(mem.length, 256ul))
        ? as_type<int>(mem.data[off >> 2]) : 0;
''' + single[single.index('    int _105 ='):]
sdk = subprocess.check_output(['xcrun','--sdk','macosx','--show-sdk-path'], text=True).strip()
for name, code in [('pool', original), ('single', single)]:
    Path(name+'.metal').write_text(code)
    subprocess.run(['metal','-isysroot',sdk,'-O1','-fpreserve-invariance','-c',name+'.metal','-o',name+'.air'], check=True)
    subprocess.run(['metallib',name+'.air','-o',name+'.metallib'], check=True)
