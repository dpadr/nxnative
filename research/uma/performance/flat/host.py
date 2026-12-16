from pathlib import Path
import sys
p=Path('dm/gfx/nvn/nvn_mtl.m')
s=p.read_text()
def sub(a,b):
    global s
    assert s.count(a)==1,a
    s=s.replace(a,b)
if 'T349 p7 audit' not in s:
    base='/Users/d/Games/OOT/0400486024DEC000-work/t349/b3/p7/'
    sub('if (dir349 && strcmp(dir349,','if (dir349 && '+''.join('strcmp(dir349,"'+base+c+'") && ' for c in 'AVB')+'strcmp(dir349,')
    sub('    int guarded349=', '''    static id<MTLBuffer> audit349;
    static int reports349;
    int verify349=probe349 && strstr(probe349,"/p7/V");
    int timed349=probe349 && strstr(probe349,"/p7/B");
    if (verify349 && !audit349) {
        audit349=[g_dev newBufferWithLength:6*7*128*4 options:MTLResourceStorageModeShared];
        if (!audit349 || !audit349.gpuAddress) MDIE("T349 p7 counters");
        memset(audit349.contents,0,audit349.length);
        res_add(audit349);
    }
    if (verify349 && reports349<2 && frame349>=2400+reports349*120) {
        reports349++;
        const uint32_t *values349=audit349.contents;
        for (int x=0;x<42;x++) {
            uint64_t total=0;
            for (int y=0;y<128;y++) total+=values349[x*128+y];
            MLOG("T349 p7 audit %d %d %llu",reports349,x,(unsigned long long)total);
        }
    }
    int guarded349=''')
    sub('int sample349=!diag349 ?', 'int sample349=!(diag349 || verify349) ?')
    sub('if (sample349 && !counts349)', 'if (diag349 && sample349 && !counts349)')
    sub('int pages349=dir349 && dir349[0] && dir349[strlen(dir349)-1]==\'B\';',"""int pages349=verify349 || (dir349 && !timed349 && dir349[0] && dir349[strlen(dir349)-1]=='B');""")
    sub('if (pages349 && (!t349_heap','if ((pages349 || timed349) && (!t349_heap')
    sub('size_t extra349=pages349 ?', 'size_t extra349=timed349 ? 64 : verify349 ? 64+4*((count349+1)/2) : pages349 ?')
    sub('uint16_t *idx=(uint16_t *)(header+((diag349 || guarded349) ? 5 : 3));','uint16_t *idx=(uint16_t *)(header+(verify349 ? 16 : ((diag349 || guarded349) ? 5 : 3)));')
    sub('    res_add(b); res_commit();\n    if (g_gmem_buf)', '''    if (verify349 || timed349) {
        if (over || !b.gpuAddress || t349_end-t349_base<32) MDIE("T349 p7 layout");
        uint64_t hdr[8]={t349_delta,t349_base,t349_end-t349_base,b.gpuAddress+8192*32+32,0,0,0,0};
        if (verify349) { hdr[4]=audit349.gpuAddress; hdr[5]=sample349; }
        memcpy(t+8192*32,hdr,sizeof hdr);
    }
    res_add(b); res_commit();
    if (g_gmem_buf)''')
    if '--apply' in sys.argv:p.write_text(s)
