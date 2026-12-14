/* MIT License - See NOTICE in src/boot/
 * Stage 2.3 minimal cold-boot SD hot-updater daemon for Sony ILCE-7C FW 2.00.
 * Zero libc, zero libgcc helpers, strictly read-only SD scanning, boot.guard
 * 2-strike fuse protection, /tmp/A7C_OFF + SD:/A7C_OFF immediate disable fuse.
 */
#include "a7c_boot_proto.h"
#include "a7c_sd_fs.h"

#define NR_EXIT         1
#define NR_FORK         2
#define NR_READ         3
#define NR_WRITE        4
#define NR_OPEN         5
#define NR_CLOSE        6
#define NR_UNLINK       10
#define NR_EXECVE       11
#define NR_ACCESS       33
#define NR_SYNC         36
#define NR_MKDIR        39
#define NR_DUP2         63
#define NR_KILL         37
#define NR_MUNMAP       91
#define NR_WAIT4        114
#define WNOHANG         1
#define NR_FSYNC        118
#define NR_INIT_MODULE  128
#define NR_NANOSLEEP    162
#define NR_MMAP2             192
#define NR_GETDENTS64        217
#define NR_SCHED_SETAFFINITY 241

#define O_RDONLY        0
#define O_WRONLY        1
#define O_CREAT         0x0040
#define O_EXCL          0x0080
#define O_TRUNC         0x0200
#define O_APPEND        0x0400
#define O_NONBLOCK      0x0800
#define O_DIRECTORY     0x4000
#define O_NOFOLLOW      0x8000

struct timespec32 {
    int32_t tv_sec;
    int32_t tv_nsec;
};

static long sc0(long n) {
    register long r7 __asm__("r7") = n;
    register long r0 __asm__("r0") = 0;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r7) : "memory", "cc");
    return r0;
}

static long sc1(long n, long a) {
    register long r7 __asm__("r7") = n;
    register long r0 __asm__("r0") = a;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r7) : "memory", "cc");
    return r0;
}

static long sc2(long n, long a, long b) {
    register long r7 __asm__("r7") = n;
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r7), "r"(r1) : "memory", "cc");
    return r0;
}

static long sc3(long n, long a, long b, long c) {
    register long r7 __asm__("r7") = n;
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r7), "r"(r1), "r"(r2) : "memory", "cc");
    return r0;
}

static long sc4(long n, long a, long b, long c, long d) {
    register long r7 __asm__("r7") = n;
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    register long r3 __asm__("r3") = d;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r7), "r"(r1), "r"(r2), "r"(r3) : "memory", "cc");
    return r0;
}

static void *mmap_rw(uint32_t bytes) {
    register long r0 __asm__("r0") = 0;
    register long r1 __asm__("r1") = (long)bytes;
    register long r2 __asm__("r2") = 0x3;  /* PROT_READ | PROT_WRITE */
    register long r3 __asm__("r3") = 0x22; /* MAP_PRIVATE | MAP_ANONYMOUS */
    register long r4 __asm__("r4") = -1;
    register long r5 __asm__("r5") = 0;
    register long r7 __asm__("r7") = NR_MMAP2;
    __asm__ volatile("svc #0"
                     : "+r"(r0)
                     : "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r5), "r"(r7)
                     : "memory", "cc");
    if ((uint32_t)r0 >= 0xfffff001u) return 0;
    return (void *)(uintptr_t)r0;
}

static void pin_to_cpu0(void) {
    /* Pin bootd and its children to CPU 0 so hrtimer_nanosleep never runs on frozen CPU 2/3 */
    uint32_t mask[4];
    mask[0] = 1u;
    mask[1] = 0u;
    mask[2] = 0u;
    mask[3] = 0u;
    (void)sc3(NR_SCHED_SETAFFINITY, 0, (long)sizeof(mask), (long)mask);
}

static void sleep_sec(uint32_t sec) {
    struct timespec32 ts;
    ts.tv_sec = (int32_t)sec;
    ts.tv_nsec = 0;
    (void)sc2(NR_NANOSLEEP, (long)&ts, 0);
}

static int join_path(char *dst, int cap, const char *dir, const char *file) {
    int p = sd_append_str(dst, 0, cap, dir);
    if (file && file[0]) {
        p = sd_append_str(dst, p, cap, "/");
        p = sd_append_str(dst, p, cap, file);
    }
    return p;
}

static void log_write(int log_fd, const char *s) {
    if (log_fd < 0) return;
    int len = sd_str_len(s);
    if (len > 0) (void)sc3(NR_WRITE, log_fd, (long)s, (long)len);
}

static void log_u32(int log_fd, uint32_t v) {
    char buf[16];
    char rev[12];
    int r = 0, p = 0;
    do {
        uint32_t q = (uint32_t)(((uint64_t)v * 0xcccccccdULL) >> 35);
        rev[r++] = (char)('0' + (int)(v - q * 10u));
        v = q;
    } while (v);
    while (r > 0) buf[p++] = rev[--r];
    buf[p] = '\0';
    log_write(log_fd, buf);
}

static void log_line(int log_fd, const char *msg) {
    log_write(log_fd, msg);
    log_write(log_fd, "\n");
}

static int write_all_fd(int fd, const uint8_t *buf, uint32_t len) {
    uint32_t pos = 0u;
    while (pos < len) {
        long w = sc3(NR_WRITE, fd, (long)(buf + pos), (long)(len - pos));
        if (w == -4 || w == -11) continue;
        if (w <= 0) return -1;
        pos += (uint32_t)w;
    }
    return 0;
}

static int write_file_atomic_simple(const char *path, const uint8_t *buf, uint32_t len, int mode) {
    long fd = sc3(NR_OPEN, (long)path, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW, mode);
    if (fd < 0) return -1;
    int rc = write_all_fd((int)fd, buf, len);
    (void)sc1(NR_FSYNC, fd);
    (void)sc1(NR_CLOSE, fd);
    return rc;
}

static int read_small_file(const char *path, uint8_t *buf, uint32_t cap, int *out_len) {
    long fd = sc3(NR_OPEN, (long)path, O_RDONLY | O_NOFOLLOW, 0);
    if (fd < 0) return -1;
    uint32_t got = 0u;
    while (got < cap) {
        long r = sc3(NR_READ, fd, (long)(buf + got), (long)(cap - got));
        if (r == -4 || r == -11) continue;
        if (r < 0) {
            (void)sc1(NR_CLOSE, fd);
            return -1;
        }
        if (r == 0) break;
        got += (uint32_t)r;
    }
    (void)sc1(NR_CLOSE, fd);
    *out_len = (int)got;
    return 0;
}

/* Source of the staged loader trio:
 *   1) the SD card's /a7c_boot/ tree (hot-update channel), or
 *   2) the on-body /setting/a7c_boot/ copy the deployer installed.
 * The card wins when it carries a full payload, so a re-flashed card alone can
 * update the loader; otherwise the body copy keeps the boot shell self-contained. */
static int read_payload_file(int from_sd, struct a7c_sd_source *sd, const char *name,
                             uint8_t *buf, uint32_t cap, uint32_t *out_len) {
    if (from_sd) {
        return a7c_sd_read_subfile(sd, "a7c_boot", name, buf, cap, out_len);
    }
    char path[192];
    (void)join_path(path, (int)sizeof(path), A7C_BOOT_DIR, name);
    int n = 0;
    if (read_small_file(path, buf, cap, &n) != 0) return -1;
    *out_len = (uint32_t)n;
    return 0;
}

static int verify_version_txt(void) {
    char buf[32];
    int n = 0;
    if (read_small_file("/version.txt", (uint8_t *)buf, (uint32_t)sizeof(buf), &n) != 0) return 0;
    while (n > 0 && (buf[n - 1] == '\n' || buf[n - 1] == '\r' || buf[n - 1] == ' ' || buf[n - 1] == '\0')) {
        n--;
    }
    if ((uint32_t)n != A7C_FW_VERSION_LEN) return 0;
    return sd_eq_bytes(buf, A7C_FW_VERSION, A7C_FW_VERSION_LEN);
}

static int buf_contains_sub(const char *hay, int hay_len, const char *needle) {
    int nlen = sd_str_len(needle);
    if (nlen <= 0 || hay_len < nlen) return 0;
    for (int i = 0; i <= hay_len - nlen; i++) {
        if (sd_eq_bytes(hay + i, needle, (uint32_t)nlen)) return 1;
    }
    return 0;
}

static int is_digits(const char *s) {
    if (!s || !s[0]) return 0;
    for (int i = 0; s[i]; i++) {
        if (s[i] < '0' || s[i] > '9') return 0;
    }
    return 1;
}

static int find_im_pid(char *pid_out, int cap, char *scratch, int scratch_cap) {
    long dfd = sc3(NR_OPEN, (long)"/proc", O_RDONLY | O_DIRECTORY | O_NONBLOCK, 0);
    if (dfd < 0) return 0;
    uint8_t dent_buf[1024];
    int found = 0;
    for (;;) {
        long n = sc3(NR_GETDENTS64, dfd, (long)dent_buf, (long)sizeof(dent_buf));
        if (n <= 0) break;
        long pos = 0;
        while (pos + 19 < n) {
            uint16_t reclen = sd_le16(dent_buf + pos + 16);
            if (reclen < 20u || pos + (long)reclen > n) break;
            const char *pid = (const char *)(dent_buf + pos + 19);
            if (is_digits(pid)) {
                char cpath[64];
                int cp = sd_append_str(cpath, 0, (int)sizeof(cpath), "/proc/");
                cp = sd_append_str(cpath, cp, (int)sizeof(cpath), pid);
                (void)sd_append_str(cpath, cp, (int)sizeof(cpath), "/comm");
                char comm[32];
                int clen = 0;
                if (read_small_file(cpath, (uint8_t *)comm, (uint32_t)sizeof(comm) - 1u, &clen) == 0) {
                    while (clen > 0 && (comm[clen - 1] == '\n' || comm[clen - 1] == '\r')) clen--;
                    comm[clen] = '\0';
                    if (sd_strcmp(comm, "im.elf") == 0) {
                        if (found) {
                            (void)sc1(NR_CLOSE, dfd);
                            return 0; /* ambiguous */
                        }
                        sd_copy_cstr(pid_out, cap, pid);
                        found = 1;
                    }
                }
            }
            pos += (long)reclen;
        }
    }
    (void)sc1(NR_CLOSE, dfd);
    if (!found || !scratch || scratch_cap < 1024) return found;

    char mpath[64];
    int mp = sd_append_str(mpath, 0, (int)sizeof(mpath), "/proc/");
    mp = sd_append_str(mpath, mp, (int)sizeof(mpath), pid_out);
    (void)sd_append_str(mpath, mp, (int)sizeof(mpath), "/maps");
    int mlen = 0;
    if (read_small_file(mpath, (uint8_t *)scratch, (uint32_t)scratch_cap, &mlen) != 0) return 0;
    if (!buf_contains_sub(scratch, mlen, "/libtestcmd.so") ||
        !buf_contains_sub(scratch, mlen, "/viewUnified2.so")) {
        return 0;
    }
    return 1;
}

static int tmp_bt_is_tmpfs_mounted(void) {
    char mbuf[4096];
    int n = 0;
    if (read_small_file("/proc/self/mounts", (uint8_t *)mbuf, (uint32_t)sizeof(mbuf), &n) != 0) {
        return 0;
    }
    return buf_contains_sub(mbuf, n, " /tmp_bt tmpfs rw");
}

static int check_im_alive(const char *pid) {
    char cpath[64];
    char comm[32];
    int clen = 0;
    int cp = sd_append_str(cpath, 0, (int)sizeof(cpath), "/proc/");
    cp = sd_append_str(cpath, cp, (int)sizeof(cpath), pid);
    (void)sd_append_str(cpath, cp, (int)sizeof(cpath), "/comm");
    if (read_small_file(cpath, (uint8_t *)comm, (uint32_t)sizeof(comm) - 1u, &clen) != 0) return 0;
    while (clen > 0 && (comm[clen - 1] == '\n' || comm[clen - 1] == '\r')) clen--;
    comm[clen] = '\0';
    return sd_strcmp(comm, "im.elf") == 0;
}

static int proc_module_loaded(const char *mod_prefix, char *scratch, int scratch_cap) {
    int n = 0;
    if (read_small_file("/proc/modules", (uint8_t *)scratch, (uint32_t)scratch_cap, &n) != 0) return 0;
    return buf_contains_sub(scratch, n, mod_prefix);
}

static int validate_arm32_elf(const uint8_t *buf, uint32_t len, uint16_t expect_type) {
    if (len < 52u) return 0;
    if (buf[0] != 0x7fu || buf[1] != 'E' || buf[2] != 'L' || buf[3] != 'F') return 0;
    if (buf[4] != 1u || buf[5] != 1u || buf[6] != 1u) return 0;
    uint16_t e_type = sd_le16(buf + 16);
    uint16_t e_machine = sd_le16(buf + 18);
    if (e_machine != 40u) return 0;
    if (expect_type != 0u && e_type != expect_type) return 0;
    return 1;
}

static int validate_smod_v2(const uint8_t *buf, uint32_t len) {
    if (len < 64u || len > A7C_MAX_MOD_BYTES) return 0;
    if (sd_le32(buf + 0) != A7C_SMOD_MAGIC) return 0;
    if (sd_le32(buf + 4) != 2u) return 0; /* SMOD v2 */
    return 1;
}

static int write_boot_guard(const char *path, uint32_t strikes, uint32_t stage) {
    struct a7c_boot_guard g;
    g.magic = A7C_GUARD_MAGIC;
    g.strikes = strikes;
    g.stage = stage;
    g.crc32 = a7c_crc32(&g, 12u);
    int rc = write_file_atomic_simple(path, (const uint8_t *)&g, (uint32_t)sizeof(g), 0600);
    (void)sc0(NR_SYNC);
    return rc;
}

static int check_and_arm_boot_guard(const char *path, int log_fd) {
    struct a7c_boot_guard g;
    sd_zero(&g, sizeof(g));
    int n = 0;
    if (read_small_file(path, (uint8_t *)&g, (uint32_t)sizeof(g), &n) == 0) {
        if (n != (int)sizeof(g) || g.magic != A7C_GUARD_MAGIC || g.crc32 != a7c_crc32(&g, 12u)) {
            log_line(log_fd, "TRIPPED_GUARD_CORRUPT");
            return -1;
        }
        if (g.strikes >= A7C_GUARD_MAX_STRIKES) {
            log_line(log_fd, "TRIPPED_BOOT_GUARD");
            return -1;
        }
    } else {
        g.strikes = 0u;
    }

    if (write_boot_guard(path, g.strikes + 1u, A7C_GUARD_STAGE_INSTALLING) != 0) {
        log_line(log_fd, "GUARD_WRITE_FAIL");
        return -1;
    }
    log_write(log_fd, "GUARD_ARMED strike=");
    log_u32(log_fd, g.strikes + 1u);
    log_write(log_fd, "\n");
    return 0;
}

static uint32_t read_uptime_sec(void) {
    char ubuf[64];
    int n = 0;
    if (read_small_file("/proc/uptime", (uint8_t *)ubuf, (uint32_t)sizeof(ubuf) - 1u, &n) != 0) {
        return 0u;
    }
    ubuf[n] = '\0';
    uint32_t sec = 0u;
    for (int i = 0; i < n && ubuf[i] >= '0' && ubuf[i] <= '9'; i++) {
        sec = sec * 10u + (uint32_t)(ubuf[i] - '0');
    }
    return sec;
}

static int read_im_threads_and_dstate(const char *pid, int *threads_out, int *dstate_out) {
    *threads_out = 0;
    *dstate_out = 0;

    char spath[64];
    int sp = sd_append_str(spath, 0, (int)sizeof(spath), "/proc/");
    sp = sd_append_str(spath, sp, (int)sizeof(spath), pid);
    (void)sd_append_str(spath, sp, (int)sizeof(spath), "/status");

    char sbuf[2048];
    int slen = 0;
    if (read_small_file(spath, (uint8_t *)sbuf, (uint32_t)sizeof(sbuf) - 1u, &slen) != 0) return -1;
    sbuf[slen] = '\0';

    int threads = 0;
    for (int i = 0; i + 8 <= slen; i++) {
        if ((i == 0 || sbuf[i - 1] == '\n') && sd_eq_bytes(sbuf + i, "Threads:", 8u)) {
            int k = i + 8;
            while (k < slen && (sbuf[k] == ' ' || sbuf[k] == '\t')) k++;
            while (k < slen && sbuf[k] >= '0' && sbuf[k] <= '9') {
                threads = threads * 10 + (int)(sbuf[k] - '0');
                k++;
            }
            break;
        }
    }
    *threads_out = threads;

    char tdir[64];
    int tp = sd_append_str(tdir, 0, (int)sizeof(tdir), "/proc/");
    tp = sd_append_str(tdir, tp, (int)sizeof(tdir), pid);
    (void)sd_append_str(tdir, tp, (int)sizeof(tdir), "/task");

    long dfd = sc3(NR_OPEN, (long)tdir, O_RDONLY | O_DIRECTORY | O_NONBLOCK, 0);
    if (dfd < 0) return (threads > 0) ? 0 : -1;

    uint8_t dent_buf[1024];
    int dstate = 0;
    for (;;) {
        long n = sc3(NR_GETDENTS64, dfd, (long)dent_buf, (long)sizeof(dent_buf));
        if (n <= 0) break;
        long pos = 0;
        while (pos + 19 < n) {
            uint16_t reclen = sd_le16(dent_buf + pos + 16);
            if (reclen < 20u || pos + (long)reclen > n) break;
            const char *tid = (const char *)(dent_buf + pos + 19);
            if (is_digits(tid)) {
                char st_path[80];
                int p = sd_append_str(st_path, 0, (int)sizeof(st_path), tdir);
                p = sd_append_str(st_path, p, (int)sizeof(st_path), "/");
                p = sd_append_str(st_path, p, (int)sizeof(st_path), tid);
                (void)sd_append_str(st_path, p, (int)sizeof(st_path), "/stat");
                char st_buf[128];
                int st_len = 0;
                if (read_small_file(st_path, (uint8_t *)st_buf, (uint32_t)sizeof(st_buf) - 1u, &st_len) == 0) {
                    int rp = -1;
                    for (int k = st_len - 1; k >= 0; k--) {
                        if (st_buf[k] == ')') {
                            rp = k;
                            break;
                        }
                    }
                    if (rp >= 0 && rp + 2 < st_len && st_buf[rp + 2] == 'D') {
                        dstate++;
                    }
                }
            }
            pos += (long)reclen;
        }
    }
    (void)sc1(NR_CLOSE, dfd);
    *dstate_out = dstate;
    return 0;
}

static int wait_im_settled(const char *im_pid, int qemu_persist, int no_wait, int log_fd) {
    if (no_wait) return 1;
    int prev_threads = -1;
    int stable = 0;
    for (int t = 0; t < 180; t++) {
        uint32_t up = read_uptime_sec();
        int threads = 0, dstate = 0;
        if (qemu_persist && up < 120u) {
            stable = 0;
        } else if (read_im_threads_and_dstate(im_pid, &threads, &dstate) == 0 &&
                   threads >= 150 && dstate == 0 && threads == prev_threads) {
            stable++;
            if (stable >= 5) {
                log_write(log_fd, "IM_SETTLED threads=");
                log_u32(log_fd, (uint32_t)threads);
                log_write(log_fd, " uptime=");
                log_u32(log_fd, up);
                log_write(log_fd, "\n");
                if (!qemu_persist) sleep_sec(5u);
                return 1;
            }
        } else {
            stable = 0;
        }
        prev_threads = threads;
        sleep_sec(1u);
    }
    log_line(log_fd, "IM_NOT_SETTLED");
    return 0;
}

static int run_child_exec(const char *prog, const char *arg1, const char *arg2,
                          int log_fd, int no_wait) {
    long pid = sc0(NR_FORK);
    if (pid < 0) return -1;
    if (pid == 0) {
        if (log_fd >= 0) {
            (void)sc2(NR_DUP2, log_fd, 1);
            (void)sc2(NR_DUP2, log_fd, 2);
        }
        const char *argv[4];
        argv[0] = prog;
        argv[1] = arg1;
        argv[2] = arg2;
        argv[3] = 0;
        const char *envp[2];
        envp[0] = "PATH=/usr/bin:/bin:/sbin:/usr/sbin";
        envp[1] = 0;
        (void)sc3(NR_EXECVE, (long)prog, (long)argv, (long)envp);
        (void)sc1(NR_EXIT, 127);
    }
    long status = 0;
    if (no_wait) {
        while (sc4(NR_WAIT4, pid, (long)&status, 0, 0) == -4 /* -EINTR */) {}
        if ((status & 0x7fl) != 0) return -1;
        return (int)((status >> 8) & 0xffl);
    }
    for (int t = 0; t < 30; t++) {
        long w = sc4(NR_WAIT4, pid, (long)&status, WNOHANG, 0);
        if (w == pid) {
            if ((status & 0x7fl) != 0) return -1;
            return (int)((status >> 8) & 0xffl);
        }
        if (w < 0 && w != -4) return -1;
        sleep_sec(1u);
    }
    (void)sc2(NR_KILL, pid, 9 /* SIGKILL */);
    while (sc4(NR_WAIT4, pid, (long)&status, 0, 0) == -4) {}
    log_line(log_fd, "CHILD_TIMEOUT");
    return -1;
}

int bootd_main(int argc, char **argv) {
    pin_to_cpu0();
    const char *override_img = 0;
    const char *override_dir = 0;
    const char *guard_path = A7C_GUARD_PATH;
    const char *stage_dir = A7C_TMP_STAGE;
    const char *mods_dir = A7C_TMP_MODS;
    int no_wait = 0;

    for (int i = 1; i < argc; i++) {
        if (sd_strcmp(argv[i], "--no-wait") == 0) {
            no_wait = 1;
        } else if (sd_strcmp(argv[i], "--sd-img") == 0 && i + 1 < argc) {
            override_img = argv[++i];
        } else if (sd_strcmp(argv[i], "--sd-dir") == 0 && i + 1 < argc) {
            override_dir = argv[++i];
        } else if (sd_strcmp(argv[i], "--guard-path") == 0 && i + 1 < argc) {
            guard_path = argv[++i];
        } else if (sd_strcmp(argv[i], "--stage-dir") == 0 && i + 1 < argc) {
            stage_dir = argv[++i];
        } else if (sd_strcmp(argv[i], "--mods-dir") == 0 && i + 1 < argc) {
            mods_dir = argv[++i];
        }
    }

    if (!verify_version_txt()) return 0;
    if (sc2(NR_ACCESS, (long)A7C_LOCAL_OFF_TMP, 0) == 0 ||
        sc2(NR_ACCESS, (long)A7C_LOCAL_OFF_SET, 0) == 0) {
        return 0;
    }

    if (sd_str_len(stage_dir) >= 7 && sd_eq_bytes(stage_dir, "/tmp_bt", 7u)) {
        int mnt_tries = no_wait ? 1 : 150;
        int mnt_ok = 0;
        for (int t = 0; t < mnt_tries; t++) {
            if (tmp_bt_is_tmpfs_mounted()) {
                mnt_ok = 1;
                break;
            }
            if (t + 1 < mnt_tries) sleep_sec(1u);
        }
        if (!mnt_ok) return 0;
    }

    (void)sc2(NR_MKDIR, (long)"/tmp_bt", 0755);
    (void)sc2(NR_MKDIR, (long)stage_dir, 0755);

    char lock_path[192], log_path[192];
    (void)join_path(lock_path, (int)sizeof(lock_path), stage_dir, ".boot.lock");
    (void)join_path(log_path, (int)sizeof(log_path), stage_dir, "a7c_boot.log");

    long lock_fd = sc3(NR_OPEN, (long)lock_path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, 0600);
    if (lock_fd < 0) return 0; /* single-shot per cold boot */
    (void)sc1(NR_CLOSE, lock_fd);

    int log_fd = (int)sc3(NR_OPEN, (long)log_path, O_WRONLY | O_CREAT | O_TRUNC | O_NOFOLLOW, 0644);
    log_line(log_fd, "A7C_BOOTD_START");

    uint32_t arena_bytes = (uint32_t)sizeof(struct a7c_sd_source) + A7C_SCRATCH_CAP + 4096u;
    arena_bytes = (arena_bytes + 4095u) & ~4095u;
    uint8_t *arena = (uint8_t *)mmap_rw(arena_bytes);
    if (!arena) {
        log_line(log_fd, "NOMEM");
        if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
        return 1;
    }
    struct a7c_sd_source *sd = (struct a7c_sd_source *)arena;
    uint8_t *scratch = arena + ((sizeof(struct a7c_sd_source) + 63u) & ~63u);

    char im_pid[16];
    int im_ready = 0;
    int im_tries = no_wait ? 1 : 120;
    for (int t = 0; t < im_tries; t++) {
        if (find_im_pid(im_pid, (int)sizeof(im_pid), (char *)scratch, (int)A7C_SCRATCH_CAP)) {
            im_ready = 1;
            break;
        }
        if (t + 1 < im_tries) sleep_sec(1u);
    }
    if (!im_ready) {
        log_line(log_fd, "IM_NOT_READY");
        (void)sc2(NR_MUNMAP, (long)(uintptr_t)arena, (long)arena_bytes);
        if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
        return 0;
    }

    int qemu_persist = (sc2(NR_ACCESS, (long)A7C_QEMU_PERSIST_FLAG, 0) == 0);
    int allow_qemu = (sc2(NR_ACCESS, (long)A7C_QEMU_MARKER, 0) == 0) || qemu_persist;
    if (qemu_persist) {
        (void)sc2(NR_MKDIR, (long)A7C_TMP_STAGE, 0755);
        (void)write_file_atomic_simple(A7C_QEMU_MARKER, (const uint8_t *)"1", 1u, 0644);
    }
    int sd_ok = 0;
    int sd_tries = no_wait ? 1 : 15;
    for (int t = 0; t < sd_tries; t++) {
        if (a7c_sd_open(sd, override_img, override_dir, allow_qemu) == 0) {
            sd_ok = 1;
            break;
        }
        if (t + 1 < sd_tries) sleep_sec(1u);
    }
    if (!sd_ok) {
        /* No readable card: keep the body payload path so the Mods page still
         * appears; its modules simply stay "not installed" until a card that
         * carries /mods/ is inserted. */
        log_line(log_fd, "NO_SD_CARD");
    }

    if (a7c_sd_root_has_off_flag(sd)) {
        log_line(log_fd, "ABORT_SD_A7C_OFF");
        a7c_sd_close(sd);
        (void)sc2(NR_MUNMAP, (long)(uintptr_t)arena, (long)arena_bytes);
        if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
        return 0;
    }

    /* Probe the loader trio: SD card /a7c_boot/ first (hot-update channel),
     * otherwise the on-body /setting/a7c_boot/ copy the deployer installed. */
    uint32_t core_len = 0u, req_len = 0u, guard_len = 0u;
    int payload_from_sd = 0;
    if (a7c_sd_read_subfile(sd, "a7c_boot", "core.bin", scratch, A7C_MAX_CORE_BYTES, &core_len) == 0 &&
        core_len >= 4096u) {
        payload_from_sd = 1;
    } else {
        char body_core[192];
        int n = 0;
        (void)join_path(body_core, (int)sizeof(body_core), A7C_BOOT_DIR, "core.bin");
        if (read_small_file(body_core, scratch, A7C_MAX_CORE_BYTES, &n) != 0 || n < 4096) {
            log_line(log_fd, "NO_PAYLOAD");
            a7c_sd_close(sd);
            (void)sc2(NR_MUNMAP, (long)(uintptr_t)arena, (long)arena_bytes);
            if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
            return 0;
        }
        core_len = (uint32_t)n;
        payload_from_sd = 0;
    }
    log_line(log_fd, payload_from_sd ? "PAYLOAD_SD" : "PAYLOAD_BODY");
    (void)sc2(NR_MKDIR, (long)mods_dir, 0755);

    char core_dst[192], req_dst[192], guard_dst[192];
    (void)join_path(core_dst, (int)sizeof(core_dst), stage_dir, "core.bin");
    (void)join_path(req_dst, (int)sizeof(req_dst), stage_dir, "mlv2.req");
    (void)join_path(guard_dst, (int)sizeof(guard_dst), stage_dir, "mlv2_guard");

    uint32_t total_staged = 0u;
    if (write_file_atomic_simple(core_dst, scratch, core_len, 0644) != 0) {
        log_line(log_fd, "STAGE_CORE_FAIL");
        a7c_sd_close(sd);
        (void)sc2(NR_MUNMAP, (long)(uintptr_t)arena, (long)arena_bytes);
        if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
        return 1;
    }
    total_staged += core_len;

    if (read_payload_file(payload_from_sd, sd, "mlv2.req", scratch, A7C_MAX_REQ_BYTES, &req_len) != 0 ||
        req_len < 64u ||
        write_file_atomic_simple(req_dst, scratch, req_len, 0644) != 0) {
        log_line(log_fd, "NO_PAYLOAD");
        a7c_sd_close(sd);
        (void)sc2(NR_MUNMAP, (long)(uintptr_t)arena, (long)arena_bytes);
        if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
        return 0;
    }
    total_staged += req_len;

    if (read_payload_file(payload_from_sd, sd, "mlv2_guard", scratch, A7C_MAX_GUARD_BYTES, &guard_len) != 0 ||
        !validate_arm32_elf(scratch, guard_len, 0u)) {
        log_line(log_fd, "BAD_GUARD");
        a7c_sd_close(sd);
        (void)sc2(NR_MUNMAP, (long)(uintptr_t)arena, (long)arena_bytes);
        if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
        return 0;
    }

    if (!wait_im_settled(im_pid, qemu_persist, no_wait, log_fd)) {
        (void)sc1(NR_UNLINK, (long)core_dst);
        (void)sc1(NR_UNLINK, (long)req_dst);
        a7c_sd_close(sd);
        (void)sc2(NR_MUNMAP, (long)(uintptr_t)arena, (long)arena_bytes);
        if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
        return 0;
    }

    /* Check & arm boot.guard BEFORE init_module or ptrace install! */
    if (check_and_arm_boot_guard(guard_path, log_fd) != 0) {
        (void)sc1(NR_UNLINK, (long)core_dst);
        (void)sc1(NR_UNLINK, (long)req_dst);
        a7c_sd_close(sd);
        (void)sc2(NR_MUNMAP, (long)(uintptr_t)arena, (long)arena_bytes);
        if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
        return 0;
    }

    if (write_file_atomic_simple(guard_dst, scratch, guard_len, 0700) != 0) {
        log_line(log_fd, "STAGE_GUARD_FAIL");
        a7c_sd_close(sd);
        (void)sc2(NR_MUNMAP, (long)(uintptr_t)arena, (long)arena_bytes);
        if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
        return 1;
    }
    total_staged += guard_len;

    /* Optional ModsTabIcon.rle */
    uint32_t icon_len = 0u;
    if (a7c_sd_read_subfile(sd, "a7c_boot", "ModsTabIcon.rle", scratch, A7C_MAX_ICON_BYTES, &icon_len) == 0 &&
        icon_len > 0u && total_staged + icon_len <= A7C_MAX_TOTAL_STAGE) {
        char icon_dst[192];
        (void)join_path(icon_dst, (int)sizeof(icon_dst), mods_dir, "ModsTabIcon.rle");
        if (write_file_atomic_simple(icon_dst, scratch, icon_len, 0644) == 0) {
            total_staged += icon_len;
        }
    }

    /* Optional /a7c_boot/zvc_fl4.ko kernel module (in-memory init_module, never touching /tmp) */
    uint32_t kmod_len = 0u;
    if (a7c_sd_read_subfile(sd, "a7c_boot", "zvc_fl4.ko", scratch, A7C_MAX_KMOD_BYTES, &kmod_len) == 0 &&
        validate_arm32_elf(scratch, kmod_len, 1u /* ET_REL */)) {
        if (!proc_module_loaded("zvc_fl4 ", (char *)(scratch + A7C_MAX_KMOD_BYTES), 8192)) {
            long krc = sc3(NR_INIT_MODULE, (long)scratch, (long)kmod_len, (long)"");
            log_write(log_fd, "ZVC_INSMOD rc=");
            if (krc < 0) {
                log_write(log_fd, "-");
                log_u32(log_fd, (uint32_t)(-krc));
            } else {
                log_u32(log_fd, (uint32_t)krc);
            }
            log_write(log_fd, "\n");
        } else {
            log_line(log_fd, "ZVC_ALREADY_LOADED");
        }
    }

    /* Stage SD /mods/ files */
    char mod_names[A7C_MAX_MODS][64];
    uint32_t mod_sizes[A7C_MAX_MODS];
    int mod_n = a7c_sd_list_mods(sd, mod_names, mod_sizes);
    int mods_staged = 0;
    for (int i = 0; i < mod_n; i++) {
        uint32_t mlen = 0u;
        if (a7c_sd_read_subfile(sd, "mods", mod_names[i], scratch, A7C_MAX_MOD_BYTES, &mlen) != 0 ||
            !validate_smod_v2(scratch, mlen)) {
            log_write(log_fd, "SKIP_BAD_MOD ");
            log_line(log_fd, mod_names[i]);
            continue;
        }
        if (total_staged + mlen > A7C_MAX_TOTAL_STAGE) {
            log_write(log_fd, "SKIP_BUDGET ");
            log_line(log_fd, mod_names[i]);
            continue;
        }
        char m_dst[192];
        (void)join_path(m_dst, (int)sizeof(m_dst), mods_dir, mod_names[i]);
        if (write_file_atomic_simple(m_dst, scratch, mlen, 0644) == 0) {
            total_staged += mlen;
            mods_staged++;
            log_write(log_fd, "STAGED_MOD ");
            log_line(log_fd, mod_names[i]);
        }
    }

    a7c_sd_close(sd);
    (void)sc2(NR_MUNMAP, (long)(uintptr_t)arena, (long)arena_bytes);
    arena = 0;

    int chk_rc = run_child_exec(guard_dst, "check", req_dst, log_fd, no_wait);
    if (chk_rc != 0) {
        log_line(log_fd, "GUARD_CHECK_FAIL");
        (void)sc1(NR_UNLINK, (long)guard_dst);
        (void)sc1(NR_UNLINK, (long)req_dst);
        if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
        return 1;
    }

    char managed_dst[192];
    (void)join_path(managed_dst, (int)sizeof(managed_dst), stage_dir, "sd-managed");
    (void)write_file_atomic_simple(managed_dst, (const uint8_t *)"", 0u, 0644);

    int inst_rc = run_child_exec(guard_dst, "install", req_dst, log_fd, no_wait);
    (void)sc1(NR_UNLINK, (long)guard_dst);
    (void)sc1(NR_UNLINK, (long)req_dst);
    if (inst_rc != 0) {
        (void)sc1(NR_UNLINK, (long)managed_dst);
        log_line(log_fd, "GUARD_INSTALL_FAIL");
        if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
        return 1;
    }

    if (!no_wait) sleep_sec(3u);
    if (!check_im_alive(im_pid)) {
        log_line(log_fd, "IM_DIED_AFTER_INSTALL");
        if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
        return 1;
    }

    if (write_boot_guard(guard_path, 0u, A7C_GUARD_STAGE_OK) != 0) {
        log_line(log_fd, "GUARD_CLEAR_FAIL");
        if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
        return 1;
    }

    log_write(log_fd, "A7C_BOOT_OK mods=");
    log_u32(log_fd, (uint32_t)mods_staged);
    log_write(log_fd, " staged=");
    log_u32(log_fd, total_staged);
    log_write(log_fd, "\n");
    if (log_fd >= 0) (void)sc1(NR_CLOSE, log_fd);
    return 0;
}

__attribute__((naked)) void _start(void) {
    __asm__ volatile(
        "ldr r0, [sp]\n"
        "add r1, sp, #4\n"
        "bl bootd_main\n"
        "mov r7, #1\n"
        "svc #0\n");
}
