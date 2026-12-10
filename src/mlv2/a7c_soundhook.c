/* a7c_soundhook -- Sony ILCE-7C (FW 2.00) custom beep sound: live beep-table patch.
 *
 * Route A of the custom beep sound work (docs/V5.0-立项调查.md, section 14):
 *
 *   The AVBBC sound system in libObj.so keeps a beep table inside im.elf's memory.
 *   Every row of that table carries the sound file name, and the path the sound system
 *   opens is built as
 *
 *       path = base_dir + row_name
 *
 *   where base_dir is the string "/usr/share/avsystemsound/" that the parser takes from
 *   the first line of beeplist.txt and keeps at SysSndData+9.  The /usr tree is a read-only
 *   ext2 image, so a custom sound can only be reached by rewriting row_name to a relative
 *   path that escapes /usr (for example "../../../tmp_bt/a7c.bin").
 *
 *   This tool finds the row in the live process and rewrites that name.  It also overwrites
 *   the already-loaded PCM buffer when the sound was preloaded at init instead of being
 *   opened on demand, so both load paths are covered.
 *
 * Usage:
 *   a7c_soundhook scan  <beep_name>[,<beep_name>...] [orig_pcm_path]
 *   a7c_soundhook patch <beep_name>[,<beep_name>...] <new_rel_path> <new_pcm_file> [orig_pcm_path]
 *
 * beep_name may list several rows (comma separated): the shutter sound comes in a whole
 * family (Sha, Sha2..4, Ka, 10FPS_Kasha..) and the camera picks one of them.
 *
 * Target: the single process whose comm is "im.elf".  All writes happen with every im.elf
 * thread stopped, are read back, and roll back on error.
 */
#define _DEFAULT_SOURCE
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ptrace.h>
#include <sys/wait.h>
#include <unistd.h>

#define MAX_TIDS   512
#define MAX_REGIONS 256
#define MAX_HITS   64
#define MAX_NAMES  16
#define CHUNK      (64u * 1024u)
#define OVERLAP    256u
#define SIG_LEN    48u
#define NAME_FIELD_MAX 128u
#define SWEEP_MAX_PER_PROC (48ull * 1024ull * 1024ull)
#define SWEEP_MAX_TOTAL   (400ull * 1024ull * 1024ull)
#define MARKER "../../../tmp_bt/"

static char proc_dir[32];
static char proc_path_buf[64];
static pid_t tids[MAX_TIDS];
static unsigned tid_count, attached;
static unsigned char owned[MAX_TIDS], stopped[MAX_TIDS];
static int mem_fd = -1;
static pid_t target_pid;

struct region { uint32_t lo, hi; };
static struct region wr[MAX_REGIONS];
static unsigned wr_count;

static const char *proc_path(const char *leaf) {
    snprintf(proc_path_buf, sizeof(proc_path_buf), "%s/%s", proc_dir, leaf);
    return proc_path_buf;
}

/* ---- thread freeze (same protocol as the v1/v2 guard) ---- */

static int enumerate(pid_t *out, unsigned *count) {
    DIR *dir = opendir(proc_path("task"));
    struct dirent *e;
    unsigned n = 0;
    if (!dir) return -90;
    while ((e = readdir(dir))) {
        char *end;
        long id = strtol(e->d_name, &end, 10);
        if (!*e->d_name || *end || id <= 0) continue;
        if (n >= MAX_TIDS) { closedir(dir); return -91; }
        out[n++] = (pid_t)id;
    }
    closedir(dir);
    *count = n;
    return 0;
}

static int resume(void) {
    int result = 0;
    unsigned resumed = 0;
    for (unsigned i = attached; i; i--) {
        unsigned n = i - 1;
        int st;
        if (!owned[n]) continue;
        if (!stopped[n]) {
            pid_t got = waitpid(tids[n], &st, __WALL | WNOHANG);
            if (got == tids[n] && WIFSTOPPED(st)) stopped[n] = 1;
            else if (got == tids[n] && (WIFEXITED(st) || WIFSIGNALED(st))) { owned[n] = 0; continue; }
            else { result = -92; continue; }
        }
        if (ptrace(PTRACE_DETACH, tids[n], 0, 0)) result = -92;
        else { owned[n] = 0; stopped[n] = 0; resumed++; }
    }
    printf("RESUME count=%u result=%d\n", resumed, result);
    return result;
}

static int freeze(void) {
    memset(owned, 0, sizeof(owned));
    memset(stopped, 0, sizeof(stopped));
    tid_count = attached = 0;
    int err = enumerate(tids, &tid_count);
    if (err) return err;
    for (unsigned i = 0; i < tid_count; i++) {
        if (ptrace(PTRACE_ATTACH, tids[i], 0, 0)) { resume(); return -93; }
        owned[i] = 1;
        attached++;
        int st;
        if (waitpid(tids[i], &st, __WALL) != tids[i] || !WIFSTOPPED(st)) { resume(); return -94; }
        stopped[i] = 1;
    }
    pid_t after[MAX_TIDS];
    unsigned after_count = 0;
    err = enumerate(after, &after_count);
    if (err || after_count != tid_count) { resume(); return err ? err : -95; }
    for (unsigned i = 0; i < tid_count; i++) if (after[i] != tids[i]) { resume(); return -95; }
    printf("FREEZE threads=%u\n", tid_count);
    return 0;
}

/* ---- memory access ---- */

static int readmem(uint32_t a, void *out, size_t n) {
    return pread(mem_fd, out, n, (off_t)a) != (ssize_t)n;
}

static int poke(uint32_t a, const void *data, size_t n) {
    for (size_t off = 0; off < n; off += 4) {
        unsigned long w = 0;
        size_t chunk = (n - off < 4) ? (n - off) : 4;
        memcpy(&w, (const unsigned char *)data + off, chunk);
        if (ptrace(PTRACE_POKEDATA, tids[0], (void *)(uintptr_t)(a + off), (void *)w)) return -1;
    }
    return 0;
}

/* ---- target discovery ---- */

static int find_im(void) {
    DIR *d = opendir("/proc");
    struct dirent *e;
    int found = 0;
    if (!d) return -1;
    while ((e = readdir(d))) {
        char *end, path[64], comm[32] = {0};
        long id = strtol(e->d_name, &end, 10);
        if (!*e->d_name || *end || id <= 0) continue;
        snprintf(path, sizeof(path), "/proc/%ld/comm", id);
        FILE *f = fopen(path, "r");
        if (!f) continue;
        if (fgets(comm, sizeof(comm), f) && !strcmp(comm, "im.elf\n")) {
            found++;
            target_pid = (pid_t)id;
            snprintf(proc_dir, sizeof(proc_dir), "/proc/%ld", id);
        }
        fclose(f);
    }
    closedir(d);
    if (found != 1) { printf("ERROR im.elf processes=%d\n", found); return -1; }
    printf("TARGET %s\n", proc_dir);
    return 0;
}

/* Parse "<lo>-<hi> <perms> <off> ..." without sscanf. */
static int parse_maps_line(const char *line, uint32_t *lo, uint32_t *hi, char perms[5]) {
    char *p = NULL, *q = NULL;
    unsigned long v_lo = strtoul(line, &p, 16);
    if (p == line || *p != '-') return 0;
    unsigned long v_hi = strtoul(p + 1, &q, 16);
    if (q == p + 1 || *q != ' ') return 0;
    while (*q == ' ') q++;
    int k = 0;
    while (k < 4 && q[k] && q[k] != ' ') { perms[k] = q[k]; k++; }
    if (k < 4) return 0;
    perms[4] = 0;
    *lo = (uint32_t)v_lo;
    *hi = (uint32_t)v_hi;
    return 1;
}

static int collect_writable_pid(pid_t pid) {
    char path[64];
    snprintf(path, sizeof(path), "/proc/%ld/maps", (long)pid);
    FILE *f = fopen(path, "r");
    char line[512], perms[5];
    uint32_t lo, hi;
    wr_count = 0;
    if (!f) return -1;
    while (fgets(line, sizeof(line), f)) {
        if (!parse_maps_line(line, &lo, &hi, perms)) continue;
        if (perms[1] != 'w') continue;
        if (hi <= lo) continue;
        if (wr_count >= MAX_REGIONS) break;
        wr[wr_count].lo = lo;
        wr[wr_count].hi = hi;
        wr_count++;
    }
    fclose(f);
    printf("REGIONS writable=%u\n", wr_count);
    return 0;
}

static int collect_writable(void) { return collect_writable_pid(target_pid); }

static int open_mem_pid(pid_t pid) {
    char path[64];
    if (mem_fd >= 0) { close(mem_fd); mem_fd = -1; }
    snprintf(path, sizeof(path), "/proc/%ld/mem", (long)pid);
    mem_fd = open(path, O_RDONLY);
    return mem_fd < 0 ? -1 : 0;
}

/* ---- scanning ---- */

static int find_all(const unsigned char *needle, size_t nlen, uint32_t *hits, unsigned max_hits,
                    unsigned *nhits, int need_nul) {
    static unsigned char buf[CHUNK + OVERLAP];
    unsigned found = 0;
    *nhits = 0;
    for (unsigned r = 0; r < wr_count; r++) {
        uint32_t lo = wr[r].lo, hi = wr[r].hi;
        size_t carry = 0;
        uint32_t pos = lo;
        while (pos < hi) {
            size_t want = CHUNK;
            if ((uint64_t)pos + want > hi) want = hi - pos;
            if (want == 0) break;
            ssize_t got = pread(mem_fd, buf + carry, want, (off_t)pos);
            if (got <= 0) break;
            size_t have = carry + (size_t)got;
            if (have >= nlen) {
                for (size_t i = 0; i + nlen <= have; i++) {
                    if (memcmp(buf + i, needle, nlen)) continue;
                    uint32_t addr = pos - (uint32_t)carry + (uint32_t)i;
                    if (need_nul) {
                        if (i + nlen >= have) continue;
                        if (buf[i + nlen]) continue;
                    }
                    if (found < max_hits) hits[found] = addr;
                    found++;
                    if (found >= max_hits) { *nhits = found; return 0; }
                    (*nhits)++;
                }
            }
            carry = (have < OVERLAP) ? have : OVERLAP;
            memmove(buf, buf + have - carry, carry);
            pos += (uint32_t)got;
        }
    }
    return 0;
}

/* ---- file helpers ---- */

static int read_file(const char *path, unsigned char **out, size_t *len) {
    FILE *f = fopen(path, "rb");
    long n;
    unsigned char *b;
    if (!f) return -1;
    if (fseek(f, 0, SEEK_END)) { fclose(f); return -1; }
    n = ftell(f);
    if (n <= 0 || n > (1 << 20)) { fclose(f); return -1; }
    rewind(f);
    b = (unsigned char *)malloc((size_t)n);
    if (!b) { fclose(f); return -1; }
    if (fread(b, 1, (size_t)n, f) != (size_t)n) { free(b); fclose(f); return -1; }
    fclose(f);
    *out = b;
    *len = (size_t)n;
    return 0;
}

/* Print the stock sound directory so we know every candidate file. */
static void list_dir(const char *path) {
    DIR *d = opendir(path);
    struct dirent *e;
    if (!d) { printf("LIST %s unavailable\n", path); return; }
    printf("LIST %s\n", path);
    while ((e = readdir(d))) {
        if (e->d_name[0] == '.') continue;
        char full[320];
        snprintf(full, sizeof(full), "%s/%s", path, e->d_name);
        unsigned long sz = 0;
        FILE *sf = fopen(full, "rb");
        if (sf) {
            if (!fseek(sf, 0, SEEK_END)) sz = (unsigned long)ftell(sf);
            fclose(sf);
        }
        printf("FILE %-44s %lu\n", e->d_name, sz);
    }
    closedir(d);
}

/* Which other process still holds the string?  The sound receiver may keep its own copy. */
static void sweep_all(const unsigned char *needle, size_t nlen) {
    DIR *d = opendir("/proc");
    struct dirent *e;
    pid_t self = getpid();
    unsigned procs = 0, with_hits = 0;
    unsigned long long swept = 0;
    char mline[512];
    if (!d) return;
    printf("SWEEP needle=[%.*s]\n", (int)(nlen > 40 ? 40 : nlen), (const char *)needle);
    while ((e = readdir(d))) {
        char *end;
        long id = strtol(e->d_name, &end, 10);
        if (!*e->d_name || *end || id <= 0 || (pid_t)id == self) continue;
        char cpath[64], mpath[64];
        snprintf(cpath, sizeof(cpath), "/proc/%ld/comm", id);
        snprintf(mpath, sizeof(mpath), "/proc/%ld/maps", id);
        FILE *cf = fopen(cpath, "r");
        char comm[32] = {0};
        if (cf) { if (!fgets(comm, sizeof(comm), cf)) comm[0] = 0; fclose(cf); }
        FILE *mf = fopen(mpath, "r");
        if (!mf) continue;
        unsigned maps = 0;
        while (fgets(mline, sizeof(mline), mf)) maps++;
        fclose(mf);
        /* Kernel threads have one mapping; real userspace processes have libraries. */
        if (maps < 5) continue;
        if (collect_writable_pid((pid_t)id)) continue;
        if (!wr_count) continue;
        {
            unsigned long long wb = 0;
            for (unsigned k = 0; k < wr_count; k++) wb += (unsigned long long)(wr[k].hi - wr[k].lo);
            if (wb > SWEEP_MAX_PER_PROC) { wr_count = 0; continue; }
            swept += wb;
            if (swept > SWEEP_MAX_TOTAL) { closedir(d); printf("SWEEPTRUNC swept=%llu\n", swept); return; }
        }
        if (open_mem_pid((pid_t)id)) continue;
        uint32_t hits[MAX_HITS];
        unsigned n = 0;
        find_all(needle, nlen, hits, MAX_HITS, &n, 1);
        procs++;
        if (n) {
            with_hits++;
            printf("SWEEPHIT pid=%ld comm=%s hits=%u", id, comm, n);
            for (unsigned i = 0; i < n && i < 8; i++) printf(" %08x", hits[i]);
            printf("\n");
        }
    }
    closedir(d);
    printf("SWEEPDONE procs=%u with_hits=%u\n", procs, with_hits);
}

static unsigned split_names(const char *spec, char out[][64]) {
    unsigned n = 0;
    const char *p = spec;
    while (*p && n < MAX_NAMES) {
        const char *c = p;
        while (*c && *c != ',') c++;
        size_t len = (size_t)(c - p);
        if (len >= 64) len = 63;
        memcpy(out[n], p, len);
        out[n][len] = 0;
        if (len) n++;
        p = *c ? c + 1 : c;
    }
    return n;
}

/* One memory pass for every needle at once: the writable set of im.elf is huge,
 * and scanning it once per beep name is what made the patch time out. */
struct needle {
    const unsigned char *p;
    size_t n;
    int need_nul;
    uint32_t hits[MAX_HITS];
    unsigned nhits;
};

static int find_multi(struct needle *nd, unsigned nnd) {
    static unsigned char buf[CHUNK + OVERLAP];
    unsigned char used[256];
    memset(used, 0, sizeof(used));
    for (unsigned k = 0; k < nnd; k++) used[nd[k].p[0]] = 1;
    for (unsigned r = 0; r < wr_count; r++) {
        uint32_t lo = wr[r].lo, hi = wr[r].hi;
        size_t carry = 0;
        uint32_t pos = lo;
        while (pos < hi) {
            size_t want = CHUNK;
            if ((uint64_t)pos + want > hi) want = hi - pos;
            if (want == 0) break;
            ssize_t got = pread(mem_fd, buf + carry, want, (off_t)pos);
            if (got <= 0) break;
            size_t have = carry + (size_t)got;
            for (size_t i = 0; i < have; i++) {
                unsigned char c = buf[i];
                if (!used[c]) continue;
                for (unsigned k = 0; k < nnd; k++) {
                    if (nd[k].p[0] != c) continue;
                    if (nd[k].nhits >= MAX_HITS) continue;
                    if (i + nd[k].n > have) continue;
                    if (memcmp(buf + i, nd[k].p, nd[k].n)) continue;
                    if (nd[k].need_nul) {
                        if (i + nd[k].n >= have) continue;
                        if (buf[i + nd[k].n]) continue;
                    }
                    nd[k].hits[nd[k].nhits++] = pos - (uint32_t)carry + (uint32_t)i;
                }
            }
            carry = (have < OVERLAP) ? have : OVERLAP;
            memmove(buf, buf + have - carry, carry);
            pos += (uint32_t)got;
        }
    }
    return 0;
}

/* The beep ID sits 8 bytes before the file name: the row is 160 bytes and the
 * name lives at row+0x94, the ID at row+0x8c. */
static uint32_t row_id(uint32_t name_addr) {
    unsigned char b[4];
    if (name_addr < 8) return 0;
    if (readmem(name_addr - 8, b, 4)) return 0;
    return (uint32_t)b[0] | ((uint32_t)b[1] << 8) | ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 24);
}

int main(int argc, char **argv) {
    const char *mode, *beep_spec;
    const char *new_rel = 0, *new_pcm = 0, *orig_pcm = 0;
    char orig_pcm_buf[192];
    char names[MAX_NAMES][64];
    unsigned n_names;
    int do_patch = 0;

    if (argc < 3) {
        fprintf(stderr, "usage: a7c_soundhook scan|patch <beep_name[,beep_name...]> [new_rel_path new_pcm_file] [orig_pcm_path]\n");
        return 2;
    }
    mode = argv[1];
    beep_spec = argv[2];
    n_names = split_names(beep_spec, names);
    if (!n_names) { fprintf(stderr, "no beep name\n"); return 2; }
    if (!strcmp(mode, "patch")) {
        if (argc < 5) { fprintf(stderr, "patch needs <new_rel_path> <new_pcm_file>\n"); return 2; }
        do_patch = 1;
        new_rel = argv[3];
        new_pcm = argv[4];
        orig_pcm = (argc >= 6) ? argv[5] : 0;
    } else if (!strcmp(mode, "scan")) {
        orig_pcm = (argc >= 4) ? argv[3] : 0;
    } else {
        fprintf(stderr, "unknown mode %s\n", mode);
        return 2;
    }
    if (!orig_pcm) {
        snprintf(orig_pcm_buf, sizeof(orig_pcm_buf), "/usr/share/avsystemsound/%s", names[0]);
        orig_pcm = orig_pcm_buf;
    }

    if (find_im()) return 4;
    /* Read-only: every write goes through ptrace POKEDATA, never through this fd. */
    if (open_mem_pid(target_pid)) { printf("ERROR open mem: %s\n", strerror(errno)); return 5; }
    if (collect_writable()) return 6;

    static struct needle nd[MAX_NAMES + 2];
    unsigned n_nd = 0;
    for (unsigned i = 0; i < n_names; i++) {
        nd[n_nd].p = (const unsigned char *)names[i];
        nd[n_nd].n = strlen(names[i]);
        nd[n_nd].need_nul = 1;
        nd[n_nd].nhits = 0;
        n_nd++;
    }
    nd[n_nd].p = (const unsigned char *)MARKER;
    nd[n_nd].n = strlen(MARKER);
    nd[n_nd].need_nul = 0;
    nd[n_nd].nhits = 0;
    unsigned marker_id = n_nd;
    n_nd++;
    find_multi(nd, n_nd);

    unsigned n_total = 0;
    for (unsigned i = 0; i < n_names; i++) {
        printf("NAME %s hits=%u\n", names[i], nd[i].nhits);
        n_total += nd[i].nhits;
        for (unsigned h = 0; h < nd[i].nhits && h < MAX_HITS; h++) {
            unsigned char s[160];
            memset(s, 0, sizeof(s));
            if (readmem(nd[i].hits[h], s, sizeof(s))) memset(s, 0, sizeof(s));
            printf("ROWID  @%08x id=0x%04x\n", nd[i].hits[h], row_id(nd[i].hits[h]));
            printf("NAMELIVE @%08x = [%s]\n", nd[i].hits[h], (const char *)s);
        }
    }
    printf("MARKER hits=%u\n", nd[marker_id].nhits);
    for (unsigned h = 0; h < nd[marker_id].nhits && h < MAX_HITS; h++) {
        unsigned char s[160];
        memset(s, 0, sizeof(s));
        if (readmem(nd[marker_id].hits[h], s, sizeof(s))) memset(s, 0, sizeof(s));
        printf("ROWID  @%08x id=0x%04x\n", nd[marker_id].hits[h], row_id(nd[marker_id].hits[h]));
        printf("MARKLIVE @%08x = [%s]\n", nd[marker_id].hits[h], (const char *)s);
    }

    unsigned char *orig = 0;
    size_t orig_len = 0;
    int have_orig = (read_file(orig_pcm, &orig, &orig_len) == 0);
    if (!have_orig) printf("PCM original not readable: %s\n", orig_pcm);
    else printf("PCM original=%s len=%u\n", orig_pcm, (unsigned)orig_len);

    uint32_t pcm_hits[MAX_HITS];
    unsigned n_pcm = 0;
    if (have_orig && orig_len >= SIG_LEN) {
        find_all(orig, SIG_LEN, pcm_hits, MAX_HITS, &n_pcm, 0);
        printf("PCMHIT hits=%u siglen=%u\n", n_pcm, (unsigned)SIG_LEN);
        for (unsigned i = 0; i < n_pcm && i < MAX_HITS; i++)
            printf("PCM @%08x\n", pcm_hits[i]);
    }

    if (!do_patch) {
        list_dir("/usr/share/avsystemsound");
        sweep_all((const unsigned char *)names[0], strlen(names[0]));
        printf("RESULT mode=scan name_hits=%u pcm_hits=%u\n", n_total, n_pcm);
        return (n_total || n_pcm) ? 0 : 1;
    }

    unsigned char *fresh = 0;
    size_t fresh_len = 0;
    if (read_file(new_pcm, &fresh, &fresh_len)) {
        printf("ERROR cannot read new pcm %s\n", new_pcm);
        return 7;
    }
    if (have_orig && fresh_len > orig_len)
        printf("WARN new pcm longer than original (%u > %u); the loaded-buffer patch needs <= that\n",
               (unsigned)fresh_len, (unsigned)orig_len);
    if (strlen(new_rel) > NAME_FIELD_MAX - 1) {
        printf("ERROR new_rel_path too long\n");
        return 3;
    }

    if (freeze()) return 9;

    unsigned char saved[NAME_FIELD_MAX];
    uint32_t saved_addr = 0;
    int wrote_name = 0, wrote_pcm = 0, already = 0, missed = 0;
    unsigned used_marker = 0;
    int result = 0;

    for (unsigned i = 0; i < n_names && !result; i++) {
        uint32_t a = 0;
        if (nd[i].nhits) {
            a = nd[i].hits[0];
        } else if (nd[marker_id].nhits > used_marker) {
            /* An earlier run already rewrote this row: take the next marker hit. */
            a = nd[marker_id].hits[used_marker];
            used_marker++;
            already++;
            printf("REPATCH %s @%08x\n", names[i], a);
        } else {
            missed++;
            printf("MISS %s\n", names[i]);
            continue;
        }
        size_t keep = strlen(names[i]) + 1;
        if (keep > NAME_FIELD_MAX) keep = NAME_FIELD_MAX;
        if (strlen(new_rel) + 1 > keep) {
            missed++;
            printf("SKIP %s field=%u too small for %u bytes\n", names[i],
                   (unsigned)keep, (unsigned)(strlen(new_rel) + 1));
            continue;
        }
        if (readmem(a, saved, keep)) { result = -11; goto done; }
        saved_addr = a;
        unsigned char patch[NAME_FIELD_MAX];
        memset(patch, 0, sizeof(patch));
        size_t nl = strlen(new_rel);
        memcpy(patch, new_rel, nl);
        patch[nl] = 0;
        if (poke(a, patch, keep)) { result = -12; goto done; }
        unsigned char back[NAME_FIELD_MAX];
        if (readmem(a, back, keep) || memcmp(back, patch, keep)) { result = -13; goto done; }
        wrote_name++;
        printf("PATCHED %s @%08x -> %s\n", names[i], a, new_rel);
    }

    /* Every other marker hit is a row rewritten by an earlier run with an older path:
     * rewrite them all so the table points at the current file. */
    for (unsigned h = used_marker; h < nd[marker_id].nhits && h < MAX_HITS; h++) {
        uint32_t a = nd[marker_id].hits[h];
        unsigned char patch[NAME_FIELD_MAX];
        memset(patch, 0, sizeof(patch));
        size_t nl = strlen(new_rel);
        memcpy(patch, new_rel, nl);
        patch[nl] = 0;
        if (poke(a, patch, nl + 1)) { result = -18; goto done; }
        unsigned char back[NAME_FIELD_MAX];
        if (readmem(a, back, nl + 1) || memcmp(back, patch, nl + 1)) { result = -19; goto done; }
        already++;
        printf("REWRITE @%08x -> %s\n", a, new_rel);
    }

    if (have_orig && n_pcm && fresh_len <= orig_len) {
        uint32_t a = pcm_hits[0];
        unsigned char *mix = (unsigned char *)calloc(1, orig_len);
        if (!mix) { result = -14; goto done; }
        memcpy(mix, fresh, fresh_len);
        if (poke(a, mix, orig_len)) { free(mix); result = -15; goto done; }
        unsigned char *back = (unsigned char *)malloc(orig_len);
        int bad = 0;
        if (!back) { free(mix); result = -16; goto done; }
        if (readmem(a, back, orig_len)) bad = 1;
        else if (memcmp(back, mix, orig_len)) bad = 1;
        free(back);
        free(mix);
        if (bad) { result = -17; goto done; }
        wrote_pcm = 1;
        printf("PATCHED pcm @%08x len=%u\n", a, (unsigned)orig_len);
    }

done:
    if (result && wrote_name) {
        poke(saved_addr, saved, NAME_FIELD_MAX);
        printf("ROLLED BACK name\n");
    }
    resume();
    printf("RESULT mode=patch name_hits=%u pcm_hits=%u name_patched=%d already=%d missed=%d pcm_patched=%d result=%d\n",
           n_total, n_pcm, wrote_name, already, missed, wrote_pcm, result);
    free(orig);
    free(fresh);
    return result ? 1 : 0;
}
