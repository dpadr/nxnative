from pathlib import Path
import sys
p=Path("dm/gfx/nvn/nvn_mtl.m")
s=p.read_text()
needle="            (void)t349_direct(3,ptr,1,pool_gen_cur(),&unused,NULL);"
extra="""
            static FILE *trace;
            static uint64_t epoch;
            static unsigned taken;
            uint64_t f349=atomic_load(&g_cur_frame);
            if (f349>=1800 && f349<2100 && t349_table && t349_generation==pool_gen_cur() && taken<131072) {
                if (!taken && getenv("DM_T349_TRACE")) {
                    trace=fopen(getenv("DM_T349_TRACE"),"wbx");
                    if (!trace) MDIE("T349 trace open");
                    epoch=t349_generation;
                    uint64_t header[]={t349_base,t349_end,t349_delta};
                    if (fwrite(header,sizeof header,1,trace)!=1 ||
                        fwrite(t349_table,DMSH_GMEM_MAP_ENTRY,DMSH_GMEM_MAP_ENTRIES,trace)!=DMSH_GMEM_MAP_ENTRIES)
                        MDIE("T349 trace table");
                }
                if (trace && epoch==t349_generation) {
                    if (fwrite(&ptr,sizeof ptr,1,trace)!=1) MDIE("T349 trace pointer");
                    ++taken;
                }
            }
            if (trace && (f349>=2100 || epoch!=t349_generation || taken==131072)) {
                if (fclose(trace)) MDIE("T349 trace close");
                trace=NULL;
                MLOG("T349 captured %u fixed pointers",taken);
            }"""
assert s.count(needle)==1
if extra not in s:
    s=s.replace(needle,needle+extra)
    if '--apply' in sys.argv: p.write_text(s)
