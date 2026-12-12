/* focus_bracket_mod.c - the mlv2 side of the FocusBracket mod (ours).
 *
 * The mod is a toggle item in the Mods page. Pressing it opens the core's
 * nested submenu: the parameter panel (SMNU). There the user picks the frame
 * count, the focus step and the delay, and the bracket starts when the "拍摄"
 * row is switched to "开始".
 *
 * There is no 自动/手动 switch: the value that runs is always the one the user
 * picked, and the default indexes are the configuration that was verified on
 * the camera (10 frames, step 5, delay 3000 ms).
 *
 * The core pushes the chosen option indexes into the mod's own bss area
 * (FB->sub) right before it calls fb_cfg(2), so the mod reads the settings
 * from there and never has to track the panel itself.
 *
 * The bracket itself was verified on hardware 2026-12-03/04: 10 frames,
 * step +5, delay 3000 ms, all taken unattended, fb_send_err = 0.
 */
#include "fb_state.h"
#include "a7c_focus_bracket.h"

int fb_backend_install(void);
int fb_backend_start(int shots, int step, int delay_ms);
void fb_backend_uninstall(void);

/* Defaults. These must match the default indexes that build_a7c.sh packs
 * into the SMNU table: the core only pushes the table into the bss when the
 * user changes a row, so the mod has to start from the same values. */
#define FB_DEF_SHOTS  2u   /* 10 张 */
#define FB_DEF_STEP   3u   /* 步进 5 */
#define FB_DEF_DELAY  2u   /* 3 秒 */

/* The defaults are the configuration that was verified on the camera, so an
 * untouched panel runs exactly that. */
#define FB_DEF_SHOTS_N 10u
#define FB_DEF_STEP_N   5u
#define FB_DEF_DELAY_N 3000u

static const uint16_t fb_shot_opts[6] = {5u, 8u, 10u, 15u, 20u, 30u};
static const uint8_t  fb_step_opts[5] = {1u, 2u, 3u, 5u, 6u};
static const uint32_t fb_delay_opts[5] = {1500u, 2000u, 3000u, 5000u, 8000u};

/* Close the menu panel from inside the mod: post the MENU key the same way
 * the core does after an ACTION item (operator new(16), event ctor, push).
 * The offsets are inside libObj.so and the live base is in FB->libobj.
 * KEY_MENU_EVENT is body specific; 0x150100f2 is the ILCE-7C value. */
#define FB_EV_DIRECT 0x1488ea0u
#define FB_EV_OPNEW  0x001084d1u
#define FB_EV_CTOR   0x00898b11u
#define FB_EV_PUSH   0x0089a0bdu
#define FB_KEY_MENU  0x150100f2u

static void fb_status(const char *text)
{
    int i = 0;
    while (text[i] && i < 70) { FB->status[i] = text[i]; i++; }
    FB->status[i] = 0;
}

static int fb_post_menu_key(void)
{
    uint32_t b = FB->libobj;
    uint32_t mgr;
    void *ev;

    if (!b) { return 0; }
    mgr = *(volatile uint32_t *)(uintptr_t)(b + FB_EV_DIRECT);
    if (!mgr) { return 0; }
    ev = ((void *(*)(uint32_t))(uintptr_t)(b + FB_EV_OPNEW))(16u);
    if (!ev) { return 0; }
    ((void (*)(void *, uint32_t, uint8_t, uint8_t))(uintptr_t)(b + FB_EV_CTOR))(
        ev, FB_KEY_MENU, 4u, 1u);
    ((void (*)(uint32_t, void *, uint32_t))(uintptr_t)(b + FB_EV_PUSH))(mgr, ev, 1u);
    return 1;
}

/* Start a bracket with the settings of the panel. */
static void fb_run_now(void)
{
    uint32_t shots = FB_DEF_SHOTS_N;
    uint32_t step = FB_DEF_STEP_N;
    uint32_t delay = FB_DEF_DELAY_N;
    uint8_t si, ti, di;

    if (FB->busy) { fb_status("进行中"); return; }

    /* The panel always holds the values the user picked. */
    si = FB->sub[FB_SUB_SHOTS];
    ti = FB->sub[FB_SUB_STEP];
    di = FB->sub[FB_SUB_DELAY];
    if (si < 6u) { shots = fb_shot_opts[si]; }
    if (ti < 5u) { step = fb_step_opts[ti]; }
    if (di < 5u) { delay = fb_delay_opts[di]; }

    /* The capture hook also resolves the live libObj.so base, so install it
     * before the menu key: the camera has to be on the shooting screen when
     * the shutter events arrive. */
    if (fb_backend_install() != 0) { fb_status("启动失败"); return; }
    (void)fb_post_menu_key();

    if (fb_backend_start((int)shots, (int)step, (int)delay) != 0) {
        fb_status("启动失败");
        return;
    }
    fb_status("包围中");
}

/* The core calls this with reason 2 after it pushed the new panel values. */
__attribute__((visibility("default")))
int fb_cfg(int reason)
{
    uint8_t act;

    if (reason != 2) { return 0; }
    act = FB->sub[FB_SUB_ACTION];
    if (act == FB->last_action) { return 0; }
    FB->last_action = act;
    if (act == 1u) { fb_run_now(); }   /* 开始 */
    return 0;
}

int fb_life(int on)
{
    if (on) {
        FB->magic = FB_MAGIC;
        FB->sub[FB_SUB_SHOTS] = (uint8_t)FB_DEF_SHOTS;
        FB->sub[FB_SUB_STEP] = (uint8_t)FB_DEF_STEP;
        FB->sub[FB_SUB_DELAY] = (uint8_t)FB_DEF_DELAY;
        FB->sub[FB_SUB_ACTION] = 0u;   /* the trigger starts on 待机 */
        FB->last_action = 0u;
        fb_status("就绪");
        return 0;
    }
    fb_backend_uninstall();
    fb_status("");
    return 0;
}
