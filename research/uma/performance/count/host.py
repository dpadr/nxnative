from pathlib import Path
import sys
p=Path('dm/gfx/nvn/nvn_mtl.m')
s=p.read_text()
def sub(x,y):
    global s
    assert s.count(x)==1,x
    s=s.replace(x,y)
if 'T349 p5 counts' not in s:
    sub('if (dir349 && strcmp(dir349,','if (dir349 && strcmp(dir349,"/Users/d/Games/OOT/0400486024DEC000-work/t349/b2/p5/B") && strcmp(dir349,')
    sub('    if (g_gmem_buf && g_gmem_gen == gen) return g_gmem_buf;', '''    static id<MTLBuffer> counts349;
    static int last349, reported349;
    enum { stride349=45*3*64*4 };
    uint64_t frame349=atomic_load(&g_cur_frame);
    const char *probe349=getenv("DM_T349_LIB");
    int diag349=probe349 && strstr(probe349,"/p5/B");
    int sample349=!diag349 ? 0 : frame349==1850 ? 1 : frame349==1950 ? 2 : frame349==2050 ? 3 : 0;
    if (counts349 && reported349<2 && frame349>=2150+100*reported349) {
        reported349++;
        const uint32_t *ptr349=counts349.contents;
        for (int i=0;i<3*45;i++) {
            uint64_t sums[3]={0};
            for (int j=0;j<3*64;j++) sums[j/64]+=ptr349[i*3*64+j];
            MLOG("T349 p5 counts %d %d %llu %llu %llu",reported349,i,(unsigned long long)sums[0],(unsigned long long)sums[1],(unsigned long long)sums[2]);
        }
    }
    if (g_gmem_buf && g_gmem_gen == gen && last349==sample349) return g_gmem_buf;
    last349=sample349;
    if (sample349 && !counts349) {
        counts349=[g_dev newBufferWithLength:3*stride349 options:MTLResourceStorageModeShared];
        if (!counts349 || !counts349.gpuAddress) MDIE("T349 p5 counters");
        memset(counts349.contents,0,counts349.length);
        res_add(counts349);
    }''')
    sub('pages349 ? 12+4*','pages349 ? (diag349 ? 20 : 12)+4*')
    sub('uint16_t *idx=(uint16_t *)(header+3);','''if (diag349) {
            uint64_t addr349=sample349 ? counts349.gpuAddress+(sample349-1)*stride349 : 0;
            memcpy(header+3,&addr349,8);
        }
        uint16_t *idx=(uint16_t *)(header+(diag349 ? 5 : 3));''')
    if '--apply' in sys.argv: p.write_text(s)
