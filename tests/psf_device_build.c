/* Host-side builder for the 黑柔 PSF tables.
 *
 * It uses the same psf_mist.h maths the on-camera module uses, so the bytes
 * it writes must be identical to the ones tools/a7c_dcv_psf.py produces.
 * The unit test that runs it is tests/test_psf_device_match.py.
 */
#include <stdio.h>
#include <stdint.h>

#include "psf_mist.h"
#include "mist_kernels.h"

int main(int argc, char **argv) {
    if (argc < 3) {
        fprintf(stderr, "usage: %s <stock.bin> <out-dir>\n", argv[0]);
        return 2;
    }
    static uint8_t stock[PSF_TOTAL_BYTES];
    FILE *f = fopen(argv[1], "rb");
    if (!f) {
        perror("stock");
        return 2;
    }
    if (fread(stock, 1, sizeof(stock), f) != sizeof(stock)) {
        fprintf(stderr, "short stock read\n");
        fclose(f);
        return 2;
    }
    fclose(f);

    for (uint32_t lv = 0; lv < PSF_MIST_LEVEL_COUNT; lv++) {
        char path[512];
        snprintf(path, sizeof(path), "%s/mist_%u.bin", argv[2], lv);
        FILE *o = fopen(path, "wb");
        if (!o) {
            perror(path);
            return 2;
        }
        if (fwrite(stock, 1, PSF_HEADER_BYTES, o) != PSF_HEADER_BYTES) {
            fclose(o);
            return 2;
        }
        for (uint32_t s = 0; s < PSF_NUM_SLOTS; s++) {
            int16_t in[PSF_SLOT_WORDS];
            int16_t out[PSF_SLOT_WORDS];
            uint8_t bytes[PSF_SLOT_BYTES];
            const uint8_t *sp = stock + PSF_HEADER_BYTES + s * PSF_SLOT_BYTES;
            for (uint32_t i = 0; i < PSF_SLOT_WORDS; i++) {
                in[i] = psf_get_i16_le(sp + i * 2u);
            }
            psf_build_slot(in, psf_mist_q14[lv], out);
            for (uint32_t i = 0; i < PSF_SLOT_WORDS; i++) {
                psf_put_i16_le(bytes + i * 2u, out[i]);
            }
            if (fwrite(bytes, 1, sizeof(bytes), o) != sizeof(bytes)) {
                fclose(o);
                return 2;
            }
        }
        fclose(o);
        printf("%s\n", path);
    }
    return 0;
}
