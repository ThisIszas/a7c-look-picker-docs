/*
 * screen_cal.c - ScreenCal: rear screen colour calibration driver for the
 * Sony ILCE-7C (FW 2.00, 39119_05.2021111501).
 *
 * The camera reaches the display through the VDF display service in libBizFw.so.
 * The whole panel API is reachable from one stack temporary VdfCh object, exactly
 * the way the camera itself uses it:
 *
 *   VdfCh::VdfCh(unsigned)                        libBizFw.so 0x37321
 *   VdfCh::~VdfCh()                               libBizFw.so 0x36b55
 *   VdfCh::getPanelOut(CMP&)                      libBizFw.so 0x37431
 *   VdfCh::getPanelColor(CMP&)                    libBizFw.so 0x37ad1
 *   VdfCh::setPanelLRMix(SET const&)              libBizFw.so 0x37e75
 *   VdfCh::getPanelLRMix(CMP&)                    libBizFw.so 0x37f65
 *   VdfCh::setPanelColor(SET const&)              libBizFw.so 0x379ed
 *   VDF_PRM_DISP_GET_PANEL_OUT_CMP::C1()          libBizFw.so 0x3727d
 *   VDF_PRM_DISP_GET_PANEL_LRMIX_CMP::C1()        libBizFw.so 0x37247
 *   VDF_PRM_DISP_GET_PANEL_COLOR_CMP::C1()        libBizFw.so 0x36c1d
 *
 * sizeof(VdfCh) is 40 bytes: the camera puts the object at frame+4 and the
 * reply structure at frame+44. The trace id lives at offset 36.
 *
 * Message layout, reverse engineered from libBizFw.so:
 *   SET_PANEL_LRMIX  cat 0x2001 id 0x0110 len 20 ver 1
 *                    byte[8] = mix value, byte[12] = second mix, u32[16] = slope
 *   GET_PANEL_LRMIX  cat 0x2001 id 0x0112 len  8 ver 1
 *                    reply 16 bytes: byte[8] = mix value, u32[12] = status
 *   GET_PANEL_OUT    cat 0x2001 id 0x010b len  8 ver 1
 *                    reply 20 bytes: byte[8..11] and byte[16..18] = panel state,
 *                    u32[12] = status
 *   SET_PANEL_COLOR  cat 0x2001 id 0x0104 len 12 ver 1
 *                    byte[8] = panel colour index, byte[9] = viewfinder index
 *
 * One press pushes ONE combination of (trace id, mix, slope). The combinations
 * are listed in SC_VARIANTS and the press counter picks the next one, so a
 * single cold boot can sweep the unknowns: which trace id the set message
 * needs, and whether the slope has to be non-zero for the panel to react.
 * A config file pins one exact combination instead of the sweep.
 *
 * Address resolution: libBizFw.so is loaded at a randomised address, so the
 * mod parses the live base of the library out of /proc/self/maps instead of
 * relying on the loader relocation table.
 */
#include <stdint.h>

/* ---- libBizFw.so entry points (ELF vaddr, Thumb bit included) ---------- */
#define BIZ_CMP_OUT_CTOR    0x0003727du
#define BIZ_CMP_LRMIX_CTOR  0x00037247u
#define BIZ_CMP_COLOR_CTOR  0x00036c1du
#define BIZ_VDFCH_CTOR      0x00037321u
#define BIZ_VDFCH_DTOR      0x00036b55u
#define BIZ_GET_PANEL_OUT   0x00037431u
#define BIZ_GET_PANEL_COLOR 0x00037ad1u
#define BIZ_SET_PANEL_COLOR 0x000379edu
#define BIZ_SET_PANEL_LRMIX 0x00037e75u
#define BIZ_GET_PANEL_LRMIX 0x00037f65u

#define SC_VDFCH_SIZE   40u

/* ---- VDF display message constants ------------------------------------ */
#define SC_CAT_DISP          0x2001u
#define SC_MID_SET_COLOR     0x0104u
#define SC_MID_GET_OUT       0x010bu
#define SC_MID_SET_LRMIX     0x0110u
#define SC_MID_GET_LRMIX     0x0112u
#define SC_LEN_SET_COLOR     12u
#define SC_LEN_SET_LRMIX     20u
#define SC_LEN_CMP_OUT       20u
#define SC_LEN_CMP_LRMIX     16u
#define SC_LEN_CMP_COLOR     16u
#define SC_VER               1u

/* ---- the sweep -------------------------------------------------------- */
struct sc_variant {
    uint32_t cid;      /* trace id in the VdfCh object */
    uint32_t mix;      /* byte[8] of the set message */
    uint32_t mix2;     /* byte[12] of the set message */
    uint32_t slope;    /* u32[16] of the set message */
};

static const struct sc_variant SC_VARIANTS[6] = {
    { 41, 0xff, 0x00, 0x00000000 },
    { 42, 0xff, 0x00, 0x00000000 },
    { 41, 0xff, 0x00, 0x00010000 },
    { 42, 0xff, 0x00, 0x00010000 },
    { 41, 0x00, 0x00, 0x00010000 },
    { 41, 0x80, 0x00, 0x00008000 },
};
#define SC_NVARIANTS (sizeof(SC_VARIANTS) / sizeof(SC_VARIANTS[0]))

#define SC_LOG_PATH  "/tmp_bt/mods/screen_cal.log"
#define SC_LOG_KEEP  "/tmp/screen_cal.log"
#define SC_CFG_KEEP  "/tmp/screen_cal.cfg"
#define SC_CFG_RAM   "/tmp_bt/mods/screen_cal.cfg"
#define SC_MAPS_PATH "/proc/self/maps"

/* ---- state ------------------------------------------------------------ */
struct sc_state {
    uint32_t magic;          /* 0x46534c31 makes the core show the text */
    char     text[72];
    uint32_t base;           /* live base of libBizFw.so */
    uint32_t press;          /* how often ON ran since the mod was loaded */
    uint32_t last_cid;
    uint32_t last_mix;
    uint32_t last_mix2;
    uint32_t last_slope;
    uint32_t base_mix;       /* byte[8] read back before the push */
    uint32_t base_mix_valid;
    uint32_t rc_get_out;
    uint32_t rc_get_lrmix;
    uint32_t rc_set_lrmix;
    uint32_t rc_get_color;
    uint32_t after_mix;      /* byte[8] read back after the push */
    uint32_t cfg_used;
    uint32_t reserved[4];
};

#define SC_MAGIC 0x46534c31u

extern uint32_t __smod_bss[] __attribute__((visibility("hidden"), aligned(4)));
#define SC ((volatile struct sc_state *)(void *)__smod_bss)

/* ---- tiny syscall layer (no libc) ------------------------------------- */
static long sc_sys3(long n, long a, long b, long c)
{
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    __asm__ volatile("mov r7, %1" "\n\t" "svc 0"
                     : "+r"(r0)
                     : "r"(n), "r"(r1), "r"(r2)
                     : "memory", "cc", "r7");
    return r0;
}

#define SC_SYS_OPEN  5
#define SC_SYS_READ  3
#define SC_SYS_WRITE 4
#define SC_SYS_CLOSE 6
#define SC_O_WRONLY  01
#define SC_O_CREAT   0100
#define SC_O_APPEND  02000
#define SC_O_TRUNC   01000

/* ---- string helpers --------------------------------------------------- */
static char *sc_put_str(char *d, const char *s)
{
    while (*s) { *d++ = *s++; }
    return d;
}

static char *sc_put_hex(char *d, uint32_t v, int digits)
{
    static const char hexd[] = "0123456789abcdef";
    for (int i = digits - 1; i >= 0; i--) {
        *d++ = hexd[(v >> (i * 4)) & 0xfu];
    }
    return d;
}

static void sc_set_text(const char *s)
{
    int i = 0;
    while (s[i] && i < 70) { SC->text[i] = s[i]; i++; }
    SC->text[i] = 0;
}

/* ---- logging ---------------------------------------------------------- */
/* The RAM tmpfs copy is lost on every reboot, so the trace is written to the
 * persistent vfat partition as well: that is the copy we read back after the
 * cold boot that a real test needs. */
static void sc_log_raw(const char *buf, int len)
{
    long fd = sc_sys3(SC_SYS_OPEN, (long)SC_LOG_PATH,
                      SC_O_WRONLY | SC_O_CREAT | SC_O_APPEND, 0644);
    if (fd >= 0) {
        sc_sys3(SC_SYS_WRITE, fd, (long)buf, (long)len);
        sc_sys3(SC_SYS_CLOSE, fd, 0, 0);
    }
    fd = sc_sys3(SC_SYS_OPEN, (long)SC_LOG_KEEP,
                 SC_O_WRONLY | SC_O_CREAT | SC_O_APPEND, 0644);
    if (fd >= 0) {
        sc_sys3(SC_SYS_WRITE, fd, (long)buf, (long)len);
        sc_sys3(SC_SYS_CLOSE, fd, 0, 0);
    }
}

static void sc_log(const char *tag, uint32_t a, uint32_t b)
{
    char buf[96];
    char *p = buf;
    p = sc_put_str(p, "screen_cal ");
    p = sc_put_str(p, tag);
    p = sc_put_str(p, " a=0x");
    p = sc_put_hex(p, a, 8);
    p = sc_put_str(p, " b=0x");
    p = sc_put_hex(p, b, 8);
    *p++ = 0x0a;
    sc_log_raw(buf, (int)(p - buf));
}

static void sc_log_bytes(const char *tag, const uint8_t *src, int n)
{
    char buf[256];
    char *p = buf;
    p = sc_put_str(p, "screen_cal ");
    p = sc_put_str(p, tag);
    for (int i = 0; i < n; i++) {
        *p++ = 0x20;
        p = sc_put_hex(p, src[i], 2);
        if ((i & 7u) == 7u) { *p++ = 0x0a; p = sc_put_str(p, "screen_cal   "); }
    }
    *p++ = 0x0a;
    sc_log_raw(buf, (int)(p - buf));
}

/* ---- /proc/self/maps parser ------------------------------------------- */
static int sc_has(const char *line, const char *needle)
{
    const char *p = line;
    while (*p) {
        const char *q = needle;
        while (*q && *p == *q) { p++; q++; }
        if (!*q) { return 1; }
        p++;
    }
    return 0;
}

static uint32_t sc_hex(const char **pp)
{
    const char *p = *pp;
    uint32_t v = 0;
    for (;;) {
        char c = *p++;
        uint32_t d;
        if (c >= 0x30 && c <= 0x39) { d = (uint32_t)(c - 0x30); }
        else if (c >= 0x61 && c <= 0x66) { d = (uint32_t)(c - 0x61 + 10); }
        else if (c >= 0x41 && c <= 0x46) { d = (uint32_t)(c - 0x41 + 10); }
        else { break; }
        v = (v << 4) | d;
    }
    *pp = p;
    return v;
}

/* The executable mapping of the library: the first r-xp segment starts at file
 * offset 0, and the ELF vaddr of the code equals that file offset. */
static uint32_t sc_map_line_base(const char *line, const char *name)
{
    if (!sc_has(line, name)) { return 0; }
    const char *p = line;
    uint32_t lo = sc_hex(&p);
    if (*p != 0x2d) { return 0; }
    p++;
    sc_hex(&p);
    while (*p == 0x20) { p++; }
    if (!p[0] || !p[1] || p[2] != 0x78) { return 0; }   /* perms[2] must be x */
    return lo;
}

static uint32_t sc_find_base(const char *name)
{
    long fd = sc_sys3(SC_SYS_OPEN, (long)SC_MAPS_PATH, 0, 0);
    if (fd < 0) { return 0; }
    char chunk[512];
    char line[256];
    int llen = 0;
    uint32_t base = 0;
    for (;;) {
        long n = sc_sys3(SC_SYS_READ, fd, (long)chunk, 512);
        if (n <= 0) { break; }
        for (long i = 0; i < n; i++) {
            char c = chunk[i];
            if (c == 0x0a) {
                line[llen] = 0;
                if (!base) { base = sc_map_line_base(line, name); }
                llen = 0;
            } else if (llen < 250) {
                line[llen++] = c;
            }
        }
    }
    sc_sys3(SC_SYS_CLOSE, fd, 0, 0);
    return base;
}

/* ---- config file ------------------------------------------------------ */
static uint32_t sc_cfg_value(const char *buf, int len, const char *key, uint32_t fallback, int *found)
{
    int klen = 0;
    while (key[klen]) { klen++; }
    for (int i = 0; i + klen < len; i++) {
        int j = 0;
        while (j < klen && buf[i + j] == key[j]) { j++; }
        if (j != klen) { continue; }
        if (i + klen < len && buf[i + klen] != 0x3d) { continue; }
        int p = i + klen + 1;
        uint32_t v = 0;
        int any = 0;
        while (p < len) {
            char c = buf[p];
            uint32_t d;
            if (c >= 0x30 && c <= 0x39) { d = (uint32_t)(c - 0x30); }
            else if (c >= 0x61 && c <= 0x66) { d = (uint32_t)(c - 0x61 + 10); }
            else if (c >= 0x41 && c <= 0x46) { d = (uint32_t)(c - 0x41 + 10); }
            else { break; }
            v = (v << 4) | d;
            any = 1;
            p++;
        }
        if (any) { *found = 1; return v; }
    }
    return fallback;
}

/* Reads the pinned combination from the config file. Returns 0 when there is
 * no config file, in which case the caller falls back to the sweep. */
static int sc_load_config(struct sc_variant *out)
{
    long fd = sc_sys3(SC_SYS_OPEN, (long)SC_CFG_KEEP, 0, 0);
    if (fd < 0) { fd = sc_sys3(SC_SYS_OPEN, (long)SC_CFG_RAM, 0, 0); }
    if (fd < 0) { return 0; }
    char buf[512];
    long n = sc_sys3(SC_SYS_READ, fd, (long)buf, 512);
    sc_sys3(SC_SYS_CLOSE, fd, 0, 0);
    if (n <= 0) { return 0; }
    int found = 0;
    struct sc_variant v;
    v.cid = 41u;
    v.mix = 0xffu;
    v.mix2 = 0x00u;
    v.slope = 0x00000000u;
    v.cid = sc_cfg_value(buf, (int)n, "cid", v.cid, &found);
    v.mix = sc_cfg_value(buf, (int)n, "mix", v.mix, &found);
    v.mix2 = sc_cfg_value(buf, (int)n, "mix2", v.mix2, &found);
    v.slope = sc_cfg_value(buf, (int)n, "slope", v.slope, &found);
    if (!found) { return 0; }
    *out = v;
    return 1;
}

/* ---- VDF message builders --------------------------------------------- */
static void sc_put_u16(uint8_t *b, uint32_t v)
{
    b[0] = (uint8_t)(v & 0xffu);
    b[1] = (uint8_t)((v >> 8) & 0xffu);
}

static void sc_put_u32(uint8_t *b, uint32_t v)
{
    b[0] = (uint8_t)(v & 0xffu);
    b[1] = (uint8_t)((v >> 8) & 0xffu);
    b[2] = (uint8_t)((v >> 16) & 0xffu);
    b[3] = (uint8_t)((v >> 24) & 0xffu);
}

static uint32_t sc_get_u32(const uint8_t *b)
{
    return (uint32_t)b[0] | ((uint32_t)b[1] << 8) |
           ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 24);
}

/* The VdfCh methods only read byte[8], byte[12] and u32[16] out of the set
 * structure, so the header of that structure does not matter. */
static void sc_build_set_lrmix(uint8_t *b, uint32_t mix, uint32_t mix2, uint32_t slope)
{
    for (int i = 0; i < 20; i++) { b[i] = 0; }
    sc_put_u16(b, SC_CAT_DISP);
    sc_put_u16(b + 2, SC_MID_SET_LRMIX);
    sc_put_u16(b + 4, SC_LEN_SET_LRMIX);
    sc_put_u16(b + 6, SC_VER);
    b[8] = (uint8_t)mix;
    b[12] = (uint8_t)mix2;
    sc_put_u32(b + 16, slope);
}

/* ---- the VdfCh session ------------------------------------------------ */
typedef void (*sc_ctor_fn)(void *self, unsigned cid);
typedef void (*sc_dtor_fn)(void *self);
typedef void (*sc_cmp_ctor_fn)(void *self);
typedef int  (*sc_get_out_fn)(void *self, void *cmp);
typedef int  (*sc_get_lrmix_fn)(void *self, void *cmp);
typedef int  (*sc_get_color_fn)(void *self, void *cmp);
typedef int  (*sc_set_lrmix_fn)(void *self, const void *param);

/* One full round trip on a fresh VdfCh with the given trace id: read the panel
 * state, optionally push the test values, read the panel state again. */
static void sc_session(uint32_t base, uint32_t cid, uint32_t mix, uint32_t mix2,
                       uint32_t slope, int push)
{
    uint8_t vdfch[SC_VDFCH_SIZE];
    uint8_t cmp[SC_LEN_CMP_OUT];
    uint8_t mixcmp[SC_LEN_CMP_LRMIX];
    uint8_t colcmp[SC_LEN_CMP_COLOR];
    uint8_t setbuf[SC_LEN_SET_LRMIX];
    sc_ctor_fn ctor = (sc_ctor_fn)(uintptr_t)(base + BIZ_VDFCH_CTOR);
    sc_dtor_fn dtor = (sc_dtor_fn)(uintptr_t)(base + BIZ_VDFCH_DTOR);
    sc_cmp_ctor_fn out_ctor = (sc_cmp_ctor_fn)(uintptr_t)(base + BIZ_CMP_OUT_CTOR);
    sc_cmp_ctor_fn lrmix_ctor = (sc_cmp_ctor_fn)(uintptr_t)(base + BIZ_CMP_LRMIX_CTOR);
    sc_cmp_ctor_fn color_ctor = (sc_cmp_ctor_fn)(uintptr_t)(base + BIZ_CMP_COLOR_CTOR);
    sc_get_out_fn get_out = (sc_get_out_fn)(uintptr_t)(base + BIZ_GET_PANEL_OUT);
    sc_get_lrmix_fn get_lrmix = (sc_get_lrmix_fn)(uintptr_t)(base + BIZ_GET_PANEL_LRMIX);
    sc_get_color_fn get_color = (sc_get_color_fn)(uintptr_t)(base + BIZ_GET_PANEL_COLOR);
    sc_set_lrmix_fn set_lrmix = (sc_set_lrmix_fn)(uintptr_t)(base + BIZ_SET_PANEL_LRMIX);

    for (int i = 0; i < (int)SC_VDFCH_SIZE; i++) { vdfch[i] = 0; }
    ctor((void *)vdfch, cid);

    for (int i = 0; i < (int)SC_LEN_CMP_OUT; i++) { cmp[i] = 0; }
    out_ctor((void *)cmp);
    SC->rc_get_out = (uint32_t)get_out((void *)vdfch, (void *)cmp);
    sc_log_bytes("out0", cmp, SC_LEN_CMP_OUT);

    for (int i = 0; i < (int)SC_LEN_CMP_LRMIX; i++) { mixcmp[i] = 0; }
    lrmix_ctor((void *)mixcmp);
    SC->rc_get_lrmix = (uint32_t)get_lrmix((void *)vdfch, (void *)mixcmp);
    sc_log_bytes("mix0", mixcmp, SC_LEN_CMP_LRMIX);
    sc_log("mix0st", sc_get_u32(mixcmp + 12), cid);
    SC->base_mix = mixcmp[8];
    SC->base_mix_valid = 1;

    for (int i = 0; i < (int)SC_LEN_CMP_COLOR; i++) { colcmp[i] = 0; }
    color_ctor((void *)colcmp);
    SC->rc_get_color = (uint32_t)get_color((void *)vdfch, (void *)colcmp);
    sc_log_bytes("col0", colcmp, SC_LEN_CMP_COLOR);

    if (push) {
        sc_build_set_lrmix(setbuf, mix, mix2, slope);
        SC->rc_set_lrmix = (uint32_t)set_lrmix((void *)vdfch, (void *)setbuf);
        sc_log("push", SC->rc_set_lrmix, (mix << 16) | (slope & 0xffffu));

        for (int i = 0; i < (int)SC_LEN_CMP_LRMIX; i++) { mixcmp[i] = 0; }
        lrmix_ctor((void *)mixcmp);
        (void)get_lrmix((void *)vdfch, (void *)mixcmp);
        SC->after_mix = mixcmp[8];
        sc_log_bytes("mix1", mixcmp, SC_LEN_CMP_LRMIX);
        sc_log("mix1st", sc_get_u32(mixcmp + 12), SC->after_mix);

        for (int i = 0; i < (int)SC_LEN_CMP_OUT; i++) { cmp[i] = 0; }
        out_ctor((void *)cmp);
        (void)get_out((void *)vdfch, (void *)cmp);
        sc_log_bytes("out1", cmp, SC_LEN_CMP_OUT);
    }

    dtor((void *)vdfch);
}

/* The first press of a boot starts a fresh trace; later presses append. */
static void sc_log_reset(void)
{
    long fd = sc_sys3(SC_SYS_OPEN, (long)SC_LOG_PATH,
                      SC_O_WRONLY | SC_O_CREAT | SC_O_TRUNC, 0644);
    if (fd >= 0) { sc_sys3(SC_SYS_CLOSE, fd, 0, 0); }
    fd = sc_sys3(SC_SYS_OPEN, (long)SC_LOG_KEEP,
                 SC_O_WRONLY | SC_O_CREAT | SC_O_TRUNC, 0644);
    if (fd >= 0) { sc_sys3(SC_SYS_CLOSE, fd, 0, 0); }
}

__attribute__((visibility("default")))
int sc_life(int on)
{
    SC->magic = SC_MAGIC;
    uint32_t base = SC->base;
    if (!base) {
        base = sc_find_base("/usr/lib/libBizFw.so");
        if (!base) { base = sc_find_base("libBizFw.so"); }
        SC->base = base;
    }
    if (!base) {
        sc_set_text("no libBizFw");
        sc_log("nobase", 0, 0);
        return -1;
    }
    if (on) {
        SC->press++;
        if (SC->press == 1u) { sc_log_reset(); }
        struct sc_variant v;
        /* No % here: gcc turns a modulo by a constant into a call to
         * __aeabi_uidivmod, and a mod cannot link libgcc. */
        uint32_t idx = SC->press - 1u;
        while (idx >= (uint32_t)SC_NVARIANTS) { idx -= (uint32_t)SC_NVARIANTS; }
        v = SC_VARIANTS[idx];
        if (sc_load_config(&v)) {
            SC->cfg_used = 1;
            idx = 0xffffu;
        }
        SC->last_cid = v.cid;
        SC->last_mix = v.mix;
        SC->last_mix2 = v.mix2;
        SC->last_slope = v.slope;
        sc_log("press", idx, SC->press);
        sc_log("cid", v.cid, (v.mix << 16) | v.mix2);
        sc_log("slope", v.slope, 0);
        sc_session(base, v.cid, v.mix, v.mix2, v.slope, 1);
        sc_set_text("mix pushed");
        return 0;
    }
    /* OFF puts the baseline mix value back. The slope has no read back, so
     * the cold boot that follows a test is the real reset. */
    if (SC->base_mix_valid) {
        uint32_t bmix = SC->base_mix;
        uint32_t bcid = SC->last_cid;
        uint32_t bmix2 = SC->last_mix2;
        uint32_t bslope = SC->last_slope;
        sc_log("restore", bmix, bcid);
        sc_session(base, bcid, bmix, bmix2, bslope, 1);
        SC->base_mix = bmix;
        SC->base_mix_valid = 1u;
    }
    sc_set_text("restored");
    return 0;
}
