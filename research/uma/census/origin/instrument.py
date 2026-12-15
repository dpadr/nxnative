from pathlib import Path
import sys
root=Path(sys.argv[1])/'dm'
def change(file,edits):
    p=root/file
    t=p.read_text()
    for a,b in edits:
        assert t.count(a)==1,a
        t=t.replace(a,b)
    p.write_text(t)
a='static void guest_file_scan(const char *vec, size_t pg) {'
change('host/hle_svc.c',[(a,r'''
// 8 GiB at 16 KiB. First physical NVN registration per heap page.
static _Atomic unsigned char first_pool[524288];
static _Atomic uint64_t heap_clear;
void t349_register(void *ptr, uint64_t n) {
    uintptr_t lo=(uintptr_t)ptr,base=(uintptr_t)g_heap;
    size_t pg=getpagesize();
    if(!base||pg!=16384||lo<base||!n||lo-base>=g_heap_cap||n>g_heap_cap-(lo-base))return;
    size_t end=(lo-base+n+pg-1)/pg;
    if(end>524288)return;
    for(size_t i=(lo-base)/pg;i<end;){
        char v[1024];size_t k=end-i;if(k>sizeof v)k=sizeof v;
        int err=mincore(g_heap+i*pg,k*pg,v);
        for(size_t j=0;j<k;j++){
            unsigned char old=0;
            atomic_compare_exchange_strong(&first_pool[i+j],&old,err?3:(v[j]&MINCORE_MODIFIED)?2:1);
        }
        i+=k;
    }
}
extern void t349_pools(uintptr_t,size_t,unsigned char *);
'''+a+'''
    static unsigned char prev[524288],pool[524288];
    unsigned counts[4][4]={0},same=0,in=0;
    memset(pool,0,sizeof pool);
    t349_pools((uintptr_t)g_heap,pg,pool);
'''),('            if (!(vec[i] & MINCORE_MODIFIED)) continue;', '''            size_t x=((uintptr_t)(g_as+i*pg)-(uintptr_t)g_heap)/pg;
            int before=x<524288?prev[x]:0;
            if(x<524288)prev[x]=0;
            if (!(vec[i] & MINCORE_MODIFIED)) continue;'''),('            if (!any) zero[r] += pg;', '''            if (!any) {
                zero[r] += pg;
                if(r==R_HEAP && x<524288){
                    counts[pool[x]][atomic_load(&first_pool[x])]++;
                    same+=before;prev[x]=1;in+=!!(vec[i]&MINCORE_INCORE);
                }
            }'''),('    free(buf); clock_gettime(CLOCK_MONOTONIC, &t1);','''    LOG("T349 origin pg=%zu same=%u in=%u host4k=%llu",pg,same,in,(unsigned long long)atomic_load(&heap_clear));
    for(int j=0;j<4;j++)LOG("T349 pool %d %u %u %u %u",j,counts[j][0],counts[j][1],counts[j][2],counts[j][3]);
    free(buf); clock_gettime(CLOCK_MONOTONIC, &t1);'''),('if (any) memset(a, 0, 4096);','if (any) { if((uintptr_t)a-(uintptr_t)g_heap<g_heap_cap)atomic_fetch_add(&heap_clear,1); memset(a, 0, 4096); }')])
a='    uint8_t *share_mem = o->mem;'
change('gfx/nvn/hle_nvn.c',[(a,a+'''
    extern void t349_register(void *, uint64_t);
    if(o->mem && !(o->flags&0x200))t349_register(o->mem,o->size);''')])
a='static void *tex_mtl_resolve(const tex_t *ct, int *in_storage, int retired, id<MTLTexture> __strong *owned) {'
b='static void fbd_pass_begin(MTL4RenderPassDescriptor *d, int main_pass) {'
change('gfx/nvn/nvn_mtl.m',[(a,'''
void t349_pools(uintptr_t base,size_t pg,unsigned char *out) {
    pthread_mutex_lock(&g_mu);
    for(int i=0;i<g_npool;i++){
        pool_ent *p=&g_pools[i];
        if(p->lo<base||p->hi<=p->lo||p->hi-base>pg*524288)continue;
        unsigned char c=!p->res?1:p->n_other?3:2;
        for(size_t j=(p->lo-base)/pg;j<(p->hi-base+pg-1)/pg;j++)if(out[j]<c)out[j]=c;
    }
    pthread_mutex_unlock(&g_mu);
}
static void t349_pair(int kind,unsigned fmt){
    static _Atomic unsigned long long count[3][256];
    if(fmt>=256)return;
    unsigned long long n=atomic_fetch_add(&count[kind][fmt],1)+1;
    if(n<=8||n%100==0)MLOG("T349 pair kind=%d fmt=%u n=%llu frame=%llu",kind,fmt,n,(unsigned long long)atomic_load(&g_cur_frame));
}
'''+a+'''
    if(ct&&ct->d.width==4096&&ct->d.height==4096)t349_pair(0,ct->d.format);'''),(b,b+'''
    id<MTLTexture> dt349=d.depthAttachment.texture,ct349=d.colorAttachments[0].texture;
    if(dt349.width==4096&&dt349.height==4096)t349_pair(1,dt349.pixelFormat);
    if(ct349.width==4096&&ct349.height==4096)t349_pair(2,ct349.pixelFormat);''')])
