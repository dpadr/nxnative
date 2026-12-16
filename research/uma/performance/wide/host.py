from pathlib import Path
import sys
p=Path('dm/gfx/nvn/nvn_mtl.m')
s=p.read_text()
def sub(a,b):
    global s
    assert s.count(a)==1,a
    s=s.replace(a,b)
if 'T349 p9 bind' not in s:
    sub('NSString *altdir; NvShader *alt;', 'uint64_t last349phase; NSString *altdir; NvShader *alt;')
    sub('int verify349=probe349 && strstr(probe349,"/p7/V");','''int wide349=getenv("DM_T349_AUDIT")!=NULL;
    int verify349=wide349 || (probe349 && strstr(probe349,"/p7/V"));''')
    sub('int timed349=(probe349 && strstr(probe349,"/p7/B")) || getenv("DM_T349_PAIR")!=NULL;', '''int timed349=!verify349 && ((probe349 && strstr(probe349,"/p7/B")) || getenv("DM_T349_PAIR")!=NULL);
    int slots349=wide349 ? 256*3*7 : 42;''')
    sub('newBufferWithLength:6*7*128*4','newBufferWithLength:(slots349*128*4)')
    sub('frame349>=2400+reports349*120','frame349>=(wide349 ? 3880 : 2400)+reports349*120')
    sub('for (int x=0;x<42;x++)','for (int x=0;x<slots349;x++)')
    sub('            MLOG("T349 p7 audit', '''            if (wide349 && !total) continue;
            MLOG("T349 p7 audit''')
    sub('        const uint32_t *values349=audit349.contents;', '''        if (wide349) MLOG("T349 p9 snapshot %d",reports349);
        const uint32_t *values349=audit349.contents;''')
    sub('            if (b->kind==NVN_RB_GMEM && atomic_load(&g_cur_frame)>=1560', '''            if (b->kind==NVN_RB_GMEM) {
                uint64_t frame349=atomic_load(&g_cur_frame);
                if (frame349>=1560 && frame349<3840 && frame349%120>=30 && sh->last349phase!=frame349/120) {
                    sh->last349phase=frame349/120;
                    MLOG("T349 p9 bind %llu %s alt=%d",(unsigned long long)frame349,sh->key,sh_alt(sh));
                }
            }
            if (b->kind==NVN_RB_GMEM && atomic_load(&g_cur_frame)>=1560''')
    if '--apply' in sys.argv:p.write_text(s)
