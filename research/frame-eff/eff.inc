// Lightweight Phase 0 Frame Execution Efficiency probe (T-422).
// Off by default: fast-path check on g_eff_on (single predicted-not-taken branch).
// No heap allocations in hot paths; fixed open-addressed tables for (fn, line) sites.
//
// Environment variables:
//   DM_NVN_EFF_STAT=1      Enable the census.
//   DM_NVN_EFF_OUT=<path>  Optional TSV report path (overwritten at periodic/exit dumps).
//                          If unset, prints compact [EFF] summary to stderr.
//   DM_NVN_EFF_SKIP=<N>    Warmup frames to skip before tallying (default 120).

#include <mach/mach_time.h>
#include <pthread.h>
#include <signal.h>
#include <stdatomic.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define EFF_SLOTS 256
#define EFF_MASK (EFF_SLOTS - 1)
#define EFF_DUMP_INTERVAL 150

typedef struct {
    const char *fn;
    int line;
    uint64_t calls;
    uint64_t zero_draws;
    uint64_t load_bytes;
    uint64_t store_bytes;
} eff_rp_slot;

typedef struct {
    const char *fn;
    int line;
    const char *kind;   // "after", "before", "both"
    uint64_t hits;
} eff_bar_slot;

static _Atomic int g_eff_on;
static int g_eff_inited;
static uint64_t g_eff_skip = 120;
static char g_eff_out[1024];

static mach_timebase_info_data_t g_eff_tb;
static pthread_mutex_t g_eff_mu = PTHREAD_MUTEX_INITIALIZER;

static _Atomic int g_eff_sampling;
static volatile sig_atomic_t g_eff_sig_seen;
static uint64_t g_eff_frames_seen;
static uint64_t g_eff_frames_sampled;
static uint64_t g_eff_last_dump_frame;

// Per-pass begin snapshot (replay thread only).
static uint64_t g_eff_rp_draws0;
static uint64_t g_eff_rp_load0;
static uint64_t g_eff_rp_store0;

static eff_rp_slot g_eff_rp[EFF_SLOTS];
static eff_bar_slot g_eff_bar[EFF_SLOTS];

// Totals across sampled frames.
static uint64_t g_eff_cb_commits;
static uint64_t g_eff_enc_render;
static uint64_t g_eff_enc_compute;
static uint64_t g_eff_enc_blit;

// Residency set commit stats (protected by g_eff_mu; called from multiple threads).
static uint64_t g_eff_res_commits;
static uint64_t g_eff_res_ns;
static uint64_t g_eff_res_max_ns;
static uint64_t g_eff_res_g_commits;
static uint64_t g_eff_res_g_ns;
static uint64_t g_eff_res_snap_add_commits;
static uint64_t g_eff_res_snap_add_ns;
static uint64_t g_eff_res_snap_rm_commits;
static uint64_t g_eff_res_snap_rm_ns;

static inline uint64_t eff_now_ns(void) {
    uint64_t t = mach_absolute_time();
    if (!g_eff_tb.denom) mach_timebase_info(&g_eff_tb);
    return (t * g_eff_tb.numer) / g_eff_tb.denom;
}

static inline uint32_t eff_hash(const char *fn, int line) {
    uint32_t h = (uint32_t)(uintptr_t)fn ^ (uint32_t)line * 2654435761u;
    h ^= h >> 16;
    h *= 0x7feb352du;
    h ^= h >> 15;
    return h;
}

static inline int eff_active(void) {
    return __builtin_expect(atomic_load_explicit(&g_eff_on, memory_order_relaxed), 0) &&
           atomic_load_explicit(&g_eff_sampling, memory_order_relaxed);
}

static void eff_dump_locked(const char *reason) {
    uint64_t nf = g_eff_frames_sampled;
    if (!nf) return;
    double df = (double)nf;
    FILE *fp = stderr;
    int close_fp = 0;
    if (g_eff_out[0]) {
        FILE *f = fopen(g_eff_out, "w");
        if (f) { fp = f; close_fp = 1; }
    }

    fprintf(fp, "# EFF_SUMMARY reason=%s frames=%llu skip=%llu\n",
            reason, (unsigned long long)nf, (unsigned long long)g_eff_skip);
    fprintf(fp, "METRIC\tname\ttotal\tper_frame\n");
    fprintf(fp, "metric\tcb_commits\t%llu\t%.3f\n",
            (unsigned long long)g_eff_cb_commits, (double)g_eff_cb_commits / df);
    fprintf(fp, "metric\tenc_render\t%llu\t%.3f\n",
            (unsigned long long)g_eff_enc_render, (double)g_eff_enc_render / df);
    fprintf(fp, "metric\tenc_compute\t%llu\t%.3f\n",
            (unsigned long long)g_eff_enc_compute, (double)g_eff_enc_compute / df);
    fprintf(fp, "metric\tenc_blit\t%llu\t%.3f\n",
            (unsigned long long)g_eff_enc_blit, (double)g_eff_enc_blit / df);
    fprintf(fp, "metric\tres_commits\t%llu\t%.3f\n",
            (unsigned long long)g_eff_res_commits, (double)g_eff_res_commits / df);
    fprintf(fp, "metric\tres_us\t%.3f\t%.3f\n",
            (double)g_eff_res_ns / 1000.0, (double)g_eff_res_ns / 1000.0 / df);
    fprintf(fp, "metric\tres_max_us\t%.3f\t%.3f\n",
            (double)g_eff_res_max_ns / 1000.0, (double)g_eff_res_max_ns / 1000.0);
    fprintf(fp, "metric\tres_g_res_commits\t%llu\t%.3f\n",
            (unsigned long long)g_eff_res_g_commits, (double)g_eff_res_g_commits / df);
    fprintf(fp, "metric\tres_g_res_us\t%.3f\t%.3f\n",
            (double)g_eff_res_g_ns / 1000.0, (double)g_eff_res_g_ns / 1000.0 / df);
    fprintf(fp, "metric\tres_snap_add_commits\t%llu\t%.3f\n",
            (unsigned long long)g_eff_res_snap_add_commits, (double)g_eff_res_snap_add_commits / df);
    fprintf(fp, "metric\tres_snap_add_us\t%.3f\t%.3f\n",
            (double)g_eff_res_snap_add_ns / 1000.0, (double)g_eff_res_snap_add_ns / 1000.0 / df);
    fprintf(fp, "metric\tres_snap_rm_commits\t%llu\t%.3f\n",
            (unsigned long long)g_eff_res_snap_rm_commits, (double)g_eff_res_snap_rm_commits / df);
    fprintf(fp, "metric\tres_snap_rm_us\t%.3f\t%.3f\n",
            (double)g_eff_res_snap_rm_ns / 1000.0, (double)g_eff_res_snap_rm_ns / 1000.0 / df);

    fprintf(fp, "RP_END\tfn\tline\tcalls\tcalls_pf\tzero_draws\tzero_pf\tload_bytes\tstore_bytes\tlb_mb_pf\tsb_mb_pf\n");
    for (int i = 0; i < EFF_SLOTS; i++) {
        eff_rp_slot *s = &g_eff_rp[i];
        if (!s->fn || !s->calls) continue;
        fprintf(fp, "rp_end\t%s\t%d\t%llu\t%.3f\t%llu\t%.3f\t%llu\t%llu\t%.3f\t%.3f\n",
                s->fn, s->line,
                (unsigned long long)s->calls, (double)s->calls / df,
                (unsigned long long)s->zero_draws, (double)s->zero_draws / df,
                (unsigned long long)s->load_bytes, (unsigned long long)s->store_bytes,
                (double)s->load_bytes / 1048576.0 / df,
                (double)s->store_bytes / 1048576.0 / df);
    }

    fprintf(fp, "STAGE_ALL\tfn\tline\tkind\thits\thits_pf\n");
    for (int i = 0; i < EFF_SLOTS; i++) {
        eff_bar_slot *s = &g_eff_bar[i];
        if (!s->fn || !s->hits) continue;
        fprintf(fp, "stage_all\t%s\t%d\t%s\t%llu\t%.3f\n",
                s->fn, s->line, s->kind ? s->kind : "after",
                (unsigned long long)s->hits, (double)s->hits / df);
    }
    fprintf(fp, "# EFF_END reason=%s frames=%llu\n", reason, (unsigned long long)nf);
    fflush(fp);
    if (close_fp) fclose(fp);

    if (close_fp) {
        fprintf(stderr, "[EFF] %s frames=%llu cb=%.2f/f rp=%.1f/f cs=%.1f/f bl=%.1f/f res=%.2f/f (%.1fus/f max=%.1fus) -> %s\n",
                reason, (unsigned long long)nf,
                (double)g_eff_cb_commits / df,
                (double)g_eff_enc_render / df,
                (double)g_eff_enc_compute / df,
                (double)g_eff_enc_blit / df,
                (double)g_eff_res_commits / df,
                (double)g_eff_res_ns / 1000.0 / df,
                (double)g_eff_res_max_ns / 1000.0,
                g_eff_out);
    }
}

static void eff_sig_handler(int sig) {
    if (g_eff_sig_seen) {
        signal(sig, SIG_DFL);
        raise(sig);
        return;
    }
    g_eff_sig_seen = sig;
}

static void eff_atexit(void) {
    if (!atomic_load_explicit(&g_eff_on, memory_order_relaxed)) return;
    pthread_mutex_lock(&g_eff_mu);
    eff_dump_locked("exit");
    pthread_mutex_unlock(&g_eff_mu);
}

static void eff_init_once(void) {
    if (g_eff_inited) return;
    g_eff_inited = 1;
    const char *en = getenv("DM_NVN_EFF_STAT");
    if (!en || !*en || en[0] == '0') return;
    const char *sk = getenv("DM_NVN_EFF_SKIP");
    if (sk && *sk) {
        char *end = NULL;
        unsigned long long v = strtoull(sk, &end, 10);
        if (end && !*end) g_eff_skip = (uint64_t)v;
    }
    const char *out = getenv("DM_NVN_EFF_OUT");
    if (out && *out) {
        size_t n = strlen(out);
        if (n < sizeof(g_eff_out)) memcpy(g_eff_out, out, n + 1);
    }
    mach_timebase_info(&g_eff_tb);
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = eff_sig_handler;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = SA_RESTART;
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGINT, &sa, NULL);
    atexit(eff_atexit);
    atomic_store_explicit(&g_eff_on, 1, memory_order_release);
}

static inline void eff_frame(uint64_t f) {
    (void)f;
    if (__builtin_expect(!g_eff_inited, 0)) eff_init_once();
    if (__builtin_expect(!atomic_load_explicit(&g_eff_on, memory_order_relaxed), 1)) return;
    pthread_mutex_lock(&g_eff_mu);
    g_eff_frames_seen++;
    if (g_eff_frames_seen > g_eff_skip) {
        if (!atomic_load_explicit(&g_eff_sampling, memory_order_relaxed)) {
            atomic_store_explicit(&g_eff_sampling, 1, memory_order_release);
        } else {
            g_eff_frames_sampled++;
            if (g_eff_frames_sampled - g_eff_last_dump_frame >= EFF_DUMP_INTERVAL) {
                g_eff_last_dump_frame = g_eff_frames_sampled;
                eff_dump_locked("periodic");
            }
        }
    }
    if (__builtin_expect(g_eff_sig_seen != 0, 0)) {
        int sig = (int)g_eff_sig_seen;
        eff_dump_locked("signal");
        pthread_mutex_unlock(&g_eff_mu);
        signal(sig, SIG_DFL);
        raise(sig);
        return;
    }
    pthread_mutex_unlock(&g_eff_mu);
}

static inline void eff_rp_begin(uint64_t draws, uint64_t load_b, uint64_t store_b) {
    if (!eff_active()) return;
    g_eff_rp_draws0 = draws;
    g_eff_rp_load0 = load_b;
    g_eff_rp_store0 = store_b;
}

static inline void eff_rp_end(const char *fn, int line, uint64_t draws, uint64_t load_b, uint64_t store_b) {
    if (!eff_active()) return;
    uint64_t dl = load_b >= g_eff_rp_load0 ? (load_b - g_eff_rp_load0) : 0;
    uint64_t ds = store_b >= g_eff_rp_store0 ? (store_b - g_eff_rp_store0) : 0;
    int zero = (draws == g_eff_rp_draws0);
    uint32_t idx = eff_hash(fn, line) & EFF_MASK;
    pthread_mutex_lock(&g_eff_mu);
    for (int i = 0; i < EFF_SLOTS; i++) {
        eff_rp_slot *s = &g_eff_rp[(idx + (uint32_t)i) & EFF_MASK];
        if (!s->fn) {
            s->fn = fn;
            s->line = line;
        }
        if (s->fn == fn && s->line == line) {
            s->calls++;
            if (zero) s->zero_draws++;
            s->load_bytes += dl;
            s->store_bytes += ds;
            break;
        }
    }
    pthread_mutex_unlock(&g_eff_mu);
}

static inline void eff_stage_all(const char *fn, int line, const char *kind) {
    if (!eff_active()) return;
    uint32_t idx = eff_hash(fn, line) & EFF_MASK;
    pthread_mutex_lock(&g_eff_mu);
    for (int i = 0; i < EFF_SLOTS; i++) {
        eff_bar_slot *s = &g_eff_bar[(idx + (uint32_t)i) & EFF_MASK];
        if (!s->fn) {
            s->fn = fn;
            s->line = line;
            s->kind = kind;
        }
        if (s->fn == fn && s->line == line) {
            s->hits++;
            break;
        }
    }
    pthread_mutex_unlock(&g_eff_mu);
}

static inline void eff_cb_commit(void) {
    if (!eff_active()) return;
    pthread_mutex_lock(&g_eff_mu);
    g_eff_cb_commits++;
    pthread_mutex_unlock(&g_eff_mu);
}

static inline void eff_enc_render(void) {
    if (!eff_active()) return;
    pthread_mutex_lock(&g_eff_mu);
    g_eff_enc_render++;
    pthread_mutex_unlock(&g_eff_mu);
}

static inline void eff_enc_compute(void) {
    if (!eff_active()) return;
    pthread_mutex_lock(&g_eff_mu);
    g_eff_enc_compute++;
    pthread_mutex_unlock(&g_eff_mu);
}

static inline void eff_enc_blit(void) {
    if (!eff_active()) return;
    pthread_mutex_lock(&g_eff_mu);
    g_eff_enc_blit++;
    pthread_mutex_unlock(&g_eff_mu);
}

static inline void eff_res_commit(int which, uint64_t dt_ns) {
    if (!eff_active()) return;
    pthread_mutex_lock(&g_eff_mu);
    g_eff_res_commits++;
    g_eff_res_ns += dt_ns;
    if (dt_ns > g_eff_res_max_ns) g_eff_res_max_ns = dt_ns;
    if (which == 0) { g_eff_res_g_commits++; g_eff_res_g_ns += dt_ns; }
    else if (which == 1) { g_eff_res_snap_add_commits++; g_eff_res_snap_add_ns += dt_ns; }
    else if (which == 2) { g_eff_res_snap_rm_commits++; g_eff_res_snap_rm_ns += dt_ns; }
    pthread_mutex_unlock(&g_eff_mu);
}
