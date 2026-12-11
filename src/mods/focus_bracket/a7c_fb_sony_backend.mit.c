/*
 * a7c_fb_sony_backend.c - Sony ILCE-7C FW 2.00 backend (MIT).
 *
 * Runs INSIDE the camera's im.elf process (injected by a loader such as the
 * a7c-look-picker payload, or an mlv2-style mod). It provides:
 *
 *   - send_key()  : osal_valloc_msg_wait/osal_snd_msg to the InfraInput
 *                   service queue 0x007A0020, message = { key, 0, status, ex_info }
 *   - capture feedback: hooks the osal_rcv_msg_tmo GOT slot and counts the
 *                   camera's capture-complete message 0x202D0006
 *   - a worker thread so the caller's UI thread stays responsive
 *
 * All offsets are for firmware 2.00 only; libObj is located at runtime from
 * /proc/self/maps, so ASLR does not matter.
 */
#include "a7c_focus_bracket.h"

#include <stdint.h>
#include <sys/mman.h>

typedef unsigned int u32;

/* libObj.so GOT slots, FW 2.00 (offsets from the library base). */
#define GOT_VALLOC          0x013D0FE8u  /* osal_valloc_msg_wait */
#define GOT_SND             0x013D173Cu  /* osal_snd_msg         */
#define GOT_RCV             0x013D1568u  /* osal_rcv_msg_tmo     */
#define GOT_PTHREAD_CREATE  0x013D065Cu  /* pthread_create       */

#define QID_INFRA           0x007A0020u
#define MSG_CAPTURE_DONE    0x202D0006u

static long sys3(long n, long a, long b, long c)
{
    register long r7 __asm__("r7") = n;
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    __asm__ volatile("svc 0" : "+r"(r0) : "r"(r7), "r"(r1), "r"(r2) : "memory", "cc");
    return r0;
}

static u32 g_libobj;
static volatile u32 g_caps;
static volatile int g_busy;
static volatile int g_frames;
static int g_hooked;

typedef int (*rcv_fn)(u32, void **, u32, u32);
static rcv_fn g_orig_rcv;

static u32 libobj_base(void)
{
    static char maps[131072];
    long fd, got = 0, off = 0;

    fd = sys3(5, (long)"/proc/self/maps", 0, 0);
    if (fd < 0) return 0;
    while (off < (long)sizeof(maps) - 1) {
        long r = sys3(3, fd, (long)(maps + off), sizeof(maps) - 1 - off);
        if (r <= 0) break;
        got += r;
        off += r;
    }
    sys3(6, fd, 0, 0);
    for (off = 0; off + 10 < got; off++) {
        if (maps[off] == 'l' && maps[off + 1] == 'i' && maps[off + 2] == 'b' &&
            maps[off + 3] == 'O' && maps[off + 4] == 'b' && maps[off + 5] == 'j' &&
            maps[off + 6] == '.' && maps[off + 7] == 's' && maps[off + 8] == 'o') {
            long s = off;
            u32 v = 0;
            long i;
            while (s > 0 && maps[s - 1] != '\n') s--;
            for (i = s; i < s + 8 && i < got; i++) {
                char ch = maps[i];
                if (ch >= '0' && ch <= '9') v = (v << 4) | (u32)(ch - '0');
                else if (ch >= 'a' && ch <= 'f') v = (v << 4) | (u32)(ch - 'a' + 10);
                else if (ch >= 'A' && ch <= 'F') v = (v << 4) | (u32)(ch - 'A' + 10);
                else break;
            }
            return v;
        }
    }
    return 0;
}

static int capture_hook(u32 qid, void **out, u32 b, u32 c)
{
    int rc = -1;
    if (g_orig_rcv) rc = g_orig_rcv(qid, out, b, c);
    if (rc == 0 && out && *out) {
        volatile u32 *m = (volatile u32 *)*out;
        if (m[0] == MSG_CAPTURE_DONE) g_caps = g_caps + 1u;
    }
    return rc;
}

int a7c_fb_capture_done(void)
{
    static u32 seen;
    if (g_caps != seen) { seen = g_caps; return 1; }
    return 0;
}

static int sony_send_key(uint32_t key, uint32_t status, uint32_t ex_info, void *ctx)
{
    int (*valloc)(u32, void **, u32, u32);
    int (*snd)(u32, void *);
    void *msg = 0;
    int rc;
    (void)ctx;

    valloc = (int (*)(u32, void **, u32, u32))(*(u32 *)(uintptr_t)(g_libobj + GOT_VALLOC));
    snd = (int (*)(u32, void *))(*(u32 *)(uintptr_t)(g_libobj + GOT_SND));
    if (!valloc || !snd) return -1;
    rc = valloc(QID_INFRA, &msg, 16u, 100);
    if (rc != 0 || !msg) return -2;
    {
        u32 *w = (u32 *)msg;
        w[0] = key;
        w[1] = 0u;
        w[2] = status;
        w[3] = ex_info;
        __asm__ volatile("dsb" ::: "memory");
    }
    return snd(QID_INFRA, msg);
}

static void sony_sleep(uint32_t ms, void *ctx)
{
    long ts[2];
    (void)ctx;
    ts[0] = ms / 1000u;
    ts[1] = (ms % 1000u) * 1000000L;
    sys3(162, (long)ts, 0, 0);
}

static void sony_log(const char *line, void *ctx)
{
    long fd;
    (void)ctx;
    fd = sys3(5, (long)"/setting/zvc/a7c_fb.log", 0x441, 0666);
    if (fd < 0) return;
    while (*line) { sys3(4, fd, (long)line, 1); line++; }
    sys3(4, fd, (long)"\n", 1);
    sys3(6, fd, 0, 0);
}

static const struct a7c_fb_host g_host = {
    sony_send_key, sony_sleep, sony_log, 0
};

void *a7c_fb_worker(void *arg)
{
    struct a7c_fb_params p;
    p.shots = *(int *)arg;
    p.step = *((int *)arg + 1);
    p.delay_ms = (uint32_t) * ((int *)arg + 2);
    p.settle_ms = 0;
    p.capture_timeout_ms = 0;
    g_frames = 0;
    a7c_fb_run(&p, &g_host);
    g_busy = 0;
    return 0;
}

/* Install the capture hook. Safe to call more than once. */
int a7c_fb_backend_install(void)
{
    u32 got, page, old;

    if (g_libobj && g_hooked) return 0;
    if (!g_libobj) g_libobj = libobj_base();
    if (!g_libobj) return -1;
    if (g_hooked) return 0;
    got = g_libobj + GOT_RCV;
    page = got & 0xFFFFF000u;
    if (mprotect((void *)(uintptr_t)page, 4096, PROT_READ | PROT_WRITE | PROT_EXEC)) return -2;
    old = *(u32 *)(uintptr_t)got;
    g_orig_rcv = (rcv_fn)old;
    *(u32 *)(uintptr_t)got = (u32)(uintptr_t)&capture_hook | 1u;
    __asm__ volatile("dsb" ::: "memory");
    g_hooked = 1;
    return 0;
}

int a7c_fb_backend_busy(void) { return g_busy; }
int a7c_fb_backend_frames(void) { return g_frames; }

/* Start a bracket on a worker thread. Arguments are copied. */
int a7c_fb_backend_start(int shots, int step, int delay_ms)
{
    static int args[3];
    int (*pthread_create)(u32 *, const void *, void *(*)(void *), void *);
    u32 th = 0;
    int rc;

    if (g_busy) return -1;
    rc = a7c_fb_backend_install();
    if (rc) return rc;
    g_busy = 1;
    args[0] = shots;
    args[1] = step;
    args[2] = delay_ms;
    pthread_create = (int (*)(u32 *, const void *, void *(*)(void *), void *))
        (*(u32 *)(uintptr_t)(g_libobj + GOT_PTHREAD_CREATE));
    if (!pthread_create) { g_busy = 0; return -3; }
    if (pthread_create(&th, 0, a7c_fb_worker, args)) { g_busy = 0; return -4; }
    return 0;
}
