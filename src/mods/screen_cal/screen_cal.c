/*
 * screen_cal.c - ScreenCal: rear screen colour calibration driver for the
 * Sony ILCE-7C (FW 2.00, 39119_05.2021111501).
 *
 * The camera reaches the display through the VDF display service in libBizFw.so.
 * Every panel parameter is a VdfCh method on one stack temporary VdfCh object,
 * exactly the way the camera itself uses it:
 *
 *   VdfCh::VdfCh(unsigned)                        libBizFw.so 0x37321
 *   VdfCh::~VdfCh()                               libBizFw.so 0x36b55
 *   VdfCh::getPanelOut(CMP&)                      libBizFw.so 0x37431
 *   VdfCh::getPanelColor(CMP&)                    libBizFw.so 0x37ad1
 *   VdfCh::getPanelBrightness(CMP&)               libBizFw.so 0x37901
 *   VdfCh::setPanelColor(SET const&)              libBizFw.so 0x379ed
 *   VdfCh::setPanelBrightness(SET const&)         libBizFw.so 0x37819
 *   VdfCh::setPanelBrightnessSlope(SET const&)    libBizFw.so 0x37ca9
 *   VdfCh::setPanelLRMix(SET const&)              libBizFw.so 0x37e75
 *   VDF_PRM_DISP_GET_PANEL_OUT_CMP::C1()          libBizFw.so 0x3727d
 *   VDF_PRM_DISP_GET_PANEL_LRMIX_CMP::C1()        libBizFw.so 0x37247
 *   VDF_PRM_DISP_GET_PANEL_COLOR_CMP::C1()        libBizFw.so 0x36c1d
 *   VDF_PRM_DISP_GET_PANEL_BRIGHTNESS_COMPC1()    libBizFw.so 0x36c03
 *
 * sizeof(VdfCh) is 40 bytes and the trace id lives at offset 36.
 *
 * Message layout, reverse engineered from libBizFw.so. Every setter builds
 * the header itself and only reads the payload out of the caller structure:
 *   SET_PANEL_BRIGHTNESS       cat 0x2001 id 0x0102 len 12 ver 1
 *                              byte[8] = panel brightness, byte[9] = viewfinder
 *   SET_PANEL_COLOR            cat 0x2001 id 0x0104 len 12 ver 1
 *                              byte[8] = panel colour index, byte[9] = viewfinder
 *   SET_PANEL_BRIGHTNESS_SLOPE cat 0x2001 id 0x010d len 12 ver 1
 *                              byte[8] = panel slope, byte[9] = viewfinder
 *   SET_PANEL_LRMIX            cat 0x2001 id 0x0110 len 20 ver 1
 *                              byte[8] = mix, byte[12] = second mix, u32[16] = slope
 *   GET_PANEL_OUT              cat 0x2001 id 0x010b len  8 ver 1, reply 20 bytes
 *   GET_PANEL_BRIGHTNESS       cat 0x2001 id 0x0107 len  8 ver 1, reply 16 bytes
 *                              byte[8] = panel brightness, byte[9] = viewfinder
 *   GET_PANEL_COLOR            cat 0x2001 id 0x0109 len  8 ver 1, reply 16 bytes
 *                              byte[8] = panel colour index, byte[9] = viewfinder
 *   GET_PANEL_LRMIX            cat 0x2001 id 0x0112 len  8 ver 1, reply 16 bytes
 *                              byte[8] = mix value, u32[12] = status
 *
 * All setters return 0 when the display service took the message and 1 when
 * it did not.
 *
 * That last sentence is only true for setPanelColor, which reports the
 * result of the send. setPanelBrightness and setPanelBrightnessSlope return
 * the category id of the message they built, so their return code says
 * nothing about the result and must not be read as a rejection.
 *
 * The channel id of the VdfCh object decides whether the display service
 * sees the message at all. The service answers on channel 41. A setter that
 * runs on another channel is silently dropped: the send still succeeds and
 * the panel never changes.
 *
 * One press pushes ONE variant and leaves it applied. The variants are listed
 * in SC_VARIANTS and the press counter picks the next one, so a single cold
 * boot sweeps the candidates: which panel parameter the display service really
 * applies, and what it stores for it. Every press reads the panel state back
 * afterwards, so the log alone says whether the service accepted a value even
 * when nobody is looking at the screen.
 *
 * Before a variant is pushed, the baseline is written back, so that every
 * press shows exactly one delta against the unmodified panel. The baseline is
 * the brightness that was read on the first press, the colour index pair the
 * camera itself uses at start up (3 for the panel, 7 for the viewfinder), and
 * the LR mix value that was read on the first press.
 *
 * The mod is packed as an ACTION without an off entry. The core then calls
 * on(1) again on every press instead of toggling the mod off and on again,
 * which is what keeps the press counter and the pushed value alive: with an
 * off entry the core reloaded the mod on the next press, which zeroed the bss
 * area, and the off callback put the baseline value straight back. That is
 * why the first version of this mod never changed anything on screen.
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
#define BIZ_CMP_BRIGHT_CTOR 0x00036c03u
#define BIZ_VDFCH_CTOR      0x00037321u
#define BIZ_VDFCH_DTOR      0x00036b55u
#define BIZ_GET_PANEL_OUT   0x00037431u
#define BIZ_GET_PANEL_COLOR 0x00037ad1u
#define BIZ_GET_PANEL_BRIGHTNESS 0x00037901u
#define BIZ_SET_PANEL_COLOR 0x000379edu
#define BIZ_SET_PANEL_BRIGHTNESS 0x00037819u
#define BIZ_SET_PANEL_SLOPE 0x00037ca9u
#define BIZ_SET_PANEL_LRMIX 0x00037e75u
#define BIZ_GET_PANEL_LRMIX 0x00037f65u
#define BIZ_SET_PANEL_OUT 0x00037349u
/* setDisplayQuality (0x010e) FREEZES the camera on the a7C: the log stops
 * inside the call itself. It is deliberately not referenced anywhere. */

#define SC_VDFCH_SIZE   40u

/* ---- VDF display message constants ------------------------------------ */
#define SC_CAT_DISP          0x2001u
#define SC_MID_SET_BRIGHT    0x0102u
#define SC_MID_SET_COLOR     0x0104u
#define SC_MID_GET_BRIGHT    0x0107u
#define SC_MID_GET_COLOR     0x0109u
#define SC_MID_GET_OUT       0x010bu
#define SC_MID_SET_SLOPE     0x010du
#define SC_MID_SET_LRMIX     0x0110u
#define SC_MID_GET_LRMIX     0x0112u
#define SC_LEN_SET_LRMIX     20u
#define SC_LEN_SET_PAIR      16u
#define SC_LEN_CMP_OUT       20u
#define SC_LEN_CMP_LRMIX     16u
#define SC_LEN_CMP_COLOR     16u
#define SC_LEN_CMP_BRIGHT    16u
#define SC_VER               1u

/* The colour index pair the camera writes into the panel at start up. */
#define SC_BASE_PANEL_COLOR  3u
#define SC_BASE_EVF_COLOR    7u

/* ---- the sweep -------------------------------------------------------- */
#define SC_K_BRIGHT 0u
#define SC_K_COLOR  1u
#define SC_K_SLOPE  2u
#define SC_K_LRMIX  3u
#define SC_K_BASE   4u
#define SC_K_OUT    5u

struct sc_variant {
    uint32_t kind;
    uint32_t cid;
    uint32_t a;
    uint32_t b;
    uint32_t c;
};

/*
 * The sweep.
 *
 * The channel id is the point of this round. The display service answers on
 * channel 41 - every getter works there - but the previous round ran the
 * pair setters on channel 42, where the service dropped the messages. Only
 * the LR mix entry, the one that used 41, had any effect: it was written
 * and it was read back. The first entry is the control group that repeats a
 * working write on channel 42, so the log can prove which of the two
 * differences mattered.
 *
 * The brightness values are small on purpose. The service reads the panel
 * brightness back as 6 for the screen and 4 for the viewfinder, so the
 * value is a step index and not a percentage.
 *
 * The colour index the camera writes at start up is 3 for the panel and 7
 * for the viewfinder, but the service reads 7 and 7 back, so the whole
 * index range is swept with the viewfinder held at 7.
 *
 * The panel out command (0x0100) is the one that carries the colour
 * temperature on the RTOS side, and the display quality command (0x010e) is
 * the only other display parameter the camera never drives itself. Their
 * payload bytes are swept around the value the panel out read back,
 * which is 1, 0, 0.
 */
static const struct sc_variant SC_VARIANTS[24] = {
    /* control group: the channel that dropped it before */
    { SC_K_BRIGHT, 42u, 0x02u, 0x02u, 0x00000000u },
    /* the brightness steps the service accepts (1..3) */
    { SC_K_BRIGHT, 41u, 0x03u, 0x03u, 0x00000000u },
    { SC_K_BRIGHT, 41u, 0x02u, 0x02u, 0x00000000u },
    { SC_K_BRIGHT, 41u, 0x01u, 0x01u, 0x00000000u },
    { SC_K_BRIGHT, 41u, 0x04u, 0x04u, 0x00000000u },
    /* the panel colour index, both targets at the same value */
    { SC_K_COLOR, 41u, 0x00u, 0x00u, 0x00000000u },
    { SC_K_COLOR, 41u, 0x01u, 0x01u, 0x00000000u },
    { SC_K_COLOR, 41u, 0x02u, 0x02u, 0x00000000u },
    { SC_K_COLOR, 41u, 0x03u, 0x03u, 0x00000000u },
    { SC_K_COLOR, 41u, 0x04u, 0x04u, 0x00000000u },
    { SC_K_COLOR, 41u, 0x05u, 0x05u, 0x00000000u },
    { SC_K_COLOR, 41u, 0x06u, 0x06u, 0x00000000u },
    /* the mix, the one write the service took before */
    { SC_K_LRMIX, 41u, 0xffu, 0x00u, 0x00000000u },
    /* the panel out command: byte 8 is the on/off flag and byte 9
     * is the candidate colour temperature */
    { SC_K_OUT, 41u, 0x01u, 0x00u, 0x00000000u },
    { SC_K_OUT, 41u, 0x01u, 0x01u, 0x00000000u },
    { SC_K_OUT, 41u, 0x01u, 0x02u, 0x00000000u },
    { SC_K_OUT, 41u, 0x01u, 0x03u, 0x00000000u },
    { SC_K_OUT, 41u, 0x01u, 0x04u, 0x00000000u },
    { SC_K_OUT, 41u, 0x01u, 0x05u, 0x00000000u },
    { SC_K_OUT, 41u, 0x01u, 0x06u, 0x00000000u },
    { SC_K_OUT, 41u, 0x01u, 0x07u, 0x00000000u },
    { SC_K_OUT, 41u, 0x01u, 0x00u, 0x00000001u },
    { SC_K_OUT, 41u, 0x01u, 0x00u, 0x00000002u },
    { SC_K_BASE, 41u, 0x00u, 0x00u, 0x00000000u },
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
    uint32_t last_kind;
    uint32_t last_a;
    uint32_t last_b;
    uint32_t last_c;
    uint32_t base_mix;       /* byte[8] of the LR mix read on the first press */
    uint32_t base_br0;       /* byte[8] of the brightness read on the first press */
    uint32_t base_br1;       /* byte[9] of the brightness read on the first press */
    uint32_t base_valid;
    uint32_t rc_get_out;
    uint32_t rc_get_lrmix;
    uint32_t rc_get_color;
    uint32_t rc_get_bright;
    uint32_t rc_restore;
    uint32_t rc_set;
    uint32_t after_mix;      /* byte[8] read back after the push */
    uint32_t after_col0;
    uint32_t after_col1;
    uint32_t after_br0;
    uint32_t after_br1;
    uint32_t cfg_used;
    uint32_t map_rc;         /* open() result of /proc/self/maps */
    uint32_t map_bytes;      /* bytes read out of the maps file */
    uint32_t elf_ok;         /* the base really starts with the ELF magic */
    uint32_t base_col0;
    uint32_t base_col1;
    uint32_t auto_run;       /* the worker thread is running */
    uint32_t auto_idx;       /* the variant the worker is on */
    uint32_t auto_cycles;    /* how many times the table was walked */
    uint32_t auto_captured;  /* the baseline was taken */
    uint32_t obj_base;       /* live base of libObj.so */
    uint32_t reserved[1];
};

#define SC_MAGIC 0x46534c31u

extern uint32_t __smod_bss[] __attribute__((visibility("hidden"), aligned(4)));
#define SC ((volatile struct sc_state *)(void *)__smod_bss)

/* ---- tiny syscall layer (no libc) ------------------------------------- *
 *
 * The wrappers are noinline leaves on purpose. When the maps parser lived in
 * the same function as the inline asm, gcc hoisted the "the needle is not
 * null" check of the inlined parse helper into a register that the asm had
 * already overwritten with the open() flags: the search was then skipped for
 * every line, the library base came out as 0, and the mod silently did
 * nothing at all. Keeping the asm out of the parsing function removes that
 * whole class of miscompile. The focus bracket mod uses the same shape.
 */
#define SC_SYS_OPEN  5
#define SC_SYS_READ  3
#define SC_SYS_WRITE 4
#define SC_SYS_CLOSE 6
#define SC_O_WRONLY  01
#define SC_O_CREAT   0100
#define SC_O_APPEND  02000
#define SC_O_TRUNC   01000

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

static __attribute__((noinline)) long sc_open_flags(const char *path, long flags, long mode)
{
    return sc_sys3(SC_SYS_OPEN, (long)path, flags, mode);
}

static __attribute__((noinline)) long sc_read_fd(long fd, void *buf, long n)
{
    return sc_sys3(SC_SYS_READ, fd, (long)buf, n);
}

static __attribute__((noinline)) long sc_write_fd(long fd, const void *buf, long n)
{
    return sc_sys3(SC_SYS_WRITE, fd, (long)buf, n);
}

static __attribute__((noinline)) void sc_close_fd(long fd)
{
    sc_sys3(SC_SYS_CLOSE, fd, 0, 0);
}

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

/* Decimal without a division: a mod cannot link libgcc, and gcc turns a
 * modulo or a division into __aeabi_uidivmod even at -Os. */
static const uint32_t SC_DEC[10] = {
    1000000000u, 100000000u, 10000000u, 1000000u, 100000u,
    10000u, 1000u, 100u, 10u, 1u
};

static char *sc_put_dec(char *d, uint32_t v)
{
    int started = 0;
    for (int i = 0; i < 10; i++) {
        uint32_t step = SC_DEC[i];
        uint32_t digit = 0;
        while (v >= step) { v -= step; digit++; }
        if (digit || started || i == 9) {
            *d++ = (char)('0' + digit);
            started = 1;
        }
    }
    return d;
}

static void sc_set_text(const char *s)
{
    int i = 0;
    while (s[i] && i < 70) { SC->text[i] = s[i]; i++; }
    SC->text[i] = 0;
}

/* The row text of the mod shows which variant is live, so a test can be
 * reported by name instead of by press count. */
static void sc_set_step_text(uint32_t idx, uint32_t total, uint32_t kind,
                             uint32_t a, uint32_t b)
{
    char buf[72];
    char *p = buf;
    p = sc_put_str(p, "SC");
    p = sc_put_dec(p, idx + 1u);
    p = sc_put_str(p, "/");
    p = sc_put_dec(p, total);
    p = sc_put_str(p, " K");
    p = sc_put_dec(p, kind);
    p = sc_put_str(p, " ");
    p = sc_put_hex(p, a, 2);
    p = sc_put_str(p, "/");
    p = sc_put_hex(p, b, 2);
    *p = 0;
    sc_set_text(buf);
}

/* ---- logging ---------------------------------------------------------- */
/* The RAM tmpfs copy is lost on every reboot, so the trace is written to the
 * persistent vfat partition as well: that is the copy we read back after the
 * cold boot that a real test needs. */
static void sc_log_raw(const char *buf, int len)
{
    long fd = sc_open_flags(SC_LOG_PATH, SC_O_WRONLY | SC_O_CREAT | SC_O_APPEND, 0644);
    if (fd >= 0) {
        sc_write_fd(fd, buf, (long)len);
        sc_close_fd(fd);
    }
    fd = sc_open_flags(SC_LOG_KEEP, SC_O_WRONLY | SC_O_CREAT | SC_O_APPEND, 0644);
    if (fd >= 0) {
        sc_write_fd(fd, buf, (long)len);
        sc_close_fd(fd);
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

/* ---- /proc/self/maps parser ------------------------------------------- *
 *
 * The needle is a literal inside this function and every syscall goes through
 * a noinline leaf, so no value has to survive an inline asm block. Both
 * matter: the first version let gcc hoist the null check of the needle into
 * a register that the open() flags had just overwritten, so the search never
 * ran and the base came out as 0.
 */
static int sc_str_eq(const char *a, const char *b)
{
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}

/* Is the needle anywhere in the line? */
static int sc_line_has(const char *line, const char *needle)
{
    const char *p = line;
    while (*p) {
        if (sc_str_eq(p, needle)) { return 1; }
        p++;
    }
    return 0;
}

/* The start address of the executable mapping of a maps line. The first
 * r-xp segment starts at file offset 0 and the ELF vaddr of the code equals
 * that file offset. */
static uint32_t sc_line_base(const char *line)
{
    const char *p = line;
    uint32_t v = 0;
    int any = 0;
    while (*p) {
        char c = *p;
        uint32_t d;
        if (c >= 0x30 && c <= 0x39) { d = (uint32_t)(c - 0x30); }
        else if (c >= 0x61 && c <= 0x66) { d = (uint32_t)(c - 0x61 + 10); }
        else if (c >= 0x41 && c <= 0x46) { d = (uint32_t)(c - 0x41 + 10); }
        else { break; }
        v = (v << 4) | d;
        any = 1;
        p++;
    }
    if (!any || *p != 0x2d) { return 0; }
    while (*p && *p != 0x20) { p++; }     /* the high end of the range */
    while (*p == 0x20) { p++; }
    if (p[0] != 0x72 || p[1] != 0x2d || p[2] != 0x78) { return 0; }  /* r-x */
    return v;
}

static uint32_t sc_find_base(void)
{
    char chunk[4096];
    char line[256];
    long used = 0;
    uint32_t base = 0;
    long fd = sc_open_flags(SC_MAPS_PATH, 0, 0);
    SC->map_rc = (uint32_t)fd;
    if (fd < 0) { return 0; }
    for (;;) {
        long n = sc_read_fd(fd, chunk, (long)sizeof(chunk));
        if (n <= 0) { break; }
        SC->map_bytes += (uint32_t)n;
        for (long i = 0; i < n; i++) {
            char c = chunk[i];
            if (c == 0x0a) {
                line[used] = 0;
                used = 0;
                if (sc_line_has(line, "libBizFw.so")) {
                    base = sc_line_base(line);
                    if (base) { break; }
                }
            } else if (used < (long)sizeof(line) - 1) {
                line[used++] = c;
            }
        }
        if (base) { break; }
    }
    sc_close_fd(fd);
    return base;
}

/* The first bytes of the mapping must be the ELF header. That turns a wrong
 * base into a visible log line instead of a crash on a bad jump. */
static uint32_t sc_elf_ok(uint32_t base)
{
    if (base < 0x03000000u || base > 0x0a000000u) { return 0; }
    const volatile uint32_t *h = (const volatile uint32_t *)(uintptr_t)base;
    return (*h == 0x464c457fu) ? 1u : 0u;    /* "\x7fELF" */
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

static int sc_cfg_get(const char *buf, int len, const char *key, uint32_t *out)
{
    int found = 0;
    uint32_t v = sc_cfg_value(buf, len, key, 0u, &found);
    if (!found) { return 0; }
    *out = v;
    return 1;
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
    uint32_t tmp = 0;
    struct sc_variant v;
    v.kind = SC_K_LRMIX;
    v.cid = 41u;
    v.a = 0xffu;
    v.b = 0x00u;
    v.c = 0x00000000u;
    if (sc_cfg_get(buf, (int)n, "kind", &tmp)) { v.kind = tmp; found = 1; }
    if (sc_cfg_get(buf, (int)n, "cid", &tmp)) { v.cid = tmp; found = 1; }
    if (sc_cfg_get(buf, (int)n, "a", &tmp)) { v.a = tmp; found = 1; }
    if (sc_cfg_get(buf, (int)n, "b", &tmp)) { v.b = tmp; found = 1; }
    if (sc_cfg_get(buf, (int)n, "c", &tmp)) { v.c = tmp; found = 1; }
    if (sc_cfg_get(buf, (int)n, "mix", &tmp)) { v.kind = SC_K_LRMIX; v.a = tmp; found = 1; }
    if (sc_cfg_get(buf, (int)n, "mix2", &tmp)) { v.b = tmp; found = 1; }
    if (sc_cfg_get(buf, (int)n, "slope", &tmp)) { v.c = tmp; found = 1; }
    if (!found) { return 0; }
    /* Field by field: a struct assignment can become a memcpy call, and a
     * mod cannot link libgcc. */
    out->kind = v.kind;
    out->cid = v.cid;
    out->a = v.a;
    out->b = v.b;
    out->c = v.c;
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

static void sc_zero(void *p, uint32_t n)
{
    uint8_t *d = (uint8_t *)p;
    for (uint32_t i = 0; i < n; i++) { d[i] = 0; }
}

/* The VdfCh methods only read byte[8], byte[12] and u32[16] out of the set
 * structure, so the header of that structure does not matter. */
static void sc_build_set_lrmix(uint8_t *b, uint32_t mix, uint32_t mix2, uint32_t slope)
{
    sc_zero(b, SC_LEN_SET_LRMIX);
    sc_put_u16(b, SC_CAT_DISP);
    sc_put_u16(b + 2, SC_MID_SET_LRMIX);
    sc_put_u16(b + 4, SC_LEN_SET_LRMIX);
    sc_put_u16(b + 6, SC_VER);
    b[8] = (uint8_t)mix;
    b[12] = (uint8_t)mix2;
    sc_put_u32(b + 16, slope);
}

/* The pair setters take the panel value in byte[8] and the viewfinder value
 * in byte[9] and rebuild the header themselves. */
static void sc_build_set_pair(uint8_t *b, uint32_t a, uint32_t b2)
{
    sc_zero(b, SC_LEN_SET_PAIR);
    b[8] = (uint8_t)a;
    b[9] = (uint8_t)b2;
}

/* The panel out command takes three payload bytes, the display quality
 * command only looks at the first one. */
static void sc_build_set_triple(uint8_t *b, uint32_t a, uint32_t b2, uint32_t c)
{
    sc_zero(b, SC_LEN_SET_PAIR);
    b[8] = (uint8_t)a;
    b[9] = (uint8_t)b2;
    b[10] = (uint8_t)c;
}

/* ---- the VdfCh session ------------------------------------------------ */
typedef void (*sc_ctor_fn)(void *self, unsigned cid);
typedef void (*sc_dtor_fn)(void *self);
typedef void (*sc_cmp_ctor_fn)(void *self);
typedef int  (*sc_get_out_fn)(void *self, void *cmp);
typedef int  (*sc_get_lrmix_fn)(void *self, void *cmp);
typedef int  (*sc_get_color_fn)(void *self, void *cmp);
typedef int  (*sc_get_bright_fn)(void *self, void *cmp);
typedef int  (*sc_set_lrmix_fn)(void *self, const void *param);
typedef int  (*sc_set_pair_fn)(void *self, const void *param);

/* One full round trip on a fresh VdfCh: read the panel state, put the
 * baseline back, push the test values, read the panel state again. */
static void sc_session(uint32_t base, const struct sc_variant *v, int capture)
{
    uint8_t vg[SC_VDFCH_SIZE];
    uint8_t vs[SC_VDFCH_SIZE];
    uint8_t out[SC_LEN_CMP_OUT];
    uint8_t lrmix[SC_LEN_CMP_LRMIX];
    uint8_t color[SC_LEN_CMP_COLOR];
    uint8_t bright[SC_LEN_CMP_BRIGHT];
    uint8_t setbuf[SC_LEN_SET_LRMIX];

    sc_ctor_fn ctor = (sc_ctor_fn)(uintptr_t)(base + BIZ_VDFCH_CTOR);
    sc_dtor_fn dtor = (sc_dtor_fn)(uintptr_t)(base + BIZ_VDFCH_DTOR);
    sc_cmp_ctor_fn out_ctor = (sc_cmp_ctor_fn)(uintptr_t)(base + BIZ_CMP_OUT_CTOR);
    sc_cmp_ctor_fn lrmix_ctor = (sc_cmp_ctor_fn)(uintptr_t)(base + BIZ_CMP_LRMIX_CTOR);
    sc_cmp_ctor_fn color_ctor = (sc_cmp_ctor_fn)(uintptr_t)(base + BIZ_CMP_COLOR_CTOR);
    sc_cmp_ctor_fn bright_ctor = (sc_cmp_ctor_fn)(uintptr_t)(base + BIZ_CMP_BRIGHT_CTOR);
    sc_get_out_fn get_out = (sc_get_out_fn)(uintptr_t)(base + BIZ_GET_PANEL_OUT);
    sc_get_lrmix_fn get_lrmix = (sc_get_lrmix_fn)(uintptr_t)(base + BIZ_GET_PANEL_LRMIX);
    sc_get_color_fn get_color = (sc_get_color_fn)(uintptr_t)(base + BIZ_GET_PANEL_COLOR);
    sc_get_bright_fn get_bright = (sc_get_bright_fn)(uintptr_t)(base + BIZ_GET_PANEL_BRIGHTNESS);
    sc_set_lrmix_fn set_lrmix = (sc_set_lrmix_fn)(uintptr_t)(base + BIZ_SET_PANEL_LRMIX);
    sc_set_pair_fn set_color = (sc_set_pair_fn)(uintptr_t)(base + BIZ_SET_PANEL_COLOR);
    sc_set_pair_fn set_bright = (sc_set_pair_fn)(uintptr_t)(base + BIZ_SET_PANEL_BRIGHTNESS);
    sc_set_pair_fn set_slope = (sc_set_pair_fn)(uintptr_t)(base + BIZ_SET_PANEL_SLOPE);
    sc_set_pair_fn set_out = (sc_set_pair_fn)(uintptr_t)(base + BIZ_SET_PANEL_OUT);

    sc_zero(vg, SC_VDFCH_SIZE);
    sc_zero(vs, SC_VDFCH_SIZE);
    ctor(vg, 41u);
    ctor(vs, v->cid);

    /* ---- the state before the push ---- */
    sc_zero(out, SC_LEN_CMP_OUT);
    out_ctor(out);
    SC->rc_get_out = (uint32_t)get_out(vg, out);
    sc_log_bytes("out0", out, SC_LEN_CMP_OUT);

    sc_zero(lrmix, SC_LEN_CMP_LRMIX);
    lrmix_ctor(lrmix);
    SC->rc_get_lrmix = (uint32_t)get_lrmix(vg, lrmix);
    sc_log_bytes("mix0", lrmix, SC_LEN_CMP_LRMIX);

    sc_zero(color, SC_LEN_CMP_COLOR);
    color_ctor(color);
    SC->rc_get_color = (uint32_t)get_color(vg, color);
    sc_log_bytes("col0", color, SC_LEN_CMP_COLOR);
    sc_log("colv0", color[8], color[9]);

    sc_zero(bright, SC_LEN_CMP_BRIGHT);
    bright_ctor(bright);
    SC->rc_get_bright = (uint32_t)get_bright(vg, bright);
    sc_log_bytes("brt0", bright, SC_LEN_CMP_BRIGHT);
    sc_log("brtv0", bright[8], bright[9]);

    /* The baseline is only taken on the first press. On every later press the
     * panel already carries the value of the previous variant, so reading it
     * again would make the baseline drift. */
    if (capture) {
        SC->base_mix = lrmix[8];
        SC->base_br0 = bright[8];
        SC->base_br1 = bright[9];
        SC->base_col0 = color[8];
        SC->base_col1 = color[9];
        SC->base_valid = 1u;
    }

    /* ---- put the baseline back ---- */
    SC->rc_restore = 0xffffffffu;
    if (SC->base_valid) {
        sc_build_set_pair(setbuf, SC->base_br0, SC->base_br1);
        SC->rc_restore = (uint32_t)set_bright(vs, setbuf);
        if (SC->base_valid) {
            sc_build_set_pair(setbuf, SC->base_col0, SC->base_col1);
        } else {
            sc_build_set_pair(setbuf, SC_BASE_PANEL_COLOR, SC_BASE_EVF_COLOR);
        }
        (void)set_color(vs, setbuf);
        if (v->kind != SC_K_LRMIX) {
            sc_build_set_lrmix(setbuf, SC->base_mix, 0u, 0u);
            (void)set_lrmix(vs, setbuf);
        }
    }
    sc_log("rest", SC->rc_restore, SC->base_valid);

    /* ---- the push ---- */
    SC->rc_set = 0xffffffffu;
    if (v->kind == SC_K_BRIGHT) {
        sc_build_set_pair(setbuf, v->a, v->b);
        SC->rc_set = (uint32_t)set_bright(vs, setbuf);
    } else if (v->kind == SC_K_COLOR) {
        sc_build_set_pair(setbuf, v->a, v->b);
        SC->rc_set = (uint32_t)set_color(vs, setbuf);
    } else if (v->kind == SC_K_SLOPE) {
        sc_build_set_pair(setbuf, v->a, v->b);
        SC->rc_set = (uint32_t)set_slope(vs, setbuf);
    } else if (v->kind == SC_K_LRMIX) {
        sc_build_set_lrmix(setbuf, v->a, v->b, v->c);
        SC->rc_set = (uint32_t)set_lrmix(vs, setbuf);
    } else if (v->kind == SC_K_OUT) {
        sc_build_set_triple(setbuf, v->a, v->b, v->c);
        SC->rc_set = (uint32_t)set_out(vs, setbuf);
} else if (v->kind == 99u) {
    } else if (v->kind == SC_K_BASE) {
        /* Nothing new: the restore above already put everything back. */
        SC->rc_set = 0u;
    }
    sc_log("set", SC->rc_set, v->kind);
    sc_log_bytes("sent", setbuf, SC_LEN_SET_PAIR);

    /* ---- the state after the push ---- */
    sc_zero(out, SC_LEN_CMP_OUT);
    out_ctor(out);
    (void)get_out(vg, out);
    sc_log_bytes("out1", out, SC_LEN_CMP_OUT);

    sc_zero(lrmix, SC_LEN_CMP_LRMIX);
    lrmix_ctor(lrmix);
    (void)get_lrmix(vg, lrmix);
    SC->after_mix = lrmix[8];
    sc_log_bytes("mix1", lrmix, SC_LEN_CMP_LRMIX);

    sc_zero(color, SC_LEN_CMP_COLOR);
    color_ctor(color);
    (void)get_color(vg, color);
    SC->after_col0 = color[8];
    SC->after_col1 = color[9];
    sc_log_bytes("col1", color, SC_LEN_CMP_COLOR);
    sc_log("colv1", SC->after_col0, SC->after_col1);

    sc_zero(bright, SC_LEN_CMP_BRIGHT);
    bright_ctor(bright);
    (void)get_bright(vg, bright);
    SC->after_br0 = bright[8];
    SC->after_br1 = bright[9];
    sc_log_bytes("brt1", bright, SC_LEN_CMP_BRIGHT);
    sc_log("brtv1", SC->after_br0, SC->after_br1);

    dtor(vg);
    dtor(vs);
}

/* The first press of a boot starts a fresh trace; later presses append. */
static void sc_log_reset(void)
{
    /* The RAM copy is per boot and is thrown away. The persistent copy is
     * never truncated: a mistake on the camera must not destroy the trace
     * of the session that produced it. The session is marked instead. */
    long fd = sc_open_flags(SC_LOG_PATH, SC_O_WRONLY | SC_O_CREAT | SC_O_TRUNC, 0644);
    if (fd >= 0) { sc_close_fd(fd); }
    sc_log_raw("=== new session ===\n", 20);
}

/* ---- the auto cycle ----------------------------------------------------
 *
 * One press starts a worker thread that walks the variant table on its own,
 * one variant every few seconds. The user then only has to watch the live
 * view: every step is logged with the uptime of the camera, so a change that
 * was seen at a certain moment can be matched to the variant that was live
 * at that moment.
 *
 * The thread comes out of libObj.so: pthread_create is read from the GOT slot
 * the loader filled in, the same way the focus bracket mod starts its own
 * worker.
 */
#define NR_NANOSLEEP 162
#define GOT_PTHREAD_CREATE 0x013D065Cu
#define SC_DWELL_S 6u
#define SC_MAX_CYCLES 3u

/* The live base of libObj.so. The needle is a literal in its own function, so
 * this parser keeps the shape the build gate checks. */
static __attribute__((noinline)) uint32_t sc_find_base_obj(void)
{
    char chunk[4096];
    char line[256];
    long used = 0;
    uint32_t base = 0;
    long fd = sc_open_flags(SC_MAPS_PATH, 0, 0);
    if (fd < 0) { return 0; }
    for (;;) {
        long n = sc_read_fd(fd, chunk, (long)sizeof(chunk));
        if (n <= 0) { break; }
        for (long i = 0; i < n; i++) {
            char c = chunk[i];
            if (c == 0x0a) {
                line[used] = 0;
                used = 0;
                if (sc_line_has(line, "libObj.so")) {
                    base = sc_line_base(line);
                    if (base) { break; }
                }
            } else if (used < (long)sizeof(line) - 1) {
                line[used++] = c;
            }
        }
        if (base) { break; }
    }
    sc_close_fd(fd);
    return base;
}

/* Sleep with the nanosleep syscall. No division: a mod cannot link libgcc,
 * so every number here is computed without one. */
static void sc_sleep_s(uint32_t sec)
{
    long ts[2];
    ts[0] = (long)sec;
    ts[1] = 0;
    sc_sys3(NR_NANOSLEEP, (long)ts, 0, 0);
}

/* The uptime of the camera in whole seconds, so the log can be lined up with
 * what the user saw. */
static uint32_t sc_uptime(void)
{
    char buf[32];
    uint32_t v = 0;
    long fd = sc_open_flags("/proc/uptime", 0, 0);
    if (fd < 0) { return 0; }
    long n = sc_read_fd(fd, buf, (long)sizeof(buf));
    sc_close_fd(fd);
    if (n <= 0) { return 0; }
    for (long i = 0; i < n; i++) {
        char c = buf[i];
        if (c >= 0x30 && c <= 0x39) { v = v * 10u + (uint32_t)(c - 0x30); }
        else { break; }
    }
    return v;
}

static void *sc_worker(void *arg)
{
    uint32_t base = SC->base;
    uint32_t idx = 0;
    (void)arg;
    for (;;) {
        struct sc_variant v;
        v.kind = SC_VARIANTS[idx].kind;
        v.cid = SC_VARIANTS[idx].cid;
        v.a = SC_VARIANTS[idx].a;
        v.b = SC_VARIANTS[idx].b;
        v.c = SC_VARIANTS[idx].c;
        if (sc_load_config(&v)) { SC->cfg_used = 1; } else { SC->cfg_used = 0; }
        SC->auto_idx = idx;
        sc_set_step_text(idx, (uint32_t)SC_NVARIANTS, v.kind, v.a, v.b);
        sc_log("up", sc_uptime(), idx);
        sc_log("auto", idx, SC->auto_cycles);
        sc_session(base, &v, SC->auto_captured == 0u);
        SC->auto_captured = 1u;
        sc_sleep_s(SC_DWELL_S);
        idx++;
        while (idx >= (uint32_t)SC_NVARIANTS) {
            idx -= (uint32_t)SC_NVARIANTS;
            SC->auto_cycles++;
            if (SC->auto_cycles >= SC_MAX_CYCLES) {
                sc_log("auto_done", SC->auto_cycles, SC->auto_idx);
                SC->auto_run = 0;
                sc_set_text("SC done");
                return 0;
            }
        }
    }
}

static int sc_start_auto(void)
{
    int (*pthread_create)(uint32_t *, const void *, void *(*)(void *), void *);
    uint32_t th = 0;
    uint32_t obj = SC->obj_base;
    if (!obj) {
        obj = sc_find_base_obj();
        SC->obj_base = obj;
    }
    if (!obj) { return -1; }
    pthread_create = (int (*)(uint32_t *, const void *, void *(*)(void *), void *))
                     *(volatile uint32_t *)(uintptr_t)(obj + GOT_PTHREAD_CREATE);
    if (!pthread_create) { return -2; }
    if (pthread_create(&th, 0, sc_worker, 0)) { return -3; }
    SC->auto_run = 1;
    SC->auto_captured = 0;
    SC->auto_cycles = 0;
    return 0;
}
__attribute__((visibility("default")))
int sc_life(int on)
{
    SC->magic = SC_MAGIC;
    if (on) {
        SC->press++;
        /* The trace is truncated here, before anything is written to it, so
         * that a cold boot always starts with a clean log. */
        if (SC->press == 1u) { sc_log_reset(); }
    }
    uint32_t base = SC->base;
    if (!base) {
        base = sc_find_base();
        SC->base = base;
        SC->elf_ok = sc_elf_ok(base);
        sc_log("base", base, SC->elf_ok);
        sc_log("map", SC->map_rc, SC->map_bytes);
    }
    if (!base) {
        sc_set_text("no libBizFw");
        sc_log("nobase", SC->map_rc, SC->map_bytes);
        return -1;
    }
    if (on) {
        int arc = 0;
        if (!SC->auto_run) { arc = sc_start_auto(); }
        sc_log("auto_start", (uint32_t)arc, SC->auto_idx);
        if (arc != 0) {
            /* No worker thread: fall back to one manual step, so a test is
             * still possible when the thread cannot be started. */
            struct sc_variant v;
            uint32_t idx = SC->press - 1u;
            while (idx >= (uint32_t)SC_NVARIANTS) { idx -= (uint32_t)SC_NVARIANTS; }
            v.kind = SC_VARIANTS[idx].kind;
            v.cid = SC_VARIANTS[idx].cid;
            v.a = SC_VARIANTS[idx].a;
            v.b = SC_VARIANTS[idx].b;
            v.c = SC_VARIANTS[idx].c;
            sc_log("press", idx, SC->press);
            sc_log("var", v.kind, (v.a << 16) | (v.b & 0xffffu));
            sc_set_step_text(idx, (uint32_t)SC_NVARIANTS, v.kind, v.a, v.b);
            sc_session(base, &v, SC->press == 1u);
        }
    }
    return 0;
}
