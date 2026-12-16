from pathlib import Path
import sys
p=Path('dm/gfx/nvn/nvn_mtl.m')
s=p.read_text()
def sub(a,b):
    global s
    assert s.count(a)==1,a
    s=s.replace(a,b)
if 'guarded349' not in s:
    sub('if (dir349 && strcmp(dir349,','if (dir349 && strcmp(dir349,"/Users/d/Games/OOT/0400486024DEC000-work/t349/b3/p6/A") && strcmp(dir349,"/Users/d/Games/OOT/0400486024DEC000-work/t349/b3/p6/B") && strcmp(dir349,')
    sub('    int diag349=', '    int guarded349=probe349 && strstr(probe349,"/p6/B");\n    int diag349=')
    sub('(diag349 ? 20 : 12)','((diag349 || guarded349) ? 20 : 12)')
    sub('header+(diag349 ? 5 : 3)','header+((diag349 || guarded349) ? 5 : 3)')
    sub('        header[2]=(uint32_t)count349;', '''        header[2]=(uint32_t)count349;
        if (guarded349) memcpy(header+3,&t349_delta,8);''')
if 'T349 p6 pass=' not in s:
    x='            if (atomic_load(&g_cur_frame)==1850 && b->kind==NVN_RB_GMEM) {'
    sub(x,"""            if (b->kind==NVN_RB_GMEM && atomic_load(&g_cur_frame)>=2100 && atomic_load(&g_cur_frame)<2340) {
                static uint64_t logged349[2];
                int which349=!strcmp(sh->key,"5ad65c0eefd09c7f_b") ? 0 : !strcmp(sh->key,"b1f06157308e3b22_b") ? 1 : -1;
                if (which349>=0 && logged349[which349]!=g_stat_pass) {
                    logged349[which349]=g_stat_pass;
                    MLOG("T349 p6 pass=%llu key=%s",(unsigned long long)g_stat_pass,sh->key);
                }
            }
"""+x)
if '--apply' in sys.argv: p.write_text(s)
