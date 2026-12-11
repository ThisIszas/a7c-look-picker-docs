/* MIT License - See NOTICE in src/mods/look_picker/
 * Standalone CLI helper for zvc_fl4.ko on Sony ILCE-7C FW 2.00.
 * Zero RWX PT_LOAD segments, Cortex-A5 softfp ABI, pure Linux EABI syscalls.
 *
 * Commands:
 *   zvc_ctl load                Load 18 look packets (0x7E5C), commit catalog (0x7E5E), apply 0
 *   zvc_ctl apply <slot> [hex]  Call FD_APPLY (0x7E5D) with packed word in r1, slot in r2
 *   zvc_ctl sel <slot>          Call FD_SEL (0x7E57) with slot in r2
 *   zvc_ctl stat                Call FD_STAT (0x7E59) (prints status to kernel log)
 *   zvc_ctl put <src> <dst>    Copy a file (writes <dst>.tmp first, then renames)
 *   zvc_ctl touch <path>       Create an empty file (fails if it already exists)
 *   zvc_ctl rm <path>          Delete a file
 */
#include <stdint.h>
#include "zvc_looks_data.h"

#define ZVC_FD_SEL     0x7E57u
#define ZVC_FD_STAT    0x7E59u
#define ZVC_FD_LOAD    0x7E5Cu
#define ZVC_FD_APPLY   0x7E5Du
#define ZVC_FD_CATALOG 0x7E5Eu

#define ZVC_CATALOG_DIGEST 0x5c6715ffu
#define ZVC_CATALOG_COMMIT 0x100u
#define ZVC_NEUTRAL_WORD (9u | (9u << 5) | (9u << 10) | (9u << 15) | (0u << 20) | (10u << 24))

static long sc3(long n, long a, long b, long c) {
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    /* The syscall number goes into r7 inside the asm block. A register
     * variable for r7 would make the compiler believe r7 still carries that
     * number at every later point - also after a real call, which clobbers
     * r7. The next inlined svc would then run with the syscall number of the
     * previous one (an mknod where an open belongs). */
    __asm__ volatile("mov r7, %1" "\n\t" "svc #0"
                     : "+r"(r0)
                     : "r"(n), "r"(r1), "r"(r2)
                     : "memory", "cc", "r7");
    return r0;
}

static void write_str(int fd, const char *s) {
    long len = 0;
    while (s[len]) len++;
    if (len > 0) (void)sc3(4, fd, (long)s, len);
}

static void write_i32(int fd, int32_t v) {
    char buf[16];
    int pos = 0;
    uint32_t u;
    if (v < 0) {
        buf[pos++] = '-';
        u = (uint32_t)(-v);
    } else {
        u = (uint32_t)v;
    }
    char rev[12];
    int r = 0;
    do {
        uint32_t q = 0;
        while (u >= 10u) { u -= 10u; q++; }
        rev[r++] = (char)('0' + (int)u);
        u = q;
    } while (u);
    while (r > 0) buf[pos++] = rev[--r];
    buf[pos] = '\0';
    write_str(fd, buf);
}

static void write_errno(int fd, long ret) {
    write_str(fd, " errno=");
    write_i32(fd, (int32_t)(-ret));
}

static int streq(const char *a, const char *b) {
    while (*a && *a == *b) { a++; b++; }
    return *a == '\0' && *b == '\0';
}

static int parse_u32(const char *s, uint32_t *out) {
    if (!s || !*s) return -1;
    uint32_t base = 10u;
    if (s[0] == '0' && (s[1] == 'x' || s[1] == 'X')) {
        base = 16u;
        s += 2;
        if (!*s) return -1;
    }
    uint32_t v = 0;
    for (; *s; s++) {
        uint32_t d;
        char c = *s;
        if (c >= '0' && c <= '9') d = (uint32_t)(c - '0');
        else if (base == 16u && c >= 'a' && c <= 'f') d = (uint32_t)(c - 'a' + 10);
        else if (base == 16u && c >= 'A' && c <= 'F') d = (uint32_t)(c - 'A' + 10);
        else return -1;
        v = v * base + d;
    }
    *out = v;
    return 0;
}

/* ---- file copy helper -------------------------------------------------
 * Used to refresh a camera-side file (the boot-chain script) from a copy
 * that lives in /tmp_bt. The data is written to <dst>.tmp first and only
 * renamed over <dst> after the whole file is on disk, so a power cut cannot
 * leave a half written script behind. */
#define SYS_OPEN    5
#define SYS_CLOSE   6
#define SYS_RENAME  38
#define SYS_UNLINK  10
#define ZVC_O_WRONLY 1
#define ZVC_O_CREAT  0100
#define ZVC_O_TRUNC  01000
#define ZVC_O_EXCL   0200

static int zvc_put(const char *src, const char *dst) {
    static uint8_t buf[4096];
    char tmp[256];
    int n = 0;
    while (dst[n] && n < 200) { n++; }
    if (n <= 0 || n > 200) return -1;
    /* The destination path has to be copied into the buffer first: only the
     * suffix was written before, so the path that was opened was whatever the
     * stack happened to hold. */
    for (int i = 0; i < n; i++) tmp[i] = dst[i];
    for (int i = 0; i < 4; i++) tmp[n + i] = ".tmp"[i];
    tmp[n + 4] = 0;

    long sfd = sc3(SYS_OPEN, (long)src, 0, 0);              /* O_RDONLY */
    if (sfd < 0) {
        write_str(2, "ZVC_PUT_OPEN_SRC failed");
        write_errno(2, sfd);
        write_str(2, "\n");
        return -1;
    }
    /* The a7C vfat answers ENOENT for open(O_WRONLY|O_CREAT|O_TRUNC) on a path
     * that does not exist yet, so the temporary file is created exclusively
     * and an old temporary of the same name goes first. */
    (void)sc3(SYS_UNLINK, (long)tmp, 0, 0);
    long dfd = sc3(SYS_OPEN, (long)tmp, ZVC_O_WRONLY | ZVC_O_CREAT | ZVC_O_EXCL, 0644);
    if (dfd < 0) {
        (void)sc3(SYS_CLOSE, sfd, 0, 0);
        write_str(2, "ZVC_PUT_OPEN_DST failed");
        write_errno(2, dfd);
        write_str(2, "\n");
        return -2;
    }

    long total = 0;
    for (;;) {
        long got = sc3(3, sfd, (long)buf, (long)sizeof(buf));
        if (got < 0) {
            (void)sc3(SYS_CLOSE, dfd, 0, 0);
            (void)sc3(SYS_CLOSE, sfd, 0, 0);
            write_str(2, "ZVC_PUT_READ failed");
            write_errno(2, got);
            write_str(2, "\n");
            return -3;
        }
        if (got == 0) break;
        long done = 0;
        while (done < got) {
            long put = sc3(4, dfd, (long)(buf + done), got - done);
            if (put <= 0) {
                (void)sc3(SYS_CLOSE, dfd, 0, 0);
                (void)sc3(SYS_CLOSE, sfd, 0, 0);
                write_str(2, "ZVC_PUT_WRITE failed");
                write_errno(2, put);
                write_str(2, "\n");
                return -4;
            }
            done += put;
        }
        total += got;
        if (total > (1 << 20)) break;
    }
    (void)sc3(SYS_CLOSE, dfd, 0, 0);
    (void)sc3(SYS_CLOSE, sfd, 0, 0);
    if (sc3(SYS_RENAME, (long)tmp, (long)dst, 0) < 0) {
        /* A vfat mount that refuses to rename over an existing file: drop the
         * old destination and try once more. */
        (void)sc3(SYS_UNLINK, (long)dst, 0, 0);
        if (sc3(SYS_RENAME, (long)tmp, (long)dst, 0) < 0) {
        write_str(2, "ZVC_PUT_RENAME failed");
        write_errno(2, -1);
        write_str(2, "\n");
        return -5;
        }
    }
    write_str(1, "ZVC_PUT_OK bytes=");
    write_i32(1, (int32_t)total);
    write_str(1, "\n");
    return 0;
}

static int zvc_call(uint32_t cmd, uint32_t r1_val, uint32_t r2_val) {
    return (int)sc3(4, (long)cmd, (long)r1_val, (long)r2_val);
}

int zvc_main(int argc, char **argv) {
    if (argc < 2) {
        write_str(2, "usage: zvc_ctl load|apply <slot> [packed]|sel <slot>|stat|put <src> <dst>|touch <path>|rm <path>\n");
        return 2;
    }
    const char *cmd = argv[1];
    if (streq(cmd, "load")) {
        int rc = zvc_call(ZVC_FD_CATALOG, 0u, ZVC_LOOK_COUNT);
        if (rc != 0) {
            write_str(2, "FD_CATALOG begin failed rc=");
            write_i32(2, rc);
            write_str(2, "\n");
            return 1;
        }
        for (uint32_t i = 0; i < ZVC_LOOK_COUNT; i++) {
            rc = zvc_call(ZVC_FD_LOAD, (uint32_t)(uintptr_t)zvc_look_packets[i], ZVC_PKT_BYTES);
            if (rc != 0) {
                write_str(2, "FD_LOAD failed slot=");
                write_i32(2, (int32_t)(i + 1u));
                write_str(2, " rc=");
                write_i32(2, rc);
                write_str(2, "\n");
                return 1;
            }
        }
        rc = zvc_call(ZVC_FD_CATALOG, ZVC_CATALOG_DIGEST, ZVC_CATALOG_COMMIT);
        if (rc != 0) {
            write_str(2, "FD_CATALOG commit failed rc=");
            write_i32(2, rc);
            write_str(2, "\n");
            return 1;
        }
        rc = zvc_call(ZVC_FD_APPLY, ZVC_NEUTRAL_WORD, 0u);
        write_str(1, "ZVC_LOAD_OK count=");
        write_i32(1, (int32_t)ZVC_LOOK_COUNT);
        write_str(1, " apply0_rc=");
        write_i32(1, rc);
        write_str(1, "\n");
        return rc == 0 ? 0 : 1;
    }
    if (streq(cmd, "apply")) {
        if (argc < 3) return 2;
        uint32_t slot = 0, packed = ZVC_NEUTRAL_WORD;
        if (parse_u32(argv[2], &slot) != 0) return 2;
        if (argc >= 4 && parse_u32(argv[3], &packed) != 0) return 2;
        int rc = zvc_call(ZVC_FD_APPLY, packed, slot);
        write_str(1, "ZVC_APPLY slot=");
        write_i32(1, (int32_t)slot);
        write_str(1, " rc=");
        write_i32(1, rc);
        write_str(1, "\n");
        return rc == 0 ? 0 : 1;
    }
    if (streq(cmd, "sel")) {
        if (argc < 3) return 2;
        uint32_t slot = 0;
        if (parse_u32(argv[2], &slot) != 0) return 2;
        int rc = zvc_call(ZVC_FD_SEL, 0u, slot);
        write_str(1, "ZVC_SEL slot=");
        write_i32(1, (int32_t)slot);
        write_str(1, " rc=");
        write_i32(1, rc);
        write_str(1, "\n");
        return rc == 0 ? 0 : 1;
    }
    if (streq(cmd, "put")) {
        if (argc < 4) { write_str(2, "usage: zvc_ctl put <src> <dst>\n"); return 2; }
        return zvc_put(argv[2], argv[3]) == 0 ? 0 : 1;
    }
    if (streq(cmd, "touch")) {
        if (argc < 3) { write_str(2, "usage: zvc_ctl touch <path>\n"); return 2; }
        long fd = sc3(SYS_OPEN, (long)argv[2], ZVC_O_WRONLY | ZVC_O_CREAT | ZVC_O_EXCL, 0644);
        if (fd < 0) {
            write_str(2, "ZVC_TOUCH_FAILED");
            write_errno(2, fd);
            write_str(2, "\n");
            return 1;
        }
        (void)sc3(SYS_CLOSE, fd, 0, 0);
        write_str(1, "ZVC_TOUCH_OK\n");
        return 0;
    }
    if (streq(cmd, "rm")) {
        if (argc < 3) { write_str(2, "usage: zvc_ctl rm <path>\n"); return 2; }
        long rc = sc3(SYS_UNLINK, (long)argv[2], 0, 0);
        if (rc < 0) {
            write_str(2, "ZVC_RM_FAILED");
            write_errno(2, rc);
            write_str(2, "\n");
            return 1;
        }
        write_str(1, "ZVC_RM_OK\n");
        return 0;
    }
    if (streq(cmd, "stat")) {
        int rc = zvc_call(ZVC_FD_STAT, 0u, 0u);
        write_str(1, "ZVC_STAT rc=");
        write_i32(1, rc);
        write_str(1, "\n");
        return rc == 0 ? 0 : 1;
    }
    write_str(2, "unknown command\n");
    return 2;
}

__attribute__((naked)) void _start(void) {
    __asm__ volatile(
        "ldr r0, [sp]\n"
        "add r1, sp, #4\n"
        "bl zvc_main\n"
        "mov r7, #1\n"
        "svc #0\n");
}
