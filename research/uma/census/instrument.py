"""Add mincore accounting to an extracted diagnostic host, without reading guest data."""
from pathlib import Path
import hashlib
import sys

src=Path(sys.argv[1])/'dm/gfx/nvn/nvn_mtl.m'
if hashlib.sha256(src.read_bytes()).hexdigest()!='b3a3e74b846d6441f65304a9b7b2fd5492be9046015e4240fea897d2cfde17da':
    raise SystemExit('expected unmodified c0c465fae nvn_mtl.m')
s=src.read_text()
def add(anchor,extra):
    global s
    if s.count(anchor)!=1:
        raise ValueError(anchor)
    s=s.replace(anchor,extra+anchor)

add('void mem_census(const char *why) { @autoreleasepool {',r'''
// Same metadata and ordering as census_rvec_sum. Round out before deduplication.
// Sample only VM flags. Preserve failed queries as unknown, not nonresident.
static void t349_pages(const char *label, census_rvec *ranges) {
    const uintptr_t page=getpagesize();
    uintptr_t last=0;
    uint64_t pages=0, in=0, dirty=0, unknown=0;
    char vec[1024];
    if (ranges->n) qsort(ranges->v,ranges->n,sizeof *ranges->v,census_rng_cmp);
    for (size_t i=0; i<ranges->n; ++i) {
        uintptr_t lo=MAX(last,ranges->v[i].lo & ~(page-1));
        uintptr_t hi=(ranges->v[i].hi+page-1) & ~(page-1);
        if (hi<=lo) continue;
        last=hi;
        while (lo<hi) {
            size_t n=MIN((hi-lo)/page,sizeof vec);
            pages+=n;
            if (mincore((void *)lo,n*page,vec)) unknown+=n;
            else for (size_t k=0;k<n;k++) {
                if (vec[k]&MINCORE_INCORE) {
                    in++;
                    if (vec[k]&MINCORE_MODIFIED) dirty++;
                }
            }
            lo+=n*page;
        }
    }
    MLOG("T349 pages %s page=%llu total=%llu incore=%llu modified_incore=%llu unknown=%llu",
        label,(unsigned long long)page,(unsigned long long)pages,(unsigned long long)in,
        (unsigned long long)dirty,(unsigned long long)unknown);
}

''')
add('    census_rvec dh_rng[3]', '    census_rvec t349_compressed={0}, t349_astc5={0};\n')
add('            dh_n[pb]++;', '''            if (pb<2 && ((m->nvn_format>=0x41 && m->nvn_format<=0x50) ||
                          (m->nvn_format>=0x79 && m->nvn_format<=0x94))) {
                census_rvec_add(&t349_compressed,m->mem,m->guest_bytes);
                if (m->nvn_format==0x7b) census_rvec_add(&t349_astc5,m->mem,m->guest_bytes);
            }
''')
add('    uint64_t dh_guest[3]', '''    t349_pages("physical",&dh_phys_rng);
    t349_pages("visible",&dh_rng[1]);
    t349_pages("noaccess",&dh_rng[0]);
    t349_pages("compressed",&t349_compressed);
    t349_pages("astc5",&t349_astc5);
    free(t349_compressed.v);
    free(t349_astc5.v);
''')
src.write_text(s)
