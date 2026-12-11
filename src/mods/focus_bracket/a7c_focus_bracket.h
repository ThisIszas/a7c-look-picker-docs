/*
 * a7c_focus_bracket.h - portable in-camera focus bracketing engine
 *
 * Target: Sony ILCE-7C (alpha 7C), firmware 2.00 (version.txt 39119_05.2021111501)
 * License: MIT
 *
 * The engine is split into two layers so it can be reused by any host:
 *
 *   1. a7c_fb_run()  - the orchestration state machine (this file's API).
 *                      It never touches Sony symbols. The host supplies three
 *                      callbacks: send_key(), sleep_ms() and optional log().
 *
 *   2. A backend - one implementation is provided in
 *      a7c_fb_sony_backend.c: it injects into the camera's im.elf process and
 *      implements send_key() through the InfraInput service queue.
 *
 * Verified on hardware 2026-12-03/04:
 *   - the shutter fires (S1/S2 key events)
 *   - the lens steps (FOCUS_DRIVE_NEAR_FAR with a signed ex_info step)
 *   - a 5..30 frame bracket runs unattended, each frame at a new focus
 */
#ifndef A7C_FOCUS_BRACKET_H
#define A7C_FOCUS_BRACKET_H

#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Physical key codes in key-config source 0x1a (verified on ILCE-7C FW 2.00). */
#define A7C_KEY_S1                 0x1A00000Du   /* shutter half press        */
#define A7C_KEY_S2                 0x1A00000Eu   /* shutter full press        */
#define A7C_KEY_FOCUS_DRIVE        0x1A000025u   /* signed focus step         */
#define A7C_KEY_STEP_FOCUS_NEAR    0x1A00002Fu   /* discrete step (unverified) */
#define A7C_KEY_STEP_FOCUS_FAR     0x1A000030u   /* discrete step (unverified) */

/* Message fields: { key, sub_key, status, ex_info } sent to the InfraInput
 * service queue 0x007A0020 as a 16-byte OSAL message. */
#define A7C_KEY_PRESS              1u
#define A7C_KEY_RELEASE            0u

/* Focus step magnitudes. 1..6 are proportional; 7 jumps to the lens maximum,
 * so it does NOT continue the linear scale (measured on a SEL lens). */
#define A7C_STEP_FINEST            1
#define A7C_STEP_FINE              3
#define A7C_STEP_MEDIUM            5
#define A7C_STEP_MAX               7

/* Direction multiplier for a7c_fb_params.step. */
#define A7C_DIR_FAR                (+1)
#define A7C_DIR_NEAR               (-1)

struct a7c_fb_params {
    int shots;        /* 1..40, how many frames                                  */
    int step;         /* signed magnitude: dir * (1..7); 0 means A7C_STEP_MEDIUM  */
    uint32_t delay_ms;/* wait before the first frame (0..30000)                  */
    uint32_t settle_ms;   /* after a focus step, before the next frame (def 850) */
    uint32_t capture_timeout_ms; /* give up waiting for a capture (def 6000)    */
};

struct a7c_fb_host {
    /* Fire one key transition. Returns 0 on success.
     * key: A7C_KEY_*, status: A7C_KEY_PRESS/RELEASE, ex_info: analog value. */
    int (*send_key)(uint32_t key, uint32_t status, uint32_t ex_info, void *ctx);

    /* Sleep, in milliseconds. */
    void (*sleep_ms)(uint32_t ms, void *ctx);

    /* Optional: one line of ASCII progress; may be NULL. */
    void (*log)(const char *line, void *ctx);

    void *ctx;
};

/* Capture feedback: the Sony backend counts the camera's capture-complete
 * message. Declared here because the state machine calls it. */
int a7c_fb_capture_done(void);

/* Returns 0 when the bracket completed. If send_key/sleep_ms are missing it
 * returns -1 without doing anything. */
int a7c_fb_run(const struct a7c_fb_params *params, const struct a7c_fb_host *host);

#ifdef __cplusplus
}
#endif

#endif /* A7C_FOCUS_BRACKET_H */
