from pathlib import Path
import subprocess,tempfile
s=Path('dm/gfx/nvn/nvn_mtl.m').read_text()
i=s.index('enum { T349_SHIFT')
j=s.index('static struct { uint64_t gen; pc_ent pc; } g_vbp',i)
k=s.index('        t349_pages=(t349_end')
l=s.index('    } else t349_table=NULL;',k)
test=r'''
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <assert.h>
#include <stdio.h>
#define DMSH_GMEM_MAP_ENTRY 32
#define MDIE(x) abort()
static int t349_mode=3;
static uint64_t t349_base=0x7000000000ull,t349_end=0x7180000000ull,t349_delta=0x800000000ull;
'''+s[i:j]+r'''
int main(void) {
    uint64_t a=t349_base,b=a+0x100000000ull;
    uint64_t rows[][4]={{0},{a,a+100,t349_delta},{a+200,a+300,t349_delta},
        {b,b+0x5000,t349_delta},{b+0x8000,b+0x9000,42},{t349_end-8,t349_end,t349_delta}};
    int n=6,over=0;
    uint8_t *t=(void*)rows;
    uint64_t gen=42;
'''+s[k:l]+r'''
    uint64_t gpu,rem;
    assert(!t349_direct(0,a,8,gen,&gpu,NULL)); // collided page, fallback
    assert(!t349_direct(0,a+150,1,gen,&gpu,NULL));
    assert(t349_direct(0,a+200,100,gen,&gpu,NULL));
    assert(!t349_direct(0,a+200,101,gen,&gpu,NULL));
    assert(t349_direct(1,b+3,0x4000,gen,&gpu,&rem));
    assert(rem==0x4ffd && gpu==b+3+t349_delta);
    assert(!t349_direct(1,b,UINT64_MAX,gen,&gpu,NULL));
    assert(!t349_direct(1,b,0,gen,&gpu,NULL));
    assert(!t349_direct(2,b,8,gen+1,&gpu,NULL));
    assert(!t349_direct(2,b+0x8000,1,gen,&gpu,NULL));
    assert(!t349_direct(2,t349_end,1,gen,&gpu,NULL));
    assert(t349_direct(3,t349_end-1,1,gen,&gpu,NULL));
    t349_mode=2; assert(!t349_direct(3,b,1,gen,&gpu,NULL));
    free(t349_page);
}
'''
with tempfile.TemporaryDirectory() as d:
    exe=Path(d)/'test'
    subprocess.run(['xcrun','clang','-std=c11','-Wall','-Werror','-x','c','-','-o',str(exe)],input=test,text=True,check=True)
    subprocess.run([exe],check=True)
    print('T349 B1 directory tests passed')
