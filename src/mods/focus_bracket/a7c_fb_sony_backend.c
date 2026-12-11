/*
 * a7c_fb_sony_backend.c - Sony ILCE-7C FW 2.00 backend for the mlv2 FocusBracket
 * mod.
 *
 * Vendored from the MIT package "a7c-focus-bracket"
 * (Copyright (c) 2026 a7c-focus-bracket contributors,
 *  Copyright (c) 2026 DevCrashDay - key codes and InfraInput injection approach).
 * The unmodified MIT file is kept next to this one as a7c_fb_sony_backend.mit.c
 * so the diff against the original stays auditable. This file is licensed under
 * the same MIT terms (see LICENSE).
 *
 * MODIFICATIONS against the MIT original:
 *   1. No libc. mprotect() goes through the raw ARM syscall, and the
 *      /proc/self/maps fallback parses in a 4 KiB buffer instead of 128 KiB.
 *   2. Every mutable byte lives in the mod's bss area (__smod_bss): the SMOD
 *      linker script requires an empty .bss, so the original file-scope
 *      statics cannot be used.
 *   3. libObj.so's base comes from the loader's RLC1 relocation: a word that
 *      lies inside libObj.so's reference range is shifted to the live address.
 *      The maps parser is only used when that word still looks unrelocated.
 *   4. The trace goes to /tmp (the MIT build wrote to the camera's flash).
 *   5. a7c_fb_capture_done() is an ordinary function now; its prototype lives
 *      in a7c_focus_bracket.h.
 *
 * The four GOT offsets are the MIT package's, verified against our own
 * libObj.so (FW 2.00) with readelf -rW:
 *   013d065c R_ARM_JUMP_SLOT pthread_create
 *   013d0fe8 R_ARM_JUMP_SLOT osal_valloc_msg_wait
 *   013d1568 R_ARM_JUMP_SLOT osal_rcv_msg_tmo
 *   013d173c R_ARM_JUMP_SLOT osal_snd_msg
 */
#include "a7c_focus_bracket.h"
#include "fb_state.h"

#define GOT_VALLOC          0x013D0FE8u
#define GOT_SND             0x013D173Cu
#define GOT_RCV             0x013D1568u
#define GOT_PTHREAD_CREATE  0x013D065Cu

#define LIBOBJ_REF          0x05d00000u
#define LIBOBJ_PROBE_OFF    0x00001000u

#define QID_INFRA           0x007A0020u
#define MSG_CAPTURE_DONE    0x202D0006u

#define NR_MPROTECT         125
#define NR_NANOSLEEP        162

/* Relocated by the loader to libObj.so's live base + LIBOBJ_PROBE_OFF. */
static volatile uint32_t fb_reloc_probe = LIBOBJ_REF + LIBOBJ_PROBE_OFF;

static long sys3(long n, long a, long b, long c)
{
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    /* The syscall number goes into r7 inside the asm block. A register
     * variable for r7 would make the compiler believe r7 still carries that
     * number after a call, and the next inlined svc would then run with the
     * syscall number of the previous one. */
    __asm__ volatile("mov r7, %1" "\n\t" "svc 0"
                     : "+r"(r0)
                     : "r"(n), "r"(r1), "r"(r2)
                     : "memory", "cc", "r7");
    return r0;
}

static int fb_streq(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}

static uint32_t fb_hex(const char *s)
{
    uint32_t v = 0;
    int any = 0;
    while (*s) {
        char c = *s++;
        if (c >= '0' && c <= '9') { v = (v << 4) | (uint32_t)(c - '0'); any = 1; }
        else if (c >= 'a' && c <= 'f') { v = (v << 4) | 0xau; any = 1; }
        else if (c >= 'A' && c <= 'F') { v = (v << 4) | 0xau; any = 1; }
        else if (any) break;
    }
    return any ? v : 0u;
}

/* Fallback: find the first mapping of libObj.so in /proc/self/maps. */
static uint32_t fb_libobj_from_maps(void)
{
    char buf[4096];
    char line[256];
    long fd, used = 0;
    uint32_t base = 0;

    fd = sys3(5, (long)"/proc/self/maps", 0, 0);
    if (fd < 0) return 0;
    for (;;) {
        long n = sys3(3, fd, (long)buf, (long)sizeof(buf));
        long i;
        if (n <= 0) break;
        for (i = 0; i < n; i++) {
            char c = buf[i];
            if (c == '\n') {
                line[used] = 0;
                used = 0;
                {
                    const char *p = line;
                    while (*p) {
                        if (fb_streq(p, "libObj.so")) { base = fb_hex(line); break; }
                        p++;
                    }
                }
                if (base) break;
            } else if (used < (long)sizeof(line) - 1) {
                line[used++] = c;
            }
        }
        if (base) break;
    }
    sys3(6, fd, 0, 0);
    return base;
}

static uint32_t fb_libobj_base(void)
{
    uint32_t probe = fb_reloc_probe;
    /* A live library base is far above the reference address. */
    if (probe > 0x10000000u && probe < 0xF0000000u) return probe - LIBOBJ_PROBE_OFF;
    return fb_libobj_from_maps();
}

typedef int (*rcv_fn)(uint32_t, void **, uint32_t, uint32_t);

static int capture_hook(uint32_t qid, void **out, uint32_t b, uint32_t c)
{
    int rc = -1;
    uint32_t orig = FB->orig_rcv;
    if (orig) rc = ((rcv_fn)orig)(qid, out, b, c);
    if (rc == 0 && out && *out) {
        volatile uint32_t *m = (volatile uint32_t *)*out;
        if (m[0] == MSG_CAPTURE_DONE) FB->caps = FB->caps + 1u;
    }
    return rc;
}

int a7c_fb_capture_done(void)
{
    uint32_t caps = FB->caps;
    if (caps != FB->seen) { FB->seen = caps; return 1; }
    return 0;
}

/* Install the capture hook. Safe to call more than once. */
int fb_backend_install(void)
{
    uint32_t base, got, page, old;

    if (FB->hooked) return 0;
    base = fb_libobj_base();
    if (!base) return -1;
    FB->libobj = base;
    FB->got_rcv = base + GOT_RCV;
    FB->got_valloc = base + GOT_VALLOC;
    FB->got_snd = base + GOT_SND;
    FB->got_pthread = base + GOT_PTHREAD_CREATE;

    got = FB->got_rcv;
    page = got & 0xFFFFF000u;
    if (sys3(NR_MPROTECT, (long)page, 4096, 7 /* RWX */) < 0) return -2;
    old = *(volatile uint32_t *)(uintptr_t)got;
    /* osal_rcv_msg_tmo is a Thumb function, so the slot has bit 0 set. A slot
     * without it means we did not find the right address - do not touch it. */
    if (!old || !(old & 1u) || old < 0x00100000u) return -3;
    FB->orig_rcv = old;
    *(volatile uint32_t *)(uintptr_t)got = (uint32_t)(uintptr_t)&capture_hook | 1u;
    __asm__ volatile("dsb" ::: "memory");
    FB->hooked = 1;
    return 0;
}

void fb_backend_uninstall(void)
{
    uint32_t got = FB->got_rcv;
    if (!FB->hooked || !got) return;
    *(volatile uint32_t *)(uintptr_t)got = FB->orig_rcv;
    __asm__ volatile("dsb" ::: "memory");
    FB->hooked = 0;
}

/* --- trace helpers (no libc) ---------------------------------------------
 *
 * The trace goes to the RAM tmpfs first. /tmp is a vfat partition on the camera
 * and it can be nearly full: an earlier run created the log file there but the
 * write did not fit, so the file stayed empty and the run looked silent. The
 * tmpfs copy is the primary one, the vfat copy is the fallback. */
#define FB_LOG_RAM   "/tmp_bt/a7c_fb.log"
#define FB_LOG_FLASH "/tmp/a7c_fb.log"

static uint32_t fb_u32_str(uint32_t v, char *out)
{
    char tmp[12];
    uint32_t n = 0, i = 0;
    if (!v) { out[0] = '0'; return 1u; }
    /* Divide by ten without a division helper: the SMOD build rejects
     * __aeabi_uidivmod, so multiply by the reciprocal instead.
     *
     * The shift MUST be 35. With 32 the quotient comes out eight times too
     * big, the remainder goes negative and the loop needs up to 31 rounds
     * for a four digit number: tmp[12] then overflows, the stack frame of
     * fb_log_num is destroyed, the length handed to write() turns into
     * garbage and the worker thread crashes. That is what froze the camera
     * on 2026-12-11 (332 kB of stack ended up in /tmp/a7c_fb.log).
     * The round count is bounded as well: a uint32 has ten digits at most. */
    while (v && n < 10u) {
        uint32_t q = (uint32_t)(((uint64_t)v * 0xCCCCCCCDull) >> 35);
        uint32_t r = v - q * 10u;
        tmp[n++] = (char)('0' + r);
        v = q;
    }
    while (n) out[i++] = tmp[--n];
    return i;
}

static void fb_log_write(const char *text, uint32_t len)
{
    long fd;
    /* A broken length must never reach write(): it would dump the thread
     * stack into the log file (see fb_u32_str). */
    if (len > 512u) len = 512u;
    fd = sys3(5, (long)FB_LOG_RAM, 0x441, 0666);   /* O_WRONLY|O_CREAT|O_APPEND */
    if (fd >= 0) { sys3(4, fd, (long)text, (long)len); sys3(6, fd, 0, 0); }
    fd = sys3(5, (long)FB_LOG_FLASH, 0x441, 0666);
    if (fd >= 0) { sys3(4, fd, (long)text, (long)len); sys3(6, fd, 0, 0); }
}

/* Truncate the trace files at the start of a run: the vfat copy survives a
 * reboot, so without this it would grow with every attempt. O_TRUNC on the
 * vfat partition works on an existing file; if it does not, the append mode
 * below still records the run. */
static void fb_log_reset(void)
{
    long fd;
    fd = sys3(5, (long)FB_LOG_RAM, 0x241, 0666);   /* O_WRONLY|O_CREAT|O_TRUNC */
    if (fd >= 0) sys3(6, fd, 0, 0);
    fd = sys3(5, (long)FB_LOG_FLASH, 0x241, 0666);
    if (fd >= 0) sys3(6, fd, 0, 0);
}

static void fb_log_num(const char *tag, uint32_t v)
{
    char buf[96];
    uint32_t i = 0;
    while (tag[i] && i < 48u) { buf[i] = tag[i]; i++; }
    if (i < 90u) {
        buf[i++] = '=';
        i += fb_u32_str(v, buf + i);
        if (i > 92u) i = 92u;
    }
    if (i < 94u) buf[i++] = '\n';
    fb_log_write(buf, i);
}

static int sony_send_key(uint32_t key, uint32_t status, uint32_t ex_info, void *ctx)
{
    int (*valloc)(uint32_t, void **, uint32_t, uint32_t);
    int (*snd)(uint32_t, void *);
    void *msg = 0;
    int rc;
    (void)ctx;

    valloc = (int (*)(uint32_t, void **, uint32_t, uint32_t))
             *(volatile uint32_t *)(uintptr_t)FB->got_valloc;
    snd = (int (*)(uint32_t, void *))
          *(volatile uint32_t *)(uintptr_t)FB->got_snd;
    if (!valloc || !snd) {
        FB->send_err = FB->send_err + 1u;
        fb_log_num("fb_no_got", 0u);
        return -1;
    }
    rc = valloc(QID_INFRA, &msg, 16u, 100);
    if (rc != 0 || !msg) {
        FB->send_err = FB->send_err + 1u;
        fb_log_num("fb_valloc_err", (uint32_t)rc);
        return -2;
    }
    {
        uint32_t *w = (uint32_t *)msg;
        w[0] = key;
        w[1] = 0u;
        w[2] = status;
        w[3] = ex_info;
        __asm__ volatile("dsb" ::: "memory");
    }
    rc = snd(QID_INFRA, msg);
    if (rc) {
        FB->send_err = FB->send_err + 1u;
        fb_log_num("fb_snd_err", (uint32_t)rc);
    } else {
        FB->sends = FB->sends + 1u;
    }
    return rc;
}

static void sony_sleep(uint32_t ms, void *ctx)
{
    long ts[2];
    (void)ctx;
    ts[0] = ms / 1000u;
    ts[1] = (ms % 1000u) * 1000000L;
    sys3(NR_NANOSLEEP, (long)ts, 0, 0);
}

static void fb_status(const char *text)
{
    int i = 0;
    while (text[i] && i < 70) { FB->status[i] = text[i]; i++; }
    FB->status[i] = 0;
}

/* The Mods page shows this text: "done/total" while the bracket runs. */
static void fb_status_count(const char *text, uint32_t done, uint32_t total)
{
    char buf[72];
    uint32_t i = 0;
    while (text[i] && i < 40u) { buf[i] = text[i]; i++; }
    buf[i++] = ' ';
    i += fb_u32_str(done, buf + i);
    buf[i++] = '/';
    i += fb_u32_str(total, buf + i);
    buf[i] = 0;
    fb_status(buf);
}

static void sony_log(const char *line, void *ctx)
{
    char buf[128];
    uint32_t i = 0;
    (void)ctx;
    /* "bracket: frame done" -> the frame counter shown in the Mods page. */
    if (fb_streq(line, "bracket: frame done")) {
        FB->frames = FB->frames + 1u;
        fb_status_count("包围", FB->frames, FB->shots);
        /* Per frame evidence: caps is the number of capture-complete
         * messages the camera delivered (it must grow by one per frame),
         * sends is the number of key messages the camera accepted. */
        fb_log_num("fb_caps_at_frame", FB->caps);
        fb_log_num("fb_sends_at_frame", FB->sends);
    } else if (fb_streq(line, "bracket: start")) {
        fb_status("包围开始");
    } else if (fb_streq(line, "bracket: end")) {
        fb_status_count("完成", FB->frames, FB->shots);
    }
    while (line[i] && i < 120u) { buf[i] = line[i]; i++; }
    buf[i++] = '\n';
    fb_log_write(buf, i);
}

/* The callbacks are stored in the mod's bss and filled here: a const host in
 * .rodata would need absolute relocations (R_ARM_ABS32) for the three
 * function pointers, and the mod is loaded at a runtime address, so those
 * pointers would point into the void. Assigning them at runtime keeps the
 * PC-relative form (R_ARM_REL32). */
static struct a7c_fb_host *fb_host(void)
{
    struct a7c_fb_host *h = (struct a7c_fb_host *)(uintptr_t)&FB->host;
    h->send_key = sony_send_key;
    h->sleep_ms = sony_sleep;
    h->log = sony_log;
    h->ctx = 0;
    return h;
}

void *fb_worker(void *arg)
{
    struct a7c_fb_params p;
    (void)arg;
    p.shots = (int)FB->shots;
    p.step = (int)FB->step;
    p.delay_ms = FB->delay_ms;
    p.settle_ms = 0;
    p.capture_timeout_ms = 0;
    FB->frames = 0;
    FB->caps = 0;
    FB->seen = 0;
    FB->sends = 0;
    FB->send_err = 0;
    fb_log_reset();
    fb_log_num("fb_shots", (uint32_t)p.shots);
    fb_log_num("fb_step", (uint32_t)p.step);
    fb_log_num("fb_delay", (uint32_t)p.delay_ms);
    a7c_fb_run(&p, fb_host());
    FB->busy = 0;
    fb_log_num("fb_frames", FB->frames);
    fb_log_num("fb_caps", FB->caps);
    fb_log_num("fb_sends", FB->sends);
    fb_log_num("fb_send_err", FB->send_err);
    if (FB->frames) fb_status_count("完成", FB->frames, FB->shots);
    else fb_status("空闲");
    return 0;
}

/* Start a bracket on a worker thread. */
int fb_backend_start(int shots, int step, int delay_ms)
{
    int (*pthread_create)(uint32_t *, const void *, void *(*)(void *), void *);
    uint32_t th = 0;
    int rc;

    if (FB->busy) return -1;
    rc = fb_backend_install();
    if (rc) {
        fb_log_num("fb_install_err", (uint32_t)(-rc));
        return rc;
    }
    FB->shots = (uint32_t)shots;
    FB->step = (uint32_t)step;
    FB->delay_ms = (uint32_t)delay_ms;
    FB->busy = 1;
    pthread_create = (int (*)(uint32_t *, const void *, void *(*)(void *), void *))
                     *(volatile uint32_t *)(uintptr_t)FB->got_pthread;
    if (!pthread_create) {
        FB->busy = 0;
        fb_log_num("fb_no_pthread", 0u);
        return -3;
    }
    if (pthread_create(&th, 0, fb_worker, 0)) {
        FB->busy = 0;
        fb_log_num("fb_thread_err", 0u);
        return -4;
    }
    return 0;
}
