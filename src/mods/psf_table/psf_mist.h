/* MIT License - See NOTICE in src/mods/psf_table/
 * Pure integer maths for the "黑柔" (mist) DCV PSF table of the ILCE-7C FW 2.00.
 *
 * This header is shared by the on-camera module and by the offline host test,
 * so the bytes the camera writes are exactly the bytes the offline tool
 * predicts.  No libc, no floating point: the target kernel arrives as Q15
 * constants (centre tap 32768 == 1.0).
 *
 * Why the maths looks like this.  The alpha7C was measured (2026-12-15) to
 * apply the slot as a convolution kernel whose coefficients are normalised by
 * their own sum:
 *
 *   - an all-positive kernel softens the frame (6.6x less edge energy than
 *     the stock shot, exposure unchanged);
 *   - a negative core is the opposite of mist: it sharpens and rings
 *     (7.2x the edge energy, 61% of the pixels overshoot).
 *
 * So a mist kernel is a narrow positive core plus a wide positive skirt:
 * the core keeps a little local contrast, the skirt spreads bright edges
 * outwards, which is the halo that makes the look read as "黑柔".
 */
#ifndef PSF_MIST_H
#define PSF_MIST_H

#include <stdint.h>

#define PSF_K_ROWS           7
#define PSF_K_COLS           11
#define PSF_K_TAPS           (PSF_K_ROWS * PSF_K_COLS)   /* 77 */
#define PSF_K_CENTER_INDEX   (3 * PSF_K_COLS + 5)         /* 38 */
#define PSF_HEADER_BYTES     248
#define PSF_SLOT_WORDS       80
#define PSF_NUM_SLOTS        360
#define PSF_SLOT_BYTES       (PSF_SLOT_WORDS * 2)
#define PSF_TOTAL_BYTES      (PSF_HEADER_BYTES + PSF_NUM_SLOTS * PSF_SLOT_BYTES)
/* Q14, not Q15: the table stores int16 and 32768 does not fit, so a Q15
 * "one point" would be clamped and the centre tap would stop being exactly
 * the stock gain. */
#define PSF_Q14_ONE          16384

/* Divide with the rounding the offline tool uses too: half away from zero. */
static inline int32_t psf_round_div(int32_t num, int32_t den) {
    if (num >= 0) return (num + den / 2) / den;
    return -((-num + den / 2) / den);
}

/* One output slot: the target kernel scaled to the stock slot's own centre
 * gain.  Scaling per slot keeps the six deconvolution groups and their
 * relative strength, exactly like the stock table does. */
static inline void psf_build_slot(const int16_t *stock_slot,
                                   const int16_t *kernel_q14,
                                   int16_t *out_slot) {
    int32_t gain = (int32_t)stock_slot[PSF_K_CENTER_INDEX];
    for (int32_t i = 0; i < PSF_K_TAPS; i++) {
        int32_t v = psf_round_div((int32_t)kernel_q14[i] * gain, PSF_Q14_ONE);
        if (v > 32767) v = 32767;
        if (v < -32768) v = -32768;
        out_slot[i] = (int16_t)v;
    }
    for (int32_t i = PSF_K_TAPS; i < PSF_SLOT_WORDS; i++) out_slot[i] = 0;
}

/* The table format is int16 little endian on the camera. */
static inline void psf_put_i16_le(uint8_t *p, int16_t v) {
    uint16_t u = (uint16_t)v;
    p[0] = (uint8_t)(u & 0xFFu);
    p[1] = (uint8_t)((u >> 8) & 0xFFu);
}

static inline int16_t psf_get_i16_le(const uint8_t *p) {
    uint16_t u = (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
    return (int16_t)u;
}

static inline uint16_t psf_get_u16_le(const uint8_t *p) {
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static inline uint32_t psf_get_u32_le(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

#endif /* PSF_MIST_H */
