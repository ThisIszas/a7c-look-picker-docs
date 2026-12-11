/* Mod Loader v2 core: position-independent, loaded by the shim into mmap memory.
 *
 * - Builds the 7th "Mods" tab (same fake-node technique as v1).
 * - Rescans the mod folders every time the menu root is set; enabled mods keep their state.
 * - Loads SMOD v1 (fixed address) and SMOD v2 (relocatable, core-allocated memory) mods.
 * - Lifecycle: v2 on()/off() offsets; v1 flag bit 1 (Thumb entry at code_addr).
 * - Survives core upgrades: the context is versioned and adopted by the next core.
 * - Takes over a running v1 loader: imports its enabled mods, leaves its state and code intact.
 * - Reload request (MLV2_RELOAD_REQ): replaces an enabled mod with its new file in one UI-thread
 *   step (load + verify new code, OFF + verify old, ON new). Details at process_reload().
 *
 * - Layout: firmware addresses are ILCE-6400 reference addresses. core_init stores the shim's
 *   viewUnified2.so difference and the relocated shim slot in two words of this image; SMOD v2
 *   mods with a relocation table are moved by library (see SMOD_V2_FLAG_RELOC in mlv2.h).
 *
 * Rules for position independence: no writable globals outside .text.zdata (this image is
 * mapped RWX and written only by core_init), no static pointer tables; function and string
 * addresses are only taken at run time (PC-relative). build_wsl.sh rejects absolute relocations.
 */
#include "mlv2.h"
#include "mlv2_sys.h"
#include "mods_tab_look_layout.h"
#ifdef MLV2_TARGET_A7C
#include "mlv2_mtl.h"
#include "mtl_icon_rle.h"
#endif

#define CTX_MAGIC    0x58544332u  /* "2CTX" */
#define CTX_VERSION  4u
#define MAX_MODS     16u
#define MAX_PAGES    3u
#define MAX_FOLDERS  8u
#define KIND_V1      1u
#define KIND_V2      2u

typedef struct Node {
    void   **vtable;
    void   **children;
    int32_t  child_count;
    void    *props;
    void    *parent;
    uint32_t layer_depth;
    int32_t  selected_idx;
    uint32_t s1c, s20, s24;
} Node;

typedef struct {
    uint32_t target;
    uint8_t  size, fixup, pad[2];
    uint8_t  orig[SMOD_MAX_PATCH];
    uint8_t  patch[SMOD_MAX_PATCH];   /* v1: final bytes; v2: template (fixup applied at ON) */
} Hook;

typedef struct {
    char     name[32];
    char     path[80];
    char     folder[24];
    char     group[24];   /* the V5.0 group of the module (see MLV2_REGISTRY) */
    uint32_t fnv;
    uint8_t  kind, enabled, invalid, flags;
    uint8_t  hook_count, present, stale, off_called;
    uint32_t code_size;
    uint32_t extra_size;   /* v1: state_size; v2: bss_size */
    uint32_t addr;         /* v1: fixed code_addr; v2: mmap base (0 until first ON) */
    uint32_t map_size;     /* v2: size of the mapping at addr */
    uint32_t state_addr;   /* v1 only */
    uint32_t on_off, off_off;
    uint32_t data_off;     /* file offset of the code bytes */
    Hook     hooks[SMOD_MAX_HOOKS];
    uint8_t  sub_count, sub_bss_off, sub_pad[2];
    uint8_t  sub_vals[SMOD_SUBMENU_MAX_ITEMS];
    uint32_t sub_cfg_off;
    SmodSubmenuItem sub_items[SMOD_SUBMENU_MAX_ITEMS];
} Mod;

typedef struct {
    uint32_t magic, version;
    uint32_t mod_count, page_count;
    uint32_t vtable_ready;
    int32_t  sub_mod;      /* -1 = top-level Mods tab; >= 0 = active nested submenu mod index */
    Node    *orig_root;
    Node    *orig_tab5;
    uint32_t last_menu;
    void    *vtable[72];
    void    *root_children[8];
    Node     tab_node;
    Node     pages[MAX_PAGES];
    Node     items[MAX_MODS];
    Node     opts[2];
    void    *page_ptrs[MAX_PAGES];
    void    *item_ptrs[MAX_MODS];
    void    *opt_ptrs[2];
    Mod      mods[MAX_MODS];
    Mod      scan[MAX_MODS];   /* scratch for rescans */
    Mod      keep[MAX_MODS];   /* merge output (kept off the UI thread stack) */
    Mod      tmp;
    uint32_t scan_count;
    uint8_t  scan_buf[512];
    uint32_t folder_count, view_count;
    char     folder_names[MAX_FOLDERS][24];
    int16_t  view_map[MAX_MODS];
    uint8_t  in_folder;
    char     group_val[6][16];   /* the value column of a group row (must outlive refresh_rows) */
    void **original_children;
    int32_t original_child_count;
} Ctx;

#define CTX_BYTES ((sizeof(Ctx) + 0xfffu) & ~0xfffu)

#if !defined(MLV2_TARGET_ILCE6400A) && !defined(MLV2_TARGET_A6100) && !defined(MLV2_TARGET_A7C)
/* ---- CTX_VERSION 2 layout (mlv2-layout-build-4 on ILCE-6400, for live upgrade) ---- */
#define V2_MAX_MODS  12u
#define V2_MAX_PAGES 2u
typedef struct {
    char     name[32];
    char     path[64];
    uint32_t fnv;
    uint8_t  kind, enabled, invalid, flags;
    uint8_t  hook_count, present, stale, off_called;
    uint32_t code_size;
    uint32_t extra_size;
    uint32_t addr;
    uint32_t map_size;
    uint32_t state_addr;
    uint32_t on_off, off_off;
    uint32_t data_off;
    Hook     hooks[SMOD_MAX_HOOKS];
} V2Mod;
_Static_assert(sizeof(V2Mod) == 460u, "V2Mod layout");

typedef struct {
    uint32_t magic, version;
    uint32_t mod_count, page_count;
    uint32_t vtable_ready;
    Node    *orig_root;
    Node    *orig_tab5;
    uint32_t last_menu;
    void    *vtable[72];
    void    *root_children[8];
    Node     tab_node;
    Node     pages[V2_MAX_PAGES];
    Node     items[V2_MAX_MODS];
    Node     opts[2];
    void    *page_ptrs[V2_MAX_PAGES];
    void    *item_ptrs[V2_MAX_MODS];
    void    *opt_ptrs[2];
    V2Mod    mods[V2_MAX_MODS];
    V2Mod    scan[V2_MAX_MODS];
    V2Mod    keep[V2_MAX_MODS];
    V2Mod    tmp;
    uint32_t scan_count;
    void   **original_children;
    int32_t  original_child_count;
} V2Ctx;
_Static_assert(sizeof(V2Ctx) == 0x46d0u, "V2Ctx layout");
#endif

/* ---- v1 state layout (read-only, for takeover). Mirrors tools/native_camera/mod_loader.c. ---- */
typedef struct {
    char     name[32];
    char     path[64];
    uint8_t  enabled, hook_count, invalid, pad;
    uint32_t code_addr, code_size, state_addr, state_size, fnv1a_32;
    SmodV1Hook hooks[SMOD_MAX_HOOKS];
} V1Mod;
typedef struct {
    uint32_t magic, mod_count, page_count;
    uint8_t  scanned, vtable_copied, pad[2];
    void    *orig_root, *orig_tab5, **orig_children;
    uint32_t last_menu;
    void    *vtable[72];
    void    *root_children[8];
    Node     fake_root, mods_tab_node, page_nodes[2], item_nodes[12];
    void    *page_ptrs[2], *item_ptrs[12];
    V1Mod    mods[12];
} V1State;
_Static_assert(sizeof(V1Mod) == 440, "v1 ModEntry layout");

/* Written once by core_init (before any hook can reach this core), read PC-relative. */
__attribute__((section(".text.zdata"), used)) static volatile uint32_t core_view_bias = 0;
__attribute__((section(".text.zdata"), used)) static volatile uint32_t core_slot = 0;
__attribute__((section(".text.zdata"), used)) static volatile uint32_t core_libobj_bias = 0;
__attribute__((section(".text.zdata"), used)) static volatile uint32_t core_libobj_ok = 0;
#define VIEW(a) ((uint32_t)(a) + core_view_bias)
#ifdef MLV2_TARGET_ILCE6400A
#define REF_LIBOBJ_BASE 0x05fc2000u
#else
#define REF_LIBOBJ_BASE 0x05d18000u
#endif
#ifdef MLV2_TARGET_A7C
/* Fail closed if the alcor hook address and the reference libObj base drift apart: the
 * live hook address is MTL_HOOK_ADDR + core_libobj_bias, and core_libobj_bias is
 * (live base - REF_LIBOBJ_BASE), so MTL_HOOK_ADDR must be REF_LIBOBJ_BASE + the ELF
 * offset of the function inside libObj.so. */
_Static_assert(MTL_HOOK_ADDR == REF_LIBOBJ_BASE + MTL_LOOKUP_OFF,
               "a7C: MTL_HOOK_ADDR must be REF_LIBOBJ_BASE + 0x7f0656");
#endif

static Ctx *ctx_get(void) {
    if (!core_slot) return 0;
    ShimState *s = *(ShimState *volatile *)core_slot;
    if (!s || s->magic != MLV2_SHIM_MAGIC) return 0;
    Ctx *c = (Ctx *)s->ctx;
    return (c && c->magic == CTX_MAGIC) ? c : 0;
}

/* ---------------- fake menu node vtable entries ---------------- */
static int node_ret0(void) { return 0; }
static int node_ret1(void) { return 1; }
static int node_child_count(Node *n, int32_t *out) { *out = n->child_count; return 1; }
static int node_child(Node *n, int32_t idx1, void **out) {
    if (idx1 >= 1 && idx1 <= n->child_count) { *out = n->children[idx1 - 1]; return 1; }
    *out = 0;
    return 0;
}
static int node_cur_child(Node *n, void **out) {
    if (n->child_count > 0) { *out = n->children[0]; return 1; }
    *out = 0;
    return 0;
}
static int node_cur_idx(Node *n, int32_t *out) { (void)n; *out = 1; return 1; }

static int node_int_prop(Node *n, int32_t prop, int32_t *out) {
    if (prop == 11) { *out = 0; return 1; }
    Ctx *c = ctx_get();
    if (!c) return 0;
    if (prop == 12 && (uint32_t)n >= (uint32_t)&c->items[0] && (uint32_t)n < (uint32_t)&c->items[MAX_MODS]) {
        *out = 0;   /* option item type 0: OK maps to Action1 (E0523) */
        return 1;
    }
    if (n == &c->tab_node && c->orig_tab5) {
        typedef int (*fn_t)(void *, int32_t, int32_t *);
        return ((fn_t)c->orig_tab5->vtable[23])(c->orig_tab5, prop, out);
    }
    return 0;
}

#ifdef MLV2_TARGET_A7C
/* ---------------- Mods tab artwork ----------------
 *
 * The firmware draws a menu tab by asking the tab node for a resource id and then
 * resolving that id inside one of the uxc image containers. The resolution ends in
 * the alcor index search of libObj.so: libObj+0x79d4b6 on the ILCE-6400, libObj+
 * 0x7f0656 on the ILCE-7C FW 2.00 (E0522). The v1 loader shipped that as a separate
 * ModsTabLook mod; this core installs the hook itself, so the Mods tab owns its own
 * artwork instead of borrowing the sixth tab's star.
 *
 * The container is not known at build time: the firmware maps it from
 * /usr/share/app/image_*.uxc. The hook handler therefore discovers it at run time
 * from the database pointer the firmware passes in, and it accepts a database only
 * when that database proves the layout: the three artwork ids the ILCE-7C sixth tab
 * really uses (0x020cc117, 0x020cc12f, 0x020cc100) must resolve to records that
 * belong to block 0x66 and carry the very same index. Any other layout is refused,
 * and then the Mods tab keeps no artwork at all (an empty seventh cell, never a
 * wrong picture).
 *
 * The hook is asked for every resource of every image block, so the discovery runs
 * again for each foreign block until the right one shows up. A single shot attempt
 * would kill the hook as soon as the first lookup belongs to another block, and
 * the Mods tab would stay blank for the rest of the session.
 *
 * The Mods tab gets its three own slots (0x012 / 0x019 / 0x01a, the ones the
 * upstream ModsTabLook used). The tab node answers them with the matching resource
 * ids, the hook serves the records, and the slot is checked again on every lookup:
 * should the firmware ever claim one of them, we step aside.
 */
#define MTL_BLOCK      0x66u   /* the image block that holds the tab artwork */
#define MTL_W          96u     /* declared width: the rows are 192 bytes; the
                                 * firmware shears 91-pixel rows (E0522 v3) */
#define MTL_H          66u
#define MTL_PIXELS     (MTL_W * MTL_H)
#define MTL_BUF_BYTES  16384u
#define MTL_PIX_OFF    32u     /* the pixels start 32 bytes behind the record */
#define MTL_KNOWN_A    0x0117u /* the ILCE-7C sixth tab, inactive artwork */
#define MTL_KNOWN_B    0x012fu /* ... current artwork */
#define MTL_KNOWN_C    0x0100u /* ... tab bar focus artwork */
/* Our own three artwork slots (the upstream ModsTabLook uses the same ones). */
#define MTL_SLOT_A     0x012u  /* inactive */
#define MTL_SLOT_B     0x019u  /* current */
#define MTL_SLOT_C     0x01au  /* tab bar focus */

/* Discovered state; it lives in the core image so it survives a core upgrade. */
__attribute__((section(".text.zdata"), used)) static volatile uint32_t mtl_ready;
__attribute__((section(".text.zdata"), used)) static volatile uint32_t mtl_hooked;
__attribute__((section(".text.zdata"), used)) static volatile uint32_t mtl_slot_ok;
__attribute__((section(".text.zdata"), used)) static volatile uint32_t mtl_notes;
__attribute__((section(".text.zdata"), used)) static volatile uint32_t mtl_index_base;
__attribute__((section(".text.zdata"), used)) static volatile uint32_t mtl_record_base;
__attribute__((section(".text.zdata"), used)) static volatile uint32_t mtl_rec[3];

static uint32_t mtl_rd8(uint32_t a)  { return *(volatile uint8_t *)a; }
static uint32_t mtl_rd16(uint32_t a) { return *(volatile uint16_t *)a; }
static uint32_t mtl_rd32(uint32_t a) { return *(volatile uint32_t *)a; }

/* The hook runs inside the firmware resource lookup: it may write a few lines to
 * the log, but never more than a couple of dozen. */
static void mtl_note(const char *tag, uint32_t val) {
    if (mtl_notes >= 32u) return;
    mtl_notes++;
    ml_log(tag, val);
}

/* Is the database the block-0x66 image container of this camera? If it is, work out
 * where its index table and its record table live. The proof is the three artwork
 * ids the sixth tab really uses: they must resolve to records that belong to block
 * 0x66 and carry the very same index. Any other layout is refused, and then the
 * Mods tab keeps no artwork at all (an empty seventh cell, never a wrong picture).
 *
 * The firmware hands the hook every database it looks a resource up in, so this
 * runs again for every foreign block until the right one shows up. */
static int mtl_discover(uint32_t db) {
    if (db < 0x00100000u) return 0;
    uint32_t b0 = mtl_rd8(db);
    uint32_t mode = b0 & 3u;       /* the lookup supports the encodings 0, 1 and 3 */
    uint32_t hdr = b0 & 0x7cu;     /* size of the container header */
    if (mtl_rd16(db + 2u) != MTL_BLOCK) return 0;   /* a different image block */
    /* From here on the database claims to be ours: every step is logged. */
    if (mode != 0u || hdr < 8u || hdr > 64u) {
        mtl_note("mtl_hdr", (mode << 16) | hdr);
        mtl_slot_ok = 0u;
        return 0;
    }
    uint32_t w = mtl_rd32(db + 4u);
    uint32_t count = w & 0x1fffu;        /* entries of the index table */
    uint32_t doff = (w >> 11) & 0x7ffcu; /* offset of the record table */
    mtl_note("mtl_geom", (count << 16) | (doff & 0xffffu));
    if (count == 0u || count > 0x1fffu) { mtl_slot_ok = 0u; return 0; }
    uint32_t base = db + hdr;            /* the u16 index table */
    uint32_t table = base + doff;        /* the record table */
    /* Prove the layout with the three artwork ids the sixth tab really uses. */
    static const uint16_t known[3] = {MTL_KNOWN_A, MTL_KNOWN_B, MTL_KNOWN_C};
    for (uint32_t i = 0; i < 3u; i++) {
        uint32_t k = known[i];
        if (k >= count) { mtl_note("mtl_k_range", k); mtl_slot_ok = 0u; return 0; }
        uint32_t v = mtl_rd16(base + 2u * k);
        if (v == 0xffffu) { mtl_note("mtl_k_empty", k); mtl_slot_ok = 0u; return 0; }
        uint32_t rid = mtl_rd32(table + v * 4u);  /* record = table + v*4 */
        if (((rid >> 13) & 0x7ffu) != MTL_BLOCK || (rid & 0x1fffu) != k) {
            mtl_note("mtl_k_rid", rid);
            mtl_slot_ok = 0u;
            return 0;
        }
        if ((rid >> 24) != 0x1au) mtl_note("mtl_k_pfx", rid);   /* only a remark */
    }
    /* Our own three slots must be free, otherwise we would take a stock icon. */
    static const uint16_t ours[3] = {MTL_SLOT_A, MTL_SLOT_B, MTL_SLOT_C};
    for (uint32_t i = 0; i < 3u; i++) {
        if (ours[i] >= count) { mtl_note("mtl_o_range", ours[i]); mtl_slot_ok = 0u; return 0; }
        if (mtl_rd16(base + 2u * ours[i]) != 0xffffu) {
            mtl_note("mtl_o_busy", ours[i]);
            mtl_slot_ok = 0u;
            return 0;
        }
    }
    mtl_index_base = base;
    mtl_record_base = table;
    return 1;
}

/* Build one of the three artwork records (inactive, active, tab bar focus).
 * The record layout is the container one: {u32 res_id, u32 format, u16 w, u16 h,
 * u32 size, u32 offset}; the pixels live at record + 4 + offset. */
static uint32_t mtl_build(uint32_t k, uint32_t state) {
    uint32_t buf = ml_mmap_rwx(MTL_BUF_BYTES);
    if (!buf) return 0;
    const uint8_t *p = mtl_icon_rle;
    uint32_t npal = p[0] | (p[1] << 8), nruns = p[2] | (p[3] << 8);
    if (npal != MTL_ICON_NPAL || nruns != MTL_ICON_NRUNS) return 0;
    const uint8_t *pal = p + 4 + 2u * npal * state;
    const uint8_t *runs = p + 4 + 2u * npal * MTL_STATES;
    volatile uint16_t *px = (volatile uint16_t *)(buf + MTL_PIX_OFF);
    uint32_t n = 0;
    for (uint32_t r = 0; r < nruns; r++) {
        uint32_t cnt = runs[2u * r] + 1u, idx = runs[2u * r + 1u];
        if (idx >= npal) return 0;
        uint16_t c = (uint16_t)(pal[2u * idx] | (pal[2u * idx + 1u] << 8));
        while (cnt-- && n < MTL_PIXELS) px[n++] = c;
    }
    if (n != MTL_PIXELS) return 0;
    volatile uint32_t *rec = (volatile uint32_t *)buf;
    rec[0] = 0x1a000000u | (MTL_BLOCK << 13) | k;
    rec[1] = 0x80000000u;                       /* raw 16 bpp RGBA4444 */
    rec[2] = MTL_W | (MTL_H << 16);
    rec[3] = MTL_PIXELS * 2u;
    rec[4] = MTL_PIX_OFF - 4u;                 /* data = record + 4 + offset */
    return buf;
}

/* Is the database the container we discovered? The hook sits in libObj.so, so
 * every user of the resource lookup reaches it - the menu, the playback, all of
 * them. The offset we answer with is relative to the record table of our own
 * container, so it is only correct for that container: for any other one the
 * caller adds the offset to ITS record table and reads a record from a wild
 * address. That is what froze the camera when the playback screen asked for one
 * of our three indices: every other container has to run the original code. */
static int mtl_container_is_ours(uint32_t db) {
    if (mtl_rd16(db + 2u) != MTL_BLOCK) return 0;
    uint32_t hdr = mtl_rd8(db) & 0x7cu;
    uint32_t w = mtl_rd32(db + 4u);
    uint32_t doff = (w >> 11) & 0x7ffcu;
    return (db + hdr == mtl_index_base) && (db + hdr + doff == mtl_record_base);
}

/* Called from the hook handler (mlv2_mtl.S). Returns the offset the caller has to
 * add to the record table, or 0 when the original code has to run. */
uint32_t mtl_lookup(uint32_t db, uint32_t k) {
    uint32_t st;
    if (k == MTL_SLOT_A) st = 0u;
    else if (k == MTL_SLOT_B) st = 1u;
    else if (k == MTL_SLOT_C) st = 2u;
    else return 0;                     /* not our index: the original runs */
    if (!mtl_ready) {
        if (!mtl_discover(db)) return 0;   /* retry on the next lookup */
        mtl_ready = 1;
        mtl_note("mtl_ok", mtl_index_base);
    }
    /* Only our own container may be answered. */
    if (!mtl_container_is_ours(db)) {
        mtl_note("mtl_foreign", db);
        return 0;
    }
    /* The slot must still be empty; otherwise the original record wins. */
    if (mtl_rd16(mtl_index_base + 2u * k) != 0xffffu) {
        mtl_note("mtl_busy", k);
        mtl_slot_ok = 0u;
        return 0;
    }
    uint32_t buf = mtl_rec[st];
    if (!buf) {
        buf = mtl_build(k, st);
        if (!buf) return 0;
        mtl_rec[st] = buf;
        mtl_note("mtl_serve", k);
    }
    return buf - mtl_record_base;
}

/* Thumb encoding of "movw ip, #imm" and "movt ip, #imm" (ARMv7-A/M, T3).
 * The result is two halfwords: the first one carries the opcode and the top half of
 * the immediate, the second one the bottom half of the immediate and the register. */
static void mtl_enc(uint16_t *h, uint32_t op, uint32_t imm16, uint32_t rd) {
    h[0] = (uint16_t)(op | (((imm16 >> 11) & 1u) << 10) | ((imm16 >> 12) & 0xfu));
    h[1] = (uint16_t)((((imm16 >> 8) & 7u) << 12) | (rd << 8) | (imm16 & 0xffu));
}

/* Is the hook site carrying one of our own trampolines? We install exactly
 * "movw ip,#lo ; movt ip,#hi ; bx ip ; nop"; the firmware has no such sequence
 * at this address, so a site that matches is one of ours. */
static int mtl_is_ours(uint32_t site) {
    uint32_t h0 = mtl_rd16(site);
    uint32_t h2 = mtl_rd16(site + 4u);
    uint32_t h4 = mtl_rd16(site + 8u);
    uint32_t h5 = mtl_rd16(site + 10u);
    if (h4 != 0x4760u || h5 != 0x46c0u) return 0;   /* bx ip ; nop */
    /* MOVW (0xf240) and MOVT (0xf2c0) share the top byte 0xf2; they differ in
     * bits 7..4 (0x40 against 0xc0). */
    if ((h0 & 0xff00u) != 0xf200u) return 0;
    if ((h0 & 0x00f0u) != 0x0040u) return 0;        /* movw ip,#imm */
    if ((h2 & 0xff00u) != 0xf200u) return 0;
    if ((h2 & 0x00f0u) != 0x00c0u) return 0;        /* movt ip,#imm */
    return 1;
}

/* Put the jump in place. The twelve bytes of the original prologue are replaced by
 * "movw ip,#lo ; movt ip,#hi ; bx ip ; nop", so no code cave is needed.
 *
 * The site can already carry our trampoline: the core image was replaced on a
 * running camera, so the previous core is still mapped and still owns the hook.
 * The menu asks the *new* core for the artwork ids, and the new core answers
 * them only when it owns the hook itself - otherwise the Mods tab loses its
 * icon while it stays selectable. So a site that carries our own trampoline is
 * taken over instead of refused. */
static int mtl_install(uint32_t bias) {
    uint32_t base = REF_LIBOBJ_BASE + bias;
    uint32_t site = base + MTL_LOOKUP_OFF;
    /* The original prologue must still be there: push {r3-r7,lr}; add r7,sp,#0;
     * mov r5,r1; mov r4,r0; bl 0x7f0626. The bytes are the little endian image of
     * the halfwords b5f8 af00 460d 4604 f7ff ffe2. */
    static const uint8_t orig[12] = {0xf8u, 0xb5u, 0x00u, 0xafu, 0x0du, 0x46u,
                                     0x04u, 0x46u, 0xffu, 0xf7u, 0xe2u, 0xffu};
    if (ml_memcmp((const void *)site, orig, sizeof(orig)) != 0) {
        /* What the site holds right now: the four halfwords of the jump. */
        mtl_note("mtl_sig", (mtl_rd16(site) << 16) | mtl_rd16(site + 4u));
        mtl_note("mtl_sig2", (mtl_rd16(site + 8u) << 16) | mtl_rd16(site + 10u));
        if (!mtl_is_ours(site)) {
            mtl_note("mtl_orig", mtl_rd32(site));
            return 0;
        }
        mtl_note("mtl_take", mtl_rd32(site));
    }
    if (ml_make_rwx(site, sizeof(orig)) < 0) {
        mtl_note("mtl_prot", site);
        return 0;
    }
    uint32_t slots = mtl_arm(bias);
    if (!slots) { mtl_note("mtl_arm", 0u); return 0; }
    volatile uint32_t *sl = (volatile uint32_t *)slots;
    /* The assembler must have computed the same runtime addresses we expect. */
    if (sl[0] != ((base + MTL_HELPER_OFF) | 1u)) { mtl_note("mtl_help", sl[0]); return 0; }
    if (sl[1] != ((base + MTL_CONT_OFF) | 1u)) { mtl_note("mtl_cont", sl[1]); return 0; }
    uint32_t handler = sl[2];
    if (!handler) { mtl_note("mtl_hand", 0u); return 0; }
    /* movw ip,#lo ; movt ip,#hi ; bx ip ; nop */
    uint16_t patch[6];
    mtl_enc(&patch[0], 0xf240u, handler & 0xffffu, 12u);
    mtl_enc(&patch[2], 0xf2c0u, (handler >> 16) & 0xffffu, 12u);
    /* BX encodes the register in bits 6..3, so "bx ip" is 0x4760 and not 0x4700
     * ("bx r0"). 0x46c0 is a nop. */
    patch[4] = 0x4760u;
    patch[5] = 0x46c0u;
    ml_memcpy((void *)site, patch, sizeof(orig));
    ml_flush_all(site, site + sizeof(orig));
    ml_flush_all(slots, slots + 16u);
    if (ml_memcmp((const void *)site, patch, sizeof(orig)) != 0) {
        mtl_note("mtl_write", 0u);
        return 0;
    }
    mtl_hooked = 1;
    mtl_note("mtl_install", handler);
    return 1;
}
#endif /* MLV2_TARGET_A7C */

/* Is the Mods tab artwork hook live? On the ILCE-6400 the v1 loader's ModsTabLook mod
 * installs it; on the ILCE-7C this core installs it itself. */
static int mtl_present(void) {
#if defined(MLV2_TARGET_A6100)
    return 0;   /* no alcor hook site known for the a6100 */
#elif defined(MLV2_TARGET_A7C)
    return mtl_hooked ? 1 : 0;
#else
    if (!core_libobj_ok) return 0;
    return *(volatile uint32_t *)(MTL_HOOK_ADDR + 2u + core_libobj_bias) == 0xf000f8dfu;
#endif
}

static int node_resid_prop(Node *n, int32_t prop, uint32_t *out) {
    Ctx *c = ctx_get();
    if (c && n == &c->tab_node && (prop == 29 || prop == 30 || prop == 31)) {
        /* E0522 built-in tab artwork: 29 inactive, 30 current, 31 tab-bar focus. */
#if defined(MLV2_TARGET_A7C)
        /* Our own three slots in the block-0x66 container. The answer does not
         * depend on the container being discovered already: the hook verifies the
         * layout while it serves the very lookup this resource id causes. */
        if (mtl_present() && mtl_slot_ok) {
            uint32_t st = (prop == 29) ? 0u : ((prop == 30) ? 1u : 2u);
            static const uint32_t slot[3] = {MTL_SLOT_A, MTL_SLOT_B, MTL_SLOT_C};
            *out = 0x02000000u | (MTL_BLOCK << 13) | slot[st];
            return 1;
        }
#else
        *out = prop == 29 ? 0x020cc012u : 0x020cc000u + (uint32_t)prop - 5u;
        return 1;
#endif
    }
    if (c && n == &c->tab_node && (prop == 2 || prop == 29 || prop == 30 || prop == 31)) {
        /* The Mods tab must not borrow anything from the sixth tab.
         *
         * Measured on the ILCE-7C FW 2.00 body (2026-12-09, /tmp_bt/mods/mod_loader.log):
         *   tab6_prop2      = 0            the sixth tab owns NO property-2 resource
         *   tab6_icon       = 0x020cc117   its inactive tab artwork
         *   tab6_icon_cur   = 0x020cc12f   its current tab artwork
         *   tab6_icon_focus = 0x020cc100   its tab-bar focus artwork
         * So the property-2 forwarding this file used to do was a no-op on the 7C (the
         * sixth tab owns no property 2), and the real leak was the artwork properties:
         * forwarding 29/30/31 handed the Mods tab the sixth tab's own resource IDs, the
         * firmware reused one texture for both tabs, and the sixth column was repainted
         * from the Mods tab's state. Answer "no such property" for all four so the
         * firmware applies its own default and the sixth column keeps its resources.
         * The Mods tab has artwork of its own when the alcor hook is live (libObj.so
         * + 0x7f0656, see mods_tab_look_layout.h). */
        *out = 0;
        return 0;
    }
    *out = 0;
    return 0;
}

static int node_is_disabled(Node *n, uint8_t *out) { (void)n; if (out) *out = 0; return 0; }

/* Point the core-owned vtable entries at this core's functions (also after an upgrade). */
static void vtable_bind(Ctx *c) {
    if (!c->vtable_ready) {
        for (uint32_t i = 0; i < 72u; i++) c->vtable[i] = (void *)node_ret0;
        c->vtable[4] = (void *)node_child_count;
        c->vtable[9] = (void *)node_child;
        c->vtable[10] = (void *)node_cur_child;
        c->vtable[12] = (void *)node_cur_idx;
    } else {
        for (uint32_t i = 65u; i < 72u; i++) c->vtable[i] = (void *)node_ret0;
        c->vtable[35] = (void *)node_ret1;
    }
    c->vtable[23] = (void *)node_int_prop;
    c->vtable[32] = (void *)node_resid_prop;
    c->vtable[40] = (void *)node_is_disabled;
}

/* ---------------- scanning ---------------- */
struct dirent64 { uint64_t ino; int64_t off; uint16_t reclen; uint8_t type; char name[1]; };

static int ends_with_mod(const char *s) {
    int n = 0;
    while (s[n]) n++;
    return n > 4 && s[n - 4] == '.' && s[n - 3] == 'm' && s[n - 2] == 'o' && s[n - 1] == 'd';
}

static void join(char *out, uint32_t cap, const char *dir, const char *file) {
    uint32_t i = 0;
    while (*dir && i + 2 < cap) out[i++] = *dir++;
    out[i++] = '/';
    while (*file && i + 1 < cap) out[i++] = *file++;
    out[i] = 0;
}

static const char *base_name(const char *p) {
    const char *b = p;
    for (; *p; p++) if (*p == '/') b = p + 1;
    return b;
}

static int already_listed(Ctx *c, const char *path) {
    for (uint32_t i = 0; i < c->scan_count; i++)
        if (!ml_strcmp(base_name(c->scan[i].path), base_name(path))) return 1;
    return 0;
}


/* ---------------- SMOD v2 relocation (SMOD_V2_FLAG_RELOC) ---------------- */
/* Runtime base of each named library: start of its first mapping at file offset 0. */
static int maps_bases(const SmodRelocLib *libs, uint32_t n, uint32_t *base) {
    for (uint32_t i = 0; i < n; i++) base[i] = 0;
    int fd = ml_open("/proc/self/maps", ML_O_RDONLY);
    if (fd < 0) return 0;
    char buf[512], line[200];
    uint32_t len = 0;
    int got;
    while ((got = ml_read(fd, buf, sizeof(buf))) > 0) {
        for (int k = 0; k < got; k++) {
            char ch = buf[k];
            if (ch != '\n') { if (len + 1u < sizeof(line)) line[len++] = ch; continue; }
            line[len] = 0;
            /* "lo-hi perms offset dev inode path" */
            uint32_t lo = 0, off = 0, i = 0;
            while (line[i] && line[i] != '-') { char c = line[i++]; lo = lo * 16u + (uint32_t)(c <= '9' ? c - '0' : (c | 0x20) - 'a' + 10); }
            while (line[i] && line[i] != ' ') i++;
            while (line[i] == ' ') i++;
            while (line[i] && line[i] != ' ') i++;          /* perms */
            while (line[i] == ' ') i++;
            while (line[i] && line[i] != ' ') { char c = line[i++]; off = off * 16u + (uint32_t)(c <= '9' ? c - '0' : (c | 0x20) - 'a' + 10); }
            const char *path = 0;
            for (uint32_t j = i; line[j]; j++) if (line[j] == '/') { path = line + j; break; }
            if (path && !off) {
                const char *leaf = base_name(path);
                for (uint32_t li = 0; li < n; li++)
                    if (!base[li] && !ml_strcmp(leaf, libs[li].name)) base[li] = lo;
            }
            len = 0;
        }
    }
    ml_close(fd);
    for (uint32_t i = 0; i < n; i++) if (!base[i]) return 0;
    return 1;
}

/* Read and check the table at the current file position; fills libs and bias. Returns nrel or -1.
 * With code != 0 the listed words of the loaded code are relocated. */
static int reloc_apply(int fd, uint32_t code_size, uint8_t *code, SmodRelocLib *libs, uint32_t *bias,
                       uint32_t *nlib_out) {
    uint32_t hdr[2], base[SMOD_RELOC_MAX_LIBS];
    if (ml_read(fd, hdr, 8) != 8 || hdr[0] != SMOD_RELOC_MAGIC) return -1;
    uint32_t nlib = hdr[1] & 0xffffu, nrel = hdr[1] >> 16;
    if (!nlib || nlib > SMOD_RELOC_MAX_LIBS || nrel > SMOD_RELOC_MAX) return -1;
    *nlib_out = nlib;
    uint32_t h = ml_fnv1a((const uint8_t *)hdr, 8);
    if (ml_read(fd, libs, nlib * sizeof(SmodRelocLib)) != (int)(nlib * sizeof(SmodRelocLib))) return -1;
    h = ml_fnv1a_more(h, (const uint8_t *)libs, nlib * sizeof(SmodRelocLib));
    for (uint32_t i = 0; i < nlib; i++) {
        libs[i].name[23] = 0;
        if (libs[i].ref_hi <= libs[i].ref_lo) return -1;
    }
    int have_bases = maps_bases(libs, nlib, base);
    if (have_bases) {
        for (uint32_t i = 0; i < nlib; i++) bias[i] = base[i] - libs[i].ref_lo;
    }
    uint32_t words[64];
    for (uint32_t done = 0; done < nrel;) {
        uint32_t chunk = nrel - done > 64u ? 64u : nrel - done;
        if (ml_read(fd, words, chunk * 4u) != (int)(chunk * 4u)) return -1;
        h = ml_fnv1a_more(h, (const uint8_t *)words, chunk * 4u);
        for (uint32_t k = 0; k < chunk; k++) {
            uint32_t off = words[k] & 0xffffffu, lib = words[k] >> 24;
            if (lib >= nlib || (off & 3u) || off + 4u > code_size) return -1;
            if (code && have_bases) {
                uint32_t w;
                ml_memcpy(&w, code + off, 4);
                w += bias[lib];
                ml_memcpy(code + off, &w, 4);
            }
        }
        done += chunk;
    }
    uint32_t want;
    if (ml_read(fd, &want, 4) != 4 || want != h) return -1;
    if (!have_bases) return -2;
    return (int)nrel;
}

/* Parse SMOD_V2_FLAG_SUBMENU ("SMNU") trailer at the current file position. */
static int submenu_parse(int fd, Mod *m) {
    SmodSubmenuHeader sh;
    if (ml_read(fd, &sh, sizeof(sh)) != (int)sizeof(sh) || sh.magic != SMOD_SUBMENU_MAGIC) return 0;
    if (!sh.item_count || sh.item_count > SMOD_SUBMENU_MAX_ITEMS) return 0;
    if ((uint32_t)sh.bss_cfg_off + (uint32_t)sh.item_count > m->extra_size) return 0;
    if (sh.cfg_call_off && (!(sh.cfg_call_off & 1u) || sh.cfg_call_off >= m->code_size)) return 0;
    uint32_t bytes = (uint32_t)sh.item_count * (uint32_t)sizeof(SmodSubmenuItem);
    if (ml_read(fd, m->sub_items, bytes) != (int)bytes) return 0;
    uint32_t h = ml_fnv1a((const uint8_t *)&sh, sizeof(sh));
    h = ml_fnv1a_more(h, (const uint8_t *)m->sub_items, bytes);
    uint32_t want = 0;
    if (ml_read(fd, &want, 4) != 4 || want != h) return 0;
    for (uint32_t i = 0; i < sh.item_count; i++) {
        SmodSubmenuItem *it = &m->sub_items[i];
        if (it->opt_count < 2u || it->opt_count > SMOD_SUBMENU_MAX_OPTS || it->default_val >= it->opt_count)
            return 0;
        it->label[23] = 0;
        for (uint32_t k = 0; k < SMOD_SUBMENU_MAX_OPTS; k++) it->opts[k][17] = 0;
        m->sub_vals[i] = it->default_val;
    }
    m->sub_count = sh.item_count;
    m->sub_bss_off = sh.bss_cfg_off;
    m->sub_cfg_off = sh.cfg_call_off;
    return 1;
}

/* Parse one .mod header into m; returns 1 if valid. */
static int parse_mod(const char *path, Mod *m) {
    int fd = ml_open(path, ML_O_RDONLY);
    if (fd < 0) return 0;
    uint8_t hdr[68];
    int ok = ml_read(fd, hdr, sizeof(hdr)) == (int)sizeof(hdr);
    const SmodV1Header *h1 = (const SmodV1Header *)hdr;
    const SmodV2Header *h2 = (const SmodV2Header *)hdr;
    ml_memset(m, 0, sizeof(*m));
    if (ok && h1->magic == SMOD_MAGIC && h1->version == 1u && h1->hook_count <= SMOD_MAX_HOOKS &&
        h1->code_size && !(h1->code_size & 3u) && h1->code_addr >= 0x00100000u) {
        m->kind = KIND_V1;
        m->flags = (uint8_t)h1->flags;
        m->hook_count = (uint8_t)h1->hook_count;
        m->code_size = h1->code_size;
        m->extra_size = h1->state_size;
        m->addr = h1->code_addr;
        m->state_addr = h1->state_addr;
        m->fnv = h1->fnv1a_32;
        ml_memcpy(m->name, h1->name, 31);
        for (uint32_t i = 0; i < m->hook_count && ok; i++) {
            SmodV1Hook hk;
            ok = ml_read(fd, &hk, sizeof(hk)) == (int)sizeof(hk) && hk.patch_size >= 1u &&
                 hk.patch_size <= SMOD_MAX_PATCH && hk.target_addr >= 0x00100000u;
            if (!ok) break;
            m->hooks[i].target = hk.target_addr;
            m->hooks[i].size = (uint8_t)hk.patch_size;
            m->hooks[i].fixup = SMOD_V2_NO_FIXUP;
            ml_memcpy(m->hooks[i].orig, hk.orig_bytes, SMOD_MAX_PATCH);
            ml_memcpy(m->hooks[i].patch, hk.hook_bytes, SMOD_MAX_PATCH);
        }
        m->data_off = 68u + m->hook_count * 40u;
    } else if (ok && h2->magic == SMOD_MAGIC && h2->version == 2u && h2->hook_count <= SMOD_MAX_HOOKS &&
               h2->code_size && !(h2->code_size & 3u) && h2->code_size + h2->bss_size <= 1024u * 1024u &&
               (!h2->on_off || ((h2->on_off & 1u) && h2->on_off < h2->code_size)) &&
               (!h2->off_off || ((h2->off_off & 1u) && h2->off_off < h2->code_size))) {
        m->kind = KIND_V2;
        m->flags = (uint8_t)h2->flags;
        m->hook_count = (uint8_t)h2->hook_count;
        m->code_size = h2->code_size;
        m->extra_size = h2->bss_size;
        m->on_off = h2->on_off;
        m->off_off = h2->off_off;
        m->fnv = h2->fnv1a_32;
        ml_memcpy(m->name, h2->name, 31);
        for (uint32_t i = 0; i < m->hook_count && ok; i++) {
            SmodV2Hook hk;
            ok = ml_read(fd, &hk, sizeof(hk)) == (int)sizeof(hk) && hk.patch_size >= 1u &&
                 hk.patch_size <= SMOD_MAX_PATCH && hk.target_addr >= 0x00100000u &&
                 (hk.fixup_off == SMOD_V2_NO_FIXUP || hk.fixup_off + 4u <= hk.patch_size);
            if (!ok) break;
            m->hooks[i].target = hk.target_addr;
            m->hooks[i].size = hk.patch_size;
            m->hooks[i].fixup = hk.fixup_off;
            ml_memcpy(m->hooks[i].orig, hk.orig_bytes, SMOD_MAX_PATCH);
            ml_memcpy(m->hooks[i].patch, hk.tmpl, SMOD_MAX_PATCH);
        }
        m->data_off = 68u + m->hook_count * 40u;
        if (ok && (m->flags & SMOD_V2_FLAG_RELOC)) {
            SmodRelocLib libs[SMOD_RELOC_MAX_LIBS];
            uint32_t bias[SMOD_RELOC_MAX_LIBS];
            ml_lseek(fd, m->data_off + m->code_size);
            uint32_t nlib = 0;
            int nrel = reloc_apply(fd, m->code_size, 0, libs, bias, &nlib);
            if (nrel == -2) {
                m->invalid = 1;               /* a listed library is not mapped: shown as ERR */
                ml_log("reloc_nolib", 0);
            } else if (nrel < 0) {
                ok = 0;
            } else {
                for (uint32_t i = 0; i < m->hook_count; i++)
                    for (uint32_t li = 0; li < nlib; li++)
                        if (m->hooks[i].target >= libs[li].ref_lo && m->hooks[i].target < libs[li].ref_hi) {
                            m->hooks[i].target += bias[li];
                            break;
                        }
            }
        }
        if (ok && (m->flags & SMOD_V2_FLAG_SUBMENU)) {
            if (m->flags & SMOD_V2_FLAG_ACTION) {
                ok = 0;
            } else {
                if (!(m->flags & SMOD_V2_FLAG_RELOC)) ml_lseek(fd, m->data_off + m->code_size);
                if (!submenu_parse(fd, m)) ok = 0;
            }
        }
    } else {
        ok = 0;
    }
    ml_close(fd);
    if (!ok) { ml_log("scan_bad", h1->magic); return 0; }
    ml_memset(m->path, 0, sizeof(m->path));
    for (uint32_t k = 0; k < sizeof(m->path) - 1u && path[k]; k++) m->path[k] = path[k];
    m->name[31] = 0;
    m->present = 1;
    return 1;
}

static void scan_mods_in(Ctx *c, const char *dir, const char *folder) {
    int dfd = ml_open(dir, ML_O_RDONLY | ML_O_DIRECTORY);
    if (dfd < 0) return;
    char sub_paths[MAX_FOLDERS][80];
    char sub_names[MAX_FOLDERS][24];
    uint32_t nsub = 0;
    int n;
    while ((n = ml_getdents64(dfd, c->scan_buf, sizeof(c->scan_buf))) > 0 && c->scan_count < MAX_MODS) {
        for (int pos = 0; pos < n && c->scan_count < MAX_MODS;) {
            struct dirent64 *d = (struct dirent64 *)(c->scan_buf + pos);
            pos += d->reclen;
            if (d->name[0] == '.') continue;
            char path[80];
            join(path, sizeof(path), dir, d->name);
            if (!folder && d->type == 4u && !ends_with_mod(d->name)) {
                if (nsub < MAX_FOLDERS) {
                    ml_memcpy(sub_paths[nsub], path, sizeof(sub_paths[nsub]));
                    ml_memset(sub_names[nsub], 0, sizeof(sub_names[nsub]));
                    for (uint32_t k = 0; k < 23u && d->name[k]; k++) sub_names[nsub][k] = d->name[k];
                    nsub++;
                }
                continue;
            }
            if (!ends_with_mod(d->name)) continue;
            if (already_listed(c, path)) continue;   /* first folder wins for a given file name */
            Mod *m = &c->scan[c->scan_count];
            if (parse_mod(path, m)) {
                ml_memset(m->folder, 0, sizeof(m->folder));
                if (folder) {
                    for (uint32_t k = 0; k < 23u && folder[k]; k++) m->folder[k] = folder[k];
                }
                c->scan_count++;
            }
        }
    }
    ml_close(dfd);
    for (uint32_t s = 0; s < nsub && c->scan_count < MAX_MODS; s++)
        scan_mods_in(c, sub_paths[s], sub_names[s]);
}

static void scan_dir(Ctx *c, const char *dir) { scan_mods_in(c, dir, 0); }

/* Rescan every folder and merge: enabled mods always stay; disabled ones follow the files. */
static void rescan(Ctx *c) {
    /* Folders in priority order, NUL-separated (built at run time; no pointer table). */
    const char *dirs = "/mnt/mmca1/mods\0/media/mmca1/mods\0/mnt/sd/mods\0/tmp_bt/mods\0";
    int managed = ml_open(MLV2_SD_MANAGED, ML_O_RDONLY);
    if (managed >= 0) {
        ml_close(managed);
        dirs = "/tmp_bt/mods\0";
    }
    c->scan_count = 0;
    for (const char *d = dirs; *d; ) {
        scan_dir(c, d);
        while (*d) d++;
        d++;
    }
    Mod *out = c->scan;
    Mod *keep = c->keep;
    uint32_t keep_n = 0;
    /* Pass 1: enabled mods stay, refreshed with presence / staleness. */
    for (uint32_t i = 0; i < c->mod_count; i++) {
        Mod *m = &c->mods[i];
        if (!m->enabled) continue;
        m->present = 0;
        m->stale = 0;
        for (uint32_t j = 0; j < c->scan_count; j++)
            if (!ml_strcmp(out[j].path, m->path)) { m->present = 1; m->stale = out[j].fnv != m->fnv; out[j].present = 2; }
        ml_memcpy(&keep[keep_n++], m, sizeof(Mod));
    }
    /* Pass 2: disabled entries are replaced by the current files (keeping any v2 mapping). */
    for (uint32_t j = 0; j < c->scan_count && keep_n < MAX_MODS; j++) {
        if (out[j].present == 2) continue;
        Mod *nm = &out[j];
        int known = 0;
        for (uint32_t i = 0; i < c->mod_count; i++)
            if (!ml_strcmp(c->mods[i].path, nm->path)) known = 1;
        if (!known && nm->kind == KIND_V2 && (nm->flags & SMOD_V2_FLAG_AUTO_ON) &&
            !(nm->flags & SMOD_V2_FLAG_ACTION) && !nm->invalid)
            nm->present = 3;              /* first appearance of an auto-on mod: switched ON below */
        for (uint32_t i = 0; i < c->mod_count; i++) {
            Mod *old = &c->mods[i];
            if (old->enabled || ml_strcmp(old->path, nm->path)) continue;
            if (old->fnv == nm->fnv) {
                nm->invalid = old->invalid;   /* unchanged file keeps its ERR state */
                if (nm->sub_count && old->sub_count == nm->sub_count)
                    ml_memcpy(nm->sub_vals, old->sub_vals, SMOD_SUBMENU_MAX_ITEMS);
            }
            if (old->kind == KIND_V2 && nm->kind == KIND_V2 && old->addr &&
                old->map_size >= nm->code_size + nm->extra_size) {
                nm->addr = old->addr;
                nm->map_size = old->map_size;
            }
        }
        ml_memcpy(&keep[keep_n++], nm, sizeof(Mod));
    }
    /* Sort by display name for a stable menu order. */
    for (uint32_t i = 1; i < keep_n; i++)
        for (uint32_t k = i; k > 0 && ml_strcmp(keep[k - 1].name, keep[k].name) > 0; k--) {
            ml_memcpy(&c->tmp, &keep[k], sizeof(Mod));
            ml_memcpy(&keep[k], &keep[k - 1], sizeof(Mod));
            ml_memcpy(&keep[k - 1], &c->tmp, sizeof(Mod));
        }
    for (uint32_t i = 0; i < keep_n; i++) ml_memcpy(&c->mods[i], &keep[i], sizeof(Mod));
    c->mod_count = keep_n;
}

static int is_action(const Mod *m) { return m->kind == KIND_V2 && (m->flags & SMOD_V2_FLAG_ACTION); }
static int has_submenu(const Mod *m) {
    return m->kind == KIND_V2 && (m->flags & SMOD_V2_FLAG_SUBMENU) && m->sub_count > 0u;
}

/* ---------------- V5.0 module registry ----------------
 *
 * The Mods page is not a file list any more: it is built from this table. The
 * registry owns the group of every module and the modules that V5.0 plans but
 * has not shipped yet - those show up as "未安装", so the page shows the whole
 * plan instead of only what happens to be on the card.
 *
 * A module that is installed but not listed lands in the group "misc".
 *
 * Adding a module to V5.0 is therefore: drop the .mod file next to the others
 * and add one line here. No other code has to change.
 */
typedef struct {
    char name[24];   /* the file base name of the module */
    char label[24];  /* the Chinese label shown in the page */
    char group[8];   /* the group id */
} Registry;

static const Registry MLV2_REGISTRY[] = {
    { "LookPicker.mod",    "滤镜与外观", "image" },
    { "FocusBracket.mod",  "对焦包围",   "image" },
    { "ScreenCal.mod",     "屏幕校色",   "image" },
    { "MenuTouchFull.mod", "菜单触控",   "input" },
};
#define MLV2_REGISTRY_N ((uint32_t)(sizeof(MLV2_REGISTRY) / sizeof(MLV2_REGISTRY[0])))

/* Copy a short string without reading past its end. */
static void copy_str(char *dst, uint32_t cap, const char *src) {
    uint32_t i = 0;
    for (; i + 1u < cap && src[i]; i++) dst[i] = src[i];
    dst[i] = 0;
}

/* The group of a module: the registry first, then the directory folder it was
 * dropped into, then "misc". */
static const char *module_group(const Mod *m) {
    const char *base = base_name(m->path);
    for (uint32_t k = 0; k < MLV2_REGISTRY_N; k++)
        if (!ml_strcmp(MLV2_REGISTRY[k].name, base)) return MLV2_REGISTRY[k].group;
    if (m->folder[0]) return m->folder;
    return "misc";
}

/* The label of a module: the registry label, or the name the module carries. */
static const char *module_label(const Mod *m) {
    const char *base = base_name(m->path);
    for (uint32_t k = 0; k < MLV2_REGISTRY_N; k++)
        if (!ml_strcmp(MLV2_REGISTRY[k].name, base)) return MLV2_REGISTRY[k].label;
    return m->name;
}

/* Is the planned module k installed? */
static int registry_installed(const Ctx *c, uint32_t k) {
    for (uint32_t i = 0; i < c->mod_count; i++)
        if (!ml_strcmp(base_name(c->mods[i].path), MLV2_REGISTRY[k].name)) return 1;
    return 0;
}

/* The Chinese label of a group id. */
static const char *group_label(const char *group) {
    if (!ml_strcmp(group, "image")) return "画面";
    if (!ml_strcmp(group, "sound")) return "声音";
    if (!ml_strcmp(group, "input")) return "操控";
    if (!ml_strcmp(group, "tool"))  return "工具";
    if (!ml_strcmp(group, "misc"))  return "其他";
    return group;
}

/* The fixed order of the groups, so the page never depends on the scan order. */
static int group_rank(const char *group) {
    if (!ml_strcmp(group, "image")) return 0;
    if (!ml_strcmp(group, "sound")) return 1;
    if (!ml_strcmp(group, "input")) return 2;
    if (!ml_strcmp(group, "tool"))  return 3;
    return 4;
}

/* Write an unsigned number into a string. */
static uint32_t fmt_u32(char *dst, uint32_t pos, uint32_t v) {
    char tmp[12];
    uint32_t n = 0;
    if (!v) tmp[n++] = '0';
    while (v) {
        uint32_t q = v / 10u;
        tmp[n++] = (char)('0' + (v - q * 10u));
        v = q;
    }
    while (n) dst[pos++] = tmp[--n];
    return pos;
}

/* ---------------- menu tree ---------------- */
static void rebuild_view(Ctx *c) {
    /* The group of every module. */
    for (uint32_t i = 0; i < c->mod_count; i++)
        copy_str(c->mods[i].group, sizeof(c->mods[i].group), module_group(&c->mods[i]));
    /* The groups: every group that holds an installed module or a planned one. */
    c->folder_count = 0;
    for (uint32_t i = 0; i < c->mod_count; i++) {
        const char *f = c->mods[i].group;
        if (!f[0]) continue;
        int seen = 0;
        for (uint32_t k = 0; k < c->folder_count; k++)
            if (!ml_strcmp(c->folder_names[k], f)) seen = 1;
        if (!seen && c->folder_count < MAX_FOLDERS)
            copy_str(c->folder_names[c->folder_count++], 24u, f);
    }
    for (uint32_t k = 0; k < MLV2_REGISTRY_N; k++) {
        if (registry_installed(c, k)) continue;
        const char *g = MLV2_REGISTRY[k].group;
        int seen = 0;
        for (uint32_t f = 0; f < c->folder_count; f++)
            if (!ml_strcmp(c->folder_names[f], g)) seen = 1;
        if (!seen && c->folder_count < MAX_FOLDERS)
            copy_str(c->folder_names[c->folder_count++], 24u, g);
    }
    /* A fixed group order, so the page never depends on the scan order. */
    for (uint32_t i = 1; i < c->folder_count; i++)
        for (uint32_t k = i; k > 0 && group_rank(c->folder_names[k]) < group_rank(c->folder_names[k - 1]); k--) {
            char tmp[24];
            ml_memcpy(tmp, c->folder_names[k], 24u);
            ml_memcpy(c->folder_names[k], c->folder_names[k - 1], 24u);
            ml_memcpy(c->folder_names[k - 1], tmp, 24u);
        }
    if (c->in_folder > c->folder_count) c->in_folder = 0;
    uint32_t n = 0;
    if (!c->in_folder) {
        /* The top level lists the groups. */
        for (uint32_t f = 0; f < c->folder_count && n < MAX_MODS; f++)
            c->view_map[n++] = (int16_t)(-(int16_t)(f + 2u));
    } else {
        const char *fname = c->folder_names[c->in_folder - 1u];
        c->view_map[n++] = -1;   /* < Back */
        for (uint32_t i = 0; i < c->mod_count && n < MAX_MODS; i++)
            if (!ml_strcmp(c->mods[i].group, fname)) c->view_map[n++] = (int16_t)i;
        /* The planned modules of this group that are not installed yet. */
        for (uint32_t k = 0; k < MLV2_REGISTRY_N && n < MAX_MODS; k++)
            if (!ml_strcmp(MLV2_REGISTRY[k].group, fname) && !registry_installed(c, k))
                c->view_map[n++] = (int16_t)(-1000 - (int32_t)k);
    }
    c->view_count = n;
}

static void build_tree(Ctx *c) {
    uint32_t n_items;
    if (c->sub_mod >= 0 && (uint32_t)c->sub_mod < c->mod_count && has_submenu(&c->mods[c->sub_mod])) {
        n_items = 2u + (uint32_t)c->mods[c->sub_mod].sub_count;
    } else {
        c->sub_mod = -1;
        n_items = c->view_count ? c->view_count : 1u;
    }
    uint32_t n_pages = n_items > 12u ? 3u : (n_items > 6u ? 2u : 1u);
    c->page_count = n_pages;
    for (uint32_t i = 0; i < n_items && i < MAX_MODS; i++) {
        uint32_t pg_idx = i >= 12u ? 2u : (i >= 6u ? 1u : 0u);
        uint32_t pos1 = i - pg_idx * 6u + 1u;
        Node *it = &c->items[i];
        it->vtable = c->vtable;
        it->children = c->opt_ptrs;
        it->child_count = 2;
        it->parent = &c->pages[pg_idx];
        it->layer_depth = 4;
        it->selected_idx = 1;
        it->s1c = it->s20 = pos1;
        it->s24 = 1;
        c->item_ptrs[i] = it;
    }
    for (uint32_t o = 0; o < 2u; o++) {
        Node *op = &c->opts[o];
        op->vtable = c->vtable;
        op->children = 0;
        op->child_count = 0;
        op->parent = &c->items[0];
        op->selected_idx = -1;
        op->s1c = op->s20 = o + 1u;
        op->s24 = o ? 1u : 2u;
        c->opt_ptrs[o] = op;
    }
    for (uint32_t p = 0; p < n_pages; p++) {
        uint32_t start = p * 6u, rem = n_items - start;
        Node *pg = &c->pages[p];
        pg->vtable = c->vtable;
        pg->children = &c->item_ptrs[start];
        pg->child_count = (int32_t)(rem > 6u ? 6u : rem);
        pg->parent = &c->tab_node;
        pg->layer_depth = 3;
        pg->selected_idx = 1;
        pg->s1c = pg->s20 = p + 1u;
        pg->s24 = 1;
        c->page_ptrs[p] = pg;
    }
    c->tab_node.vtable = c->vtable;
    c->tab_node.children = c->page_ptrs;
    c->tab_node.child_count = (int32_t)n_pages;
    c->tab_node.layer_depth = 2;
    c->tab_node.selected_idx = 1;
    c->tab_node.s1c = c->tab_node.s20 = 7;
    c->tab_node.s24 = 1;
}

static void toggle(Mod *m);
static int process_reload(Ctx *c);

static int sd_disabled(Ctx *c) {
    int fd = ml_open(MLV2_SD_DISABLED, ML_O_RDONLY);
    if (fd < 0) return 0;
    ml_close(fd);
    for (uint32_t i = 0; i < c->mod_count; i++) {
        Mod *m = &c->mods[i];
        if (m->enabled) toggle(m);
    }
    return 1;
}

static void sd_acknowledge_stop(const Ctx *c) {
    for (uint32_t i = 0; i < c->mod_count; i++)
        if (c->mods[i].enabled) return;
    int fd = ml_open(MLV2_SD_STOPPED, ML_O_WR_CREAT_APP);
    if (fd >= 0) ml_close(fd);
}

/* Counted, so that a view which keeps rebuilding its tree cannot fill the log. */
__attribute__((section(".text.zdata"), used)) static volatile uint32_t root_foreign_notes;
__attribute__((section(".text.zdata"), used)) static volatile uint32_t root_shape_notes;

#if defined(MLV2_TARGET_A7C)
/* Is this the page tab bar of the menu?
 *
 * The judgement must not call into the firmware. vtable slot 32 is the property
 * getter on the tab class only; on any other node it is a different method with a
 * different signature, and calling it takes the camera down - the MENU never
 * opens and the body reboots (2026-12-10: every view builds a tree of its own,
 * and the playback tree passes the child count filter too, so the artwork query
 * was a wild call on a node that is not a tab).
 *
 * The shape is the only safe evidence: the page tab bar is six tab nodes of one
 * and the same class. The node pointers cannot be compared - the firmware
 * rebuilds the menu tree whenever the menu is opened, so the children are new
 * objects every time - but the class of a tab does not change, so its vtable
 * pointer does.
 *
 * The verdict and the shape are logged, so a refused tree can be identified from
 * /tmp_bt/mods/mod_loader.log instead of being guessed at.
 */
static int root_is_tabbar(Node *root) {
    if (!root || !root->children) return 0;
    Node *ch[6];
    uint32_t vt = 0u;
    uint32_t same = 0u;
    for (uint32_t i = 0; i < 6u; i++) {
        ch[i] = (Node *)root->children[i];
        if (!ch[i] || !ch[i]->vtable) return 0;
        uint32_t v = (uint32_t)ch[i]->vtable;
        if (v < 0x04000000u || v >= 0x20000000u) return 0;
        if (i == 0u) vt = v;
        if (v == vt) same++;
    }
    int ok = (same == 6u);
    /* The shape of the tree is a measurement, not a guess: log the class of
     * every child, so a tree that is refused can be recognised afterwards. */
    if (root_shape_notes < 4u) {
        root_shape_notes++;
        ml_log("tv0", (uint32_t)ch[0]->vtable);
        ml_log("tv1", (uint32_t)ch[1]->vtable);
        ml_log("tv2", (uint32_t)ch[2]->vtable);
        ml_log("tv3", (uint32_t)ch[3]->vtable);
        ml_log("tv4", (uint32_t)ch[4]->vtable);
        ml_log("tv5", (uint32_t)ch[5]->vtable);
        ml_log("tabbar_root", (uint32_t)root->vtable);
        ml_log(ok ? "tabbar_ok" : "tabbar_no", same | ((uint32_t)root->child_count << 8));
    }
    return ok;
}
#endif

static uint32_t core_before_set_root(uint32_t menu, uint32_t root_addr) {
    (void)menu;
    Node *root = (Node *)root_addr;
    if (!root || root_addr < 0x00100000u || (root->child_count != 6 && root->child_count != 7)) return root_addr;
    if (!root->vtable || (uint32_t)root->vtable < 0x00100000u || !root->children ||
        (uint32_t)root->children < 0x00100000u) return root_addr;
    Ctx *c = ctx_get();
    if (!c) return root_addr;
    /* Only the page tab bar of the menu may be extended. A tree we have
     * already extended is ours by definition; a fresh tree must look like the
     * page tab bar before we touch its children. */
#if defined(MLV2_TARGET_A7C)
    if (root->children != c->root_children && !root_is_tabbar(root)) {
        if (root_foreign_notes < 8u) {   /* the log lives in a 1 MiB tmpfs */
            root_foreign_notes++;
            ml_log("root_foreign", root_addr);
        }
        return root_addr;
    }
#endif
    if (sd_disabled(c)) {
        if (root == c->orig_root && root->children == c->root_children && c->original_children) {
            root->children = c->original_children;
            root->child_count = c->original_child_count;
        }
        if (root->children != c->root_children) sd_acknowledge_stop(c);
        return root_addr;
    }
    if (!c->vtable_ready) {
        for (uint32_t i = 0; i < 65u; i++) c->vtable[i] = root->vtable[i];
        c->vtable_ready = 1;
        vtable_bind(c);
    }
    process_reload(c);
    c->in_folder = 0;
    rescan(c);
    rebuild_view(c);
    for (uint32_t i = 0; i < c->mod_count; i++) {
        Mod *m = &c->mods[i];
        if (m->present != 3) continue;
        m->present = 1;
        if (!m->enabled && !m->invalid) {
            toggle(m);
            ml_log("auto_on", m->enabled ? m->addr : 0u);
        }
    }
    c->sub_mod = -1;
    build_tree(c);
    if (root->children != c->root_children) {
        c->orig_root = root;
        c->original_children = root->children;
        c->original_child_count = root->child_count;
        for (uint32_t i = 0; i < 6u; i++) c->root_children[i] = root->children[i];
        c->orig_tab5 = (Node *)root->children[5];
        /* Record what the sixth column owns. On the ILCE-6400 no tab owns property 2; if the
         * ILCE-7C's sixth tab does, that is the resource the Mods tab used to share with it.
         * Logged once per install, into /tmp_bt/mods/mod_loader.log. */
        /* The property getter of the sixth tab. It is only called when the entry
         * really is a function of the firmware: a tree that is not ours would hand
         * us a vtable slot that is not a getter at all, and calling that would
         * take the camera down. */
        uint32_t vt = c->orig_tab5 ? (uint32_t)c->orig_tab5->vtable : 0u;
        uint32_t fn = (vt >= 0x04000000u && vt < 0x20000000u && c->orig_tab5)
                      ? (uint32_t)c->orig_tab5->vtable[32] : 0u;
        if (fn >= 0x04000000u && fn < 0x20000000u && (fn & 1u)) {
            typedef int (*fn_t)(void *, int32_t, uint32_t *);
            fn_t getr = (fn_t)fn;
            uint32_t v2 = 0, v29 = 0, v30 = 0, v31 = 0;
            getr(c->orig_tab5, 2, &v2);
            getr(c->orig_tab5, 29, &v29);
            getr(c->orig_tab5, 30, &v30);
            getr(c->orig_tab5, 31, &v31);
            ml_log("tab6_prop2", v2);
            ml_log("tab6_icon", v29);
            ml_log("tab6_icon_cur", v30);
            ml_log("tab6_icon_focus", v31);
        }
        root->children = c->root_children;
    }
    c->tab_node.parent = root;
    c->root_children[6] = &c->tab_node;
    root->child_count = 7;
    return root_addr;
}

static const char *state_text(const Mod *m) {
    if (m->invalid || (m->enabled && !m->present)) return "ERR";
    if (is_action(m)) {
        if (m->enabled && !m->off_off && m->addr && m->extra_size >= 20u) {
            const volatile uint32_t *st = (const volatile uint32_t *)(m->addr + m->code_size);
            if (st[0] == 0x46534c31u && ((const volatile char *)(st + 1))[0])
                return (const char *)(m->addr + m->code_size + 4u);
        }
        return (m->enabled && m->off_off) ? (m->stale ? "Active*" : "Active") : "";
    }
    if (m->enabled) return m->stale ? "ON*" : "ON";
    return "OFF";
}

static const char *state_text_top(const Mod *m) {
    if (has_submenu(m) && !m->invalid && (!m->enabled || m->present)) {
        if (m->enabled) return m->stale ? "ON* >" : "ON >";
        return "OFF >";
    }
    return state_text(m);
}

/* Post the MENU key to the firmware event manager, as MenuTouchFull does for KEY_MENU (E0520):
 * operator new(16), event constructor (id, type 4, 1), push. ILCE-6400 reference addresses in
 * libObj.so, moved by the live libObj.so base. Returns 1 when the event was queued. */
#ifdef MLV2_TARGET_ILCE6400A
#define REF_EVMGR_SLOT   0x07319874u
#define REF_OP_NEW       0x060bd48cu
#define REF_EV_CTOR      0x060bc938u
#define REF_EVMGR_PUSH   0x067f8c49u
#elif defined(MLV2_TARGET_A6100)
#define REF_EVMGR_DIRECT (REF_LIBOBJ_BASE + 0x1425c70u)
#define REF_OP_NEW       (REF_LIBOBJ_BASE + 0x000fd974u)
#define REF_EV_CTOR      (REF_LIBOBJ_BASE + 0x00840f7du)
#define REF_EVMGR_PUSH   (REF_LIBOBJ_BASE + 0x00842529u)
#elif defined(MLV2_TARGET_A7C)
#define REF_EVMGR_DIRECT (REF_LIBOBJ_BASE + 0x1488ea0u)
#define REF_OP_NEW       (REF_LIBOBJ_BASE + 0x001084d1u)
#define REF_EV_CTOR      (REF_LIBOBJ_BASE + 0x00898b11u)
#define REF_EVMGR_PUSH   (REF_LIBOBJ_BASE + 0x0089a0bdu)
#else
#define REF_EVMGR_SLOT   0x07089984u
#define REF_OP_NEW       0x05e15974u
#define REF_EV_CTOR      0x05e14e20u
#define REF_EVMGR_PUSH   0x05e18d5du
#endif
#ifdef MLV2_TARGET_A7C
#define KEY_MENU_EVENT   0x150100f2u
#else
#define KEY_MENU_EVENT   0x15010102u
#endif
static int post_menu_key(void) {
    if (!core_libobj_ok) return 0;
    uint32_t b = core_libobj_bias;
#if defined(MLV2_TARGET_A6100) || defined(MLV2_TARGET_A7C)
    uint32_t mgr = *(volatile uint32_t *)(REF_EVMGR_DIRECT + b);
#else
    uint32_t slot = *(volatile uint32_t *)(REF_EVMGR_SLOT + b);
    uint32_t mgr = slot ? *(volatile uint32_t *)slot : 0u;
#endif
    if (!mgr) return 0;
    void *ev = ((void *(*)(uint32_t))(REF_OP_NEW + b))(16u);
    if (!ev) return 0;
    ((void (*)(void *, uint32_t, uint8_t, uint8_t))(REF_EV_CTOR + b))(ev, KEY_MENU_EVENT, 4u, 1u);
    ((void (*)(uint32_t, void *, uint32_t))(REF_EVMGR_PUSH + b))(mgr, ev, 1u);
    return 1;
}

static void refresh_rows(Ctx *c, uint32_t menu, int clear_unused) {
    if (!menu || *(volatile uint32_t *)(menu + 0x1f0u) != 7u) return;
    typedef void (*set_text_t)(void *, const char *);
    set_text_t set_text = (set_text_t)VIEW(MLV2_SET_TEXT);
    uint32_t page = *(volatile uint32_t *)(menu + 0x1f4u);
    if (!page) page = 1;
    uint32_t base = (page - 1u) * 6u;
    if (c->sub_mod >= 0 && (uint32_t)c->sub_mod < c->mod_count && has_submenu(&c->mods[c->sub_mod])) {
        const Mod *m = &c->mods[c->sub_mod];
        uint32_t total = 2u + (uint32_t)m->sub_count;
        set_text((void *)(menu + 0x5470u), module_label(m));
        for (uint32_t r = 0; r < 6u; r++) {
            uint32_t btn = menu + 0x9350u + r * 0x1118u, idx = base + r;
            if (idx < total) {
                if (idx == 0u) {
                    set_text((void *)(btn + 0x7c8u), "< Back");
                    set_text((void *)(btn + 0xb60u), "");
                } else if (idx == 1u) {
                    set_text((void *)(btn + 0x7c8u), "Mod Status");
                    set_text((void *)(btn + 0xb60u), state_text(m));
                } else {
                    uint32_t s = idx - 2u;
                    uint8_t v = m->sub_vals[s] < m->sub_items[s].opt_count ? m->sub_vals[s] : 0u;
                    set_text((void *)(btn + 0x7c8u), m->sub_items[s].label);
                    set_text((void *)(btn + 0xb60u), m->sub_items[s].opts[v]);
                }
            } else if (clear_unused) {
                set_text((void *)(btn + 0x7c8u), "");
                set_text((void *)(btn + 0xb60u), "");
            }
        }
        return;
    }
    set_text((void *)(menu + 0x5470u),
             c->in_folder ? group_label(c->folder_names[c->in_folder - 1u]) : "Mods");
    for (uint32_t r = 0; r < 6u; r++) {
        uint32_t btn = menu + 0x9350u + r * 0x1118u, idx = base + r;
        if (idx < c->view_count) {
            int16_t v = c->view_map[idx];
            if (v == -1) {
                set_text((void *)(btn + 0x7c8u), "< Back");
                set_text((void *)(btn + 0xb60u), "");
            } else if (v <= -1000) {
                /* A module of the V5.0 plan that is not installed yet. */
                uint32_t k = (uint32_t)(-v - 1000);
                set_text((void *)(btn + 0x7c8u), MLV2_REGISTRY[k].label);
                set_text((void *)(btn + 0xb60u), "未安装");
            } else if (v <= -2) {
                /* A group: how many of its modules are on, how many it holds. */
                const char *fname = c->folder_names[(uint32_t)(-v - 2)];
                uint32_t on = 0, total = 0;
                for (uint32_t i = 0; i < c->mod_count; i++)
                    if (!ml_strcmp(c->mods[i].group, fname)) {
                        total++;
                        if (c->mods[i].enabled) on++;
                    }
                for (uint32_t k = 0; k < MLV2_REGISTRY_N; k++)
                    if (!ml_strcmp(MLV2_REGISTRY[k].group, fname) && !registry_installed(c, k)) total++;
                /* The value must outlive this function: the firmware may read the
                 * text later, so it lives in the context and not on the stack. */
                char *val = c->group_val[r];
                uint32_t p = fmt_u32(val, 0, on);
                val[p++] = '/';
                p = fmt_u32(val, p, total);
                val[p++] = ' ';
                val[p++] = '>';
                val[p] = 0;
                set_text((void *)(btn + 0x7c8u), group_label(fname));
                set_text((void *)(btn + 0xb60u), val);
            } else {
                set_text((void *)(btn + 0x7c8u), module_label(&c->mods[v]));
                set_text((void *)(btn + 0xb60u), state_text_top(&c->mods[v]));
            }
        } else if (!r && !c->view_count) {
            set_text((void *)(btn + 0x7c8u), "No mods found");
            set_text((void *)(btn + 0xb60u), "");
        } else if (clear_unused) {
            set_text((void *)(btn + 0x7c8u), "");
            set_text((void *)(btn + 0xb60u), "");
        }
    }
}

static void core_after_refresh(uint32_t menu) {
    Ctx *c = ctx_get();
    if (!c || !menu) return;
    /* Only the menu we extended may be written into. The menu object keeps the
     * tree it shows at +0x186ac (the firmware stores it there when a root is
     * set), and the only tree we ever changed is ours - a menu that shows
     * another tree is another view and must stay untouched. */
    if (c->orig_root && *(volatile uint32_t *)(menu + 0x186acu) != (uint32_t)c->orig_root) return;
    int off = sd_disabled(c);
    /* The core is a position independent image: MLV2_SET_MODE is the REFERENCE
     * address (MLV2_REF_VIEW_BASE + offset) and the firmware lives at the mapped
     * base, so the runtime bias has to be added. The shim carried this call
     * before, and the shim is the build that gets relocated - moving the call
     * into the core without VIEW() pointed it at a hole in RAM, and the camera
     * died on every menu refresh (2026-12-10). */
    if (!off) ((void (*)(void *, int))VIEW(MLV2_SET_MODE))((void *)(menu + 0x97cu), 3);
    if (off) return;
    process_reload(c);   /* in place: a new file name waits for the next root setup */
    c->last_menu = menu;
    if (c->orig_root && c->orig_root->children == c->root_children) {
        c->root_children[6] = &c->tab_node;
        c->orig_root->child_count = 7;
    }
    if (!menu || *(volatile uint32_t *)(menu + 0x1f0u) != 7u) {
        if (c->sub_mod >= 0) {
            c->sub_mod = -1;
            build_tree(c);
        }
        return;
    }
    refresh_rows(c, menu, 0);
}

/* ---------------- loading and toggling ---------------- */
static void hook_bytes(const Mod *m, const Hook *hk, uint8_t *bytes) {
    ml_memcpy(bytes, hk->patch, SMOD_MAX_PATCH);
    if (m->kind == KIND_V2 && hk->fixup != SMOD_V2_NO_FIXUP) {
        uint32_t entry;
        ml_memcpy(&entry, bytes + hk->fixup, 4);
        entry += m->addr;
        ml_memcpy(bytes + hk->fixup, &entry, 4);
    }
}

static int hooks_revert(Mod *m, uint32_t upto) {
    int failed = 0;
    for (uint32_t h = 0; h < upto; h++) {
        Hook *hk = &m->hooks[h];
        void *target = (void *)hk->target;
        if (!ml_memcmp(target, hk->orig, hk->size)) continue;
        uint8_t bytes[SMOD_MAX_PATCH];
        hook_bytes(m, hk, bytes);
        if (ml_memcmp(target, bytes, hk->size) || ml_make_rwx(hk->target, hk->size) < 0) {
            failed = 1;
            continue;
        }
        ml_memcpy(target, hk->orig, hk->size);
        ml_flush_all(hk->target, hk->target + hk->size);
        if (ml_memcmp(target, hk->orig, hk->size)) failed = 1;
    }
    return failed;
}

static void call_entry(uint32_t addr, int arg) { ((void (*)(int))(addr | 1u))(arg); }

static int load_code(Mod *m) {
    uint32_t dst = m->addr, need = m->code_size + m->extra_size;
    if (m->kind == KIND_V2 && (!dst || m->map_size < need)) {
        dst = ml_mmap_rwx(need);
        if (!dst) return 4;
        m->addr = dst;
        m->map_size = (need + 0xfffu) & ~0xfffu;   /* old mappings are never unmapped */
    } else if (m->kind == KIND_V1 && ml_make_rwx(dst, m->code_size) < 0) {
        return 4;
    }
    int fd = ml_open(m->path, ML_O_RDONLY);
    if (fd < 0) return 3;
    ml_lseek(fd, m->data_off);
    int n = ml_read(fd, (void *)dst, m->code_size);
    if (m->kind == KIND_V1 && (m->flags & SMOD_V1_FLAG_STATE_INIT)) {
        if (ml_read(fd, (void *)m->state_addr, m->extra_size) != (int)m->extra_size) n = -1;
    } else if (m->kind == KIND_V1 && m->state_addr && m->extra_size) {
        ml_memset((void *)m->state_addr, 0, m->extra_size);
    } else if (m->kind == KIND_V2 && m->extra_size) {
        ml_memset((void *)(dst + m->code_size), 0, m->extra_size);
    }
    ml_close(fd);
    if (n != (int)m->code_size) return 5;
    if (ml_fnv1a((const uint8_t *)dst, m->code_size) != m->fnv) return 6;
    if (m->kind == KIND_V2 && (m->flags & SMOD_V2_FLAG_RELOC)) {
        SmodRelocLib libs[SMOD_RELOC_MAX_LIBS];
        uint32_t bias[SMOD_RELOC_MAX_LIBS];
        fd = ml_open(m->path, ML_O_RDONLY);
        if (fd < 0) return 3;
        ml_lseek(fd, m->data_off + m->code_size);
        uint32_t nlib = 0;
        int nrel = reloc_apply(fd, m->code_size, (uint8_t *)dst, libs, bias, &nlib);
        ml_close(fd);
        if (nrel < 0) return 8;
    }
    ml_flush_all(dst, dst + m->code_size);
    return 0;
}

static void sync_sub_config(const Mod *m) {
    if (m->kind != KIND_V2 || !m->sub_count || !m->addr) return;
    uint8_t *dst = (uint8_t *)(m->addr + m->code_size + m->sub_bss_off);
    for (uint32_t i = 0; i < m->sub_count; i++) dst[i] = m->sub_vals[i];
    ml_flush_all((uint32_t)dst, (uint32_t)dst + m->sub_count);
}

/* Apply the hooks of a mod whose code is loaded and verified, then run its on() entry.
 * The caller has checked that every target still holds its original bytes. */
static void enable_loaded(Mod *m) {
    sync_sub_config(m);
    for (uint32_t h = 0; h < m->hook_count; h++) {
        Hook *hk = &m->hooks[h];
        uint8_t bytes[SMOD_MAX_PATCH];
        hook_bytes(m, hk, bytes);
        if (ml_make_rwx(hk->target, hk->size) < 0) {
            m->enabled = hooks_revert(m, h);
            m->off_called = 1;  /* ON lifecycle never ran. */
            ml_log("tgl_err", 7u);
            m->invalid = 1;
            return;
        }
        ml_memcpy((void *)hk->target, bytes, hk->size);
        ml_flush_all(hk->target, hk->target + hk->size);
    }
    m->enabled = 1;
    m->off_called = 0;
    if (m->kind == KIND_V2 && m->on_off) call_entry(m->addr + m->on_off, 1);
    if (m->kind == KIND_V1 && (m->flags & SMOD_V1_FLAG_LIFECYCLE)) call_entry(m->addr, 1);
    ml_log("mod_on", m->addr);
}

static void toggle(Mod *m) {
    if (!m->enabled) {
        if (m->invalid) return;
        if (m->stale) { m->invalid = 1; return; }
        for (uint32_t h = 0; h < m->hook_count; h++)
            if (ml_memcmp((void *)m->hooks[h].target, m->hooks[h].orig, m->hooks[h].size)) {
                ml_log("tgl_err", 2u);   /* target bytes differ: another patch is present */
                m->invalid = 1;
                return;
            }
        int rc = load_code(m);
        if (rc) { ml_log("tgl_err", (uint32_t)rc); if (rc != 3) m->invalid = 1; return; }
        enable_loaded(m);
    } else {
        if (!m->off_called) {
            if (m->kind == KIND_V2 && m->off_off) call_entry(m->addr + m->off_off, 0);
            if (m->kind == KIND_V1 && (m->flags & SMOD_V1_FLAG_LIFECYCLE)) call_entry(m->addr, 0);
            m->off_called = 1;
        }
        if (hooks_revert(m, m->hook_count)) {
            m->invalid = 1;
            ml_log("mod_off_failed", m->addr);
            return;
        }
        m->invalid = 0;
        m->enabled = 0;
        ml_log("mod_off", m->addr);
    }
}


/* ---------------- reload ---------------- */
static int targets_original(const Mod *m) {
    for (uint32_t h = 0; h < m->hook_count; h++)
        if (ml_memcmp((void *)m->hooks[h].target, m->hooks[h].orig, m->hooks[h].size)) return 0;
    return 1;
}

/* Every hook of the new version must either replace an old hook exactly (same target, size and
 * original bytes) or sit on bytes that are original now and do not overlap an old hook. */
static int reload_targets_ok(const Mod *old, const Mod *n) {
    for (uint32_t h = 0; h < n->hook_count; h++) {
        const Hook *hk = &n->hooks[h];
        int covered = 0;
        for (uint32_t k = 0; k < old->hook_count; k++) {
            const Hook *ok = &old->hooks[k];
            if (ok->target == hk->target) {
                if (ok->size != hk->size || ml_memcmp(ok->orig, hk->orig, hk->size)) return 0;
                covered = 1;
            } else if (ok->target < hk->target + hk->size && hk->target < ok->target + ok->size) {
                return 0;
            }
        }
        if (!covered && ml_memcmp((void *)hk->target, hk->orig, hk->size)) return 0;
    }
    return 1;
}

static void reload_result(const char *msg, uint32_t val) {
    ml_log_to(MLV2_RELOAD_RESULT, ML_O_WR_CREAT_TRUNC, msg, val);
    ml_log(msg, val);
}

/* Replace the enabled mod `name` with its current file. Order:
 *   1. parse the new file, require SMOD v2, load it into a fresh mapping and verify its hash;
 *   2. check the new hook targets against the old hooks and the live bytes;
 *   3. switch the old copy OFF (off() entry, revert, readback); stop if that fails;
 *   4. re-check that every new target holds its original bytes, apply the new hooks, run on().
 * Any failure before step 3 leaves the old copy running unchanged. The old mapping is never
 * unmapped, so a thread still inside an old hook finishes in valid code; the new copy starts
 * with fresh (zeroed) bss, so no gesture or other state crosses versions. */
static void reload_mod(Ctx *c, const char *name) {
    uint32_t i = 0;
    while (i < c->mod_count && ml_strcmp(base_name(c->mods[i].path), name)) i++;
    if (i >= c->mod_count || !c->mods[i].enabled) { reload_result("reload_scan", i < c->mod_count); return; }
    Mod *m = &c->mods[i], *n = &c->tmp;
    if (m->invalid) { reload_result("reload_err_state", 0); return; }
    if (!parse_mod(m->path, n)) { reload_result("reload_err_file", 0); return; }
    if (n->kind != KIND_V2) { reload_result("reload_err_kind", n->kind); return; }
    n->addr = 0;
    n->map_size = 0;
    int rc = load_code(n);
    if (rc) { reload_result("reload_err_load", (uint32_t)rc); return; }
    if (!reload_targets_ok(m, n)) { reload_result("reload_err_target", 0); return; }
    toggle(m);
    if (m->enabled || !targets_original(m)) { reload_result("reload_err_off", m->addr); return; }
    ml_memcpy(n->folder, m->folder, sizeof(n->folder));
    if (n->sub_count && m->sub_count == n->sub_count) {
        for (uint32_t k = 0; k < n->sub_count; k++)
            if (m->sub_vals[k] < n->sub_items[k].opt_count) n->sub_vals[k] = m->sub_vals[k];
    }
    ml_memcpy(m, n, sizeof(Mod));
    if (!targets_original(m)) { m->invalid = 1; reload_result("reload_err_target", 1); return; }
    enable_loaded(m);
    if (!m->enabled) { reload_result("reload_err_on", m->addr); return; }
    reload_result("reload_ok", m->addr);
}

/* Consume a pending reload request. Returns 1 if one was present. */
static int process_reload(Ctx *c) {
    int fd = ml_open(MLV2_RELOAD_REQ, ML_O_RDONLY);
    if (fd < 0) return 0;
    char name[48];
    ml_memset(name, 0, sizeof(name));
    int n = ml_read(fd, name, sizeof(name) - 1u);
    ml_close(fd);
    if (ml_unlink(MLV2_RELOAD_REQ) < 0) { reload_result("reload_err_unlink", 0); return 1; }
    int bad = n <= 0;
    for (int k = 0; k < n && !bad; k++) {
        if (name[k] == '\n' || name[k] == '\r') { name[k] = 0; break; }
        if (name[k] == '/' || name[k] < ' ') bad = 1;
    }
    if (bad || !ends_with_mod(name)) { reload_result("reload_err_request", (uint32_t)n); return 1; }
    reload_mod(c, name);
    return 1;
}

static void menu_switch_view(Ctx *c, uint32_t menu, int32_t new_sub_mod, uint32_t focus_idx) {
    c->sub_mod = new_sub_mod;
    build_tree(c);
    uint32_t pg = focus_idx >= 12u ? 2u : (focus_idx >= 6u ? 1u : 0u);
    if (pg >= c->page_count) pg = 0u;
    uint32_t rw = focus_idx - pg * 6u;
    if ((int32_t)rw >= c->pages[pg].child_count) rw = 0u;
    c->tab_node.selected_idx = (int32_t)(pg + 1u);
    for (uint32_t p = 0; p < c->page_count; p++)
        c->pages[p].selected_idx = (p == pg) ? (int32_t)(rw + 1u) : 1;
    *(volatile uint32_t *)(menu + 0x1f4u) = pg + 1u;
    *(volatile uint32_t *)(menu + 0x1f8u) = rw;
#if defined(MLV2_TARGET_A6100) || defined(MLV2_TARGET_A7C)
    refresh_rows(c, menu, 1);
#else
    ((void (*)(uint32_t, uint32_t))VIEW(MLV2_MENU_REFRESH))(menu, 0u);
#endif
}

static int core_before_enter(uint32_t menu, uint32_t leaf) {
    Ctx *c = ctx_get();
    if (!c) return -1;
    int disabled = sd_disabled(c);
    uint32_t lo = (uint32_t)&c->items[0], hi = (uint32_t)&c->items[MAX_MODS];
    if (leaf < lo || leaf >= hi) return -1;
    if (disabled) return 0;
    uint32_t idx = 0;
    while (idx < MAX_MODS && (uint32_t)&c->items[idx] != leaf) idx++;
    typedef void (*set_text_t)(void *, const char *);
    if (c->sub_mod >= 0 && (uint32_t)c->sub_mod < c->mod_count && has_submenu(&c->mods[c->sub_mod])) {
        uint32_t mi = (uint32_t)c->sub_mod;
        Mod *m = &c->mods[mi];
        if (idx == 0u) {
            uint32_t focus_idx = 0u;
            for (uint32_t k = 0; k < c->view_count; k++)
                if (c->view_map[k] == (int16_t)mi) { focus_idx = k; break; }
            menu_switch_view(c, menu, -1, focus_idx);
            return 0;
        }
        if (idx == 1u) {
            if (!m->enabled && m->folder[0]) {
                for (uint32_t i = 0; i < c->mod_count; i++)
                    if (&c->mods[i] != m && c->mods[i].enabled && !ml_strcmp(c->mods[i].folder, m->folder))
                        toggle(&c->mods[i]);
            }
            toggle(m);
            ((set_text_t)VIEW(MLV2_SET_TEXT))((void *)(menu + 0x9350u + 1u * 0x1118u + 0xb60u), state_text(m));
            return 0;
        }
        uint32_t s = idx - 2u;
        if (s < m->sub_count) {
            uint8_t nxt = (uint8_t)(m->sub_vals[s] + 1u);
            if (nxt >= m->sub_items[s].opt_count) nxt = 0u;
            m->sub_vals[s] = nxt;
            if (m->enabled && m->kind == KIND_V2 && m->addr) {
                sync_sub_config(m);
                if (m->sub_cfg_off) call_entry(m->addr + m->sub_cfg_off, 2);
                ml_log("mod_cfg", ((uint32_t)s << 8) | nxt);
            }
            uint32_t row = idx >= 12u ? idx - 12u : (idx >= 6u ? idx - 6u : idx);
            ((set_text_t)VIEW(MLV2_SET_TEXT))(
                (void *)(menu + 0x9350u + row * 0x1118u + 0xb60u), m->sub_items[s].opts[nxt]);
        }
        return 0;
    }
    if (idx >= c->view_count) return 0;
    int16_t v = c->view_map[idx];
    if (v <= -1000) {
        /* A planned module that is not installed: there is nothing to start. */
        ml_log("mod_missing", (uint32_t)(-v - 1000));
        return 0;
    }
    if (v < 0) {
        c->in_folder = (v == -1) ? 0u : (uint8_t)(-v - 1);
        *(volatile uint32_t *)(menu + 0x1f4u) = 1u;
        rebuild_view(c);
        build_tree(c);
        refresh_rows(c, menu, 1);
        return 0;
    }
    Mod *m = &c->mods[v];
    if (has_submenu(m) && !m->invalid) {
        menu_switch_view(c, menu, (int32_t)v, 1u);
        return 0;
    }
    if (!m->enabled && m->folder[0]) {
        for (uint32_t i = 0; i < c->mod_count; i++)
            if (&c->mods[i] != m && c->mods[i].enabled && !ml_strcmp(c->mods[i].folder, m->folder))
                toggle(&c->mods[i]);
    }
    int was_on = m->enabled;
    if (is_action(m) && !m->off_off && was_on) {
        if (m->kind == KIND_V2 && m->on_off) call_entry(m->addr + m->on_off, 1);
        ml_log(post_menu_key() ? "action_close" : "action_close_unavailable", m->addr);
    } else {
        toggle(m);
        if (is_action(m) && !was_on && m->enabled)
            ml_log(post_menu_key() ? "action_close" : "action_close_unavailable", m->addr);
    }
    refresh_rows(c, menu, 0);
    return 0;
}

/* ---------------- init / takeover / upgrade ---------------- */
static void import_v1(Ctx *c) {
    volatile uint32_t *anchor = (volatile uint32_t *)VIEW(MLV2_V1_ANCHOR);
    if (anchor[0] != MLV2_V1_MAGIC || !anchor[1]) return;
    V1State *v = (V1State *)anchor[1];
    for (uint32_t i = 0; i < v->mod_count && i < 12u && c->mod_count < MAX_MODS; i++) {
        V1Mod *o = &v->mods[i];
        if (!o->enabled) continue;
        Mod *m = &c->mods[c->mod_count++];
        ml_memset(m, 0, sizeof(*m));
        ml_memcpy(m->name, o->name, 31);
        ml_memcpy(m->path, o->path, 63);
        m->kind = KIND_V1;
        m->enabled = 1;
        m->flags = o->pad;          /* v1 stored the SMOD flags in pad */
        m->hook_count = o->hook_count;
        m->code_size = o->code_size;
        m->addr = o->code_addr;
        m->state_addr = o->state_addr;
        m->extra_size = o->state_size;
        m->fnv = o->fnv1a_32;
        m->present = 1;
        m->data_off = 68u + o->hook_count * 40u;
        for (uint32_t h = 0; h < o->hook_count && h < SMOD_MAX_HOOKS; h++) {
            m->hooks[h].target = o->hooks[h].target_addr;
            m->hooks[h].size = (uint8_t)o->hooks[h].patch_size;
            m->hooks[h].fixup = SMOD_V2_NO_FIXUP;
            ml_memcpy(m->hooks[h].orig, o->hooks[h].orig_bytes, SMOD_MAX_PATCH);
            ml_memcpy(m->hooks[h].patch, o->hooks[h].hook_bytes, SMOD_MAX_PATCH);
        }
        ml_log("v1_import", m->addr);
    }
}

__attribute__((section(".text.core_init"), used))
int core_init(ShimState *s) {
    int layout = s->layout_magic == MLV2_LAYOUT_MAGIC;
    core_view_bias = layout ? s->view_bias : 0u;
    core_slot = MLV2_REF_SHIM_ADDR + (layout ? s->testcmd_bias : 0u);
    Ctx *c = (Ctx *)s->ctx;
    if (c && (c->magic != CTX_MAGIC || c->version != CTX_VERSION)) {
#if !defined(MLV2_TARGET_ILCE6400A) && !defined(MLV2_TARGET_A6100) && !defined(MLV2_TARGET_A7C)
        if (c->magic == CTX_MAGIC && c->version == 2u) {
            V2Ctx *v2 = (V2Ctx *)c;
            if (v2->mod_count > V2_MAX_MODS) { ml_log("core_refuse", v2->version); return -1; }
            Ctx *nc = (Ctx *)ml_mmap_rwx(CTX_BYTES);
            if (!nc) return -2;
            ml_memset(nc, 0, sizeof(*nc));
            nc->magic = CTX_MAGIC;
            nc->version = CTX_VERSION;
            nc->mod_count = v2->mod_count;
            nc->page_count = v2->page_count;
            nc->vtable_ready = v2->vtable_ready;
            nc->sub_mod = -1;
            nc->orig_root = v2->orig_root;
            nc->orig_tab5 = v2->orig_tab5;
            nc->last_menu = v2->last_menu;
            ml_memcpy(nc->vtable, v2->vtable, sizeof(nc->vtable));
            ml_memcpy(nc->root_children, v2->root_children, sizeof(nc->root_children));
            for (uint32_t i = 0; i < v2->mod_count; i++) {
                const V2Mod *s2 = &v2->mods[i];
                Mod *d2 = &nc->mods[i];
                ml_memcpy(d2->name, s2->name, sizeof(s2->name));
                ml_memcpy(d2->path, s2->path, sizeof(s2->path));
                d2->fnv = s2->fnv;
                d2->kind = s2->kind;
                d2->enabled = s2->enabled;
                d2->invalid = s2->invalid;
                d2->flags = s2->flags;
                d2->hook_count = s2->hook_count;
                d2->present = s2->present;
                d2->stale = s2->stale;
                d2->off_called = s2->off_called;
                d2->code_size = s2->code_size;
                d2->extra_size = s2->extra_size;
                d2->addr = s2->addr;
                d2->map_size = s2->map_size;
                d2->state_addr = s2->state_addr;
                d2->on_off = s2->on_off;
                d2->off_off = s2->off_off;
                d2->data_off = s2->data_off;
                ml_memcpy(d2->hooks, s2->hooks, sizeof(s2->hooks));
            }
            nc->original_children = v2->original_children;
            nc->original_child_count = v2->original_child_count;
            rebuild_view(nc);
            build_tree(nc);
            nc->tab_node.parent = nc->orig_root;
            if (nc->orig_root && nc->orig_root->children == v2->root_children) {
                nc->root_children[6] = &nc->tab_node;
                nc->orig_root->children = nc->root_children;
            }
            c = nc;
            ml_log("ctx_v2_migrated", nc->mod_count);
        } else if (c->magic == CTX_MAGIC) {
            ml_log("core_refuse", c->version);
            return -1;
        } else {
            c = 0;
        }
#else
        if (c->magic == CTX_MAGIC && c->mod_count) { ml_log("core_refuse", c->version); return -1; }
        c = 0;
#endif
    }
    if (!c) {
        c = (Ctx *)ml_mmap_rwx(CTX_BYTES);
        if (!c) return -2;
        ml_memset(c, 0, sizeof(*c));
        c->magic = CTX_MAGIC;
        c->version = CTX_VERSION;
        c->sub_mod = -1;
        import_v1(c);
        /* Fresh install (no v1): provide the anchor block the tab artwork uses for its cache. */
        volatile uint32_t *anchor = (volatile uint32_t *)VIEW(MLV2_V1_ANCHOR);
        if (anchor[0] != MLV2_V1_MAGIC || !anchor[1]) {
            uint32_t blk = ml_mmap_rwx(MLV2_V1_STATE_BYTES);
            if (blk && ml_make_rwx(VIEW(MLV2_V1_ANCHOR), 8u) == 0) { anchor[1] = blk; anchor[0] = MLV2_V1_MAGIC; }
        }
    }
    vtable_bind(c);
    s->ctx = c;
    s->before_set_root = core_before_set_root;
    s->after_refresh = core_after_refresh;
    s->before_enter = core_before_enter;
    ml_log("core_init", CTX_VERSION);
    /* Every core image is mapped at its own address, so this tells the log
     * which copy of the core is running. */
    ml_log("core_at", (uint32_t)(uintptr_t)&core_init);
    if (core_view_bias) ml_log("core_view_bias", core_view_bias);
    {
        SmodRelocLib lib;
        uint32_t base = 0;
        ml_memset(&lib, 0, sizeof(lib));
        lib.ref_lo = REF_LIBOBJ_BASE;
        lib.ref_hi = REF_LIBOBJ_BASE + 1u;
        ml_memcpy(lib.name, "libObj.so", 10);
        if (maps_bases(&lib, 1, &base)) {
            core_libobj_bias = base - REF_LIBOBJ_BASE;
            core_libobj_ok = 1;
        }
#ifdef MLV2_TARGET_A7C
        mtl_slot_ok = 1u;      /* optimistic: the hook verifies the slots itself */
        ml_log("tab_icon_bias", core_libobj_bias);
        ml_log("tab_icon_hook", mtl_install(core_libobj_bias) ? 1u : 0u);
        ml_log(mtl_present() ? "tab_icon_mtl" : "tab_icon_tab6", core_libobj_bias);
#else
        ml_log(mtl_present() ? "tab_icon_mtl" : "tab_icon_tab6", core_libobj_bias);
#endif
    }
    return 0;
}
