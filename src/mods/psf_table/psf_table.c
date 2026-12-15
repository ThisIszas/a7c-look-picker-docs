/* MIT License - See NOTICE in src/mods/psf_table/
 * PsfTable.mod - "黑柔" (mist / soft focus) for the Sony ILCE-7C FW 2.00.
 *
 * The still pipeline reads its point-spread-function bank from
 * /usr/sabin/dcv_psf_table_still.bin.  This module builds a mist kernel
 * table in RAM, copies it into tmpfs and covers the stock file with a bind
 * mount, so every capture goes through the softer kernel.
 *
 * Nothing is written to flash: the table only ever lives in tmpfs, and the
 * overlay is gone when the camera reboots.
 *
 * What the ILCE-7C was measured to do (2026-12-15, real shots):
 *
 *   - the pipeline re-reads the table for every capture, so the overlay
 *     takes effect immediately, with no reboot and no pipeline restart;
 *   - the slot is applied as a convolution kernel whose coefficients are
 *     normalised by their own sum: an all-positive kernel softens the frame
 *     (6.6x less edge energy, exposure unchanged), while a negative core is
 *     the opposite of mist - it sharpens and rings (7.2x the edge energy,
 *     61% of the pixels overshoot).
 *
 * 5.1: the level is picked in the Mods page.  The module carries a native
 * SMOD submenu: "黑柔" opens it, the "柔光" row cycles 弱 / 中 / 高, and the
 * core calls psf_mist_cfg(2) when that row changes while the module is on,
 * so the table is rebuilt and re-mounted without leaving the menu.
 *
 * The table is generated on the camera from the stock table, so no file has
 * to sit on the card: the module ships on its own.
 */
#include <stdint.h>

#include "a7c_boot_proto.h"
#include "a7c_sd_fs.h"
#include "psf_mist.h"
#include "mist_kernels.h"

/* ---- target and staging ---------------------------------------------- */
#define PSF_TARGET      "/usr/sabin/dcv_psf_table_still.bin"
#define PSF_STAGE_DIR   "/tmp_bt/psf"
#define PSF_LOG         "/tmp_bt/mods/psf_table.log"

/* ARM EABI syscall numbers used here. */
#define PSF_SYS_READ     3
#define PSF_SYS_WRITE    4
#define PSF_SYS_OPEN     5
#define PSF_SYS_CLOSE    6
#define PSF_SYS_MOUNT    21
#define PSF_SYS_UMOUNT2  22
#define PSF_SYS_MKDIR    39
#define PSF_MS_BIND      0x1000
#define PSF_O_RDONLY     0
#define PSF_O_WRONLY     1
#define PSF_O_CREAT      0100
#define PSF_O_TRUNC      01000
#define PSF_O_APPEND     02000

/* Header fields of the FW 2.00 table. */
#define PSF_MAGIC          "IMX157"
#define PSF_HDR_FILE_SIZE  0x30
#define PSF_HDR_GRID_W     0x4C
#define PSF_HDR_GRID_H     0x4E
#define PSF_HDR_SELF       0xA0

/* Stock slot 0 of FW 2.00.  Reading the table has to yield exactly this:
 * anything else means we are looking at our own overlay, and the module
 * refuses to build on top of it. */
#define PSF_STOCK_CENTRE   2644
#define PSF_STOCK_AXIAL    (-668)

_Static_assert(PSF_MIST_LEVEL_COUNT == 3, "psf_table expects three mist levels");

/* One staged file per level, so a level switch never rewrites a file
 * that is still mounted.  The paths are returned from a function on purpose:
 * an array of pointers would need absolute relocations, and the module has
 * to stay position independent. */
static const char *psf_stage_path(uint32_t level) {
    switch (level) {
    case 0: return "/tmp_bt/psf/mist_0.bin";
    case 1: return "/tmp_bt/psf/mist_1.bin";
    default: return "/tmp_bt/psf/mist_2.bin";
    }
}

struct psf_state {
    uint32_t magic;        /* 0  */
    uint32_t mounted;      /* 4  */
    uint32_t stock_ok;     /* 8  */
    uint32_t level;        /* 12 */
    uint8_t  cfg[8];       /* 16 submenu selection, written by the core */
    uint8_t  stock[PSF_TOTAL_BYTES]; /* 24 */
};

extern uint8_t __smod_bss[] __attribute__((visibility("hidden")));
#define PSF ((struct psf_state *)(void *)__smod_bss)
#define PSF_CFG_OFF 16u

static void psf_log(const char *tag, uint32_t val) {
    char buf[64];
    uint32_t i = 0;
    while (*tag && i < 40u) buf[i++] = *tag++;
    buf[i++] = ' ';
    for (int s = 28; s >= 0; s -= 4) {
        uint32_t d = (val >> s) & 0xfu;
        buf[i++] = (char)(d < 10u ? ('0' + d) : ('a' + d - 10u));
    }
    buf[i++] = '\n';
    long fd = sd_sc3(PSF_SYS_OPEN, (long)PSF_LOG,
                     PSF_O_WRONLY | PSF_O_CREAT | PSF_O_APPEND, 0644);
    if (fd < 0) return;
    (void)sd_sc3(PSF_SYS_WRITE, fd, (long)buf, (long)i);
    (void)sd_sc3(PSF_SYS_CLOSE, fd, 0, 0);
}

static int psf_write_all(long fd, const uint8_t *buf, uint32_t len) {
    uint32_t done = 0;
    while (done < len) {
        long r = sd_sc3(PSF_SYS_WRITE, fd, (long)(buf + done), (long)(len - done));
        if (r == -4) continue;          /* EINTR */
        if (r <= 0) return 0;
        done += (uint32_t)r;
    }
    return 1;
}

/* The level the user picked.  The core writes the submenu index into the
 * module's BSS before on() runs and whenever the row changes. */
static uint32_t psf_level(void) {
    uint32_t l = PSF->cfg[0];
    if (l >= PSF_MIST_LEVEL_COUNT) l = 1u;   /* the submenu default is 中 */
    return l;
}

/* Read the stock table once and keep it in RAM: after the overlay is in
 * place the target path returns our own table, so the stock copy has to
 * survive for the level switches. */
static int psf_load_stock(void) {
    if (PSF->stock_ok) return 1;

    long fd = sd_sc3(PSF_SYS_OPEN, (long)PSF_TARGET, PSF_O_RDONLY, 0);
    if (fd < 0) {
        psf_log("stock_open_fail", (uint32_t)fd);
        return 0;
    }
    uint32_t got = 0;
    while (got < PSF_TOTAL_BYTES) {
        long r = sd_sc3(PSF_SYS_READ, fd, (long)(PSF->stock + got),
                        (long)(PSF_TOTAL_BYTES - got));
        if (r == -4) continue;
        if (r <= 0) break;
        got += (uint32_t)r;
    }
    (void)sd_sc3(PSF_SYS_CLOSE, fd, 0, 0);
    if (got != PSF_TOTAL_BYTES) {
        psf_log("stock_read_fail", got);
        return 0;
    }

    for (uint32_t i = 0; i < 6u; i++) {
        if (PSF->stock[i] != (uint8_t)PSF_MAGIC[i]) {
            psf_log("stock_magic_bad", i);
            return 0;
        }
    }
    if (psf_get_u32_le(PSF->stock + PSF_HDR_FILE_SIZE) != PSF_TOTAL_BYTES) {
        psf_log("stock_size_bad", psf_get_u32_le(PSF->stock + PSF_HDR_FILE_SIZE));
        return 0;
    }
    if (psf_get_u16_le(PSF->stock + PSF_HDR_GRID_W) != PSF_K_COLS ||
        psf_get_u16_le(PSF->stock + PSF_HDR_GRID_H) != PSF_K_ROWS) {
        psf_log("stock_grid_bad", 0);
        return 0;
    }
    if (psf_get_u32_le(PSF->stock + PSF_HDR_SELF) != PSF_HEADER_BYTES) {
        psf_log("stock_self_bad", 0);
        return 0;
    }

    /* Stock signature: the centre gain and one axial tap of slot 0. */
    const uint8_t *slot0 = PSF->stock + PSF_HEADER_BYTES;
    int16_t centre = psf_get_i16_le(slot0 + PSF_K_CENTER_INDEX * 2);
    int16_t axial = psf_get_i16_le(slot0 + (PSF_K_CENTER_INDEX - 1) * 2);
    if (centre != PSF_STOCK_CENTRE || axial != PSF_STOCK_AXIAL) {
        psf_log("stock_sig_bad", (uint32_t)centre);
        return 0;
    }

    PSF->stock_ok = 1;
    psf_log("stock_ok", (uint32_t)centre);
    return 1;
}

/* Write the table for one level into tmpfs.  The header is the stock header,
 * byte for byte; every slot is the target kernel scaled to that slot's own
 * centre gain, which keeps the six deconvolution groups and their relative
 * strength. */
static int psf_write_table(uint32_t level) {
    const int16_t *kernel = psf_mist_q14[level];
    long fd = sd_sc3(PSF_SYS_OPEN, (long)psf_stage_path(level),
                     PSF_O_WRONLY | PSF_O_CREAT | PSF_O_TRUNC, 0644);
    if (fd < 0) {
        psf_log("stage_open_fail", (uint32_t)fd);
        return 0;
    }
    if (!psf_write_all(fd, PSF->stock, PSF_HEADER_BYTES)) {
        psf_log("stage_header_fail", 0);
        (void)sd_sc3(PSF_SYS_CLOSE, fd, 0, 0);
        return 0;
    }

    uint8_t slot_bytes[PSF_SLOT_BYTES];
    int16_t stock_slot[PSF_SLOT_WORDS];
    int16_t out_slot[PSF_SLOT_WORDS];
    for (uint32_t s = 0; s < PSF_NUM_SLOTS; s++) {
        const uint8_t *sp = PSF->stock + PSF_HEADER_BYTES + s * PSF_SLOT_BYTES;
        for (uint32_t i = 0; i < PSF_SLOT_WORDS; i++) {
            stock_slot[i] = psf_get_i16_le(sp + i * 2u);
        }
        psf_build_slot(stock_slot, kernel, out_slot);
        for (uint32_t i = 0; i < PSF_SLOT_WORDS; i++) {
            psf_put_i16_le(slot_bytes + i * 2u, out_slot[i]);
        }
        if (!psf_write_all(fd, slot_bytes, PSF_SLOT_BYTES)) {
            psf_log("stage_slot_fail", s);
            (void)sd_sc3(PSF_SYS_CLOSE, fd, 0, 0);
            return 0;
        }
    }
    (void)sd_sc3(PSF_SYS_CLOSE, fd, 0, 0);
    return 1;
}

/* The overlay has to be in place: read the target back and compare it with
 * what we wrote. */
static int psf_verify_overlay(uint32_t level) {
    const int16_t *kernel = psf_mist_q14[level];
    long fd = sd_sc3(PSF_SYS_OPEN, (long)PSF_TARGET, PSF_O_RDONLY, 0);
    if (fd < 0) return 0;

    uint8_t head[PSF_HEADER_BYTES + 32u];
    uint32_t got = 0;
    while (got < sizeof(head)) {
        long r = sd_sc3(PSF_SYS_READ, fd, (long)(head + got),
                        (long)(sizeof(head) - got));
        if (r == -4) continue;
        if (r <= 0) break;
        got += (uint32_t)r;
    }
    (void)sd_sc3(PSF_SYS_CLOSE, fd, 0, 0);
    if (got != sizeof(head)) return 0;

    for (uint32_t i = 0; i < PSF_HEADER_BYTES; i++) {
        if (head[i] != PSF->stock[i]) return 0;
    }
    /* The first taps of slot 0 must be the level's kernel, scaled to the
     * stock gain - not the stock sharpening kernel. */
    int16_t gain = psf_get_i16_le(PSF->stock + PSF_HEADER_BYTES +
                                   PSF_K_CENTER_INDEX * 2u);
    for (uint32_t i = 0; i < 8u; i++) {
        int16_t expect = (int16_t)psf_round_div((int32_t)kernel[i] * gain,
                                                 PSF_Q14_ONE);
        if (psf_get_i16_le(head + PSF_HEADER_BYTES + i * 2u) != expect) return 0;
    }
    return 1;
}

/* Build the table for one level and put it in front of the camera. */
static int psf_apply(uint32_t level) {
    if (!psf_load_stock()) return 0;

    /* Drop any previous overlay first.  The staged file must never be
     * rewritten while it is mounted: the camera could read a half written
     * table. */
    if (PSF->mounted) {
        (void)sd_sc3(PSF_SYS_UMOUNT2, (long)PSF_TARGET, 0, 0);
        PSF->mounted = 0;
    }

    (void)sd_sc3(PSF_SYS_MKDIR, (long)PSF_STAGE_DIR, 0755, 0);
    if (!psf_write_table(level)) return 0;

    long r = sd_sc5(PSF_SYS_MOUNT, (long)psf_stage_path(level), (long)PSF_TARGET,
                    0, PSF_MS_BIND, 0);
    if (r != 0) {
        psf_log("mount_fail", (uint32_t)r);
        return 0;
    }
    PSF->mounted = 1;
    PSF->level = level;
    psf_log(psf_verify_overlay(level) ? "apply_ok" : "apply_unverified", level);
    return 1;
}

/* Module lifecycle: the core calls this with 1 (ON) and 0 (OFF). */
int psf_life(int on) {
    if (on) {
        uint32_t level = psf_level();
        if (PSF->mounted && PSF->level == level) {
            psf_log("already_on", level);
            return 0;
        }
        return psf_apply(level) ? 0 : 1;
    }
    if (PSF->mounted) {
        long r = sd_sc3(PSF_SYS_UMOUNT2, (long)PSF_TARGET, 0, 0);
        PSF->mounted = 0;
        psf_log("unmounted", (uint32_t)r);
    }
    return 0;
}

/* The core calls this with reason 2 when the submenu row changed while the
 * module is on: rebuild the table for the new level and re-mount it. */
int psf_mist_cfg(int reason) {
    if (reason != 2) return 0;
    uint32_t level = psf_level();
    if (!PSF->mounted) return 0;      /* the module is off: the choice is remembered */
    if (level == PSF->level) return 0;
    psf_apply(level);
    return 0;
}
