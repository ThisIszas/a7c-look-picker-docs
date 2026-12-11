/*
 * a7c_focus_bracket.c - host-agnostic focus bracket state machine (MIT).
 *
 * Sequence per frame:
 *   S1 press -> 150 ms -> S2 press -> 220 ms -> S2 release -> 120 ms -> S1 release
 *   wait for the capture to finish (backend dependent, see capture_wait hook)
 *   focus step (press/release of FOCUS_DRIVE with the signed ex_info)
 *   settle
 */
#include "a7c_focus_bracket.h"

#define DEF_SETTLE_MS       850u
#define DEF_CAPTURE_MS     6000u
#define MAX_SHOTS            40

static void logf(const struct a7c_fb_host *h, const char *line)
{
    if (h->log) h->log(line, h->ctx);
}

static void shoot(const struct a7c_fb_host *h)
{
    h->send_key(A7C_KEY_S1, A7C_KEY_PRESS, 0u, h->ctx);
    h->sleep_ms(150u, h->ctx);
    h->send_key(A7C_KEY_S2, A7C_KEY_PRESS, 0u, h->ctx);
    h->sleep_ms(220u, h->ctx);
    h->send_key(A7C_KEY_S2, A7C_KEY_RELEASE, 0u, h->ctx);
    h->sleep_ms(120u, h->ctx);
    h->send_key(A7C_KEY_S1, A7C_KEY_RELEASE, 0u, h->ctx);
}

static void step_focus(const struct a7c_fb_host *h, int step)
{
    h->send_key(A7C_KEY_FOCUS_DRIVE, A7C_KEY_PRESS, (uint32_t)step, h->ctx);
    h->sleep_ms(120u, h->ctx);
    h->send_key(A7C_KEY_FOCUS_DRIVE, A7C_KEY_RELEASE, (uint32_t)step, h->ctx);
}

/* Weak default: hosts that can observe the camera's capture-complete message
 * override this to return non-zero once the frame is done. */
int a7c_fb_capture_done(void) __attribute__((weak));
int a7c_fb_capture_done(void)
{
    return 1;   /* no backend feedback: fall back to the timeout */
}

int a7c_fb_run(const struct a7c_fb_params *p, const struct a7c_fb_host *h)
{
    int shots, step, i;
    uint32_t settle, timeout;

    if (!p || !h || !h->send_key || !h->sleep_ms) return -1;
    shots = p->shots;
    if (shots < 1) shots = 1;
    if (shots > MAX_SHOTS) shots = MAX_SHOTS;
    step = p->step ? p->step : A7C_STEP_MEDIUM;
    settle = p->settle_ms ? p->settle_ms : DEF_SETTLE_MS;
    timeout = p->capture_timeout_ms ? p->capture_timeout_ms : DEF_CAPTURE_MS;

    logf(h, "bracket: start");
    if (p->delay_ms) h->sleep_ms(p->delay_ms, h->ctx);

    for (i = 0; i < shots; i++) {
        uint32_t waited = 0;

        shoot(h);
        while (!a7c_fb_capture_done() && waited < timeout) {
            h->sleep_ms(100u, h->ctx);
            waited += 100u;
        }
        logf(h, "bracket: frame done");
        if (i + 1 >= shots) break;
        step_focus(h, step);
        h->sleep_ms(settle, h->ctx);
    }
    logf(h, "bracket: end");
    return 0;
}
