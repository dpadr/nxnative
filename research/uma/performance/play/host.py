from pathlib import Path
import sys
p=Path('dm/gfx/nvn/nvn_mtl.m')
s=p.read_text()
if 'T349 p4 library' in s: sys.exit()
def sub(x,y):
    global s
    assert s.count(x)==1,x
    s=s.replace(x,y)
x='static id<MTLLibrary> lib_from_file(NSString *path, NSError **err) {'
sub(x,x.replace('*path,','*originalPath,')+'''
    NSString *path=originalPath;
    const char *dir349=getenv("DM_T349_LIB");
    if (dir349 && strcmp(dir349,"/Users/d/Games/OOT/0400486024DEC000-work/t349/b2/p4/A") && strcmp(dir349,"/Users/d/Games/OOT/0400486024DEC000-work/t349/b2/p4/B")) MDIE("T349 invalid library");
    if (dir349 && [path hasSuffix:@"_b.metallib"]) {
        NSString *alt=[@(dir349) stringByAppendingPathComponent:path.lastPathComponent];
        if (access(alt.fileSystemRepresentation,R_OK)==0) {
            path=alt;
            MLOG("T349 p4 library %s",path.fileSystemRepresentation);
        }
    }''')
x='    id<MTLBuffer> b = [g_dev newBufferWithLength:DMSH_GMEM_MAP_ENTRIES * DMSH_GMEM_MAP_ENTRY options:MTLResourceStorageModeShared];'
sub(x,'''    const char *dir349=getenv("DM_T349_LIB");
    int pages349=dir349 && dir349[0] && dir349[strlen(dir349)-1]=='B';
    if (pages349 && (!t349_heap || t349_mode!=3 || DMSH_GMEM_MAP_ENTRIES!=8192 || DMSH_GMEM_MAP_ENTRY!=32)) MDIE("T349 p4 layout");
    size_t count349=pages349 ? (t349_end-t349_base)>>14 : 0;
    size_t extra349=pages349 ? 12+4*((count349+1)/2) : 0;
    id<MTLBuffer> b = [g_dev newBufferWithLength:(DMSH_GMEM_MAP_ENTRIES * DMSH_GMEM_MAP_ENTRY + extra349) options:MTLResourceStorageModeShared];
    if (!b) MDIE("T349 p4 allocation");''')
x='    res_add(b); res_commit();\n    if (g_gmem_buf) defer_obj_release(g_gmem_buf);'
sub(x,'''    if (pages349) {
        uint32_t *header=(uint32_t *)(t+8192*32);
        memcpy(header,&t349_base,8);
        header[2]=(uint32_t)count349;
        uint16_t *idx=(uint16_t *)(header+3);
        size_t filled=0;
        for (int k=1;k<n;k++) {
            uint64_t e[3]; memcpy(e,t+k*32,sizeof e);
            if (e[2]!=t349_delta || e[0]<t349_base || e[1]>t349_end || e[1]<=e[0]) continue;
            size_t first=(e[0]-t349_base+16383)>>14, stop=(e[1]-t349_base)>>14;
            for (size_t j=first;j<stop;j++) { idx[j]=(uint16_t)k; ++filled; }
        }
        static int logged349;
        if (filled && !logged349) { MLOG("T349 p4 directory %zu/%zu",filled,count349); logged349=1; }
    }
'''+x)
x='            slots[aid] = b->kind == NVN_RB_GMEM ? raw_map.gpuAddress : gml_take(raw_map);'
sub(x,'''            if (atomic_load(&g_cur_frame)==1850 && b->kind==NVN_RB_GMEM) {
                static unsigned seen349[65536];
                unsigned hash349=(unsigned)strtoul(sh->key,NULL,16)&65535;
                if (!seen349[hash349]++) MLOG("T349 p4 bound %s bytes=%zu",sh->key,(size_t)raw_map.length);
            }
'''+x)
if '--apply' in sys.argv: p.write_text(s)
