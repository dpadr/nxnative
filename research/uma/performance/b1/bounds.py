"""Exercise the actual B0 branch and range splitting from the patched host in a small C fixture."""
from pathlib import Path
import subprocess,tempfile
s=Path('dm/gfx/nvn/nvn_mtl.m').read_text()
i=s.index('        uint64_t delta;\n        mapped_bytes+=hi-lo;')
j=s.index('        if (lo > end) end = lo;',i)
test=r'''
#include <assert.h>
#include <stdint.h>
#include <string.h>
#define NVN_MEMORY_POOL_FLAGS_PHYSICAL 1
#define NVN_MEMORY_POOL_FLAGS_VIRTUAL 2
#define DMSH_GMEM_MAP_ENTRIES 16
#define DMSH_GMEM_MAP_ENTRY 32
#define pool_materialize(x) ((void)0)
#define res_add(x) ((void)0)
static void check(int t349_mode, int t349_heap, unsigned flags, uint64_t start, uint64_t stop, int flat){
    const uint64_t t349_base=0x7080000000ull,t349_end=t349_base+6354ull*1048576,t349_delta=0x123400000000ull-t349_base;
    struct pool {uint64_t lo,hi,gpu,base; unsigned flags,res;} one={start,stop,0x30000000,start,flags,0},*p=&one;
    uint64_t lo=start,hi=stop,flat_bytes=0,mapped_bytes=0;
    int flat_ranges=0,n=1,over=0,g_pool_res_n=0;
    uint8_t t[16*32]={0};
'''+s[i:j]+r'''
    assert(!over && mapped_bytes==stop-start && flat_ranges==flat && flat_bytes==(flat?stop-start:0));
    assert(g_pool_res_n==!flat && p->res==!flat);
    uint64_t cursor=start;
    for(int k=1;k<n;k++){
        uint64_t e[3]; uint32_t span;
        memcpy(e,t+k*32,24); memcpy(&span,t+k*32+28,4);
        assert(e[0]==cursor && span && e[1]-e[0]==span && (e[0]>>32)==((e[1]-1)>>32));
        assert(e[0]+e[2]==(flat?0x123400000000ull+(cursor-t349_base):p->gpu+(cursor-start)));
        cursor=e[1];
    }
    assert(cursor==stop);
}
int main(void){
    uint64_t a=0x7080000000ull,b=a+6354ull*1048576;
    check(2,1,0,a,b,1); check(2,1,0,b-1,b,1);
    check(2,1,0,a-1,b,0); check(2,1,0,a,b+1,0);
    check(2,1,1,a,b,0); check(2,1,2,a,b,0);
    check(2,0,0,a,b,0); check(1,1,0,a,b,0); check(0,0,0,a,b,0);
    check(2,1,0,a,a+32,1); check(2,1,0,a+128,a+256,1);
}
'''
with tempfile.TemporaryDirectory() as d:
    exe=Path(d)/'test'
    subprocess.run(['xcrun','clang','-std=c11','-Wall','-Werror','-x','c','-','-o',str(exe)],input=test,text=True,check=True)
    subprocess.run([exe],check=True)
    print('T349 passed 11 mapping cases')
