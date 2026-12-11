/* focus_bracket_mod.c - the mlv2 side of the FocusBracket mod (ours).
 *
 * The mod is an ACTION item in the Mods page: pressing it calls fb_life(1),
 * the core closes the menu and the camera returns to the shooting screen. The
 * bracket then runs on a worker thread inside im.elf, so the UI thread is
 * never blocked.
 *
 * The parameters are fixed for now (FB_SHOTS / FB_STEP / FB_DELAY); the
 * submenu of the Mods page can expose them later, the bss area is already
 * reserved for it.
 */
#include "fb_state.h"
#include "a7c_focus_bracket.h"

int fb_backend_install(void);
int fb_backend_start(int shots, int step, int delay_ms);
void fb_backend_uninstall(void);

#define FB_SHOTS   10
#define FB_STEP    5       /* positive = towards the far end: start at the
                             * nearest focus, then walk outwards */
#define FB_DELAY   3000u

static void fb_status(const char *text)
{
    int i = 0;
    while (text[i] && i < 70) { FB->status[i] = text[i]; i++; }
    FB->status[i] = 0;
}

int fb_life(int on)
{
    if (on) {
        FB->magic = FB_MAGIC;
        fb_status("启动中");
        if (fb_backend_start(FB_SHOTS, FB_STEP, (int)FB_DELAY) != 0) {
            fb_status("启动失败");
            return -1;
        }
        fb_status("包围中");
        return 0;
    }
    fb_backend_uninstall();
    fb_status("");
    return 0;
}
