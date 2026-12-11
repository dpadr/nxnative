// mtlshim: a Metal interposer for an unmodified dmhost (T-341). Loaded with DYLD_INSERT_LIBRARIES; see README.md.
// It maps every render pipeline the host creates (Metal 4 compiler, Metal 4 archive, specialization of a base, Metal 3 device) to its recipe: function names, the
// library's tag, the function-constant values set on the MTLFunctionConstantValues, alpha-to-coverage, sample count and colour attachments; and it logs per-draw state in
// a frame window (MTLSHIM_FRAMES=<first>:<count>). Built without ARC: the hooks pass the +1 results of new* methods straight through.
#import <Foundation/Foundation.h>
#import <Metal/Metal.h>
#import <objc/runtime.h>
#import <objc/message.h>
#include <dlfcn.h>
#include <mach-o/dyld.h>
#include <mach-o/loader.h>
#include <mach-o/nlist.h>
#include <os/lock.h>
#include <stdatomic.h>
#include <pthread.h>
#include <mach/mach_time.h>
#include <CommonCrypto/CommonDigest.h>

#if __has_feature(objc_arc)
#error "build mtlshim without ARC (-fno-objc-arc)"
#endif

// ---------------------------------------------------------------------------------------------------------------------------------------------------------- settings
static FILE *g_log, *g_rec, *g_out;
static long g_f0 = -1, g_f1 = -2;               // frame window, inclusive
static const volatile uint64_t *g_frame_p;      // the host's g_cur_frame (decoded from mtl_set_frame)
static uint64_t (*g_frame_fn)(void);            // fallback: dm_nvn_frame_count
static const char *g_frame_src = "none";
static const void *g_key_lib_file, *g_key_lib_tag; // the host's associated-object keys for a library's file name / content tag
static char g_shim_lib_key;                      // the shim's own: the name a library got at load (lib_note)
static double g_tb;                              // mach ticks -> ms
static os_unfair_lock g_lk = OS_UNFAIR_LOCK_INIT;

#define SLOG(...) do { if (g_log) { fprintf(g_log, "mtlshim: " __VA_ARGS__); fputc('\n', g_log); fflush(g_log); } } while (0)

static inline long cur_frame(void) {
    if (g_frame_p) return (long)__atomic_load_n(g_frame_p, __ATOMIC_RELAXED);
    if (g_frame_fn) return (long)g_frame_fn();
    return -1;
}
static inline int in_window(long f) { return f >= g_f0 && f <= g_f1; }

// --------------------------------------------------------------------------------------------------------------------------------------- small pointer -> value map
typedef struct { uintptr_t k; void *v; } pm_ent;
typedef struct { pm_ent *e; size_t cap, n; } pmap;
static size_t pm_h(uintptr_t k, size_t cap) { k ^= k >> 33; k *= 0xff51afd7ed558ccdULL; k ^= k >> 33; return (size_t)k & (cap - 1); }
static void pm_put(pmap *m, uintptr_t k, void *v);
static void pm_grow(pmap *m) {
    pmap o = *m; m->cap = o.cap ? o.cap * 2 : 4096; m->n = 0; m->e = calloc(m->cap, sizeof(pm_ent));
    for (size_t i = 0; i < o.cap; i++) if (o.e[i].k) pm_put(m, o.e[i].k, o.e[i].v);
    free(o.e);
}
static void pm_put(pmap *m, uintptr_t k, void *v) {
    if ((m->n + 1) * 2 > m->cap) pm_grow(m);
    for (size_t i = pm_h(k, m->cap);; i = (i + 1) & (m->cap - 1)) {
        if (m->e[i].k == k) { m->e[i].v = v; return; }
        if (!m->e[i].k) { m->e[i].k = k; m->e[i].v = v; m->n++; return; }
    }
}
static void *pm_get(pmap *m, uintptr_t k) {
    if (!m->cap) return NULL;
    for (size_t i = pm_h(k, m->cap);; i = (i + 1) & (m->cap - 1)) { if (m->e[i].k == k) return m->e[i].v; if (!m->e[i].k) return NULL; }
}
static void pm_del(pmap *m, uintptr_t k) {   // backward-shift delete (linear probing)
    if (!m->cap) return;
    size_t i = pm_h(k, m->cap);
    for (;; i = (i + 1) & (m->cap - 1)) { if (!m->e[i].k) return; if (m->e[i].k == k) break; }
    m->e[i].k = 0; m->n--;
    for (size_t j = (i + 1) & (m->cap - 1); m->e[j].k; j = (j + 1) & (m->cap - 1)) {
        pm_ent x = m->e[j]; m->e[j].k = 0; m->n--; pm_put(m, x.k, x.v);
    }
}

// ------------------------------------------------------------------------------------------------------------------------------------------- function constants
// One table per MTLFunctionConstantValues object: "idx=val" items in set order (a later set of the same index replaces the earlier one).
typedef struct { int n, cap; char **it; char hist[256]; } fcset;   // hist: "idx:old>new;" for every value a later set changed
static pmap g_fc;   // cv -> fcset*, under g_lk
static void fc_free(fcset *s) { if (!s) return; for (int i = 0; i < s->n; i++) free(s->it[i]); free(s->it); free(s); }
static void fc_add(id cv, const char *key, const char *val) {
    char *item; asprintf(&item, "%s=%s", key, val);
    size_t kl = strlen(key) + 1;   // "key=" prefix
    os_unfair_lock_lock(&g_lk);
    fcset *s = pm_get(&g_fc, (uintptr_t)cv);
    if (!s) { s = calloc(1, sizeof *s); pm_put(&g_fc, (uintptr_t)cv, s); }
    for (int i = 0; i < s->n; i++) if (!strncmp(s->it[i], item, kl)) {
        if (strcmp(s->it[i] + kl, val) && strlen(s->hist) < sizeof s->hist - 40) { char h[64]; snprintf(h, sizeof h, "%s:%s>%s;", key, s->it[i] + kl, val); strlcat(s->hist, h, sizeof s->hist); }
        free(s->it[i]); s->it[i] = item; item = NULL; break; }
    if (item) { if (s->n == s->cap) { s->cap = s->cap ? s->cap * 2 : 16; s->it = realloc(s->it, s->cap * sizeof(char *)); } s->it[s->n++] = item; }
    os_unfair_lock_unlock(&g_lk);
}
static int fc_cmp(const void *a, const void *b) {
    const char *x = *(char *const *)a, *y = *(char *const *)b;
    int dx = x[0] >= '0' && x[0] <= '9', dy = y[0] >= '0' && y[0] <= '9';
    if (dx && dy) return atoi(x) - atoi(y);
    return dx != dy ? dy - dx : strcmp(x, y);
}
// "200=0,216=1,...[|idx:old>new;...]" sorted by index (named constants after), or "" when the object has none recorded; *known = 0 when the object was never seen
static char *fc_string(id cv, int *known) {
    *known = 0;
    if (!cv) return strdup("");
    os_unfair_lock_lock(&g_lk);
    fcset *s = pm_get(&g_fc, (uintptr_t)cv);
    char **v = NULL; int n = 0;
    char hist[256] = "";
    if (s) { *known = 1; n = s->n; v = malloc((n ? n : 1) * sizeof(char *)); for (int i = 0; i < n; i++) v[i] = strdup(s->it[i]); strlcpy(hist, s->hist, sizeof hist); }
    os_unfair_lock_unlock(&g_lk);
    qsort(v, n, sizeof(char *), fc_cmp);
    size_t len = 2 + strlen(hist); for (int i = 0; i < n; i++) len += strlen(v[i]) + 1;
    char *o = calloc(1, len);
    for (int i = 0; i < n; i++) { if (i) strcat(o, ","); strcat(o, v[i]); free(v[i]); }
    if (hist[0]) { strcat(o, "|"); strcat(o, hist); }   // values a later set changed (the host's fn_off variants copy the base values, then turn offs on)
    free(v); return o;
}
static void fc_fmt(char *b, size_t bl, const void *p, MTLDataType t) {
    switch (t) {
        case MTLDataTypeBool: snprintf(b, bl, "%d", *(const uint8_t *)p ? 1 : 0); break;
        case MTLDataTypeInt: snprintf(b, bl, "%d", *(const int32_t *)p); break;
        case MTLDataTypeUInt: { uint32_t u = *(const uint32_t *)p; if (u >= 0x10000) snprintf(b, bl, "x%x", u); else snprintf(b, bl, "%u", u); } break;
        case MTLDataTypeFloat: snprintf(b, bl, "%gf", *(const float *)p); break;
        case MTLDataTypeShort: snprintf(b, bl, "%d", *(const int16_t *)p); break;
        case MTLDataTypeUShort: snprintf(b, bl, "%u", *(const uint16_t *)p); break;
        case MTLDataTypeChar: snprintf(b, bl, "%d", *(const int8_t *)p); break;
        case MTLDataTypeUChar: snprintf(b, bl, "%u", *(const uint8_t *)p); break;
        default: snprintf(b, bl, "t%lu", (unsigned long)t); break;
    }
}
static size_t fc_size(MTLDataType t) {
    switch (t) { case MTLDataTypeBool: case MTLDataTypeChar: case MTLDataTypeUChar: return 1; case MTLDataTypeShort: case MTLDataTypeUShort: return 2;
                 case MTLDataTypeInt: case MTLDataTypeUInt: case MTLDataTypeFloat: return 4; default: return 0; }
}

// --------------------------------------------------------------------------------------------------------------------------------------------------- recipes
typedef struct recipe {
    int id, base; char api[16];
    char *label, *vs, *vlib, *vfc, *fs, *flib, *ffc, *colors, *path;
    int a2c, samples, vfc_known, ffc_known;
} recipe;
static pmap g_pso;    // pipeline -> recipe*
static pmap g_dss;    // depth-stencil state -> char* "cmp:write:stencil"
static pmap g_fn3;    // MTLFunction (Metal 3, made with constants) -> recipe* holding just name/lib/fc in vs fields
static _Atomic int g_rid;
static _Atomic long g_n_created, g_n_cv_unknown;

static const char *S(const char *s) { return s && *s ? s : "-"; }
static char *lib_name(id lib) {
    if (!lib) return strdup("-");
    id n = nil;
    if (g_key_lib_file) n = objc_getAssociatedObject(lib, g_key_lib_file);   // the host's file name (set after the load returned)
    if (!n) n = objc_getAssociatedObject(lib, &g_shim_lib_key);              // a URL's file name, or the content digest (= the host's g_lib_tag)
    if (!n && g_key_lib_tag) n = objc_getAssociatedObject(lib, g_key_lib_tag);
    if (!n && [lib respondsToSelector:@selector(label)]) n = [lib label];
    if ([n isKindOfClass:NSString.class] && [n length]) return strdup([n UTF8String]);
    char *s; asprintf(&s, "lib%p", lib); return s;
}
static const char *blend_name(long b) { return b == 0 ? "off" : b == 1 ? "on" : b == 2 ? "unspec" : "?"; }
// Function-constant path the host's builder took (nvn_mtl.m @4558d6a9): fn_load's base sets 218=NO, 219=NO (:10858-10859) -> "direct"; pre_fn (the pair archive's
// specialization) sets 216=YES, 218=NO, 219=YES in a new values object (:16963-16967) -> "pre_fn"; fn_off copies fn_load's values and turns 216/218/219 on (:10919-10931), which
// shows as a changed value in the history -> "fn_off". No 216/218/219 at all -> "nofc"; values object never seen -> "unknown"
static const char *fc_val(const char *fc, const char *idx, char *b, size_t bl) {
    size_t l = strlen(idx); b[0] = 0;
    for (const char *p = fc; p && *p;) {
        if (!strncmp(p, idx, l) && p[l] == '=') { const char *e = strchr(p, ','); size_t n = e ? (size_t)(e - p - l - 1) : strlen(p + l + 1); if (n >= bl) n = bl - 1; memcpy(b, p + l + 1, n); b[n] = 0; return b; }
        if (*p == '|') break;
        p = strchr(p, ','); if (p) p++;
    }
    return NULL;
}
static char *infer_path(const char *ffc, int known) {
    if (!known) return strdup("unknown");
    char a[16], b[16], c[16];
    const char *v219 = fc_val(ffc, "219", a, sizeof a), *v216 = fc_val(ffc, "216", b, sizeof b), *v218 = fc_val(ffc, "218", c, sizeof c);
    if (!v219 && !v216 && !v218) return strdup("nofc");
    const char *h = strchr(ffc, '|');   // a changed value: a copy of fn_load's base with offs turned on (fn_off)
    if (h && (strstr(h, "216:") || strstr(h, "218:") || strstr(h, "219:"))) return strdup("fn_off");
    if (v219 && !strcmp(v219, "0")) return strdup((v218 && !strcmp(v218, "1")) || (v216 && !strcmp(v216, "1")) ? "fn_off" : "direct");
    if (v219 && !strcmp(v219, "1") && (!v218 || !strcmp(v218, "0"))) return strdup("pre_fn");
    return strdup("other");
}
// A Metal 4 function descriptor -> name, library, constants
static void fd4(id fd, char **name, char **lib, char **fc, int *known) {
    *known = 0; *fc = strdup(""); *name = NULL; *lib = NULL;
    if (!fd) { *name = strdup("-"); *lib = strdup("-"); return; }
    if ([fd respondsToSelector:@selector(constantValues)] && [fd respondsToSelector:@selector(functionDescriptor)]) {
        id cv = [fd constantValues]; free(*fc); *fc = fc_string(cv, known);
        if (cv && !*known) atomic_fetch_add(&g_n_cv_unknown, 1);
        if (!cv) *known = 1;
        fd = [fd functionDescriptor];
    } else *known = 1;   // a plain library function descriptor: no constants set
    if ([fd respondsToSelector:@selector(name)] && [fd respondsToSelector:@selector(library)]) {
        NSString *n = [fd name]; *name = strdup(n ? n.UTF8String : "-"); *lib = lib_name([fd library]);
    } else { *name = strdup(object_getClassName(fd)); *lib = strdup("-"); }
}
static void fn3(id f, char **name, char **lib, char **fc, int *known) {
    *known = 0;
    os_unfair_lock_lock(&g_lk); recipe *r = f ? pm_get(&g_fn3, (uintptr_t)f) : NULL; os_unfair_lock_unlock(&g_lk);
    if (r) { *name = strdup(r->vs); *lib = strdup(r->vlib); *fc = strdup(r->vfc); *known = 1; return; }
    *name = strdup(f ? [[f name] UTF8String] : "-"); *lib = strdup("-"); *fc = strdup("");
    if (f && ![[f functionConstantsDictionary] count]) *known = 1;
}
static char *colors4(id cas) {
    NSMutableString *s = [NSMutableString string];
    for (NSUInteger i = 0; i < 8; i++) {
        id ca = [cas objectAtIndexedSubscript:i]; if (!ca) continue;
        MTLPixelFormat pf = [ca pixelFormat]; if (pf == MTLPixelFormatInvalid) continue;
        long bs = [ca respondsToSelector:@selector(blendingState)] ? (long)[ca blendingState] : ([ca respondsToSelector:@selector(isBlendingEnabled)] ? (long)[ca isBlendingEnabled] : -1);
        [s appendFormat:@"%s%lu:pf%lu:%s:m%lx", s.length ? ";" : "", (unsigned long)i, (unsigned long)pf, blend_name(bs), (unsigned long)[(MTLRenderPipelineColorAttachmentDescriptor *)ca writeMask]];
        if (bs == 1) [s appendFormat:@":%lu.%lu.%lu/%lu.%lu.%lu", (unsigned long)[ca sourceRGBBlendFactor], (unsigned long)[ca destinationRGBBlendFactor], (unsigned long)[ca rgbBlendOperation],
                      (unsigned long)[ca sourceAlphaBlendFactor], (unsigned long)[ca destinationAlphaBlendFactor], (unsigned long)[ca alphaBlendOperation]];
    }
    return strdup(s.length ? s.UTF8String : "-");
}
static void rec_write(recipe *r, int ok, double ms) {
    if (!g_rec) return;
    os_unfair_lock_lock(&g_lk);
    fprintf(g_rec, "%d\t%s\t%d\t%.3f\t%d\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%d\t%d\t%s\n", r->id, r->api, ok, ms, r->base, S(r->label), S(r->vs), S(r->vlib), S(r->vfc),
            S(r->fs), S(r->flib), S(r->ffc), S(r->path), r->a2c, r->samples, S(r->colors));
    fflush(g_rec);
    os_unfair_lock_unlock(&g_lk);
}
// Recipe of a Metal 4 pipeline descriptor (render or mesh); base: the pipeline a specialization starts from
static recipe *recipe4(id d, const char *api, id base) {
    recipe *r = calloc(1, sizeof *r); r->id = atomic_fetch_add(&g_rid, 1) + 1; strlcpy(r->api, api, sizeof r->api);
    recipe *b = NULL;
    if (base) { os_unfair_lock_lock(&g_lk); b = pm_get(&g_pso, (uintptr_t)base); os_unfair_lock_unlock(&g_lk); }
    r->base = b ? b->id : base ? -1 : 0;
    NSString *l = [d respondsToSelector:@selector(label)] ? [d label] : nil; r->label = strdup(l ? l.UTF8String : "-");
    id vfd = nil, ffd = nil;
    if ([d respondsToSelector:@selector(meshFunctionDescriptor)]) vfd = [d meshFunctionDescriptor];
    else if ([d respondsToSelector:@selector(vertexFunctionDescriptor)]) vfd = [d vertexFunctionDescriptor];
    if ([d respondsToSelector:@selector(fragmentFunctionDescriptor)]) ffd = [d fragmentFunctionDescriptor];
    fd4(vfd, &r->vs, &r->vlib, &r->vfc, &r->vfc_known);
    fd4(ffd, &r->fs, &r->flib, &r->ffc, &r->ffc_known);
    if (b && (!vfd || !strcmp(r->vs, "-"))) { free(r->vs); free(r->vlib); free(r->vfc); r->vs = strdup(b->vs); r->vlib = strdup(b->vlib); r->vfc = strdup(b->vfc); r->vfc_known = b->vfc_known; }
    if (b && (!ffd || !strcmp(r->fs, "-"))) { free(r->fs); free(r->flib); free(r->ffc); r->fs = strdup(b->fs); r->flib = strdup(b->flib); r->ffc = strdup(b->ffc); r->ffc_known = b->ffc_known; }
    r->a2c = [d respondsToSelector:@selector(alphaToCoverageState)] ? (int)[d alphaToCoverageState] : -1;
    r->samples = [d respondsToSelector:@selector(rasterSampleCount)] ? (int)[d rasterSampleCount] : -1;
    r->colors = [d respondsToSelector:@selector(colorAttachments)] ? colors4([d colorAttachments]) : strdup("-");
    r->path = infer_path(r->ffc, r->ffc_known);
    return r;
}
static recipe *recipe3(id d, const char *api) {
    recipe *r = calloc(1, sizeof *r); r->id = atomic_fetch_add(&g_rid, 1) + 1; strlcpy(r->api, api, sizeof r->api);
    NSString *l = [d label]; r->label = strdup(l ? l.UTF8String : "-");
    id vf = [d respondsToSelector:@selector(meshFunction)] ? [d meshFunction] : [d respondsToSelector:@selector(vertexFunction)] ? [d vertexFunction] : nil;
    fn3(vf, &r->vs, &r->vlib, &r->vfc, &r->vfc_known);
    fn3([d fragmentFunction], &r->fs, &r->flib, &r->ffc, &r->ffc_known);
    r->a2c = [d respondsToSelector:@selector(isAlphaToCoverageEnabled)] ? (int)[d isAlphaToCoverageEnabled] : -1;
    r->samples = [d respondsToSelector:@selector(rasterSampleCount)] ? (int)[d rasterSampleCount] : -1;
    r->colors = colors4([d colorAttachments]);
    r->path = infer_path(r->ffc, r->ffc_known);
    return r;
}
static void recipe_free(recipe *r) {
    if (!r) return;
    free(r->label); free(r->vs); free(r->vlib); free(r->vfc); free(r->fs); free(r->flib); free(r->ffc); free(r->colors); free(r->path); free(r);
}
static id note_pso(id ps, recipe *r, uint64_t t0) {
    double ms = (mach_absolute_time() - t0) * g_tb;
    atomic_fetch_add(&g_n_created, 1);
    rec_write(r, ps != nil, ms);
    if (!ps) { recipe_free(r); return ps; }
    os_unfair_lock_lock(&g_lk); pm_put(&g_pso, (uintptr_t)ps, r); os_unfair_lock_unlock(&g_lk);   // an old recipe at a reused address leaks (kept: a draw may still be reading it)
    return ps;
}

// ----------------------------------------------------------------------------------------------------------------------------------------------------- hooking
static __thread int t_in_create, t_in_draw;
static pmap g_hooked;   // (class ^ group) -> 1
enum { G_DEV = 1, G_CV, G_COMP, G_ARCH, G_CB4, G_Q3, G_CB3, G_ENC, G_LIB };
static int claim(Class c, int g) {
    uintptr_t k = ((uintptr_t)c) ^ ((uintptr_t)g << 56);
    os_unfair_lock_lock(&g_lk); int had = pm_get(&g_hooked, k) != NULL; if (!had) pm_put(&g_hooked, k, (void *)1); os_unfair_lock_unlock(&g_lk);
    return !had;
}
typedef id (*mk_fn)(IMP orig, SEL sel);
static int hook(Class c, SEL s, mk_fn mk) {
    Method m = class_getInstanceMethod(c, s);
    if (!m) return 0;
    IMP orig = method_getImplementation(m);
    IMP n = imp_implementationWithBlock(mk(orig, s));
    if (!class_addMethod(c, s, n, method_getTypeEncoding(m))) method_setImplementation(m, n);
    return 1;
}
static void hook_class(Class c, int g);
static id hooked_result(id o, int g) { if (o) hook_class(object_getClass(o), g); return o; }

// ---- function constants (MTLFunctionConstantValues)
static id mk_cv_set_idx(IMP o, SEL s) { return [^(id self, const void *v, MTLDataType t, NSUInteger i) {
    char k[24], b[48]; snprintf(k, sizeof k, "%lu", (unsigned long)i); fc_fmt(b, sizeof b, v, t); fc_add(self, k, b);
    ((void (*)(id, SEL, const void *, MTLDataType, NSUInteger))o)(self, s, v, t, i); } copy]; }
static id mk_cv_set_name(IMP o, SEL s) { return [^(id self, const void *v, MTLDataType t, NSString *n) {
    char b[48]; fc_fmt(b, sizeof b, v, t); fc_add(self, n ? n.UTF8String : "?", b);
    ((void (*)(id, SEL, const void *, MTLDataType, NSString *))o)(self, s, v, t, n); } copy]; }
static id mk_cv_set_range(IMP o, SEL s) { return [^(id self, const void *v, MTLDataType t, NSRange r) {
    size_t sz = fc_size(t);
    for (NSUInteger i = 0; i < r.length; i++) { char k[24], b[48]; snprintf(k, sizeof k, "%lu", (unsigned long)(r.location + i));
        if (sz) fc_fmt(b, sizeof b, (const uint8_t *)v + i * sz, t); else snprintf(b, sizeof b, "t%lu", (unsigned long)t); fc_add(self, k, b); }
    ((void (*)(id, SEL, const void *, MTLDataType, NSRange))o)(self, s, v, t, r); } copy]; }
static id mk_cv_copy(IMP o, SEL s) { return [^id(id self, NSZone *z) {
    id c = ((id (*)(id, SEL, NSZone *))o)(self, s, z);
    if (c && c != self) {
        os_unfair_lock_lock(&g_lk);
        fcset *src = pm_get(&g_fc, (uintptr_t)self), *old = pm_get(&g_fc, (uintptr_t)c);
        if (old) { pm_del(&g_fc, (uintptr_t)c); fc_free(old); }
        if (src) { fcset *d = calloc(1, sizeof *d); d->n = d->cap = src->n; d->it = malloc((src->n ? src->n : 1) * sizeof(char *));
                   for (int i = 0; i < src->n; i++) d->it[i] = strdup(src->it[i]); memcpy(d->hist, src->hist, sizeof d->hist); pm_put(&g_fc, (uintptr_t)c, d); }
        os_unfair_lock_unlock(&g_lk);
    }
    return c; } copy]; }
static id mk_cv_dealloc(IMP o, SEL s) { return [^(id self) {
    os_unfair_lock_lock(&g_lk); fcset *x = pm_get(&g_fc, (uintptr_t)self); if (x) pm_del(&g_fc, (uintptr_t)self); os_unfair_lock_unlock(&g_lk); fc_free(x);
    ((void (*)(id, SEL))o)(self, s); } copy]; }

// ---- Metal 4 compiler and archive
#define CREATE_BEGIN(api, d, base) uint64_t t0 = mach_absolute_time(); int top = !t_in_create++; recipe *r = top ? recipe4(d, api, base) : NULL;
#define CREATE_END(ps) t_in_create--; return top ? note_pso(ps, r, t0) : ps;
static id mk_c4_render(IMP o, SEL s) { return [^id(id self, id d, id opt, NSError **e) {
    CREATE_BEGIN("mtl4c", d, nil) id ps = ((id (*)(id, SEL, id, id, NSError **))o)(self, s, d, opt, e); CREATE_END(ps) } copy]; }
static id mk_c4_render_dyn(IMP o, SEL s) { return [^id(id self, id d, id dyn, id opt, NSError **e) {
    CREATE_BEGIN("mtl4c-dyn", d, nil) id ps = ((id (*)(id, SEL, id, id, id, NSError **))o)(self, s, d, dyn, opt, e); CREATE_END(ps) } copy]; }
static id mk_c4_spec(IMP o, SEL s) { return [^id(id self, id d, id base, NSError **e) {
    CREATE_BEGIN("mtl4c-spec", d, base) id ps = ((id (*)(id, SEL, id, id, NSError **))o)(self, s, d, base, e); CREATE_END(ps) } copy]; }
static id mk_c4_render_async(IMP o, SEL s) { return [^id(id self, id d, id opt, MTLNewRenderPipelineStateCompletionHandler h) {
    uint64_t t0 = mach_absolute_time(); recipe *r = recipe4(d, "mtl4c-async", nil);
    MTLNewRenderPipelineStateCompletionHandler w = ^(id<MTLRenderPipelineState> ps, NSError *err) { note_pso(ps, r, t0); if (h) h(ps, err); };
    return ((id (*)(id, SEL, id, id, id))o)(self, s, d, opt, w); } copy]; }
static id mk_c4_spec_async(IMP o, SEL s) { return [^id(id self, id d, id base, MTLNewRenderPipelineStateCompletionHandler h) {
    uint64_t t0 = mach_absolute_time(); recipe *r = recipe4(d, "mtl4c-spec-async", base);
    MTLNewRenderPipelineStateCompletionHandler w = ^(id<MTLRenderPipelineState> ps, NSError *err) { note_pso(ps, r, t0); if (h) h(ps, err); };
    return ((id (*)(id, SEL, id, id, id))o)(self, s, d, base, w); } copy]; }
static id mk_a4_render(IMP o, SEL s) { return [^id(id self, id d, NSError **e) {
    CREATE_BEGIN("mtl4arch", d, nil) id ps = ((id (*)(id, SEL, id, NSError **))o)(self, s, d, e); CREATE_END(ps) } copy]; }

// ---- device
static id mk_dev_ret(IMP o, SEL s, int g) {   // new* with one object argument and an error pointer, result class hooked into group g
    return [^id(id self, id a, NSError **e) { return hooked_result(((id (*)(id, SEL, id, NSError **))o)(self, s, a, e), g); } copy]; }
static id mk_dev_compiler(IMP o, SEL s) { return mk_dev_ret(o, s, G_COMP); }
static id mk_dev_archive(IMP o, SEL s) { return mk_dev_ret(o, s, G_ARCH); }
// Libraries are named at load, from what the call itself gives, so a name never depends on the host's private symbols: a URL's file name; for data or source, the content digest
// the host's own g_lib_tag holds (lib_tag_bytes / lib_digest, nvn_mtl.m @4558d6a9: first 16 bytes of SHA-256, lower-case hex). dmhost loads its b-<chain>.img slices with
// newLibraryWithData (lib_from_slice / lib_from_map) and sets the file name (g_lib_file) only after the call returns, so for its libraries this gives the digest, which the host's
// pipeline index and the image's slot table key by too; the file name comes from the host key when main_sym finds it.
static _Atomic int g_n_lib_named;
static void lib_note(id lib, NSString *name, const char *how) {
    if (!lib || !name.length) return;
    objc_setAssociatedObject(lib, &g_shim_lib_key, name, OBJC_ASSOCIATION_COPY_NONATOMIC);
    if (atomic_fetch_add(&g_n_lib_named, 1) < 8) SLOG("library %p named at load: %s (%s)", lib, name.UTF8String, how);
}
static NSString *digest_hex(const uint8_t h[CC_SHA256_DIGEST_LENGTH]) {
    char hex[33]; for (int i = 0; i < 16; i++) snprintf(hex + 2 * i, 3, "%02x", h[i]);
    return @(hex);
}
static NSString *data_digest(id data) {   // dispatch_data_t (the host's) or NSData
    __block CC_SHA256_CTX c; CC_SHA256_Init(&c); uint8_t h[CC_SHA256_DIGEST_LENGTH];
    if ([data isKindOfClass:NSData.class]) CC_SHA256_Update(&c, [data bytes], (CC_LONG)[data length]);
    else dispatch_data_apply((dispatch_data_t)data, ^bool(dispatch_data_t r, size_t off, const void *p, size_t n) { CC_SHA256_Update(&c, p, (CC_LONG)n); return true; });
    CC_SHA256_Final(h, &c); return digest_hex(h);
}
static id mk_dev_lib_err(IMP o, SEL s) {   // newLibraryWithData:error: / newLibraryWithURL:error:
    int url = !strcmp(sel_getName(s), "newLibraryWithURL:error:");
    return [^id(id self, id a, NSError **e) {
        id lib = hooked_result(((id (*)(id, SEL, id, NSError **))o)(self, s, a, e), G_LIB);
        if (lib && a) lib_note(lib, url ? [(NSURL *)a lastPathComponent] : data_digest(a), url ? "url" : "data digest");
        return lib; } copy]; }
static id mk_dev_lib_src(IMP o, SEL s) { return [^id(id self, id src, id opt, NSError **e) {
    id lib = hooked_result(((id (*)(id, SEL, id, id, NSError **))o)(self, s, src, opt, e), G_LIB);
    if (lib && src) { const char *u = [(NSString *)src UTF8String]; uint8_t h[CC_SHA256_DIGEST_LENGTH]; CC_SHA256(u, (CC_LONG)strlen(u), h); lib_note(lib, digest_hex(h), "source digest"); }
    return lib; } copy]; }
static id mk_dev_cb4(IMP o, SEL s) { return [^id(id self) { return hooked_result(((id (*)(id, SEL))o)(self, s), G_CB4); } copy]; }
static id mk_dev_q3(IMP o, SEL s) { return [^id(id self) { return hooked_result(((id (*)(id, SEL))o)(self, s), G_Q3); } copy]; }
static id mk_dev_q3_arg(IMP o, SEL s) { return [^id(id self, uintptr_t a) { return hooked_result(((id (*)(id, SEL, uintptr_t))o)(self, s, a), G_Q3); } copy]; }
static id mk_dev_dss(IMP o, SEL s) { return [^id(id self, MTLDepthStencilDescriptor *d) {
    id ds = ((id (*)(id, SEL, id))o)(self, s, d);
    if (ds && d) {
        MTLStencilDescriptor *fs = [d frontFaceStencil], *bs = [d backFaceStencil];   // stencil: front/back compare function and write mask, "-" when unset
        char f[32] = "-", b[32] = "-", *v;
        if (fs) snprintf(f, sizeof f, "%lu/x%x", (unsigned long)fs.stencilCompareFunction, fs.writeMask);
        if (bs) snprintf(b, sizeof b, "%lu/x%x", (unsigned long)bs.stencilCompareFunction, bs.writeMask);
        asprintf(&v, "%lu:%d:%s:%s", (unsigned long)[d depthCompareFunction], (int)[d isDepthWriteEnabled], f, b);
        os_unfair_lock_lock(&g_lk); pm_put(&g_dss, (uintptr_t)ds, v); os_unfair_lock_unlock(&g_lk);   // a reused address's old string leaks (small)
    }
    return ds; } copy]; }
static id mk_dev3_render(IMP o, SEL s) { return [^id(id self, id d, NSError **e) {
    uint64_t t0 = mach_absolute_time(); int top = !t_in_create++; recipe *r = top ? recipe3(d, "mtl3") : NULL;
    id ps = ((id (*)(id, SEL, id, NSError **))o)(self, s, d, e); CREATE_END(ps) } copy]; }
static id mk_dev3_render_opt(IMP o, SEL s) { return [^id(id self, id d, MTLPipelineOption opt, id *refl, NSError **e) {
    uint64_t t0 = mach_absolute_time(); int top = !t_in_create++; recipe *r = top ? recipe3(d, "mtl3") : NULL;
    id ps = ((id (*)(id, SEL, id, MTLPipelineOption, id *, NSError **))o)(self, s, d, opt, refl, e); CREATE_END(ps) } copy]; }
// MTLLibrary newFunctionWithName:constantValues:error: (Metal 3 pipelines take functions, not descriptors)
static id mk_lib_fn_cv(IMP o, SEL s) { return [^id(id self, NSString *n, id cv, NSError **e) {
    id f = ((id (*)(id, SEL, id, id, NSError **))o)(self, s, n, cv, e);
    if (f) { recipe *r = calloc(1, sizeof *r); r->vs = strdup(n ? n.UTF8String : "-"); r->vlib = lib_name(self); int k; r->vfc = fc_string(cv, &k);
             os_unfair_lock_lock(&g_lk); recipe *old = pm_get(&g_fn3, (uintptr_t)f); pm_put(&g_fn3, (uintptr_t)f, r); os_unfair_lock_unlock(&g_lk); (void)old; }
    return f; } copy]; }

// ---- command buffers and queues
static id mk_cb_enc(IMP o, SEL s) { return [^id(id self, id d) { return hooked_result(((id (*)(id, SEL, id))o)(self, s, d), G_ENC); } copy]; }
static id mk_cb_enc_opt(IMP o, SEL s) { return [^id(id self, id d, uintptr_t opt) { return hooked_result(((id (*)(id, SEL, id, uintptr_t))o)(self, s, d, opt), G_ENC); } copy]; }
static id mk_q3_cb(IMP o, SEL s) { return [^id(id self) { return hooked_result(((id (*)(id, SEL))o)(self, s), G_CB3); } copy]; }
static id mk_q3_cb_d(IMP o, SEL s) { return [^id(id self, id d) { return hooked_result(((id (*)(id, SEL, id))o)(self, s, d), G_CB3); } copy]; }

// ---- render encoders: bound state per encoder (thread-local; an encoder is encoded from one thread at a time) and the window's rows
#define TSLOTS 4
typedef struct { void *enc, *pso, *dss; int ndraw, seq; char *rows; size_t len, cap; } tslot;
static __thread tslot t_sl[TSLOTS];
static __thread int t_next;
static _Atomic int g_encseq;
static char *g_buf; static size_t g_blen, g_bcap;   // finished rows, under g_lk
static _Atomic long g_wdraws, g_wnorec, g_wnofc, g_wnodss;
static _Atomic int g_flushed;
static tslot *slot(id enc, int make) {
    for (int i = 0; i < TSLOTS; i++) if (t_sl[i].enc == (void *)enc) return &t_sl[i];
    if (!make) return NULL;
    tslot *s = &t_sl[t_next++ % TSLOTS];
    free(s->rows); memset(s, 0, sizeof *s); s->enc = (void *)enc; s->seq = -1;
    return s;
}
static void buf_add(const char *p, size_t n) {
    if (g_blen + n + 1 > g_bcap) { g_bcap = (g_blen + n + 1) * 2; g_buf = realloc(g_buf, g_bcap); }
    memcpy(g_buf + g_blen, p, n); g_blen += n; g_buf[g_blen] = 0;
}
static void flush_out(const char *why) {
    if (!g_out) return;
    os_unfair_lock_lock(&g_lk);
    if (g_blen) { fwrite(g_buf, 1, g_blen, g_out); g_blen = 0; }
    fflush(g_out);
    os_unfair_lock_unlock(&g_lk);
    SLOG("draws flushed (%s): window %ld-%ld, %ld draws, %ld with no recipe, %ld whose fragment constants were never seen, %ld with no depth-stencil record; pipelines recorded %ld, values objects unknown %ld",
         why, g_f0, g_f1, (long)g_wdraws, (long)g_wnorec, (long)g_wnofc, (long)g_wnodss, (long)g_n_created, (long)g_n_cv_unknown);
}
static void enc_finish(id enc) {   // endEncoding: the rows get the encoder's label (the host labels a pass just before it ends it)
    tslot *s = slot(enc, 0);
    if (!s) return;
    if (s->len) {
        NSString *l = [enc label]; const char *lb = l.length ? l.UTF8String : "-";
        size_t ll = strlen(lb);
        os_unfair_lock_lock(&g_lk);
        for (char *p = s->rows, *e; p && *p; p = e + 1) { e = strchr(p, '\n'); if (!e) break;
            char *tab = strchr(p, '\t'); tab = tab ? strchr(tab + 1, '\t') : NULL;   // after frame and encoder seq
            if (!tab || tab > e) continue;
            buf_add(p, (size_t)(tab - p) + 1); buf_add(lb, ll); buf_add(tab, (size_t)(e - tab) + 1); }
        os_unfair_lock_unlock(&g_lk);
    }
    free(s->rows); memset(s, 0, sizeof *s);
}
static void draw_row(id enc, const char *kind, unsigned long prim, unsigned long count, unsigned long inst) {
    long f = cur_frame();
    if (!in_window(f)) {
        if (f > g_f1 && g_f1 >= 0 && (!g_flushed || g_blen)) { int first = !atomic_exchange(&g_flushed, 1); flush_out(first ? "window end" : "late encoder"); }
        return;
    }
    tslot *s = slot(enc, 1);
    if (s->seq < 0) s->seq = atomic_fetch_add(&g_encseq, 1);
    int di = s->ndraw++;
    os_unfair_lock_lock(&g_lk);
    recipe *r = s->pso ? pm_get(&g_pso, (uintptr_t)s->pso) : NULL;
    const char *ds = s->dss ? pm_get(&g_dss, (uintptr_t)s->dss) : NULL;
    char *row = NULL;
    int n = asprintf(&row, "%ld\t%d\t%d\t%s\t%lu\t%lu\t%lu\t%d\t%s\t%d\t%s\t%s\t%s\t%s\t%s\t%s\t%s\t%d\t%d\t%s\t%s\n", f, s->seq, di, kind, prim, count, inst,
                     r ? r->id : 0, r ? r->api : "-", r ? r->base : 0, r ? S(r->vs) : "-", r ? S(r->vlib) : "-", r ? S(r->vfc) : "-",
                     r ? S(r->fs) : "-", r ? S(r->flib) : "-", r ? S(r->ffc) : "-", r ? S(r->path) : "norecipe", r ? r->a2c : -9, r ? r->samples : -9,
                     r ? S(r->colors) : "-", ds ? ds : (s->dss ? "unknown" : "none"));
    int nofc = r && !r->ffc_known;
    os_unfair_lock_unlock(&g_lk);
    atomic_fetch_add(&g_wdraws, 1); if (!r) atomic_fetch_add(&g_wnorec, 1); if (nofc) atomic_fetch_add(&g_wnofc, 1); if (s->dss && !ds) atomic_fetch_add(&g_wnodss, 1);
    if (n > 0) { if (s->len + n + 1 > s->cap) { s->cap = (s->len + n + 1) * 2; s->rows = realloc(s->rows, s->cap); } memcpy(s->rows + s->len, row, n); s->len += n; s->rows[s->len] = 0; }
    free(row);
}
#define DRAW(kind, prim, count, inst) do { if (!t_in_draw++ && g_out) draw_row(self, kind, (unsigned long)(prim), (unsigned long)(count), (unsigned long)(inst)); t_in_draw--; } while (0)
static id mk_e_pso(IMP o, SEL s) { return [^(id self, id p) { if (g_out) { tslot *t = slot(self, 1); t->pso = (void *)p; } ((void (*)(id, SEL, id))o)(self, s, p); } copy]; }
static id mk_e_dss(IMP o, SEL s) { return [^(id self, id p) { if (g_out) { tslot *t = slot(self, 1); t->dss = (void *)p; } ((void (*)(id, SEL, id))o)(self, s, p); } copy]; }
static id mk_e_end(IMP o, SEL s) { return [^(id self) { if (g_out) enc_finish(self); ((void (*)(id, SEL))o)(self, s); } copy]; }
// drawPrimitives:vertexStart:vertexCount:[instanceCount:[baseInstance:]] (same selectors in Metal 3 and 4)
static id mk_d_v3(IMP o, SEL s) { return [^(id self, NSUInteger p, NSUInteger vs, NSUInteger vc) { DRAW("draw", p, vc, 1); ((void (*)(id, SEL, NSUInteger, NSUInteger, NSUInteger))o)(self, s, p, vs, vc); } copy]; }
static id mk_d_v4(IMP o, SEL s) { return [^(id self, NSUInteger p, NSUInteger vs, NSUInteger vc, NSUInteger ic) { DRAW("draw", p, vc, ic); ((void (*)(id, SEL, NSUInteger, NSUInteger, NSUInteger, NSUInteger))o)(self, s, p, vs, vc, ic); } copy]; }
static id mk_d_v5(IMP o, SEL s) { return [^(id self, NSUInteger p, NSUInteger vs, NSUInteger vc, NSUInteger ic, NSUInteger bi) { DRAW("draw", p, vc, ic); ((void (*)(id, SEL, NSUInteger, NSUInteger, NSUInteger, NSUInteger, NSUInteger))o)(self, s, p, vs, vc, ic, bi); } copy]; }
// drawIndexedPrimitives:indexCount:indexType:indexBuffer:indexBuffer{Length|Offset}:[instanceCount:[baseVertex:baseInstance:]] (Metal 4: GPU address + length; Metal 3: buffer + offset; same registers)
static id mk_d_i5(IMP o, SEL s) { return [^(id self, NSUInteger p, NSUInteger n, NSUInteger t, uintptr_t b, NSUInteger l) { DRAW("indexed", p, n, 1); ((void (*)(id, SEL, NSUInteger, NSUInteger, NSUInteger, uintptr_t, NSUInteger))o)(self, s, p, n, t, b, l); } copy]; }
static id mk_d_i6(IMP o, SEL s) { return [^(id self, NSUInteger p, NSUInteger n, NSUInteger t, uintptr_t b, NSUInteger l, NSUInteger ic) { DRAW("indexed", p, n, ic); ((void (*)(id, SEL, NSUInteger, NSUInteger, NSUInteger, uintptr_t, NSUInteger, NSUInteger))o)(self, s, p, n, t, b, l, ic); } copy]; }
static id mk_d_i8(IMP o, SEL s) { return [^(id self, NSUInteger p, NSUInteger n, NSUInteger t, uintptr_t b, NSUInteger l, NSUInteger ic, NSInteger bv, NSUInteger bi) { DRAW("indexed", p, n, ic); ((void (*)(id, SEL, NSUInteger, NSUInteger, NSUInteger, uintptr_t, NSUInteger, NSUInteger, NSInteger, NSUInteger))o)(self, s, p, n, t, b, l, ic, bv, bi); } copy]; }
static id mk_d_ind4(IMP o, SEL s) { return [^(id self, NSUInteger p, uint64_t ib) { DRAW("indirect", p, 0, 0); ((void (*)(id, SEL, NSUInteger, uint64_t))o)(self, s, p, ib); } copy]; }
static id mk_d_ind3(IMP o, SEL s) { return [^(id self, NSUInteger p, id ib, NSUInteger off) { DRAW("indirect", p, 0, 0); ((void (*)(id, SEL, NSUInteger, id, NSUInteger))o)(self, s, p, ib, off); } copy]; }
static id mk_d_iind4(IMP o, SEL s) { return [^(id self, NSUInteger p, NSUInteger t, uint64_t b, NSUInteger l, uint64_t ib) { DRAW("indexed-indirect", p, 0, 0); ((void (*)(id, SEL, NSUInteger, NSUInteger, uint64_t, NSUInteger, uint64_t))o)(self, s, p, t, b, l, ib); } copy]; }
static id mk_d_iind3(IMP o, SEL s) { return [^(id self, NSUInteger p, NSUInteger t, id b, NSUInteger bo, id ib, NSUInteger io) { DRAW("indexed-indirect", p, 0, 0); ((void (*)(id, SEL, NSUInteger, NSUInteger, id, NSUInteger, id, NSUInteger))o)(self, s, p, t, b, bo, ib, io); } copy]; }
static id mk_d_mesh(IMP o, SEL s) { return [^(id self, MTLSize g, MTLSize to, MTLSize tm) { DRAW("mesh", 0, g.width * g.height * g.depth, 1); ((void (*)(id, SEL, MTLSize, MTLSize, MTLSize))o)(self, s, g, to, tm); } copy]; }
static id mk_d_mesht(IMP o, SEL s) { return [^(id self, MTLSize g, MTLSize to, MTLSize tm) { DRAW("mesh-threads", 0, g.width * g.height * g.depth, 1); ((void (*)(id, SEL, MTLSize, MTLSize, MTLSize))o)(self, s, g, to, tm); } copy]; }
static id mk_d_meshi4(IMP o, SEL s) { return [^(id self, uint64_t ib, MTLSize to, MTLSize tm) { DRAW("mesh-indirect", 0, 0, 0); ((void (*)(id, SEL, uint64_t, MTLSize, MTLSize))o)(self, s, ib, to, tm); } copy]; }
static id mk_d_meshi3(IMP o, SEL s) { return [^(id self, id ib, NSUInteger off, MTLSize to, MTLSize tm) { DRAW("mesh-indirect", 0, 0, 0); ((void (*)(id, SEL, id, NSUInteger, MTLSize, MTLSize))o)(self, s, ib, off, to, tm); } copy]; }
static id mk_d_icb(IMP o, SEL s) { return [^(id self, id icb, NSRange r) { DRAW("icb", 0, r.length, 0); ((void (*)(id, SEL, id, NSRange))o)(self, s, icb, r); } copy]; }

typedef struct { const char *sel; mk_fn mk; } hk;
static void hook_list(Class c, const char *grp, const hk *l, int n) {
    int k = 0; char got[1024] = "";
    for (int i = 0; i < n; i++) if (hook(c, sel_registerName(l[i].sel), l[i].mk)) { k++; if (strlen(got) < 900) { strcat(got, " "); strcat(got, l[i].sel); } }
    SLOG("hooked %s %s: %d of %d:%s", grp, class_getName(c), k, n, got);
}
static void hook_class(Class c, int g) {
    if (!c || !claim(c, g)) return;
    switch (g) {
    case G_DEV: { static const hk l[] = {
        {"newCompilerWithDescriptor:error:", mk_dev_compiler}, {"newArchiveWithURL:error:", mk_dev_archive},
        {"newLibraryWithData:error:", mk_dev_lib_err}, {"newLibraryWithURL:error:", mk_dev_lib_err}, {"newLibraryWithSource:options:error:", mk_dev_lib_src},
        {"newCommandBuffer", mk_dev_cb4}, {"newCommandQueue", mk_dev_q3}, {"newCommandQueueWithMaxCommandBufferCount:", mk_dev_q3_arg}, {"newCommandQueueWithDescriptor:", mk_dev_q3_arg},
        {"newDepthStencilStateWithDescriptor:", mk_dev_dss},
        {"newRenderPipelineStateWithDescriptor:error:", mk_dev3_render}, {"newRenderPipelineStateWithDescriptor:options:reflection:error:", mk_dev3_render_opt},
        {"newRenderPipelineStateWithMeshDescriptor:options:reflection:error:", mk_dev3_render_opt} };
        hook_list(c, "device", l, sizeof l / sizeof *l); break; }
    case G_CV: { static const hk l[] = { {"setConstantValue:type:atIndex:", mk_cv_set_idx}, {"setConstantValue:type:withName:", mk_cv_set_name},
        {"setConstantValues:type:withRange:", mk_cv_set_range}, {"copyWithZone:", mk_cv_copy}, {"dealloc", mk_cv_dealloc} };
        hook_list(c, "constant values", l, sizeof l / sizeof *l); break; }
    case G_COMP: { static const hk l[] = {
        {"newRenderPipelineStateWithDescriptor:compilerTaskOptions:error:", mk_c4_render},
        {"newRenderPipelineStateWithDescriptor:dynamicLinkingDescriptor:compilerTaskOptions:error:", mk_c4_render_dyn},
        {"newRenderPipelineStateBySpecializationWithDescriptor:pipeline:error:", mk_c4_spec},
        {"newRenderPipelineStateWithDescriptor:compilerTaskOptions:completionHandler:", mk_c4_render_async},
        {"newRenderPipelineStateBySpecializationWithDescriptor:pipeline:completionHandler:", mk_c4_spec_async} };
        hook_list(c, "compiler", l, sizeof l / sizeof *l); break; }
    case G_ARCH: { static const hk l[] = { {"newRenderPipelineStateWithDescriptor:error:", mk_a4_render} };
        hook_list(c, "archive", l, sizeof l / sizeof *l); break; }
    case G_LIB: { static const hk l[] = { {"newFunctionWithName:constantValues:error:", mk_lib_fn_cv} };
        hook_list(c, "library", l, sizeof l / sizeof *l); break; }
    case G_CB4: case G_CB3: { static const hk l[] = { {"renderCommandEncoderWithDescriptor:", mk_cb_enc}, {"renderCommandEncoderWithDescriptor:options:", mk_cb_enc_opt} };
        hook_list(c, g == G_CB4 ? "command buffer (Metal 4)" : "command buffer (Metal 3)", l, sizeof l / sizeof *l); break; }
    case G_Q3: { static const hk l[] = { {"commandBuffer", mk_q3_cb}, {"commandBufferWithUnretainedReferences", mk_q3_cb}, {"commandBufferWithDescriptor:", mk_q3_cb_d} };
        hook_list(c, "queue (Metal 3)", l, sizeof l / sizeof *l); break; }
    case G_ENC: {
        if (!g_out) { SLOG("render encoder %s: no MTLSHIM_OUT, not hooked", class_getName(c)); break; }
        static const hk l[] = { {"setRenderPipelineState:", mk_e_pso}, {"setDepthStencilState:", mk_e_dss}, {"endEncoding", mk_e_end},
        {"drawPrimitives:vertexStart:vertexCount:", mk_d_v3}, {"drawPrimitives:vertexStart:vertexCount:instanceCount:", mk_d_v4},
        {"drawPrimitives:vertexStart:vertexCount:instanceCount:baseInstance:", mk_d_v5},
        {"drawIndexedPrimitives:indexCount:indexType:indexBuffer:indexBufferLength:", mk_d_i5},
        {"drawIndexedPrimitives:indexCount:indexType:indexBuffer:indexBufferLength:instanceCount:", mk_d_i6},
        {"drawIndexedPrimitives:indexCount:indexType:indexBuffer:indexBufferLength:instanceCount:baseVertex:baseInstance:", mk_d_i8},
        {"drawIndexedPrimitives:indexCount:indexType:indexBuffer:indexBufferOffset:", mk_d_i5},
        {"drawIndexedPrimitives:indexCount:indexType:indexBuffer:indexBufferOffset:instanceCount:", mk_d_i6},
        {"drawIndexedPrimitives:indexCount:indexType:indexBuffer:indexBufferOffset:instanceCount:baseVertex:baseInstance:", mk_d_i8},
        {"drawPrimitives:indirectBuffer:", mk_d_ind4}, {"drawPrimitives:indirectBuffer:indirectBufferOffset:", mk_d_ind3},
        {"drawIndexedPrimitives:indexType:indexBuffer:indexBufferLength:indirectBuffer:", mk_d_iind4},
        {"drawIndexedPrimitives:indexType:indexBuffer:indexBufferOffset:indirectBuffer:indirectBufferOffset:", mk_d_iind3},
        {"drawMeshThreadgroups:threadsPerObjectThreadgroup:threadsPerMeshThreadgroup:", mk_d_mesh},
        {"drawMeshThreads:threadsPerObjectThreadgroup:threadsPerMeshThreadgroup:", mk_d_mesht},
        {"drawMeshThreadgroupsWithIndirectBuffer:threadsPerObjectThreadgroup:threadsPerMeshThreadgroup:", mk_d_meshi4},
        {"drawMeshThreadgroupsWithIndirectBuffer:indirectBufferOffset:threadsPerObjectThreadgroup:threadsPerMeshThreadgroup:", mk_d_meshi3},
        {"executeCommandsInBuffer:withRange:", mk_d_icb} };
        hook_list(c, "render encoder", l, sizeof l / sizeof *l); break; }
    }
}

// ------------------------------------------------------------------------------------------------------------------- host symbols (frame counter, library tags)
// A symbol of the host's image, local ones too (dmhost keeps its symbol table). The image is the one that defines mtl_set_frame (dladdr), not dyld image 0: with
// DYLD_INSERT_LIBRARIES, image 0 is likely not the executable: the T-341 self-test (12-10) logged "library keys file 0x0" though nm lists _g_lib_file, while the frame
// decoding, which goes through dlsym, worked (find_host logs both images' paths to confirm). Falls back to the MH_EXECUTE image.
static const void *main_sym(const void *in_image, const char *name) {
    const struct mach_header_64 *h = NULL; intptr_t slide = 0; Dl_info di;
    if (in_image && dladdr(in_image, &di)) h = di.dli_fbase;
    for (uint32_t i = 0, n = _dyld_image_count(); i < n; i++) {
        const struct mach_header_64 *x = (const struct mach_header_64 *)_dyld_get_image_header(i);
        if (h ? x == h : (x && x->filetype == MH_EXECUTE)) { h = x; slide = _dyld_get_image_vmaddr_slide(i); break; }
        if (i == n - 1) return NULL;
    }
    if (!h || h->magic != MH_MAGIC_64) return NULL;
    const struct load_command *lc = (const void *)(h + 1);
    const struct segment_command_64 *le = NULL; const struct symtab_command *st = NULL;
    for (uint32_t i = 0; i < h->ncmds; i++, lc = (const void *)((const char *)lc + lc->cmdsize)) {
        if (lc->cmd == LC_SEGMENT_64 && !strcmp(((const struct segment_command_64 *)lc)->segname, "__LINKEDIT")) le = (const void *)lc;
        else if (lc->cmd == LC_SYMTAB) st = (const void *)lc;
    }
    if (!le || !st) return NULL;
    const char *base = (const char *)(slide + le->vmaddr - le->fileoff);
    const struct nlist_64 *sy = (const void *)(base + st->symoff); const char *str = base + st->stroff;
    for (uint32_t i = 0; i < st->nsyms; i++)
        if (!(sy[i].n_type & N_STAB) && (sy[i].n_type & N_TYPE) == N_SECT && !strcmp(str + sy[i].n_un.n_strx, name)) return (const void *)(sy[i].n_value + slide);
    return NULL;
}
// mtl_set_frame(f) stores f to the host's static g_cur_frame: find "adrp xN; add xN, xN, #lo; stlr x0, [xN]" (or "str x0, [xN, #imm]") in its first instructions
static const volatile uint64_t *decode_set_frame(const uint32_t *fn) {
    uint64_t reg[32] = {0}; uint32_t known = 0;
    for (int i = 0; i < 64; i++) {
        uint32_t x = fn[i]; uint64_t pc = (uint64_t)(uintptr_t)(fn + i);
        if ((x & 0x9F000000) == 0x90000000) {   // ADRP
            int rd = x & 31; int64_t imm = (int64_t)((((x >> 5) & 0x7FFFF) << 2) | ((x >> 29) & 3)); imm = (imm << 43) >> 43;
            reg[rd] = (pc & ~0xFFFULL) + (uint64_t)(imm << 12); known |= 1u << rd;
        } else if ((x & 0xFF800000) == 0x91000000) {   // ADD Xd, Xn, #imm{, lsl 12}
            int rd = x & 31, rn = (x >> 5) & 31; uint64_t imm = (x >> 10) & 0xFFF; if (x >> 22 & 1) imm <<= 12;
            if (known >> rn & 1) { reg[rd] = reg[rn] + imm; known |= 1u << rd; } else known &= ~(1u << rd);
        } else if ((x & 0xFFFFFC00) == 0xC89FFC00) {   // STLR Xt, [Xn]
            int rt = x & 31, rn = (x >> 5) & 31; if (rt == 0 && (known >> rn & 1)) return (const volatile uint64_t *)reg[rn];
        } else if ((x & 0xFFC00000) == 0xF9000000) {   // STR Xt, [Xn, #imm*8]
            int rt = x & 31, rn = (x >> 5) & 31; if (rt == 0 && (known >> rn & 1)) return (const volatile uint64_t *)(reg[rn] + ((x >> 10) & 0xFFF) * 8);
        } else if ((x & 0x1F000000) == 0x10000000 || (x & 0xFF000000) == 0x14000000 || x == 0xD65F03C0) {
            if (x == 0xD65F03C0 || (x & 0xFC000000) == 0x14000000) break;   // ret / b: end of the straight-line head
        }
    }
    return NULL;
}
static void find_host(void) {
    const void *sf = dlsym(RTLD_DEFAULT, "mtl_set_frame");
    g_frame_fn = (uint64_t (*)(void))dlsym(RTLD_DEFAULT, "dm_nvn_frame_count");
    if (sf) g_frame_p = decode_set_frame(sf);
    if (g_frame_p) g_frame_src = "g_cur_frame (decoded from mtl_set_frame; the frame being encoded, as DM_NVN_PASSDUMP's F)";
    else if (g_frame_fn) g_frame_src = "dm_nvn_frame_count (the game's present count; can lead the encoder by a frame)";
    g_key_lib_file = main_sym(sf, "_g_lib_file"); g_key_lib_tag = main_sym(sf, "_g_lib_tag");
    { Dl_info di; SLOG("host image: %s; dyld image 0: %s", sf && dladdr(sf, &di) ? di.dli_fname : "?", _dyld_get_image_name(0)); }
    SLOG("frame source: %s; mtl_set_frame %p -> %p, dm_nvn_frame_count %p (now %llu); library keys file %p tag %p", g_frame_src, sf, (const void *)g_frame_p,
         (void *)g_frame_fn, g_frame_fn ? (unsigned long long)g_frame_fn() : 0ULL, g_key_lib_file, g_key_lib_tag);
}

// --------------------------------------------------------------------------------------------------------------------------------- device interposition, init
static void hook_device(id dev) {
    static _Atomic int once;
    if (!dev) return;
    if (!atomic_exchange(&once, 1)) {
        find_host();
        id cv = [MTLFunctionConstantValues new];
        hook_class(object_getClass(cv), G_CV); hook_class([MTLFunctionConstantValues class], G_CV);
        [cv release];
    }
    hook_class(object_getClass(dev), G_DEV);
}
extern id<MTLDevice> MTLCreateSystemDefaultDevice(void);
static id<MTLDevice> shim_create_default(void) { id<MTLDevice> d = MTLCreateSystemDefaultDevice(); if (g_log) hook_device(d); return d; }
static NSArray *shim_copy_all(void) { NSArray *a = MTLCopyAllDevices(); if (g_log) for (id d in a) hook_device(d); return a; }
__attribute__((used, section("__DATA,__interpose"))) static const struct { const void *rep, *orig; } g_interpose[] = {
    { (const void *)shim_create_default, (const void *)MTLCreateSystemDefaultDevice },
    { (const void *)shim_copy_all, (const void *)MTLCopyAllDevices },
};
static void at_exit(void) { if (g_out) flush_out("exit"); if (g_rec) fflush(g_rec); }
__attribute__((constructor)) static void shim_init(void) {
    const char *out = getenv("MTLSHIM_OUT"), *rec = getenv("MTLSHIM_RECIPES"), *lg = getenv("MTLSHIM_LOG"), *fr = getenv("MTLSHIM_FRAMES");
    if (!out && !rec && !lg) return;   // loaded but asked for nothing: hooks nothing
    g_log = lg ? fopen(lg, "w") : stderr; if (!g_log) g_log = stderr;
    mach_timebase_info_data_t tb; mach_timebase_info(&tb); g_tb = (double)tb.numer / tb.denom / 1e6;
    if (fr) { long a = -1, n = 0; if (sscanf(fr, "%ld:%ld", &a, &n) == 2 && a >= 0 && n > 0) { g_f0 = a; g_f1 = a + n - 1; } else SLOG("MTLSHIM_FRAMES=%s not <first>:<count>: no window", fr); }
    if (out) {
        if (g_f1 < g_f0) SLOG("MTLSHIM_OUT without a window (MTLSHIM_FRAMES): no draws are logged");
        else if ((g_out = fopen(out, "w"))) fprintf(g_out, "frame\tenc\tlabel\tdraw\tkind\tprim\tcount\tinstances\trecipe\tapi\tbase\tvs\tvs_lib\tvs_fc\tfs\tfs_lib\tfs_fc\tpath\ta2c\tsamples\tcolors\tdepth_cmp:write:stencil_front:back\n");
        else SLOG("cannot open %s", out);
    }
    if (rec && (g_rec = fopen(rec, "w"))) fprintf(g_rec, "recipe\tapi\tok\tms\tbase\tlabel\tvs\tvs_lib\tvs_fc\tfs\tfs_lib\tfs_fc\tpath\ta2c\tsamples\tcolors\n");
    atexit(at_exit);
    SLOG("loaded into pid %d; window %ld-%ld; draws %s; recipes %s", getpid(), g_f0, g_f1, out ? out : "-", rec ? rec : "-");
}
