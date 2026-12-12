/* fb_state.h - shared state of the FocusBracket mod (ours, not MIT).
 *
 * The SMOD v2 linker script requires an empty .bss (writable data has to live
 * in the RWX .text or in the bss area the core maps behind the code), so every
 * mutable byte of this mod lives in that bss area. The core also shows
 * bss+4 as the status text of an ACTION mod, so the first word is the magic
 * it looks for.
 *
 * The parameter panel is the core's nested submenu (SMNU): the core pushes the
 * chosen option indexes into FB->sub and then calls fb_cfg(2). FB->sub sits
 * right behind the status text, so its offset is the constant FB_SUB_OFF that
 * build_a7c.sh hands to the packer.
 */
#ifndef FB_STATE_H
#define FB_STATE_H
#include <stddef.h>
#include <stdint.h>
#include "a7c_focus_bracket.h"

#define FB_MAGIC 0x46534c31u   /* "1SLF": the core checks bss[0] for this */

/* The rows of the parameter panel, in the order the core renders them.
 * Four parameter rows on purpose: the core shows 2 + sub_count rows and fits
 * 6 per page, so four rows keep the whole panel on ONE page - no paging and
 * no chance of the labels drifting away from the visible window. */
#define FB_SUB_COUNT 4u
#define FB_SUB_SHOTS  0u   /* 5 / 8 / 10 / 15 / 20 / 30                 */
#define FB_SUB_STEP   1u   /* 1 / 2 / 3 / 5 / 6  (focus step magnitude)  */
#define FB_SUB_DELAY  2u   /* 1.5 / 2 / 3 / 5 / 8 seconds               */
#define FB_SUB_ACTION 3u   /* 待机 / 开始  - the trigger, LAST row       */

/* Offset of FB->sub inside the bss area. magic (4) + status (72) = 76. */
#define FB_SUB_OFF 76u

struct fb_state {
    uint32_t magic;
    char     status[72];
    uint8_t  sub[FB_SUB_COUNT];  /* the panel values the core pushed */
    uint8_t  last_action;        /* the last 拍摄 value we acted on    */
    uint32_t libobj;        /* libObj.so runtime base                       */
    uint32_t got_rcv;       /* live GOT slot: osal_rcv_msg_tmo             */
    uint32_t got_valloc;    /* live GOT slot: osal_valloc_msg_wait         */
    uint32_t got_snd;       /* live GOT slot: osal_snd_msg                 */
    uint32_t got_pthread;   /* live GOT slot: pthread_create               */
    uint32_t orig_rcv;      /* the original osal_rcv_msg_tmo                */
    uint32_t caps;          /* capture-complete counter                     */
    uint32_t seen;          /* last counter seen by the state machine       */
    uint32_t busy;          /* a bracket is running                         */
    uint32_t frames;        /* frames taken so far                          */
    uint32_t sends;         /* key messages the camera accepted             */
    uint32_t send_err;      /* key messages the camera refused              */
    uint32_t hooked;        /* the capture hook is installed               */
    uint32_t shots;         /* requested frame count                        */
    uint32_t step;          /* signed focus step (negative = near)          */
    uint32_t delay_ms;      /* delay before the first frame                 */
    /* The MIT host callbacks live here, not in .rodata: a const struct with
     * function pointers would need absolute relocations, and the mod is
     * loaded at a runtime address, so those pointers would be wrong. */
    struct a7c_fb_host host;
};

_Static_assert(offsetof(struct fb_state, sub) == FB_SUB_OFF,
               "FB_SUB_OFF must match the packed submenu bss offset");

extern uint8_t __smod_bss[] __attribute__((visibility("hidden")));
#define FB ((volatile struct fb_state *)__smod_bss)

#endif /* FB_STATE_H */
