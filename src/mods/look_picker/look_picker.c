/* MIT License - See NOTICE in src/mods/look_picker/
 * LookPicker.mod: SMOD v2 Live-View Glass Rail 1-18 slot LUT picker, 6-axis pure-RAM
 * ISP tune, and read-only SD /ZVC/ ZVLOOK01 hot-import for Sony ILCE-7C FW 2.00.
 *
 * Frontend architecture (zero heap alloc, zero idle redraw, >60% unobstructed live view):
 * - Left 62% (0..395): transparent liveview with a compact top-left Live Badge capsule.
 * - Right floating rail (396..628): translucent glass dock with unified 3-tab header
 *   ([滤镜] / [微调] / [导入]):
 *   - MODE_LOOKS: 5-row rolling viewport over Stock + 1..18 LUTs, 10-step real-time
 *     Strength slider, and [分组] / [原片] / [完成] dock.
 *   - MODE_TUNE: 5-row rolling viewport over 6 pure-RAM zvc_fl4.ko hardware axes
 *     (对比度, 高光, 阴影, 褪色, 饱和度, 强度) with per-slot independent memory,
 *     center-zero bipolar / unipolar slider bar, and [重置] / [原片] / [完成] dock.
 *   - MODE_PACKS: read-only SD /ZVC/ (mounted VFS + MBR/FAT32/64-bit exFAT fallback)
 *     ZVLOOK01 bundle list with CRC32 validation and 4-step hot catalog swap.
 * - Typography & color: Sony native CJK+Latin system font (0x02076000 with fallback),
 *   GPU-native Widget::setFilterColor + Widget::setLocalScale + GEN_Panel native 1px borders.
 */
#include <stdint.h>
#include "zvc_looks_data.h"
#include <stddef.h>
#include "zvc_sd.h"

#define LP_MAGIC 0x4c504b32u /* "LPK2" */

#define LP_ROWS        5
#define LP_TOTAL_ITEMS 19 /* max 0 = Stock + 1..18 = LUT slots */
#define LP_NUM_PARAMS  6
#define LP_NUM_PANELS  26
#define LP_NUM_LABELS  17
#define LP_PANEL_BYTES 0x200u
#define LP_LABEL_BYTES 0x400u

/* Look categories. The built-in 18 keep their ZV / FILM / GR tags; an imported
 * pack is classified by the brand prefix of its look id (the ZVLOOK01 record
 * id), so a pack of Fuji looks reads as 富士 whatever the file is called. */
enum {
    CAT_SONY = 0,
    CAT_FUJI = 1,
    CAT_KODAK = 2,
    CAT_LEICA = 3,
    CAT_RICOH = 4,
    CAT_CINE = 5,
    CAT_OTHER = 6,
    CAT_COUNT = 7
};

#define LP_FAM_BUILTIN 3   /* tags 0..2 are the built-in families */
#define LP_ID_MEM      24  /* look ids whose tune is remembered across packs */

/* Verified Sony ILCE-7C FW 2.00 EventManager::push key IDs (qemu-a7c + viewUnified2.so). */
#define KEY_ENTER_PRESS 0x15010042u
#define KEY_ENTER_REL   0x15010041u
#define KEY_UP_PRESS    0x15010052u
#define KEY_UP_REL      0x15010051u
#define KEY_DOWN_PRESS  0x15010062u
#define KEY_DOWN_REL    0x15010061u
#define KEY_RIGHT_PRESS 0x15010072u
#define KEY_RIGHT_REL   0x15010071u
#define KEY_LEFT_PRESS  0x15010082u
#define KEY_LEFT_REL    0x15010081u
#define KEY_WHEEL_CW    0x15010092u
#define KEY_WHEEL_CCW   0x150100a2u
#define KEY_MENU_PRESS  0x150100f2u
#define KEY_MENU_REL    0x150100f1u
#define KEY_MENU_POLL   0x150100f0u
#define KEY_MENU_SYNTH  0x15010102u

#define ZVC_FD_LOAD        0x7E5Cu
#define ZVC_FD_APPLY       0x7E5Du
#define ZVC_FD_CATALOG     0x7E5Eu
#define ZVC_CATALOG_DIGEST 0x5c6715ffu
#define ZVC_CATALOG_COMMIT 0x100u
#define ZVC_CATALOG_VERIFY 0x102u
#define ZVC_CATALOG_ABORT  0x261u
#define ZVC_NEUTRAL_WORD   (9u | (9u << 5) | (9u << 10) | (9u << 15) | (0u << 20) | (10u << 24))

#define LP_HOLD_MS 2000u

/* Label horizontal align IDs */
#define HALIGN_LEFT   0x02066025u
#define HALIGN_CENTER 0x02066026u
#define HALIGN_RIGHT  0x02066027u

/* Font IDs: 0x02076000 supports Sony CJK + Latin glyphs on ILCE-7C FW 2.00 */
#define FONT_SONY_CJK     0x02076000u
#define FONT_SONY_ENGLISH 0x02066005u

/* View modes & 6 pure-RAM ISP hardware parameter indices */
enum {
    MODE_LOOKS = 0,
    MODE_TUNE  = 1,
    MODE_PACKS = 2
};

enum {
    PAR_CONTRAST   = 0,
    PAR_HIGHLIGHT  = 1,
    PAR_SHADOW     = 2,
    PAR_FADE       = 3,
    PAR_SATURATION = 4,
    PAR_STRENGTH   = 5
};

/* Hit-test target IDs */
#define HIT_NONE       -1
#define HIT_LIVEVIEW   -2
#define HIT_ROW_BASE   0   /* 0..4 */
#define HIT_TAB_BASE   10  /* 10..12: 滤镜 / 微调 / 导入 */
#define HIT_STR_MINUS  20
#define HIT_STR_PLUS   21
#define HIT_STR_TRACK  22
#define HIT_ACT_MODE   29
#define HIT_ACT_AB     30
#define HIT_ACT_DONE   31

/* Panel index map (26 panels total) */
enum {
    PNL_BADGE = 0,
    PNL_BADGE_ACCENT = 1,
    PNL_RAIL = 2,
    PNL_RAIL_ACCENT = 3,
    PNL_DIV_TOP = 4,
    PNL_DIV_BOT = 5,
    PNL_TAB0 = 6,
    PNL_TAB1 = 7,
    PNL_TAB2 = 8,
    PNL_ROW0 = 9,
    PNL_ROW4 = 13,
    PNL_RACC0 = 14,
    PNL_RACC4 = 18,
    PNL_STR_TRACK = 19,
    PNL_STR_FILL = 20,
    PNL_STR_MINUS = 21,
    PNL_STR_PLUS = 22,
    PNL_ACT_MODE = 23,
    PNL_ACT_AB = 24,
    PNL_ACT_DONE = 25
};

/* Label index map (17 labels total) */
enum {
    LBL_BADGE = 0,
    LBL_HDR_TITLE = 1,
    LBL_HDR_COUNT = 2,
    LBL_TAB0 = 3,
    LBL_TAB1 = 4,
    LBL_TAB2 = 5,
    LBL_ROW0 = 6,
    LBL_ROW4 = 10,
    LBL_STR_VAL = 11,
    LBL_STR_MINUS = 12,
    LBL_STR_PLUS = 13,
    LBL_ACT_MODE = 14,
    LBL_ACT_AB = 15,
    LBL_ACT_DONE = 16
};

/* Verified Sony ILCE-7C FW 2.00 libObj.so symbols (ref base 0x05d00000). */
#define LIBOBJ_REF_BASE     0x05d00000u
#define FN_WIDGET_CTOR      (LIBOBJ_REF_BASE + 0x006192edu)
#define FN_PANEL_CTOR       (LIBOBJ_REF_BASE + 0x00435ff9u)
#define FN_LABEL_CTOR       (LIBOBJ_REF_BASE + 0x003e8aa9u)
#define FN_WIDGET_SET_LAYER (LIBOBJ_REF_BASE + 0x0061924du)
#define FN_WIDGET_SET_POS   (LIBOBJ_REF_BASE + 0x0061919du)
#define FN_WIDGET_SET_COLOR (LIBOBJ_REF_BASE + 0x006191d5u)
#define FN_WIDGET_SET_SCALE (LIBOBJ_REF_BASE + 0x006191f1u)
#define FN_PANEL_SET_SIZE   (LIBOBJ_REF_BASE + 0x0043643bu)
#define FN_PANEL_SET_COLOR  (LIBOBJ_REF_BASE + 0x00435f31u)
#define FN_PANEL_SET_ESIZE  (LIBOBJ_REF_BASE + 0x0043641fu)
#define FN_PANEL_SET_ECOLOR (LIBOBJ_REF_BASE + 0x00435efbu)
#define FN_LABEL_SET_SIZE   (LIBOBJ_REF_BASE + 0x003e90e9u)
#define FN_LABEL_SET_TEXT   (LIBOBJ_REF_BASE + 0x003e8637u)
#define FN_LABEL_SET_HALIGN (LIBOBJ_REF_BASE + 0x003e86a5u)
#define FN_LABEL_SET_VALIGN (LIBOBJ_REF_BASE + 0x003e87f3u)
#define FN_LABEL_SET_FONT   (LIBOBJ_REF_BASE + 0x003e8717u)
#define FN_LAYER_SET_ACTIVE (LIBOBJ_REF_BASE + 0x0061ae6fu)
#define FN_LAYER_SET_CLEAR  (LIBOBJ_REF_BASE + 0x0061ae99u)
#define FN_WGT_SET_ANIMATE  (LIBOBJ_REF_BASE + 0x00632691u)
#define FN_WGT_ON_ANIMATE   (LIBOBJ_REF_BASE + 0x00632333u)
#define FN_LAYER_MOVE_LAST  (LIBOBJ_REF_BASE + 0x0062d071u)
#define FN_ID_GEN           (LIBOBJ_REF_BASE + 0x0066d49du)
#define FN_WS_GET_INSTANCE  (LIBOBJ_REF_BASE + 0x0061ca71u)
#define FN_WS_CREATE_LAYER  (LIBOBJ_REF_BASE + 0x0061cc89u)
#define FN_WS_GET_LAYER     (LIBOBJ_REF_BASE + 0x0061e791u)
#define FN_WS_DESTROY_LAYER (LIBOBJ_REF_BASE + 0x0061e7afu)
#define FN_LABEL_DTOR       (LIBOBJ_REF_BASE + 0x003e94d9u)
#define FN_PANEL_DTOR       (LIBOBJ_REF_BASE + 0x00435f69u)
#define FN_WIDGET_DTOR      (LIBOBJ_REF_BASE + 0x006192a9u)
#define FN_WS_MOUSE_POS     (LIBOBJ_REF_BASE + 0x0061cd59u)
#define FN_WS_MOUSE_STATE   (LIBOBJ_REF_BASE + 0x0061cd85u)
#define FN_INFRA_GET_INST   (LIBOBJ_REF_BASE + 0x008b8afdu)
#define FN_INFRA_EVENT_STAT (LIBOBJ_REF_BASE + 0x008b925du)

typedef void (*ctor_fn)(void *);
typedef void (*unary_fn)(void *);
typedef void (*bool_fn)(void *, int);
typedef void (*layer_id_fn)(void *, const uint32_t *);
typedef void (*vec2_fn)(void *, const float *);
typedef void (*size_fn)(void *, float, float);
typedef void (*text_fn)(void *, const char *);
typedef void (*u32_fn)(void *, uint32_t);
typedef void (*color_fn)(void *, const unsigned char *);
typedef uint32_t (*id_fn)(const char *);
typedef void *(*ws_inst_fn)(void);
typedef void *(*create_layer_fn)(void *, const uint32_t *);
typedef void (*mouse_pos_fn)(const void *, unsigned char, short *, short *);
typedef int (*mouse_state_fn)(const void *, unsigned char, unsigned char);
typedef int (*event_stat_fn)(void *, int, int, void *);

struct lp_timespec {
    long tv_sec;
    long tv_nsec;
};

struct lp_slot_adj {
    int8_t  contrast;   /* -9..+9 */
    int8_t  saturation; /* -9..+9 */
    int8_t  highlight;  /* -9..+9 */
    int8_t  shadow;     /* -9..+9 */
    uint8_t fade;       /*  0..9  */
    uint8_t strength10; /*  1..10 */
    uint8_t pad[2];
};

/* The tune of a look follows the look, not the slot: the key is the look id. */
struct lp_id_mem {
    char     key[24];
    struct lp_slot_adj adj;
};

struct __attribute__((aligned(4))) lp_state {
    uint32_t status_magic;   /* 0x46534c31u ("FSL1"): mlv2 Mods menu live status label */
    char     status_text[16]; /* e.g. "关闭", "鲜艳 Vel 90%*" (NUL-terminated, <= 15 bytes) */
    uint32_t magic;
    int32_t  attached;
    int32_t  visible;
    int32_t  cursor;      /* 0 = Stock, 1..active_count = LUT slots */
    int32_t  scroll_top;  /* 0..max_scroll */
    int32_t  sel;         /* effective applied slot: 0..active_count */
    int32_t  last_sel;    /* remembered non-zero LUT slot: 1..active_count */
    int32_t  strength10;  /* active slot strength: 1..10 (10%..100%) */
    int32_t  ab_orig;     /* 1 = A/B comparing original Stock */
    int32_t  pressed_hit; /* active touch press hit id or HIT_NONE */
    int32_t  catalog_ready;
    int32_t  last_apply_rc;
    uint32_t dirty;
    int32_t  pending_slot_delta;  /* written by input thread, drained by UI thread */
    int32_t  pending_str_delta;   /* written by input thread, drained by UI thread */
    uint32_t pending_close;       /* written by input thread, drained by UI thread */
    int32_t  view_mode;           /* MODE_LOOKS, MODE_TUNE, or MODE_PACKS */
    int32_t  tune_idx;            /* 0..5 focused parameter in MODE_TUNE */
    int32_t  tune_scroll;         /* 0..1 rolling offset in MODE_TUNE */
    int32_t  touch_x;             /* last valid touch X for direct slider track tap */
    int32_t  pending_wheel_delta; /* written by input thread, drained by UI thread */
    uint32_t pending_enter;       /* written by input thread, drained by UI thread */
    uint32_t pending_menu;        /* written by input thread, drained by UI thread */
    uint32_t cur_digest;          /* active zvc_fl4 catalog digest */
    int32_t  active_count;        /* 1..18 LUTs in active catalog */
    int32_t  custom_pack;         /* 0 = built-in 18 LUTs, 1 = SD imported ZVLOOK01 pack */
    int32_t  pack_cursor;         /* 0 = built-in default, 1..sd.pack_count = SD pack */
    int32_t  pack_scroll;
    int32_t  pack_applied_idx;    /* 0 = built-in default, 1..sd.pack_count = active pack */
    uint32_t ticks;
    uint32_t last_tick_ms;
    uint32_t tid;
    uint32_t skip_first_menu;
    uint32_t swallow_enter_rel;
    uint32_t swallow_menu_rel;
    uint32_t need_top_raise;
    uint32_t hold_have_sample;
    uint32_t hold_released;
    uint32_t hold_pending;
    uint32_t hold_fired;
    uint32_t hold_last_sample;
    uint32_t hold_started;
    uint32_t last_menu_poll;
    uint32_t menu_poll_logs;
    uint32_t touch_ready;
    uint32_t touching;
    int32_t  touch_hit;
    uint32_t touch_cancelled;
    uint32_t last_touch_state;
    void    *system;
    void    *keys;
    void    *layer;
    void    *ticker_layer;
    uint32_t layer_id;
    uint32_t ticker_layer_id;
    uintptr_t orig_ticker_vptr;
    uintptr_t vtable[42];
    struct lp_slot_adj slot_adj[LP_TOTAL_ITEMS];
    struct lp_id_mem id_mem[LP_ID_MEM];
    uint32_t id_mem_n;
    struct zvc_sd_ctx sd;
    uint8_t  pkt_buf[ZVC_PKT_BYTES];
    char     look_names[LP_TOTAL_ITEMS][32];
    char     look_ids[LP_TOTAL_ITEMS][24];   /* memory key per slot */
    uint32_t look_cat[LP_TOTAL_ITEMS];       /* brand per slot (CAT_*) */
    char     pack_banner[36];
    uint8_t  panels[LP_NUM_PANELS][LP_PANEL_BYTES];
    uint8_t  ticker_buf[LP_PANEL_BYTES];
    uint8_t  labels[LP_NUM_LABELS][LP_LABEL_BYTES];
    char     texts[LP_NUM_LABELS][48];
};

/* The widget buffers below are handed to firmware constructors that write
 * 32-bit words. An odd offset here would make every one of them unaligned,
 * so the layout must keep these members 4-byte aligned. */
_Static_assert(sizeof(struct lp_state) <= 49152u, "lp_state fits --bss 49152");
_Static_assert(offsetof(struct lp_state, panels) % 4u == 0u, "panels aligned");
_Static_assert(offsetof(struct lp_state, ticker_buf) % 4u == 0u, "ticker_buf aligned");
_Static_assert(offsetof(struct lp_state, labels) % 4u == 0u, "labels aligned");
_Static_assert(offsetof(struct lp_state, texts) % 4u == 0u, "texts aligned");
_Static_assert(sizeof(struct lp_state) % 4u == 0u, "lp_state size aligned");

/* Built-in localized display names (0 = Stock, 1..8 Sony kept as ST/PT/..., 9..18 Fuji/Ricoh CN). */
static const char lp_builtin_names[LP_TOTAL_ITEMS][24] = {
    "关闭 (原厂)",
    "Sony ST",
    "Sony PT",
    "Sony NT",
    "Sony FL",
    "Sony FL2",
    "Sony FL3",
    "Sony IN",
    "Sony SH",
    "经典正片 CC",
    "经典负片 NC",
    "怀旧负片 NN",
    "柔和 Astia",
    "鲜艳 Velvia",
    "高反差人像 Hi",
    "标准人像 Std",
    "标准 Provia",
    "理光正片",
    "理光负片"
};

/* Stable memory keys for the built-in looks (their records carry no id). */
static const char lp_builtin_ids[LP_TOTAL_ITEMS][16] = {
    "stock",
    "zv-st", "zv-pt", "zv-nt", "zv-fl", "zv-fl2", "zv-fl3", "zv-in", "zv-sh",
    "fuji-cc", "fuji-nc", "fuji-nn", "fuji-astia", "fuji-velvia",
    "fuji-hi", "fuji-std", "fuji-provia",
    "gr-pos", "gr-neg"
};

/* Refined dark-glass palette (Sony FX3 / Leica Q translucent HUD aesthetic) */
static const unsigned char C_TRANSPARENT[4] = {  0,   0,   0,   0};
static const unsigned char C_RAIL_BG[4]     = { 14,  17,  24, 214};
static const unsigned char C_RAIL_EDGE[4]   = {120, 138, 166,  92};
static const unsigned char C_BADGE_BG[4]    = { 12,  15,  21, 188};
static const unsigned char C_BADGE_EDGE[4]  = {140, 158, 184,  88};
static const unsigned char C_DIV[4]         = { 72,  84, 104, 110};

static const unsigned char C_TAB_IDLE[4]    = { 24,  30,  42, 195};
static const unsigned char C_TAB_ACTIVE[4]  = { 44,  58,  82, 238};
static const unsigned char C_TAB_PRESS[4]   = {234, 114,  36, 245};
static const unsigned char C_TAB_EDGE[4]    = { 76,  90, 114, 110};

static const unsigned char C_ROW_IDLE[4]    = { 22,  27,  37, 178};
static const unsigned char C_ROW_FOCUS[4]   = { 38,  54,  80, 236};
static const unsigned char C_ROW_ACTIVE[4]  = { 48,  38,  26, 212};
static const unsigned char C_ROW_PRESS[4]   = {234, 114,  36, 245};
static const unsigned char C_ROW_EDGE[4]    = { 54,  64,  82,  80};

static const unsigned char C_TRACK[4]       = { 34,  42,  56, 210};
static const unsigned char C_PILL_BG[4]     = { 30,  37,  50, 220};
static const unsigned char C_PILL_AB_ON[4]  = { 92,  52,  22, 238};
static const unsigned char C_PILL_EDGE[4]   = { 92, 108, 134, 130};
static const unsigned char C_PILL_PRESS[4]  = {234, 114,  36, 248};
static const unsigned char C_MUTED_BAR[4]   = { 58,  68,  84, 160};

/* Text tints (GPU-native Widget::setFilterColor) */
static const unsigned char T_WHITE[4]       = {248, 250, 252, 255};
static const unsigned char T_SOFT[4]        = {198, 208, 224, 255};
static const unsigned char T_MUTED[4]       = {136, 150, 172, 255};
static const unsigned char T_AMBER[4]       = {248, 174,  76, 255};

extern uint8_t __smod_bss[] __attribute__((visibility("hidden")));
#define LP_STATE ((volatile struct lp_state *)__smod_bss)

extern uint32_t lp_orig_event_push(void *mgr, void *ev, uint32_t notify)
    __attribute__((visibility("hidden")));

static long sc3(long n, long a, long b, long c) {
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    /* The syscall number goes into r7 inside the asm block. A register
     * variable for r7 would make the compiler believe r7 still carries that
     * number after a call, and the next inlined svc would then run with the
     * syscall number of the previous one. */
    __asm__ volatile("mov r7, %1" "\n\t" "svc #0"
                     : "+r"(r0)
                     : "r"(n), "r"(r1), "r"(r2)
                     : "memory", "cc", "r7");
    return r0;
}

static uint32_t current_tid(void) {
    register long r0 __asm__("r0") = 0;
    register long r7 __asm__("r7") = 224; /* __NR_gettid */
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r7) : "memory");
    return (uint32_t)r0;
}

static uint32_t now_ms(void) {
    struct lp_timespec ts;
    if (sc3(263, 1 /* CLOCK_MONOTONIC */, (long)&ts, 0) != 0) return 0u;
    return (uint32_t)((uint64_t)(uint32_t)ts.tv_sec * 1000u + (uint32_t)ts.tv_nsec / 1000000u);
}

static void lp_log(const char *tag, uint32_t val) {
    char buf[48];
    int n = 0;
    while (tag[n] && n < 24) { buf[n] = tag[n]; n++; }
    buf[n++] = ' ';
    for (int s = 28; s >= 0; s -= 4) {
        unsigned d = (val >> s) & 0xfu;
        buf[n++] = (char)(d < 10u ? '0' + d : 'a' + d - 10u);
    }
    buf[n++] = '\n';
    int fd = (int)sc3(5, (long)"/tmp_bt/mods/look_picker.log", 0x441, 0644);
    if (fd >= 0) {
        (void)sc3(4, fd, (long)buf, n);
        (void)sc3(6, fd, 0, 0);
    }
}

static void lp_memcpy(void *dst, const void *src, uint32_t n) {
    if ((((uintptr_t)dst | (uintptr_t)src | n) & 3u) == 0u) {
        uint32_t *d = (uint32_t *)dst;
        const uint32_t *s = (const uint32_t *)src;
        for (uint32_t i = 0; i < (n >> 2); i++) d[i] = s[i];
        return;
    }
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    for (uint32_t i = 0; i < n; i++) d[i] = s[i];
}

static void lp_memset(void *dst, uint8_t val, uint32_t n) {
    if ((((uintptr_t)dst | n) & 3u) == 0u) {
        uint32_t w = (uint32_t)val | ((uint32_t)val << 8) |
                     ((uint32_t)val << 16) | ((uint32_t)val << 24);
        uint32_t *d = (uint32_t *)dst;
        for (uint32_t i = 0; i < (n >> 2); i++) d[i] = w;
        return;
    }
    uint8_t *d = (uint8_t *)dst;
    for (uint32_t i = 0; i < n; i++) d[i] = val;
}

static int str_append(char *dst, int pos, int cap, const char *s) {
    while (*s && pos < cap - 1) dst[pos++] = *s++;
    dst[pos] = '\0';
    return pos;
}

static int uint_append(char *dst, int pos, int cap, uint32_t v, int pad2) {
    char tmp[12];
    int n = 0;
    if (v == 0u) {
        tmp[n++] = '0';
    } else {
        while (v > 0u && n < 10) {
            uint32_t q = 0u;
            while (v >= 10u) { v -= 10u; q++; }
            tmp[n++] = (char)('0' + v);
            v = q;
        }
    }
    if (pad2 && n == 1 && pos < cap - 1) dst[pos++] = '0';
    while (n > 0 && pos < cap - 1) dst[pos++] = tmp[--n];
    dst[pos] = '\0';
    return pos;
}

static int hex8_append(char *dst, int pos, int cap, uint32_t v) {
    static const char H[17] = "0123456789ABCDEF";
    for (int s = 28; s >= 0 && pos < cap - 1; s -= 4) {
        dst[pos++] = H[(v >> s) & 0xfu];
    }
    dst[pos] = '\0';
    return pos;
}

static int signed_append(char *dst, int pos, int cap, int32_t v) {
    if (v > 0) {
        pos = str_append(dst, pos, cap, "+");
        return uint_append(dst, pos, cap, (uint32_t)v, 0);
    }
    if (v < 0) {
        pos = str_append(dst, pos, cap, "-");
        return uint_append(dst, pos, cap, (uint32_t)(-v), 0);
    }
    return str_append(dst, pos, cap, "0");
}

static int utf8_copy_bounded(char *dst, int pos, int cap, const char *src, int max_bytes) {
    int i = 0;
    int last_good = pos;
    if (cap <= 0 || pos >= cap - 1) return pos;
    int limit = (max_bytes < (cap - 1 - pos)) ? max_bytes : (cap - 1 - pos);
    while (src[i] && i < limit) {
        uint8_t c = (uint8_t)src[i];
        int seq_len = 1;
        if (c < 0x80u) seq_len = 1;
        else if ((c & 0xE0u) == 0xC0u) seq_len = 2;
        else if ((c & 0xF0u) == 0xE0u) seq_len = 3;
        else if ((c & 0xF8u) == 0xF0u) seq_len = 4;
        else break;
        if (i + seq_len > limit) break;
        int ok = 1;
        for (int k = 0; k < seq_len; k++) {
            if (!src[i + k]) { ok = 0; break; }
            dst[pos + i + k] = src[i + k];
        }
        if (!ok) break;
        i += seq_len;
        last_good = pos + i;
    }
    dst[last_good] = '\0';
    return last_good;
}

static int utf8_visual_cols(const char *s) {
    int cols = 0;
    for (int i = 0; s[i]; i++) {
        uint8_t c = (uint8_t)s[i];
        if (c < 0x80u) cols += 1;
        else if ((c & 0xC0u) != 0x80u) cols += 2;
    }
    return cols;
}

static int32_t clamp_i32(int32_t v, int32_t lo, int32_t hi) {
    if (v < lo) return lo;
    if (v > hi) return hi;
    return v;
}

static void lp_reset_adj(volatile struct lp_slot_adj *a) {
    a->contrast = 0;
    a->saturation = 0;
    a->highlight = 0;
    a->shadow = 0;
    a->fade = 0u;
    a->strength10 = 10u;
    a->pad[0] = 0u;
    a->pad[1] = 0u;
}

static void lp_reset_all_adj(volatile struct lp_state *s) {
    for (int i = 0; i < LP_TOTAL_ITEMS; i++) lp_reset_adj(&s->slot_adj[i]);
}

static void lp_copy_adj(volatile struct lp_slot_adj *d, volatile struct lp_slot_adj *src) {
    d->contrast = src->contrast;
    d->saturation = src->saturation;
    d->highlight = src->highlight;
    d->shadow = src->shadow;
    d->fade = src->fade;
    d->strength10 = src->strength10;
    d->pad[0] = 0u;
    d->pad[1] = 0u;
}

static int lp_starts_with(const char *s, const char *p) {
    if (!s || !p) return 0;
    for (int i = 0; p[i]; i++) {
        if (s[i] != p[i]) return 0;
        if (!s[i]) return 0;
    }
    return 1;
}

static int lp_streq(const char *a, const char *b) {
    if (!a || !b) return 0;
    for (int i = 0;; i++) {
        if (a[i] != b[i]) return 0;
        if (!a[i]) return 1;
    }
}

/* Brand of a look: the id prefix decides (ZVLOOK01 record id or built-in key). */
static int lp_cat_of_id(const char *id) {
    if (lp_starts_with(id, "fuji-")) return CAT_FUJI;
    if (lp_starts_with(id, "kodak-")) return CAT_KODAK;
    if (lp_starts_with(id, "leica-")) return CAT_LEICA;
    if (lp_starts_with(id, "ricoh-")) return CAT_RICOH;
    if (lp_starts_with(id, "sony-")) return CAT_SONY;
    if (lp_starts_with(id, "zv")) return CAT_SONY;
    if (lp_starts_with(id, "cine")) return CAT_CINE;
    return CAT_OTHER;
}

/* Remembered tune of a look id. */
static volatile struct lp_id_mem *lp_mem_find(volatile struct lp_state *s, const char *key) {
    if (!key || !key[0]) return 0;
    for (uint32_t i = 0; i < s->id_mem_n; i++) {
        if (lp_streq((const char *)s->id_mem[i].key, key)) return &s->id_mem[i];
    }
    return 0;
}

static volatile struct lp_id_mem *lp_mem_get(volatile struct lp_state *s, const char *key) {
    if (!key || !key[0]) return 0;
    volatile struct lp_id_mem *e = lp_mem_find(s, key);
    if (e) return e;
    if (s->id_mem_n >= (uint32_t)LP_ID_MEM) return 0;
    e = &s->id_mem[s->id_mem_n];
    s->id_mem_n++;
    (void)utf8_copy_bounded((char *)e->key, 0, 24, key, 23);
    lp_reset_adj(&e->adj);
    return e;
}

/* Load the remembered tune of every look of the active catalog into the slots. */
static void lp_load_slot_tunes(volatile struct lp_state *s, int32_t cnt) {
    for (int32_t i = 1; i <= cnt && i < LP_TOTAL_ITEMS; i++) {
        volatile struct lp_id_mem *e = lp_mem_get(s, (const char *)s->look_ids[i]);
        if (e) lp_copy_adj(&s->slot_adj[i], &e->adj);
        else lp_reset_adj(&s->slot_adj[i]);
    }
}

static void lp_load_builtin_names(volatile struct lp_state *s) {
    for (int i = 0; i < LP_TOTAL_ITEMS; i++) {
        (void)utf8_copy_bounded((char *)s->look_names[i], 0, 32, lp_builtin_names[i], 31);
        (void)utf8_copy_bounded((char *)s->look_ids[i], 0, 24, lp_builtin_ids[i], 23);
        s->look_cat[i] = (uint8_t)((i >= 1 && i <= 8) ? CAT_SONY
                                : ((i >= 9 && i <= 16) ? CAT_FUJI
                                : ((i >= 17 && i <= 18) ? CAT_RICOH : CAT_OTHER)));
    }
}

static int lp_adj_is_tone_mod(const volatile struct lp_slot_adj *a) {
    return a->contrast != 0 || a->saturation != 0 ||
           a->highlight != 0 || a->shadow != 0 || a->fade != 0u;
}

static int lp_adj_is_any_mod(const volatile struct lp_slot_adj *a) {
    return lp_adj_is_tone_mod(a) || a->strength10 != 10u;
}

static int lp_total_items(const volatile struct lp_state *s) {
    int32_t cnt = (s->active_count >= 1 && s->active_count <= (int32_t)ZVC_LOOK_COUNT)
                      ? s->active_count
                      : (int32_t)ZVC_LOOK_COUNT;
    return cnt + 1;
}

static void lp_sync_active_strength(volatile struct lp_state *s) {
    if (s->sel > 0 && s->sel <= s->active_count) {
        s->strength10 = (int32_t)s->slot_adj[s->sel].strength10;
    } else if (s->last_sel > 0 && s->last_sel <= s->active_count) {
        s->strength10 = (int32_t)s->slot_adj[s->last_sel].strength10;
    } else {
        s->strength10 = 10;
    }
}

static uint32_t zvc_pack_adjust(const volatile struct lp_slot_adj *a) {
    uint32_t con = (uint32_t)(clamp_i32((int32_t)a->contrast, -9, 9) + 9);
    uint32_t sat = (uint32_t)(clamp_i32((int32_t)a->saturation, -9, 9) + 9);
    uint32_t hi  = (uint32_t)(clamp_i32((int32_t)a->highlight, -9, 9) + 9);
    uint32_t shd = (uint32_t)(clamp_i32((int32_t)a->shadow, -9, 9) + 9);
    uint32_t fad = (uint32_t)clamp_i32((int32_t)a->fade, 0, 9);
    uint32_t st  = (uint32_t)clamp_i32((int32_t)a->strength10, 1, 10);
    return con | (sat << 5) | (hi << 10) | (shd << 15) | (fad << 20) | (st << 24);
}

static int32_t zvc_write_reg(uint32_t fd, uint32_t arg1, uint32_t arg2) {
    return (int32_t)sc3(4 /* __NR_write */, (long)fd, (long)arg1, (long)arg2);
}

static int32_t zvc_ensure_catalog(volatile struct lp_state *s) {
    int32_t max_slot = (s->active_count >= 1 && s->active_count <= (int32_t)ZVC_LOOK_COUNT)
                           ? s->active_count
                           : (int32_t)ZVC_LOOK_COUNT;
    int32_t sel = clamp_i32(s->sel, 0, max_slot);
    uint32_t word = (sel == 0) ? ZVC_NEUTRAL_WORD : zvc_pack_adjust(&s->slot_adj[sel]);
    int32_t rc = zvc_write_reg(ZVC_FD_APPLY, ZVC_NEUTRAL_WORD, 1u);
    if (rc == 0) {
        rc = zvc_write_reg(ZVC_FD_APPLY, word, (uint32_t)sel);
        s->catalog_ready = 1;
        s->last_apply_rc = rc;
        return rc;
    }
    if (rc == -22) {
        int32_t brc = zvc_write_reg(ZVC_FD_CATALOG, 0u, ZVC_LOOK_COUNT);
        if (brc != 0) {
            s->catalog_ready = 0;
            s->last_apply_rc = brc;
            lp_log("fd_beg_err", (uint32_t)brc);
            return brc;
        }
        for (uint32_t i = 0; i < ZVC_LOOK_COUNT; i++) {
            int32_t lrc = zvc_write_reg(ZVC_FD_LOAD, (uint32_t)(uintptr_t)zvc_look_packets[i], ZVC_PKT_BYTES);
            if (lrc != 0) {
                s->catalog_ready = 0;
                s->last_apply_rc = lrc;
                lp_log("fd_load_err", (uint32_t)lrc);
                return lrc;
            }
        }
        int32_t crc = zvc_write_reg(ZVC_FD_CATALOG, ZVC_CATALOG_DIGEST, ZVC_CATALOG_COMMIT);
        if (crc != 0) {
            s->catalog_ready = 0;
            s->last_apply_rc = crc;
            lp_log("fd_cat_err", (uint32_t)crc);
            return crc;
        }
        s->cur_digest = ZVC_CATALOG_DIGEST;
        s->active_count = (int32_t)ZVC_LOOK_COUNT;
        s->custom_pack = 0;
        rc = zvc_write_reg(ZVC_FD_APPLY, word, (uint32_t)sel);
        lp_log("cat_loaded", (uint32_t)rc);
    } else {
        lp_log("no_kmod", (uint32_t)rc);
    }
    s->catalog_ready = (rc == 0) ? 1 : 0;
    s->last_apply_rc = rc;
    return rc;
}

static int32_t zvc_apply_slot(volatile struct lp_state *s, int32_t slot) {
    int32_t max_slot = (s->active_count >= 1 && s->active_count <= (int32_t)ZVC_LOOK_COUNT)
                           ? s->active_count
                           : (int32_t)ZVC_LOOK_COUNT;
    int32_t target = clamp_i32(slot, 0, max_slot);
    uint32_t word = (target == 0) ? ZVC_NEUTRAL_WORD : zvc_pack_adjust(&s->slot_adj[target]);
    int32_t rc = zvc_write_reg(ZVC_FD_APPLY, word, (uint32_t)target);
    if (rc == -22 && !s->catalog_ready) {
        rc = zvc_ensure_catalog(s);
        if (rc == 0) rc = zvc_write_reg(ZVC_FD_APPLY, word, (uint32_t)target);
    }
    s->last_apply_rc = rc;
    lp_log("apply_slot", ((uint32_t)target << 16) | ((uint32_t)s->strength10 << 8) | ((uint32_t)rc & 0xffu));
    return rc;
}

__attribute__((noinline))
static int32_t lp_hot_swap_catalog(volatile struct lp_state *s, const uint8_t *bundle_buf,
                                   uint32_t count, uint32_t new_digest) {
    int32_t is_hot = (s->catalog_ready && zvc_write_reg(ZVC_FD_CATALOG, s->cur_digest, ZVC_CATALOG_VERIFY) == 0);
    if (is_hot) {
        int32_t rc = zvc_write_reg(ZVC_FD_CATALOG, s->cur_digest, 0x200u + count);
        if (rc != 0) return rc;
        for (uint32_t i = 0u; i < count; i++) {
            const uint8_t *pkt_ptr;
            if (bundle_buf) {
                const uint8_t *rec = bundle_buf + ZVC_BUNDLE_HDR_BYTES + i * ZVC_BUNDLE_REC_BYTES;
                zvc_bundle_build_pkt(rec, i, (uint8_t *)s->pkt_buf);
                pkt_ptr = (const uint8_t *)s->pkt_buf;
            } else {
                pkt_ptr = zvc_look_packets[i];
            }
            rc = zvc_write_reg(ZVC_FD_LOAD, (uint32_t)(uintptr_t)pkt_ptr, ZVC_PKT_BYTES);
            if (rc != 0) {
                (void)zvc_write_reg(ZVC_FD_CATALOG, 0u, ZVC_CATALOG_ABORT);
                return rc;
            }
        }
        rc = zvc_write_reg(ZVC_FD_CATALOG, ZVC_NEUTRAL_WORD, 0x240u);
        if (rc != 0) {
            (void)zvc_write_reg(ZVC_FD_CATALOG, 0u, ZVC_CATALOG_ABORT);
            return rc;
        }
        rc = zvc_write_reg(ZVC_FD_CATALOG, new_digest, 0x260u);
        if (rc != 0) {
            (void)zvc_write_reg(ZVC_FD_CATALOG, 0u, ZVC_CATALOG_ABORT);
            return rc;
        }
        return 0;
    }

    int32_t rc = zvc_write_reg(ZVC_FD_CATALOG, 0u, count);
    if (rc != 0) return rc;
    for (uint32_t i = 0u; i < count; i++) {
        const uint8_t *pkt_ptr;
        if (bundle_buf) {
            const uint8_t *rec = bundle_buf + ZVC_BUNDLE_HDR_BYTES + i * ZVC_BUNDLE_REC_BYTES;
            zvc_bundle_build_pkt(rec, i, (uint8_t *)s->pkt_buf);
            pkt_ptr = (const uint8_t *)s->pkt_buf;
        } else {
            pkt_ptr = zvc_look_packets[i];
        }
        rc = zvc_write_reg(ZVC_FD_LOAD, (uint32_t)(uintptr_t)pkt_ptr, ZVC_PKT_BYTES);
        if (rc != 0) return rc;
    }
    rc = zvc_write_reg(ZVC_FD_CATALOG, new_digest, ZVC_CATALOG_COMMIT);
    if (rc != 0) return rc;
    return zvc_write_reg(ZVC_FD_APPLY, ZVC_NEUTRAL_WORD, 0u);
}

/* Family classification: 0 = ZV (1..8), 1 = FILM (9..16), 2 = GR (17..18),
 * 3..9 = the brand of an imported pack's look (LP_FAM_BUILTIN + CAT_*),
 * 9 = Stock. */
static int lp_slot_family(const volatile struct lp_state *s, int32_t slot) {
    if (slot <= 0) return 9;
    if (s->custom_pack) {
        uint8_t c = (slot < LP_TOTAL_ITEMS) ? s->look_cat[slot] : (uint8_t)CAT_OTHER;
        return LP_FAM_BUILTIN + (int)c;
    }
    if (slot >= 1 && slot <= 8) return 0;
    if (slot >= 9 && slot <= 16) return 1;
    if (slot >= 17 && slot <= 18) return 2;
    return 9;
}

static const unsigned char *lp_family_accent(int fam) {
    static const unsigned char C_FAM_ZV[4]    = {240, 124,  40, 255}; /* Sony Alpha Orange */
    static const unsigned char C_FAM_FILM[4]  = { 45, 212, 191, 255}; /* Fuji Film Emerald */
    static const unsigned char C_FAM_GR[4]    = { 96, 165, 250, 255}; /* Ricoh GR Cobalt */
    static const unsigned char C_FAM_STOCK[4] = {148, 163, 184, 255}; /* Cool Silver */
    static const unsigned char C_FAM_KODAK[4] = {244, 176,  66, 255}; /* Kodak Amber */
    static const unsigned char C_FAM_LEICA[4] = {196, 181, 253, 255}; /* Leica Lilac */
    static const unsigned char C_FAM_RICOH[4] = { 74, 222, 128, 255}; /* Ricoh Green */
    static const unsigned char C_FAM_CINE[4]  = {244, 114, 182, 255}; /* Cine Pink */
    if (fam == 0 || fam == 3) return C_FAM_ZV;
    if (fam == 1 || fam == 4) return C_FAM_FILM;
    if (fam == 2) return C_FAM_GR;
    if (fam == 5) return C_FAM_KODAK;
    if (fam == 6) return C_FAM_LEICA;
    if (fam == 7) return C_FAM_RICOH;
    if (fam == 8) return C_FAM_CINE;
    return C_FAM_STOCK;
}

static void place_panel(void *w, int x, int y, int width, int height) {
    const float xy[2] = {(float)x, (float)y};
    ((vec2_fn)FN_WIDGET_SET_POS)(w, xy);
    ((size_fn)FN_PANEL_SET_SIZE)(w, (float)width, (float)height);
}

static void style_panel(void *w, const unsigned char *fill, const unsigned char *edge, float ew) {
    ((color_fn)FN_PANEL_SET_COLOR)(w, fill);
    ((size_fn)FN_PANEL_SET_ESIZE)(w, ew, ew);
    if (edge) ((color_fn)FN_PANEL_SET_ECOLOR)(w, edge);
}

/* Place label with GPU-native scaling (inv_scale = 1 / scale avoids softfp fdiv). */
static void place_label_scaled(void *w, int x, int y, int width, int height,
                               float scale, float inv_scale, const unsigned char *tint) {
    const float xy[2] = {(float)x, (float)y};
    const float sc[2] = {scale, scale};
    ((vec2_fn)FN_WIDGET_SET_POS)(w, xy);
    ((size_fn)FN_LABEL_SET_SIZE)(w, (float)width * inv_scale, (float)height * inv_scale);
    ((vec2_fn)FN_WIDGET_SET_SCALE)(w, sc);
    if (tint) ((color_fn)FN_WIDGET_SET_COLOR)(w, tint);
}

static int init_panel(void *buf, uint32_t layer_id) {
    lp_memset(buf, 0, LP_PANEL_BYTES);
    ((ctor_fn)FN_PANEL_CTOR)(buf);
    ((layer_id_fn)FN_WIDGET_SET_LAYER)(buf, &layer_id);
    return 0;
}

static int init_label(void *buf, uint32_t layer_id, uint32_t halign) {
    lp_memset(buf, 0, LP_LABEL_BYTES);
    ((ctor_fn)FN_LABEL_CTOR)(buf);
    uint32_t attrs[6] = {
        FONT_SONY_CJK, 0x0207a00fu, 0x0207a000u, halign, 0x02076002u, 0xffffffffu
    };
    lp_memcpy((uint8_t *)buf + 0x2b4u, attrs, sizeof(attrs));
    ((u32_fn)FN_LABEL_SET_FONT)(buf, FONT_SONY_CJK);
    if (!*(void *const *)((const uint8_t *)buf + 0x1f4u)) {
        attrs[0] = FONT_SONY_ENGLISH;
        lp_memcpy((uint8_t *)buf + 0x2b4u, attrs, sizeof(attrs));
        ((u32_fn)FN_LABEL_SET_FONT)(buf, FONT_SONY_ENGLISH);
    }
    ((u32_fn)FN_LABEL_SET_HALIGN)(buf, halign);
    ((u32_fn)FN_LABEL_SET_VALIGN)(buf, 1u /* middle */);
    if (!*(void *const *)((const uint8_t *)buf + 0x1f4u)) return -1;
    ((layer_id_fn)FN_WIDGET_SET_LAYER)(buf, &layer_id);
    return 0;
}

static int lp_format_param_val(char *dst, int pos, int cap,
                               const volatile struct lp_slot_adj *a, int idx) {
    if (idx == PAR_CONTRAST)   return signed_append(dst, pos, cap, (int32_t)a->contrast);
    if (idx == PAR_HIGHLIGHT)  return signed_append(dst, pos, cap, (int32_t)a->highlight);
    if (idx == PAR_SHADOW)     return signed_append(dst, pos, cap, (int32_t)a->shadow);
    if (idx == PAR_FADE)       return uint_append(dst, pos, cap, (uint32_t)a->fade, 0);
    if (idx == PAR_SATURATION) return signed_append(dst, pos, cap, (int32_t)a->saturation);
    pos = uint_append(dst, pos, cap, (uint32_t)a->strength10 * 10u, 0);
    return str_append(dst, pos, cap, "%");
}

static int lp_param_is_mod(const volatile struct lp_slot_adj *a, int idx) {
    if (idx == PAR_CONTRAST)   return a->contrast != 0;
    if (idx == PAR_HIGHLIGHT)  return a->highlight != 0;
    if (idx == PAR_SHADOW)     return a->shadow != 0;
    if (idx == PAR_FADE)       return a->fade != 0u;
    if (idx == PAR_SATURATION) return a->saturation != 0;
    return a->strength10 != 10u;
}

static void lp_update_status_text(volatile struct lp_state *s) {
    char buf[16];
    int p = 0;
    if (s->sel == 0) {
        p = str_append(buf, p, 16, "关闭");
    } else {
        const char *nm = (const char *)s->look_names[s->sel];
        const volatile struct lp_slot_adj *a = &s->slot_adj[s->sel];
        int pct = (int)a->strength10 * 10;
        int toned = lp_adj_is_tone_mod(a);
        /* Suffix is " 100%*" (6) / " 100%" (5) / " 90%*" (5) / " 90%" (4) */
        int sfx = 1 + (pct >= 100 ? 3 : 2) + 1 + (toned ? 1 : 0);
        int max_nm = 15 - sfx;
        p = utf8_copy_bounded(buf, 0, 16, nm, max_nm);
        while (p > 0 && buf[p - 1] == ' ') p--;
        buf[p] = '\0';
        p = str_append(buf, p, 16, " ");
        p = uint_append(buf, p, 16, (uint32_t)pct, 0);
        p = str_append(buf, p, 16, "%");
        if (toned) p = str_append(buf, p, 16, "*");
    }
    buf[p] = '\0';
    lp_memcpy((void *)s->status_text, buf, 16u);
    s->status_magic = 0x46534c31u;
}

static void lp_sync_scroll(volatile struct lp_state *s) {
    int total = lp_total_items(s);
    int max_top = (total > LP_ROWS) ? (total - LP_ROWS) : 0;
    int32_t top = s->cursor - 2;
    if (top < 0) top = 0;
    if (top > max_top) top = max_top;
    s->scroll_top = top;
}

static void lp_sync_tune_scroll(volatile struct lp_state *s) {
    int32_t top = s->tune_idx - 2;
    if (top < 0) top = 0;
    if (top > LP_NUM_PARAMS - LP_ROWS) top = LP_NUM_PARAMS - LP_ROWS;
    s->tune_scroll = top;
}

static void lp_sync_pack_scroll(volatile struct lp_state *s) {
    int total = 1 + s->sd.pack_count;
    int max_top = (total > LP_ROWS) ? (total - LP_ROWS) : 0;
    int32_t top = s->pack_cursor - 2;
    if (top < 0) top = 0;
    if (top > max_top) top = max_top;
    s->pack_scroll = top;
}

__attribute__((noinline))
static void lp_draw_badge_and_tabs(volatile struct lp_state *s, int32_t eff_slot,
                                   int32_t active_slot, const unsigned char *accent) {
    int eff_fam = lp_slot_family(s, eff_slot);
    const unsigned char *badge_acc = lp_family_accent(eff_fam);

    /* ---- 1. Top-Left Compact Live Badge (unobstructed liveview zone) ---- */
    place_panel((void *)s->panels[PNL_BADGE], 16, 16, 240, 38);
    style_panel((void *)s->panels[PNL_BADGE], C_BADGE_BG, C_BADGE_EDGE, 1.0f);
    place_panel((void *)s->panels[PNL_BADGE_ACCENT], 17, 17, 4, 36);
    style_panel((void *)s->panels[PNL_BADGE_ACCENT], badge_acc, C_TRANSPARENT, 0.0f);

    static const char fam_tags[10][12] = {
        "ZV", "FILM", "GR",                  /* built-in families */
        "ZV", "富士", "柯达", "徕卡", "理光", "胶片", "其他"   /* imported pack brands */
    };
    char *btxt = (char *)s->texts[LBL_BADGE];
    int bp = 0;
    if (s->ab_orig) {
        bp = str_append(btxt, bp, 48, "原片 | A/B 对比");
    } else if (eff_slot > 0) {
        const volatile struct lp_slot_adj *ea = &s->slot_adj[eff_slot];
        bp = str_append(btxt, bp, 48, fam_tags[(eff_fam >= 0 && eff_fam < 10) ? eff_fam : 9]);
        bp = str_append(btxt, bp, 48, " | ");
        bp = utf8_copy_bounded(btxt, bp, 48, (const char *)s->look_names[eff_slot], 24);
        bp = str_append(btxt, bp, 48, " ");
        bp = uint_append(btxt, bp, 48, (uint32_t)ea->strength10 * 10u, 0);
        bp = str_append(btxt, bp, 48, "%");
        if (lp_adj_is_tone_mod(ea)) bp = str_append(btxt, bp, 48, " *");
    } else {
        bp = str_append(btxt, bp, 48, "原厂 | 关闭");
    }
    if (s->last_apply_rc != 0) str_append(btxt, bp, 48, " !");
    place_label_scaled((void *)s->labels[LBL_BADGE], 28, 20, 222, 28,
                       0.78f, 1.282f, eff_slot > 0 ? T_WHITE : (s->ab_orig ? T_AMBER : T_SOFT));
    ((text_fn)FN_LABEL_SET_TEXT)((void *)s->labels[LBL_BADGE], btxt);

    /* ---- 2. Right Floating Glass Rail ---- */
    place_panel((void *)s->panels[PNL_RAIL], 396, 14, 232, 452);
    style_panel((void *)s->panels[PNL_RAIL], C_RAIL_BG, C_RAIL_EDGE, 1.0f);
    place_panel((void *)s->panels[PNL_RAIL_ACCENT], 397, 15, 230, 3);
    style_panel((void *)s->panels[PNL_RAIL_ACCENT], accent, C_TRANSPARENT, 0.0f);

    /* Header row (expanded title width prevents long-name clipping) */
    char *ht = (char *)s->texts[LBL_HDR_TITLE];
    char *hc = (char *)s->texts[LBL_HDR_COUNT];
    if (s->view_mode == MODE_TUNE) {
        (void)utf8_copy_bounded(ht, 0, 48, (const char *)s->look_names[active_slot], 28);
        int cp = uint_append(hc, 0, 48, (uint32_t)(s->tune_idx + 1), 0);
        str_append(hc, cp, 48, "/6");
    } else if (s->view_mode == MODE_PACKS) {
        str_append(ht, 0, 48, "SD /ZVC/ 导入");
        int cp = uint_append(hc, 0, 48, (uint32_t)(s->pack_cursor + 1), 0);
        cp = str_append(hc, cp, 48, "/");
        uint_append(hc, cp, 48, (uint32_t)(1 + s->sd.pack_count), 0);
    } else {
        str_append(ht, 0, 48, s->custom_pack ? "SD 滤镜包" : "创意滤镜");
        if (s->cursor == 0) {
            str_append(hc, 0, 48, "原厂");
        } else {
            int cp = uint_append(hc, 0, 48, (uint32_t)s->cursor, 1);
            cp = str_append(hc, cp, 48, "/");
            uint_append(hc, cp, 48, (uint32_t)s->active_count, 0);
        }
    }
    place_label_scaled((void *)s->labels[LBL_HDR_TITLE], 408, 26, 162, 24, 0.72f, 1.389f,
                       s->view_mode == MODE_TUNE ? T_WHITE : T_MUTED);
    ((text_fn)FN_LABEL_SET_TEXT)((void *)s->labels[LBL_HDR_TITLE], ht);
    place_label_scaled((void *)s->labels[LBL_HDR_COUNT], 572, 26, 44, 24, 0.74f, 1.351f, accent);
    ((text_fn)FN_LABEL_SET_TEXT)((void *)s->labels[LBL_HDR_COUNT], hc);

    /* ---- 3. Unified 3 Top Mode Tabs: [滤镜] | [微调] | [导入] ---- */
    static const char tab_names[3][8] = {"滤镜", "微调", "导入"};
    const int tx[3] = {408, 479, 550};
    for (int t = 0; t < 3; t++) {
        int hit = HIT_TAB_BASE + t;
        int active = (s->view_mode == t);
        const unsigned char *bg = (s->pressed_hit == hit) ? C_TAB_PRESS
                                                          : (active ? C_TAB_ACTIVE : C_TAB_IDLE);
        const unsigned char *eg = active ? accent : C_TAB_EDGE;
        const unsigned char *tc = active ? T_WHITE : T_MUTED;
        place_panel((void *)s->panels[PNL_TAB0 + t], tx[t], 56, 66, 28);
        style_panel((void *)s->panels[PNL_TAB0 + t], bg, eg, 1.0f);

        char *tt = (char *)s->texts[LBL_TAB0 + t];
        str_append(tt, 0, 48, tab_names[t]);
        place_label_scaled((void *)s->labels[LBL_TAB0 + t], tx[t], 57, 66, 22,
                           0.74f, 1.351f, tc);
        ((text_fn)FN_LABEL_SET_TEXT)((void *)s->labels[LBL_TAB0 + t], tt);
    }

    place_panel((void *)s->panels[PNL_DIV_TOP], 408, 92, 208, 1);
    style_panel((void *)s->panels[PNL_DIV_TOP], C_DIV, C_TRANSPARENT, 0.0f);
}

__attribute__((noinline))
static void lp_draw_rows(volatile struct lp_state *s, int32_t active_slot,
                         const unsigned char *accent) {
    const volatile struct lp_slot_adj *act_adj = &s->slot_adj[active_slot];
    static const char param_names[LP_NUM_PARAMS][12] = {
        "对比度", "高光", "阴影", "褪色", "饱和度", "强度"
    };
    int total_looks = lp_total_items(s);
    int total_packs = 1 + s->sd.pack_count;

    for (int r = 0; r < LP_ROWS; r++) {
        int y = 100 + r * 47;
        int is_focus = 0;
        int is_applied = 0;
        const unsigned char *fam_col = accent;
        char *rt = (char *)s->texts[LBL_ROW0 + r];

        if (s->view_mode == MODE_TUNE) {
            int pidx = s->tune_scroll + r;
            is_focus = (pidx == s->tune_idx);
            is_applied = (pidx >= 0 && pidx < LP_NUM_PARAMS && lp_param_is_mod(act_adj, pidx));
            if (pidx >= 0 && pidx < LP_NUM_PARAMS) {
                char vbuf[10];
                int vp = lp_format_param_val(vbuf, 0, 10, act_adj, pidx);
                int rp = str_append(rt, 0, 48, param_names[pidx]);
                int vcols = utf8_visual_cols(rt);
                int pad = 16 - vcols - vp;
                if (pad < 2) pad = 2;
                while (pad-- > 0 && rp < 46) rt[rp++] = ' ';
                rt[rp] = '\0';
                str_append(rt, rp, 48, vbuf);
            } else {
                rt[0] = '\0';
            }
        } else if (s->view_mode == MODE_PACKS) {
            int idx = s->pack_scroll + r;
            is_focus = (idx == s->pack_cursor);
            is_applied = (idx == s->pack_applied_idx);
            int rp = 0;
            if (idx == 0) {
                rp = str_append(rt, 0, 48, "00  内置 18款默认包");
                (void)rp;
            } else if (idx > 0 && idx < total_packs) {
                rp = uint_append(rt, rp, 48, (uint32_t)idx, 1);
                rp = str_append(rt, rp, 48, "  ");
                (void)utf8_copy_bounded(rt, rp, 48, (const char *)s->sd.packs[idx - 1].name, 26);
            } else {
                rt[0] = '\0';
            }
        } else {
            int item = s->scroll_top + r;
            is_focus = (item == s->cursor);
            is_applied = (!s->ab_orig && item == s->sel && item > 0);
            fam_col = lp_family_accent(lp_slot_family(s, item));
            int rp = 0;
            if (item >= 0 && item < total_looks) {
                rp = uint_append(rt, rp, 48, (uint32_t)item, 1);
                rp = str_append(rt, rp, 48, "  ");
                rp = utf8_copy_bounded(rt, rp, 48, (const char *)s->look_names[item], 24);
                if (item > 0 && lp_adj_is_tone_mod(&s->slot_adj[item])) {
                    str_append(rt, rp, 48, " *");
                }
            } else {
                rt[0] = '\0';
            }
        }

        const unsigned char *rbg = C_ROW_IDLE;
        const unsigned char *redge = C_ROW_EDGE;
        if (s->pressed_hit == HIT_ROW_BASE + r) {
            rbg = C_ROW_PRESS;
            redge = T_AMBER;
        } else if (is_focus) {
            rbg = C_ROW_FOCUS;
            redge = fam_col;
        } else if (is_applied) {
            rbg = C_ROW_ACTIVE;
            redge = (s->view_mode == MODE_LOOKS) ? fam_col : T_AMBER;
        }

        place_panel((void *)s->panels[PNL_ROW0 + r], 408, y, 208, 42);
        style_panel((void *)s->panels[PNL_ROW0 + r], rbg, redge, 1.0f);
        place_panel((void *)s->panels[PNL_RACC0 + r], 409, y + 1, 4, 40);
        style_panel((void *)s->panels[PNL_RACC0 + r],
                    (is_focus || is_applied) ? fam_col : C_MUTED_BAR, C_TRANSPARENT, 0.0f);

        place_label_scaled((void *)s->labels[LBL_ROW0 + r], 420, y + 6, 190, 28,
                           0.84f, 1.190f, is_focus ? T_WHITE : (is_applied ? T_AMBER : T_SOFT));
        ((text_fn)FN_LABEL_SET_TEXT)((void *)s->labels[LBL_ROW0 + r], rt);
    }

    place_panel((void *)s->panels[PNL_DIV_BOT], 408, 340, 208, 1);
    style_panel((void *)s->panels[PNL_DIV_BOT], C_DIV, C_TRANSPARENT, 0.0f);
}

__attribute__((noinline))
static void lp_draw_slider_and_dock(volatile struct lp_state *s, int32_t eff_slot,
                                    int32_t active_slot, const unsigned char *accent) {
    const volatile struct lp_slot_adj *act_adj = &s->slot_adj[active_slot];
    static const uint16_t STR_W[11]     = {0, 13, 26, 38, 51, 64, 77, 90, 102, 115, 128};
    static const uint16_t FADE_W[10]    = {0, 14, 28, 43, 57, 71, 85, 100, 114, 128};
    static const uint16_t BIPOLAR_W[10] = {0, 7, 14, 21, 28, 36, 43, 50, 57, 64};
    static const char param_names[LP_NUM_PARAMS][12] = {
        "对比度", "高光", "阴影", "褪色", "饱和度", "强度"
    };

    /* ---- 5. Real-Time Slider / Status Bar ---- */
    int active_param = (s->view_mode == MODE_TUNE) ? s->tune_idx : PAR_STRENGTH;
    char *sv = (char *)s->texts[LBL_STR_VAL];
    if (s->view_mode == MODE_PACKS) {
        if (s->pack_banner[0]) {
            (void)utf8_copy_bounded(sv, 0, 48, (const char *)s->pack_banner, 35);
        } else if (s->sd.pack_count > 0) {
            int sp = str_append(sv, 0, 48, "SD /ZVC/ 共 ");
            sp = uint_append(sv, sp, 48, (uint32_t)s->sd.pack_count, 0);
            str_append(sv, sp, 48, " 包");
        } else {
            int sp = str_append(sv, 0, 48, "无包 ");
            hex8_append(sv, sp, 48, s->sd.diag_code);
        }
        place_label_scaled((void *)s->labels[LBL_STR_VAL], 446, 348, 132, 22, 0.72f, 1.389f, T_SOFT);
        ((text_fn)FN_LABEL_SET_TEXT)((void *)s->labels[LBL_STR_VAL], sv);

        place_panel((void *)s->panels[PNL_STR_TRACK], 448, 376, 128, 6);
        style_panel((void *)s->panels[PNL_STR_TRACK], C_TRACK, C_TRANSPARENT, 0.0f);
        place_panel((void *)s->panels[PNL_STR_FILL], 448, 376, 1, 6);
        style_panel((void *)s->panels[PNL_STR_FILL], C_TRACK, C_TRANSPARENT, 0.0f);
    } else {
        int sp = str_append(sv, 0, 48, param_names[active_param]);
        sp = str_append(sv, sp, 48, "  ");
        if (s->view_mode == MODE_TUNE) {
            (void)lp_format_param_val(sv, sp, 48, act_adj, active_param);
        } else {
            sp = uint_append(sv, sp, 48, (uint32_t)(s->strength10 * 10), 0);
            str_append(sv, sp, 48, "%");
        }
        place_label_scaled((void *)s->labels[LBL_STR_VAL], 448, 348, 128, 22, 0.72f, 1.389f,
                           (eff_slot > 0 || s->view_mode == MODE_TUNE) ? T_WHITE : T_MUTED);
        ((text_fn)FN_LABEL_SET_TEXT)((void *)s->labels[LBL_STR_VAL], sv);

        place_panel((void *)s->panels[PNL_STR_TRACK], 448, 376, 128, 6);
        style_panel((void *)s->panels[PNL_STR_TRACK], C_TRACK, C_TRANSPARENT, 0.0f);
        if (active_param == PAR_STRENGTH) {
            int st_val = (s->view_mode == MODE_TUNE) ? (int)act_adj->strength10 : s->strength10;
            int fw = (eff_slot > 0) ? (int)STR_W[clamp_i32(st_val, 0, 10)] : 0;
            place_panel((void *)s->panels[PNL_STR_FILL], 448, 376, fw > 0 ? fw : 1, 6);
            style_panel((void *)s->panels[PNL_STR_FILL], fw > 0 ? accent : C_TRACK, C_TRANSPARENT, 0.0f);
        } else if (active_param == PAR_FADE) {
            int fw = (int)FADE_W[clamp_i32((int32_t)act_adj->fade, 0, 9)];
            const unsigned char *fc = s->ab_orig ? C_MUTED_BAR : accent;
            place_panel((void *)s->panels[PNL_STR_FILL], 448, 376, fw > 0 ? fw : 1, 6);
            style_panel((void *)s->panels[PNL_STR_FILL], fw > 0 ? fc : C_TRACK, C_TRANSPARENT, 0.0f);
        } else {
            int32_t val = 0;
            if (active_param == PAR_CONTRAST)        val = (int32_t)act_adj->contrast;
            else if (active_param == PAR_HIGHLIGHT)  val = (int32_t)act_adj->highlight;
            else if (active_param == PAR_SHADOW)     val = (int32_t)act_adj->shadow;
            else                                     val = (int32_t)act_adj->saturation;
            val = clamp_i32(val, -9, 9);
            const unsigned char *fc = s->ab_orig ? C_MUTED_BAR : accent;
            if (val > 0) {
                int fw = (int)BIPOLAR_W[val];
                place_panel((void *)s->panels[PNL_STR_FILL], 512, 376, fw, 6);
                style_panel((void *)s->panels[PNL_STR_FILL], fc, C_TRANSPARENT, 0.0f);
            } else if (val < 0) {
                int fw = (int)BIPOLAR_W[-val];
                place_panel((void *)s->panels[PNL_STR_FILL], 512 - fw, 376, fw, 6);
                style_panel((void *)s->panels[PNL_STR_FILL], fc, C_TRANSPARENT, 0.0f);
            } else {
                place_panel((void *)s->panels[PNL_STR_FILL], 511, 375, 2, 8);
                style_panel((void *)s->panels[PNL_STR_FILL], T_SOFT, C_TRANSPARENT, 0.0f);
            }
        }
    }

    /* [-] and [+] compact touch pills */
    place_panel((void *)s->panels[PNL_STR_MINUS], 408, 352, 32, 34);
    style_panel((void *)s->panels[PNL_STR_MINUS],
                s->pressed_hit == HIT_STR_MINUS ? C_PILL_PRESS : C_PILL_BG, C_PILL_EDGE, 1.0f);
    str_append((char *)s->texts[LBL_STR_MINUS], 0, 48, s->view_mode == MODE_PACKS ? "<" : "-");
    place_label_scaled((void *)s->labels[LBL_STR_MINUS], 408, 354, 32, 26, 0.90f, 1.111f, T_WHITE);
    ((text_fn)FN_LABEL_SET_TEXT)((void *)s->labels[LBL_STR_MINUS], (char *)s->texts[LBL_STR_MINUS]);

    place_panel((void *)s->panels[PNL_STR_PLUS], 584, 352, 32, 34);
    style_panel((void *)s->panels[PNL_STR_PLUS],
                s->pressed_hit == HIT_STR_PLUS ? C_PILL_PRESS : C_PILL_BG, C_PILL_EDGE, 1.0f);
    str_append((char *)s->texts[LBL_STR_PLUS], 0, 48, s->view_mode == MODE_PACKS ? ">" : "+");
    place_label_scaled((void *)s->labels[LBL_STR_PLUS], 584, 354, 32, 26, 0.90f, 1.111f, T_WHITE);
    ((text_fn)FN_LABEL_SET_TEXT)((void *)s->labels[LBL_STR_PLUS], (char *)s->texts[LBL_STR_PLUS]);

    /* ---- 6. Bottom 3-Button Action Dock ---- */
    int slot_mod = lp_adj_is_any_mod(act_adj);
    const unsigned char *md_bg = (s->pressed_hit == HIT_ACT_MODE) ? C_PILL_PRESS : C_PILL_BG;
    const unsigned char *md_ed = C_PILL_EDGE;
    const unsigned char *md_tc = T_WHITE;
    const char *md_lbl = "分组";
    if (s->view_mode == MODE_TUNE) {
        md_lbl = "重置";
        if (slot_mod) { md_ed = T_AMBER; md_tc = T_AMBER; }
    } else if (s->view_mode == MODE_PACKS) {
        md_lbl = "刷新";
    }
    place_panel((void *)s->panels[PNL_ACT_MODE], 408, 404, 66, 40);
    style_panel((void *)s->panels[PNL_ACT_MODE], md_bg, md_ed, 1.0f);
    str_append((char *)s->texts[LBL_ACT_MODE], 0, 48, md_lbl);
    place_label_scaled((void *)s->labels[LBL_ACT_MODE], 408, 409, 66, 26, 0.78f, 1.282f, md_tc);
    ((text_fn)FN_LABEL_SET_TEXT)((void *)s->labels[LBL_ACT_MODE], (char *)s->texts[LBL_ACT_MODE]);

    const unsigned char *ab_bg = (s->pressed_hit == HIT_ACT_AB)
                                     ? C_PILL_PRESS
                                     : ((s->view_mode != MODE_PACKS && s->ab_orig) ? C_PILL_AB_ON : C_PILL_BG);
    const unsigned char *ab_ed = (s->view_mode == MODE_PACKS) ? accent : (s->ab_orig ? T_AMBER : C_PILL_EDGE);
    const unsigned char *ab_tc = (s->view_mode != MODE_PACKS && s->ab_orig) ? T_AMBER : T_WHITE;
    const char *ab_lbl = (s->view_mode == MODE_PACKS) ? "载入" : (s->ab_orig ? "对比中" : "原片");
    place_panel((void *)s->panels[PNL_ACT_AB], 480, 404, 64, 40);
    style_panel((void *)s->panels[PNL_ACT_AB], ab_bg, ab_ed, 1.0f);
    str_append((char *)s->texts[LBL_ACT_AB], 0, 48, ab_lbl);
    place_label_scaled((void *)s->labels[LBL_ACT_AB], 480, 409, 64, 26, 0.78f, 1.282f, ab_tc);
    ((text_fn)FN_LABEL_SET_TEXT)((void *)s->labels[LBL_ACT_AB], (char *)s->texts[LBL_ACT_AB]);

    place_panel((void *)s->panels[PNL_ACT_DONE], 550, 404, 66, 40);
    style_panel((void *)s->panels[PNL_ACT_DONE],
                s->pressed_hit == HIT_ACT_DONE ? C_PILL_PRESS : C_PILL_BG, accent, 1.0f);
    str_append((char *)s->texts[LBL_ACT_DONE], 0, 48, "完成");
    place_label_scaled((void *)s->labels[LBL_ACT_DONE], 550, 409, 66, 26, 0.80f, 1.250f, T_WHITE);
    ((text_fn)FN_LABEL_SET_TEXT)((void *)s->labels[LBL_ACT_DONE], (char *)s->texts[LBL_ACT_DONE]);
}

static void lp_draw(volatile struct lp_state *s) {
    lp_sync_active_strength(s);
    lp_update_status_text(s);
    if (!s->attached || !s->layer) return;
    s->dirty = 0u;

    int32_t eff_slot = s->ab_orig ? 0 : s->sel;
    int32_t active_slot = (s->sel > 0 && s->sel <= s->active_count)
                              ? s->sel
                              : ((s->last_sel > 0 && s->last_sel <= s->active_count) ? s->last_sel : 1);
    int cur_fam = lp_slot_family(s, s->view_mode == MODE_TUNE ? active_slot : s->cursor);
    const unsigned char *accent = lp_family_accent(cur_fam);

    lp_draw_badge_and_tabs(s, eff_slot, active_slot, accent);
    lp_draw_rows(s, active_slot, accent);
    lp_draw_slider_and_dock(s, eff_slot, active_slot, accent);
}

static void lp_show(volatile struct lp_state *s, int active) {
    if (!s->attached || !s->layer) return;
    if (active) {
        s->visible = 1;
        s->pressed_hit = HIT_NONE;
        s->touch_ready = 0;
        s->last_touch_state = 0u;
        s->touching = 0;
        s->touch_hit = HIT_NONE;
        s->touch_cancelled = 0;
        s->hold_released = 0u;
        lp_sync_scroll(s);
        lp_sync_tune_scroll(s);
        lp_sync_pack_scroll(s);
        lp_draw(s);
        ((unary_fn)FN_LAYER_MOVE_LAST)(s->layer);
        ((bool_fn)FN_LAYER_SET_ACTIVE)(s->layer, 1);
    } else {
        if (s->ab_orig) {
            s->ab_orig = 0;
            (void)zvc_apply_slot(s, s->sel);
        }
        s->view_mode = MODE_LOOKS;
        lp_sync_active_strength(s);
        lp_update_status_text(s);
        s->visible = 0;
        s->pressed_hit = HIT_NONE;
        s->touching = 0;
        ((bool_fn)FN_LAYER_SET_ACTIVE)(s->layer, 0);
    }
}

static void lp_select_slot_live(volatile struct lp_state *s, int32_t slot) {
    int total = lp_total_items(s);
    if (slot < 0) slot = total - 1;
    if (slot >= total) slot = 0;
    s->cursor = slot;
    s->ab_orig = 0;
    s->sel = slot;
    if (slot > 0) s->last_sel = slot;
    lp_sync_active_strength(s);
    lp_sync_scroll(s);
    (void)zvc_apply_slot(s, s->sel);
    lp_draw(s);
}

static void lp_enter_tune(volatile struct lp_state *s) {
    if (s->sel == 0) {
        int32_t wake = (s->last_sel > 0 && s->last_sel <= s->active_count) ? s->last_sel : 1;
        s->sel = s->cursor = s->last_sel = wake;
        lp_sync_scroll(s);
    }
    s->ab_orig = 0;
    s->view_mode = MODE_TUNE;
    s->tune_idx = clamp_i32(s->tune_idx, 0, LP_NUM_PARAMS - 1);
    lp_sync_tune_scroll(s);
    lp_sync_active_strength(s);
    (void)zvc_apply_slot(s, s->sel);
    lp_draw(s);
}

static void lp_enter_packs(volatile struct lp_state *s) {
    s->view_mode = MODE_PACKS;
    s->pack_banner[0] = '\0';
    (void)zvc_sd_scan((struct zvc_sd_ctx *)&s->sd);
    lp_log("sd_scan", s->sd.diag_code);
    if (s->pack_cursor > s->sd.pack_count) s->pack_cursor = s->sd.pack_count;
    if (s->pack_applied_idx > s->sd.pack_count) s->pack_applied_idx = 0;
    lp_sync_pack_scroll(s);
    lp_draw(s);
}

static void lp_set_param_value(volatile struct lp_state *s, int param_idx, int32_t value) {
    if (s->ab_orig) {
        s->ab_orig = 0;
        if (s->sel == 0 && s->last_sel > 0) s->sel = s->cursor = s->last_sel;
    } else if (s->sel == 0) {
        if (s->last_sel <= 0 || s->last_sel > s->active_count) return;
        s->sel = s->cursor = s->last_sel;
        lp_sync_scroll(s);
    }
    volatile struct lp_slot_adj *a = &s->slot_adj[s->sel];
    if (param_idx == PAR_CONTRAST)        a->contrast = (int8_t)clamp_i32(value, -9, 9);
    else if (param_idx == PAR_HIGHLIGHT)  a->highlight = (int8_t)clamp_i32(value, -9, 9);
    else if (param_idx == PAR_SHADOW)     a->shadow = (int8_t)clamp_i32(value, -9, 9);
    else if (param_idx == PAR_FADE)       a->fade = (uint8_t)clamp_i32(value, 0, 9);
    else if (param_idx == PAR_SATURATION) a->saturation = (int8_t)clamp_i32(value, -9, 9);
    else                                  a->strength10 = (uint8_t)clamp_i32(value, 1, 10);
    /* The tune follows the look, not the slot: remember it under the look id. */
    if (s->sel > 0 && s->sel < LP_TOTAL_ITEMS) {
        volatile struct lp_id_mem *e = lp_mem_get(s, (const char *)s->look_ids[s->sel]);
        if (e) lp_copy_adj(&e->adj, &s->slot_adj[s->sel]);
    }
    lp_sync_active_strength(s);
    (void)zvc_apply_slot(s, s->sel);
    lp_draw(s);
}

static void lp_adjust_param(volatile struct lp_state *s, int param_idx, int delta) {
    if (s->ab_orig) {
        s->ab_orig = 0;
        if (s->sel == 0 && s->last_sel > 0) s->sel = s->cursor = s->last_sel;
    } else if (s->sel == 0) {
        if ((param_idx == PAR_STRENGTH && delta <= 0) || s->last_sel <= 0 || s->last_sel > s->active_count) {
            int32_t ns = clamp_i32(s->strength10 + delta, 1, 10);
            s->strength10 = ns;
            (void)zvc_apply_slot(s, 0);
            lp_draw(s);
            return;
        }
        s->sel = s->cursor = s->last_sel;
        lp_sync_scroll(s);
    }
    const volatile struct lp_slot_adj *a = &s->slot_adj[s->sel];
    int32_t cur = 0;
    if (param_idx == PAR_CONTRAST)        cur = (int32_t)a->contrast;
    else if (param_idx == PAR_HIGHLIGHT)  cur = (int32_t)a->highlight;
    else if (param_idx == PAR_SHADOW)     cur = (int32_t)a->shadow;
    else if (param_idx == PAR_FADE)       cur = (int32_t)a->fade;
    else if (param_idx == PAR_SATURATION) cur = (int32_t)a->saturation;
    else                                  cur = (int32_t)a->strength10;
    lp_set_param_value(s, param_idx, cur + delta);
}

static void lp_reset_current_slot(volatile struct lp_state *s) {
    int32_t target = (s->sel > 0 && s->sel <= s->active_count)
                         ? s->sel
                         : ((s->last_sel > 0 && s->last_sel <= s->active_count) ? s->last_sel : 1);
    s->ab_orig = 0;
    s->sel = s->cursor = target;
    lp_reset_adj(&s->slot_adj[target]);
    if (target > 0 && target < LP_TOTAL_ITEMS) {
        volatile struct lp_id_mem *e = lp_mem_get(s, (const char *)s->look_ids[target]);
        if (e) lp_reset_adj(&e->adj);
    }
    lp_sync_active_strength(s);
    (void)zvc_apply_slot(s, s->sel);
    lp_draw(s);
}

static void lp_toggle_ab(volatile struct lp_state *s) {
    if (s->ab_orig) {
        s->ab_orig = 0;
        if (s->sel == 0 && s->last_sel > 0) s->sel = s->last_sel;
        (void)zvc_apply_slot(s, s->sel);
    } else {
        if (s->sel > 0) s->last_sel = s->sel;
        s->ab_orig = 1;
        (void)zvc_apply_slot(s, 0);
    }
    lp_draw(s);
}

static void lp_cycle_family(volatile struct lp_state *s) {
    if (s->custom_pack) {
        /* Inside an imported pack the button walks the brands: it jumps to the
         * first look of the next brand, so a pack of several brands is one
         * press away from each of them. */
        int32_t cnt = s->active_count;
        if (cnt < 1) return;
        int32_t cur = (s->cursor >= 1 && s->cursor <= cnt) ? s->cursor : 1;
        uint8_t c0 = (cur < LP_TOTAL_ITEMS) ? s->look_cat[cur] : (uint8_t)CAT_OTHER;
        for (int32_t step = 1; step <= cnt; step++) {
            int32_t idx = cur + step;
            if (idx > cnt) idx -= cnt;
            if (s->look_cat[idx] != c0) {
                lp_select_slot_live(s, idx);
                return;
            }
        }
        /* One brand only: keep the old Stock / first look toggle. */
        lp_select_slot_live(s, s->cursor == 0 ? 1 : 0);
        return;
    }
    if (s->active_count >= 17) {
        if (s->cursor >= 1 && s->cursor <= 8) lp_select_slot_live(s, 9);
        else if (s->cursor >= 9 && s->cursor <= 16) lp_select_slot_live(s, 17);
        else lp_select_slot_live(s, 1);
    } else {
        lp_select_slot_live(s, s->cursor == 0 ? 1 : 0);
    }
}

__attribute__((noinline))
static void lp_import_pack(volatile struct lp_state *s, int32_t pack_idx) {
    if (pack_idx <= 0) {
        int32_t rc = lp_hot_swap_catalog(s, 0, ZVC_LOOK_COUNT, ZVC_CATALOG_DIGEST);
        if (rc != 0) {
            str_append((char *)s->pack_banner, 0, 36, rc == -12 ? "切换次数已满" : "恢复默认失败");
            lp_log("pack_rst_err", (uint32_t)rc);
            lp_draw(s);
            return;
        }
        s->catalog_ready = 1;
        s->cur_digest = ZVC_CATALOG_DIGEST;
        s->active_count = (int32_t)ZVC_LOOK_COUNT;
        s->custom_pack = 0;
        s->pack_applied_idx = 0;
        lp_load_builtin_names(s);
        lp_load_slot_tunes(s, (int32_t)ZVC_LOOK_COUNT);
        s->ab_orig = 0;
        s->sel = s->cursor = 0;
        s->last_sel = 1;
        s->scroll_top = 0;
        s->last_apply_rc = 0;
        s->view_mode = MODE_LOOKS;
        str_append((char *)s->pack_banner, 0, 36, "已恢复默认 18 款");
        lp_log("pack_builtin", 18u);
        lp_draw(s);
        return;
    }

    if (pack_idx > s->sd.pack_count) return;
    uint8_t *buf = (uint8_t *)zsd_mmap_anon(65536u);
    if (!buf) {
        str_append((char *)s->pack_banner, 0, 36, "内存不足");
        lp_draw(s);
        return;
    }
    uint32_t blen = 0u, cnt = 0u, fcrc = 0u;
    int rrc = zvc_sd_read_pack((struct zvc_sd_ctx *)&s->sd, pack_idx - 1,
                               buf, ZVC_BUNDLE_MAX_BYTES, &blen);
    if (rrc != 0) {
        zsd_munmap_anon(buf, 65536u);
        str_append((char *)s->pack_banner, 0, 36, "SD 读取失败");
        lp_log("pack_rd_err", (uint32_t)rrc);
        lp_draw(s);
        return;
    }
    int vrc = zvc_bundle_validate(buf, blen, &cnt, &fcrc);
    if (vrc != 0) {
        zsd_munmap_anon(buf, 65536u);
        str_append((char *)s->pack_banner, 0, 36,
                   (vrc == ZSD_ERR_CRC_FILE || vrc == ZSD_ERR_CRC_REC) ? "校验失败: CRC" : "包格式无效");
        lp_log("pack_val_err", (uint32_t)vrc);
        lp_draw(s);
        return;
    }
    int32_t hrc = lp_hot_swap_catalog(s, buf, cnt, fcrc);
    if (hrc != 0) {
        zsd_munmap_anon(buf, 65536u);
        str_append((char *)s->pack_banner, 0, 36, hrc == -12 ? "切换次数已满" : "内核加载失败");
        lp_log("pack_swp_err", (uint32_t)hrc);
        lp_draw(s);
        return;
    }

    (void)utf8_copy_bounded((char *)s->look_names[0], 0, 32, "关闭 (原厂)", 31);
    for (uint32_t i = 0u; i < cnt; i++) {
        const uint8_t *rec = buf + ZVC_BUNDLE_HDR_BYTES + i * ZVC_BUNDLE_REC_BYTES;
        const char *rname = (const char *)(rec + 32u);
        if (!rname[0]) rname = (const char *)rec;
        (void)utf8_copy_bounded((char *)s->look_names[i + 1u], 0, 32, rname, 31);
        /* The record id is the memory key and tells the brand of the look. */
        char idbuf[24];
        (void)utf8_copy_bounded(idbuf, 0, 24, (const char *)rec, 23);
        (void)utf8_copy_bounded((char *)s->look_ids[i + 1u], 0, 24, idbuf, 23);
        s->look_cat[i + 1u] = (uint8_t)lp_cat_of_id(idbuf);
    }
    zsd_munmap_anon(buf, 65536u);

    s->catalog_ready = 1;
    s->cur_digest = fcrc;
    s->active_count = (int32_t)cnt;
    s->custom_pack = 1;
    s->pack_applied_idx = pack_idx;
    lp_load_slot_tunes(s, (int32_t)cnt);
    s->ab_orig = 0;
    s->sel = s->cursor = 0;
    s->last_sel = 1;
    s->scroll_top = 0;
    s->last_apply_rc = 0;
    s->view_mode = MODE_LOOKS;
    int bp = str_append((char *)s->pack_banner, 0, 36, "已导入 ");
    bp = uint_append((char *)s->pack_banner, bp, 36, cnt, 0);
    str_append((char *)s->pack_banner, bp, 36, " 款滤镜");
    lp_log("pack_ok", (cnt << 16) | (fcrc & 0xffffu));
    lp_draw(s);
}

static int lp_hit_test(int x, int y) {
    if (x < 396) return HIT_LIVEVIEW;
    if (x > 628 || y < 14 || y > 466) return HIT_NONE;
    if (y >= 54 && y < 88) {
        if (x >= 404 && x < 476) return HIT_TAB_BASE + 0;
        if (x >= 477 && x < 548) return HIT_TAB_BASE + 1;
        if (x >= 549 && x < 622) return HIT_TAB_BASE + 2;
    }
    if (x >= 404 && x < 620) {
        for (int r = 0; r < LP_ROWS; r++) {
            int ry = 100 + r * 47;
            if (y >= ry && y < ry + 44) return HIT_ROW_BASE + r;
        }
    }
    if (y >= 348 && y < 392) {
        if (x >= 404 && x < 448) return HIT_STR_MINUS;
        if (x >= 448 && x < 576) return HIT_STR_TRACK;
        if (x >= 576 && x < 622) return HIT_STR_PLUS;
    }
    if (y >= 400 && y < 448) {
        if (x >= 404 && x < 476) return HIT_ACT_MODE;
        if (x >= 477 && x < 547) return HIT_ACT_AB;
        if (x >= 547 && x < 622) return HIT_ACT_DONE;
    }
    return HIT_NONE;
}

static void lp_activate_hit(volatile struct lp_state *s, int hit) {
    if (hit == HIT_LIVEVIEW || hit == HIT_ACT_DONE) {
        lp_show(s, 0);
        return;
    }
    if (hit == HIT_TAB_BASE + 0) {
        s->view_mode = MODE_LOOKS;
        lp_sync_scroll(s);
        lp_draw(s);
        return;
    }
    if (hit == HIT_TAB_BASE + 1) {
        lp_enter_tune(s);
        return;
    }
    if (hit == HIT_TAB_BASE + 2) {
        lp_enter_packs(s);
        return;
    }

    if (s->view_mode == MODE_PACKS) {
        int total_packs = 1 + s->sd.pack_count;
        if (hit == HIT_ACT_MODE) {
            lp_enter_packs(s);
            return;
        }
        if (hit == HIT_ACT_AB) {
            lp_import_pack(s, s->pack_cursor);
            return;
        }
        if (hit == HIT_STR_MINUS || hit == HIT_STR_PLUS) {
            int32_t next = s->pack_cursor + (hit == HIT_STR_PLUS ? 1 : -1);
            if (next < 0) next = total_packs - 1;
            if (next >= total_packs) next = 0;
            s->pack_cursor = next;
            lp_sync_pack_scroll(s);
            lp_draw(s);
            return;
        }
        if (hit >= HIT_ROW_BASE && hit < HIT_ROW_BASE + LP_ROWS) {
            int32_t idx = s->pack_scroll + (hit - HIT_ROW_BASE);
            if (idx >= 0 && idx < total_packs) {
                if (idx == s->pack_cursor) {
                    lp_import_pack(s, idx);
                } else {
                    s->pack_cursor = idx;
                    lp_sync_pack_scroll(s);
                    lp_draw(s);
                }
            }
        }
        return;
    }

    if (hit == HIT_ACT_AB) {
        lp_toggle_ab(s);
        return;
    }
    if (hit == HIT_ACT_MODE) {
        if (s->view_mode == MODE_TUNE) lp_reset_current_slot(s);
        else lp_cycle_family(s);
        return;
    }

    int active_param = (s->view_mode == MODE_TUNE) ? s->tune_idx : PAR_STRENGTH;
    if (hit == HIT_STR_MINUS) { lp_adjust_param(s, active_param, -1); return; }
    if (hit == HIT_STR_PLUS)  { lp_adjust_param(s, active_param, 1); return; }
    if (hit == HIT_STR_TRACK) {
        int32_t dx = clamp_i32(s->touch_x - 448, 0, 127);
        int32_t val;
        if (active_param == PAR_STRENGTH) {
            val = 1 + ((dx * 10) >> 7);
        } else if (active_param == PAR_FADE) {
            val = (dx * 10) >> 7;
        } else {
            val = ((dx * 19) >> 7) - 9;
        }
        lp_set_param_value(s, active_param, val);
        return;
    }

    if (s->view_mode == MODE_TUNE) {
        if (hit >= HIT_ROW_BASE && hit < HIT_ROW_BASE + LP_ROWS) {
            int32_t pidx = s->tune_scroll + (hit - HIT_ROW_BASE);
            if (pidx >= 0 && pidx < LP_NUM_PARAMS) {
                s->tune_idx = pidx;
                lp_sync_tune_scroll(s);
                lp_draw(s);
            }
        }
    } else if (hit >= HIT_ROW_BASE && hit < HIT_ROW_BASE + LP_ROWS) {
        int32_t item = s->scroll_top + (hit - HIT_ROW_BASE);
        if (item >= 0 && item < lp_total_items(s)) lp_select_slot_live(s, item);
    }
}

static void lp_handle_hold(volatile struct lp_state *s, uint32_t now, int pressed) {
    if (s->hold_have_sample && (now - s->hold_last_sample) > 250u) {
        /* the native screen swallowed a sample: restart the hold */
        s->hold_pending = 0u;
        s->hold_released = 1u;
    }
    s->hold_last_sample = now;
    s->hold_have_sample = 1u;
    if (!pressed) {
        s->hold_released = 1u;
        s->hold_pending = 0u;
        s->hold_fired = 0u;
        return;
    }
    /* Rising edge: the key was up before, so this press starts a new hold.
     * Before this fix "hold_released" was only ever set and never cleared, so
     * the guard below could never be passed and a long press never opened the
     * overlay - the picker was only reachable from the menu. */
    if (s->hold_released) {
        s->hold_released = 0u;
        s->hold_pending = 1u;
        s->hold_started = now;
        s->hold_fired = 0u;
        return;
    }
    if (s->hold_fired || !s->hold_pending) return;
    if ((now - s->hold_started) < LP_HOLD_MS) return;
    s->hold_fired = 1u;
    lp_show(s, s->visible ? 0 : 1);
}

static void lp_tick(void *self) {
    volatile struct lp_state *s = LP_STATE;
    if (s->magic != LP_MAGIC || !s->attached) return;
    if (self != (void *)s->ticker_buf || current_tid() != s->tid) return;

    uint32_t now = now_ms();
    s->ticks++;

    /* Drain thread-safe input queue strictly on the UI thread (zero off-thread wgtsys calls). */
    if (s->visible) {
        if (s->pending_close) {
            s->pending_close = 0u;
            s->pending_menu = 0u;
            s->pending_enter = 0u;
            s->pending_slot_delta = 0;
            s->pending_str_delta = 0;
            s->pending_wheel_delta = 0;
            lp_show(s, 0);
            return;
        }
        if (s->pending_menu) {
            s->pending_menu = 0u;
            if (s->view_mode != MODE_LOOKS) {
                s->view_mode = MODE_LOOKS;
                lp_sync_scroll(s);
                lp_draw(s);
            } else {
                lp_show(s, 0);
                return;
            }
        }
        if (s->pending_enter) {
            s->pending_enter = 0u;
            if (s->view_mode == MODE_PACKS) {
                lp_import_pack(s, s->pack_cursor);
            } else if (s->view_mode == MODE_TUNE) {
                s->pending_slot_delta = 0;
                s->pending_str_delta = 0;
                s->pending_wheel_delta = 0;
                lp_show(s, 0);
                return;
            } else if (s->view_mode == MODE_LOOKS && s->sel > 0) {
                lp_enter_tune(s);
            } else {
                lp_enter_packs(s);
            }
        }
        int32_t sd = s->pending_slot_delta;
        if (sd != 0) {
            s->pending_slot_delta = 0;
            if (s->view_mode == MODE_TUNE) {
                int32_t next = s->tune_idx + sd;
                while (next < 0) next += LP_NUM_PARAMS;
                while (next >= LP_NUM_PARAMS) next -= LP_NUM_PARAMS;
                s->tune_idx = next;
                lp_sync_tune_scroll(s);
                lp_draw(s);
            } else if (s->view_mode == MODE_PACKS) {
                int total_packs = 1 + s->sd.pack_count;
                int32_t next = s->pack_cursor + sd;
                while (next < 0) next += total_packs;
                while (next >= total_packs) next -= total_packs;
                s->pack_cursor = next;
                lp_sync_pack_scroll(s);
                lp_draw(s);
            } else {
                int total_looks = lp_total_items(s);
                int32_t next = s->cursor + sd;
                while (next < 0) next += total_looks;
                while (next >= total_looks) next -= total_looks;
                lp_select_slot_live(s, next);
            }
        }
        int32_t st = s->pending_str_delta;
        if (st != 0) {
            s->pending_str_delta = 0;
            if (s->view_mode == MODE_PACKS) {
                if (st > 0) {
                    lp_enter_packs(s);
                } else {
                    s->view_mode = MODE_LOOKS;
                    lp_sync_scroll(s);
                    lp_draw(s);
                }
            } else {
                int active_param = (s->view_mode == MODE_TUNE) ? s->tune_idx : PAR_STRENGTH;
                lp_adjust_param(s, active_param, st);
            }
        }
        int32_t wd = s->pending_wheel_delta;
        if (wd != 0) {
            s->pending_wheel_delta = 0;
            if (s->view_mode == MODE_TUNE) {
                lp_adjust_param(s, s->tune_idx, wd);
            } else if (s->view_mode == MODE_PACKS) {
                int total_packs = 1 + s->sd.pack_count;
                int32_t next = s->pack_cursor + wd;
                while (next < 0) next += total_packs;
                while (next >= total_packs) next -= total_packs;
                s->pack_cursor = next;
                lp_sync_pack_scroll(s);
                lp_draw(s);
            } else {
                int total_looks = lp_total_items(s);
                int32_t next = s->cursor + wd;
                while (next < 0) next += total_looks;
                while (next >= total_looks) next -= total_looks;
                lp_select_slot_live(s, next);
            }
        }
    }

    if ((now - s->last_tick_ms) < 15u) return;
    s->last_tick_ms = now;

    if (s->visible && s->need_top_raise && s->layer) {
        s->need_top_raise = 0u;
        ((unary_fn)FN_LAYER_MOVE_LAST)(s->layer);
        ((bool_fn)FN_LAYER_SET_ACTIVE)(s->layer, 1);
    }

    if (s->keys) {
        int menu_down = ((event_stat_fn)FN_INFRA_EVENT_STAT)(s->keys, 2, (int)KEY_MENU_POLL, 0);
        /* The long press depends on this raw status: log the first changes so the
         * body tells us what the camera really returns. */
        if (menu_down != (int)s->last_menu_poll) {
            s->last_menu_poll = (uint32_t)menu_down;
            if (s->menu_poll_logs < 8u) {
                s->menu_poll_logs++;
                lp_log("menu_poll", (uint32_t)menu_down);
            }
        }
        if (menu_down >= 0) {
            lp_handle_hold(s, now, menu_down == 1 ? 1 : 0);
        }
    }

    if (!s->visible || !s->system) return;

    short x = 32767, y = 32767;
    ((mouse_pos_fn)FN_WS_MOUSE_POS)(s->system, 0u, &x, &y);
    int state = ((mouse_state_fn)FN_WS_MOUSE_STATE)(s->system, 0u, 0u);
    if ((uint32_t)state != s->last_touch_state) {
        s->last_touch_state = (uint32_t)state;
        if (state == 5) {
            if (s->touch_ready) {
                int hit = (x >= 0 && x < 640 && y >= 0 && y < 480) ? lp_hit_test(x, y) : HIT_NONE;
                s->touch_x = (int32_t)x;
                if (!s->touching) {
                    s->touching = 1u;
                    s->touch_hit = hit;
                    s->touch_cancelled = (hit == HIT_NONE) ? 1u : 0u;
                } else if (hit != s->touch_hit) {
                    s->touch_cancelled = 1u;
                }
                int new_press = (s->touch_cancelled || hit == HIT_LIVEVIEW) ? HIT_NONE : hit;
                if (new_press != s->pressed_hit) {
                    s->pressed_hit = new_press;
                    lp_draw(s);
                }
            }
        } else if (state == 6) {
            s->touch_ready = 1u;
            if (s->touching) {
                int hit = s->touch_hit;
                uint32_t cancelled = s->touch_cancelled;
                s->touching = 0u;
                s->touch_hit = HIT_NONE;
                int had_press = (s->pressed_hit != HIT_NONE);
                s->pressed_hit = HIT_NONE;
                if (!cancelled && hit != HIT_NONE) {
                    lp_activate_hit(s, hit);
                } else if (had_press) {
                    lp_draw(s);
                }
            }
        }
    }
}

static void lp_destroy_layer_if_present(void *sys, uint32_t id) {
    if (!sys || !id) return;
    if (((create_layer_fn)FN_WS_GET_LAYER)(sys, (const uint32_t *)&id)) {
        ((create_layer_fn)FN_WS_DESTROY_LAYER)(sys, (const uint32_t *)&id);
    }
}

static void lp_teardown_ui(volatile struct lp_state *s) {
    if (!s->attached) return;
    if (s->layer) ((bool_fn)FN_LAYER_SET_ACTIVE)(s->layer, 0);
    if (s->ticker_layer) ((bool_fn)FN_LAYER_SET_ACTIVE)(s->ticker_layer, 0);
    ((bool_fn)FN_WGT_SET_ANIMATE)((void *)s->ticker_buf, 0);
    for (int i = LP_NUM_LABELS - 1; i >= 0; i--) {
        ((unary_fn)FN_LABEL_DTOR)((void *)s->labels[i]);
    }
    for (int i = LP_NUM_PANELS - 1; i >= 0; i--) {
        ((unary_fn)FN_PANEL_DTOR)((void *)s->panels[i]);
    }
    if (s->orig_ticker_vptr) *(uintptr_t **)s->ticker_buf = (uintptr_t *)s->orig_ticker_vptr;
    ((unary_fn)FN_WIDGET_DTOR)((void *)s->ticker_buf);
    lp_destroy_layer_if_present(s->system, s->layer_id);
    lp_destroy_layer_if_present(s->system, s->ticker_layer_id);
    s->attached = 0;
    s->layer = 0;
    s->ticker_layer = 0;
}

static int lp_ensure_ui(volatile struct lp_state *s) {
    if (s->attached) return 0;

    void *sys = ((ws_inst_fn)FN_WS_GET_INSTANCE)();
    if ((uintptr_t)sys < 0x10000u) return -1;
    void *keys = ((ws_inst_fn)FN_INFRA_GET_INST)();
    if ((uintptr_t)keys < 0x10000u) return -2;

    s->system = sys;
    s->keys = keys;
    s->tid = current_tid();

    s->layer_id = ((id_fn)FN_ID_GEN)("A7C_LOOK_PICK_V2");
    lp_destroy_layer_if_present(sys, s->layer_id);
    s->layer = ((create_layer_fn)FN_WS_CREATE_LAYER)(sys, (const uint32_t *)&s->layer_id);
    if (!s->layer) return -3;
    ((bool_fn)FN_LAYER_SET_ACTIVE)(s->layer, 0);
    ((bool_fn)FN_LAYER_SET_CLEAR)(s->layer, 1);

    for (int i = 0; i < LP_NUM_PANELS; i++) {
        init_panel((void *)s->panels[i], s->layer_id);
    }

    static const uint32_t label_aligns[LP_NUM_LABELS] = {
        HALIGN_LEFT,   /* LBL_BADGE */
        HALIGN_LEFT,   /* LBL_HDR_TITLE */
        HALIGN_RIGHT,  /* LBL_HDR_COUNT */
        HALIGN_CENTER, /* LBL_TAB0 */
        HALIGN_CENTER, /* LBL_TAB1 */
        HALIGN_CENTER, /* LBL_TAB2 */
        HALIGN_LEFT,   /* LBL_ROW0 */
        HALIGN_LEFT,   /* LBL_ROW1 */
        HALIGN_LEFT,   /* LBL_ROW2 */
        HALIGN_LEFT,   /* LBL_ROW3 */
        HALIGN_LEFT,   /* LBL_ROW4 */
        HALIGN_CENTER, /* LBL_STR_VAL */
        HALIGN_CENTER, /* LBL_STR_MINUS */
        HALIGN_CENTER, /* LBL_STR_PLUS */
        HALIGN_CENTER, /* LBL_ACT_MODE */
        HALIGN_CENTER, /* LBL_ACT_AB */
        HALIGN_CENTER  /* LBL_ACT_DONE */
    };
    for (int i = 0; i < LP_NUM_LABELS; i++) {
        if (init_label((void *)s->labels[i], s->layer_id, label_aligns[i])) return -4;
    }

    lp_memset((void *)s->ticker_buf, 0, LP_PANEL_BYTES);
    ((ctor_fn)FN_WIDGET_CTOR)((void *)s->ticker_buf);
    uintptr_t *orig_vt = *(uintptr_t *const *)s->ticker_buf;
    if (!orig_vt || orig_vt[32] != (uintptr_t)FN_WGT_ON_ANIMATE) return -5;
    s->orig_ticker_vptr = (uintptr_t)orig_vt;
    lp_memcpy((void *)s->vtable, orig_vt - 2, sizeof(s->vtable));
    s->vtable[34] = (uintptr_t)lp_tick;
    *(uintptr_t **)s->ticker_buf = (uintptr_t *)s->vtable + 2;

    s->ticker_layer_id = ((id_fn)FN_ID_GEN)("A7C_LOOK_PICK_TICK_V2");
    lp_destroy_layer_if_present(sys, s->ticker_layer_id);
    s->ticker_layer = ((create_layer_fn)FN_WS_CREATE_LAYER)(sys, (const uint32_t *)&s->ticker_layer_id);
    if (!s->ticker_layer) return -3;
    ((bool_fn)FN_LAYER_SET_CLEAR)(s->ticker_layer, 0);
    ((layer_id_fn)FN_WIDGET_SET_LAYER)((void *)s->ticker_buf, (const uint32_t *)&s->ticker_layer_id);
    ((bool_fn)FN_LAYER_SET_ACTIVE)(s->ticker_layer, 1);

    s->attached = 1;
    ((bool_fn)FN_WGT_SET_ANIMATE)((void *)s->ticker_buf, 1);
    return 0;
}

uint32_t lp_event_push_hook(void *mgr, void *ev, uint32_t notify) {
    volatile struct lp_state *s = LP_STATE;
    if (s->magic == LP_MAGIC && ev) {
        uint32_t id = *(const volatile uint32_t *)((uintptr_t)ev + 4u);
        if (!s->visible || s->pending_close) {
            if (s->swallow_enter_rel && id == KEY_ENTER_REL) {
                s->swallow_enter_rel = 0u;
                return 0u;
            }
            if (s->swallow_menu_rel && id == KEY_MENU_REL) {
                s->swallow_menu_rel = 0u;
                return 0u;
            }
            return lp_orig_event_push(mgr, ev, notify);
        }
        if (id == KEY_MENU_SYNTH || id == KEY_MENU_PRESS) {
            if (s->skip_first_menu) {
                s->skip_first_menu = 0u;
                s->need_top_raise = 1u;
                return lp_orig_event_push(mgr, ev, notify);
            }
            if (id == KEY_MENU_PRESS) s->swallow_menu_rel = 1u;
            s->pending_menu = 1u;
            return 0u;
        }
        if (id == KEY_MENU_REL) return 0u;
        if (id == KEY_DOWN_PRESS) {
            s->skip_first_menu = 0u;
            s->pending_slot_delta++;
            return 0u;
        }
        if (id == KEY_UP_PRESS) {
            s->skip_first_menu = 0u;
            s->pending_slot_delta--;
            return 0u;
        }
        if (id == KEY_RIGHT_PRESS) {
            s->skip_first_menu = 0u;
            s->pending_str_delta++;
            return 0u;
        }
        if (id == KEY_LEFT_PRESS) {
            s->skip_first_menu = 0u;
            s->pending_str_delta--;
            return 0u;
        }
        if (id == KEY_WHEEL_CW) {
            s->skip_first_menu = 0u;
            s->pending_wheel_delta++;
            return 0u;
        }
        if (id == KEY_WHEEL_CCW) {
            s->skip_first_menu = 0u;
            s->pending_wheel_delta--;
            return 0u;
        }
        if (id == KEY_ENTER_PRESS) {
            s->skip_first_menu = 0u;
            s->swallow_enter_rel = 1u;
            s->pending_enter = 1u;
            return 0u;
        }
        if (id == KEY_UP_REL || id == KEY_DOWN_REL ||
            id == KEY_LEFT_REL || id == KEY_RIGHT_REL || id == KEY_ENTER_REL) {
            return 0u;
        }
    }
    return lp_orig_event_push(mgr, ev, notify);
}

int lp_life(int on) {
    volatile struct lp_state *s = LP_STATE;
    if (!on) {
        if (s->magic == LP_MAGIC) {
            s->visible = 0;
            lp_teardown_ui(s);
            lp_reset_all_adj(s);
            s->strength10 = 10;
            (void)zvc_apply_slot(s, 0);
            s->sel = 0;
            s->status_magic = 0u;
            s->magic = 0u;
            lp_log("lp_off", 0u);
        }
        return 0;
    }

    if (s->magic == LP_MAGIC && s->attached && s->layer) {
        /* Fast 1-click reopen from Mods: preserve active LUT/pack/6-axis tuning and reuse widgets. */
        s->pending_close = 0u;
        s->pending_menu = 0u;
        s->pending_enter = 0u;
        s->pending_slot_delta = 0;
        s->pending_str_delta = 0;
        s->pending_wheel_delta = 0;
        s->view_mode = MODE_LOOKS;
        s->ab_orig = 0;
        s->touching = 0u;
        s->touch_hit = HIT_NONE;
        s->pressed_hit = HIT_NONE;
        s->swallow_enter_rel = 0u;
        s->swallow_menu_rel = 0u;
        s->skip_first_menu = 1u;
        s->need_top_raise = 1u;
        s->cursor = s->sel;
        lp_sync_active_strength(s);
        (void)zvc_ensure_catalog(s);
        lp_show(s, 1);
        lp_log("lp_reopen",
               (uint32_t)(((uint32_t)s->strength10 << 16) | ((uint32_t)s->sel << 8) |
                          (s->catalog_ready ? 1u : 0u)));
        return 0;
    }

    int32_t prev_sel = (s->magic == LP_MAGIC && s->sel >= 0 && s->sel <= (int32_t)ZVC_LOOK_COUNT)
                           ? s->sel : 0;
    int32_t prev_last = (s->magic == LP_MAGIC && s->last_sel >= 1 && s->last_sel <= (int32_t)ZVC_LOOK_COUNT)
                            ? s->last_sel : 1;
    int32_t prev_str = (s->magic == LP_MAGIC && s->strength10 >= 1 && s->strength10 <= 10)
                           ? s->strength10 : 10;
    s->magic = 0u;
    lp_memset((void *)s, 0, sizeof(*s));
    lp_reset_all_adj(s);
    lp_load_builtin_names(s);
    s->active_count = (int32_t)ZVC_LOOK_COUNT;
    s->cur_digest = ZVC_CATALOG_DIGEST;
    if (prev_sel > 0) s->slot_adj[prev_sel].strength10 = (uint8_t)prev_str;
    s->cursor = prev_sel;
    s->sel = prev_sel;
    s->last_sel = prev_last;
    s->strength10 = prev_str;
    s->pressed_hit = HIT_NONE;
    s->touch_hit = HIT_NONE;
    s->skip_first_menu = 1u;
    s->need_top_raise = 1u;

    (void)zvc_ensure_catalog(s);
    int ui_rc = lp_ensure_ui(s);
    if (ui_rc != 0) {
        lp_log("ui_err", (uint32_t)ui_rc);
        return ui_rc;
    }
    s->magic = LP_MAGIC;
    lp_show(s, 1);
    lp_log("lp_on", (uint32_t)((s->catalog_ready ? 1u : 0u) | ((uint32_t)s->sel << 8)));
    return 0;
}
