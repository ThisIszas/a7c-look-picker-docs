#ifndef MODS_TAB_LOOK_LAYOUT_H
#define MODS_TAB_LOOK_LAYOUT_H

#if defined(MLV2_TARGET_ILCE6400A) || defined(TARGET_ILCE6400A)
#define ML_ANCHOR_ADDR  0x13abfc40u
#define MTL_HOOK_ADDR   0x067a862eu
#elif defined(MLV2_TARGET_A7C)
#define ML_ANCHOR_ADDR  0x1615ec40u
/* ILCE-7C FW 2.00: the alcor index lookup is the uxc\x07 container parser in libObj.so.
 * The ILCE-6400 hook site is libObj+0x79d4b6; on the ILCE-7C the same function (u16 index
 * x4, 0xffff -> -1, encodings 0/1/3) sits at libObj+0x7f0656, and its caller at +0x7f06d4
 * turns the returned offset into "table + value = record" exactly like the ILCE-6400.
 * ML_LIBOBJ_BASE must match the REF_LIBOBJ_BASE used by the core (checked in core.c). */
#define ML_LIBOBJ_BASE  0x05d18000u
#define MTL_HOOK_ADDR   (ML_LIBOBJ_BASE + 0x7f0656u)
#define MTL_LOOKUP_OFF  0x7f0656u
/* The two addresses the hooked prologue needs: the helper its "bl" calls and the
 * first instruction after that call. The hook handler replays the prologue and
 * continues there, so the body of the original function is never modified. */
#define MTL_HELPER_OFF  0x7f0626u
#define MTL_CONT_OFF    0x7f0662u
#else
#define ML_ANCHOR_ADDR  0x1615ec40u
#define MTL_HOOK_ADDR   0x064b54b6u
#define MTL_HOOK_ADDR_FW200 0x064b5526u
#endif
#ifndef MTL_HELPER_OFF
#define MTL_HELPER_OFF  0x79d486u
#define MTL_CONT_OFF    0x79d4c2u
#endif
#define ML_ANCHOR_MAGIC 0x444f4d53u
#define ML_STATE_BYTES  8192u
#define MTL_STATES      3u
#define MTL_CACHE_OFF   (ML_STATE_BYTES - MTL_STATES * 4u)
#define MTL_CODE_ADDR   0x11434398u
#define MTL_CODE_CAP    3176u
#define MTL_MARKER      0x344c544du
#define MTL_BUILTIN_MARKER 0x424c544du

#endif
