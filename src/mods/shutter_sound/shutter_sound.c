/* Shutter Sound: inject a custom shutter beep into the Sony ILCE-7C FW 2.00.
 *
 * Why this exists: on the ILCE-7C there is no electronic shutter sound of its own.
 * Silent Shooting mutes the mechanical and the electronic shutter sound at once
 * (Sony: "the Silent Shooting function allows you to turn off both the mechanical
 * and Electronic Shutter sounds at once"), and the camera has no Shutter Type
 * switch, so the stock beep table rows BEEP_ID_SHA / BEEP_ID_KASHA are never
 * played while taking a picture. A custom shutter sound therefore has to be
 * injected: the mod hooks the model call that happens when the shutter fires and
 * asks the camera to play the shutter beep row itself.
 *
 * Addresses are the FW 2.00 reference layout (see reference_layout_ilce7c.txt).
 *
 *   hook  viewUnified2.so + 0x47ca2c  CmnViewModelWrpStlRecCapture::startStillCapture(int)
 *         The model entry the camera calls when a still capture starts. It is a
 *         plain inline hook: the OSAL message hook (libObj GOT 0x013d1568) is
 *         deliberately NOT used, because hooking osal_rcv_msg_tmo broke the
 *         burst flow in the focus-bracket work on FW 2.03.
 *   play  libObj.so + 0x41f81e        AppWidgetBase::beepPlay(int)
 *         Needs no instance: it tail-calls the global LkmBeep instance, so the
 *         beep row is resolved from the same table the camera uses.
 *   id    0x0002 = BEEP_ID_SHA. The deployment step rewrites that table row to
 *         the custom 8-bit PCM (../../../tmp_bt/ss.bin), so the id plays ours.
 */
#include <stdint.h>

#define SS_BEEP_ID 0x0002u

extern void ss_beep_play(uint32_t id);

static long ss_sys(long n, long a, long b, long c) {
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    register long r7 __asm__("r7") = n;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory");
    return r0;
}

static void ss_log(const char *tag, uint32_t val) {
    char buf[48];
    int n = 0;
    while (tag[n] && n < 24) { buf[n] = tag[n]; n++; }
    buf[n++] = ' ';
    for (int s = 28; s >= 0; s -= 4) {
        unsigned d = (val >> s) & 0xfu;
        buf[n++] = (char)(d < 10u ? '0' + d : 'a' + d - 10u);
    }
    buf[n++] = '\n';
    int fd = (int)ss_sys(5, (long)"/tmp_bt/mods/shutter_sound.log", 0x441, 0644);
    if (fd >= 0) {
        (void)ss_sys(4, fd, (long)buf, n);
        (void)ss_sys(6, fd, 0, 0);
    }
}

int ss_life(int on) {
    if (on) {
        ss_log("ss_on", SS_BEEP_ID);
        /* One beep on enable: the user can confirm the audio path without shooting. */
        ss_beep_play(SS_BEEP_ID);
    } else {
        ss_log("ss_off", 0u);
    }
    return 0;
}