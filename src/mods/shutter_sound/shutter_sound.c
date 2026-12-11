/* Shutter Sound: inject a custom shutter beep into the Sony ILCE-7C FW 2.00.
 *
 * Why this exists: on the ILCE-7C there is no electronic shutter sound of its
 * own. Silent Shooting mutes the mechanical and the electronic shutter sound
 * at once (Sony: "the Silent Shooting function allows you to turn off both
 * the mechanical and Electronic Shutter sounds at once"), and the camera has
 * no Shutter Type switch, so the stock beep table rows BEEP_ID_SHA /
 * BEEP_ID_KASHA are never played while taking a picture. A custom shutter
 * sound therefore has to be injected: the mod hooks the model call that
 * happens when the shutter fires and asks the camera to play the shutter beep
 * row itself.
 *
 * v2 fixes two fatal bugs of v1 - the camera froze on the first run:
 *   1. AppWidgetBase::beepPlay(int) takes the beep id in r1, not in r0. v1
 *      loaded the callee address into r1 and put the id into r0, so the sound
 *      engine received 0x05d41f81f - the address of beepPlay itself - as the
 *      beep id and looked up a table row that does not exist. The id goes into
 *      r1 now, the callee address into r0.
 *   2. The trampoline returned to the hooked function with an even address.
 *      A Thumb return address carries bit 0 - the working look_picker
 *      trampoline does the same - otherwise the camera leaves Thumb state and
 *      runs the Thumb code as ARM. The resume address is 0x47ca3b now.
 *
 * v2 also stays silent when the custom PCM is not installed, traces the first
 * shots in the tmpfs and the enable/disable events in /tmp, so the next freeze
 * can be read back from the card after the power was pulled.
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
 *         beep row is resolved from the same table the camera uses. The id
 *         arrives in r1, r0 is the unused widget pointer.
 *   id    0x0002 = BEEP_ID_SHA. The deployment step rewrites that table row to
 *         the custom 8-bit PCM (../../../tmp_bt/a.bin), so the id plays ours.
 */
#include <stdint.h>

#define SS_BEEP_ID   0x0002u
#define SS_PCM_PATH  "/tmp_bt/a.bin"
#define SS_LOG_TMP   "/tmp_bt/mods/shutter_sound.log"
#define SS_LOG_KEEP  "/tmp/a7c_shutter.log"

extern void ss_beep_play(uint32_t id);

/* The shot counter lives in .data, which the mod linker script folds into the
 * RWX .text of the mod. .bss is not used: the runtime resolution of the bss
 * symbol is not settled, and the value has to survive the enable/disable
 * cycle, so it must not be a zero initialised static. */
static uint32_t ss_shots = 0x5a5a5a5au;

static long ss_sys(long n, long a, long b, long c) {
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    register long r7 __asm__("r7") = n;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory");
    return r0;
}

static void ss_log(const char *path, const char *tag, uint32_t val) {
    char buf[48];
    int n = 0;
    while (tag[n] && n < 24) { buf[n] = tag[n]; n++; }
    buf[n++] = ' ';
    for (int s = 28; s >= 0; s -= 4) {
        unsigned d = (val >> s) & 0xfu;
        buf[n++] = (char)(d < 10u ? '0' + d : 'a' + d - 10u);
    }
    buf[n++] = '\n';
    int fd = (int)ss_sys(5, (long)path, 0x441, 0644);
    if (fd >= 0) {
        (void)ss_sys(4, fd, (long)buf, n);
        (void)ss_sys(6, fd, 0, 0);
    }
}

/* Is the custom PCM installed? Without it the mod stays silent, so it can
 * never make noise the user did not ask for, and it is the kill switch: drop
 * the file and the shutter is silent again. */
static int ss_pcm_ready(void) {
    int fd = (int)ss_sys(5, (long)SS_PCM_PATH, 0, 0);
    if (fd < 0) return 0;
    (void)ss_sys(6, fd, 0, 0);
    return 1;
}

/* Called from the capture trampoline, so it runs on the model thread - the
 * thread the camera itself plays its beeps on. */
int ss_shot(void) {
    if (ss_shots == 0x5a5a5a5au) ss_shots = 0u;
    if (!ss_pcm_ready()) {
        if (ss_shots < 2u) ss_log(SS_LOG_TMP, "ss_nopcm", ss_shots);
        ss_shots++;
        return 0;
    }
    ss_beep_play(SS_BEEP_ID);
    if (ss_shots < 4u) ss_log(SS_LOG_TMP, "ss_shot", ss_shots);
    ss_shots++;
    return 0;
}

int ss_life(int on) {
    if (on) {
        int ok = ss_pcm_ready();
        ss_log(SS_LOG_KEEP, "ss_on", ok ? 1u : 0u);
        /* Self test: the audio path without shooting. beepPlay is the widget
         * API of the firmware itself, so the UI thread is the right one. */
        if (ok) ss_beep_play(SS_BEEP_ID);
    } else {
        ss_log(SS_LOG_KEEP, "ss_off", 0u);
    }
    return 0;
}
