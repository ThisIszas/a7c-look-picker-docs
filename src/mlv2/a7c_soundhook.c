/* a7c_soundhook -- Sony ILCE-7C (FW 2.00) custom shutter sound: live beep-table patch.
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
 *   the first line of beeplist.txt and keeps at SysSndData+9. The /usr tree is a read-only
 *   ext2 image, so a custom sound can only be reached by rewriting row_name to a relative
 *   path that escapes /usr (for example "../../../tmp/a7c.bin").
 *
 *   This tool finds the row in the live process and rewrites that name. It also overwrites
 *   the already-loaded PCM buffer when the sound was preloaded at init instead of being
 *   opened on demand, so both load paths are covered.
 *
 * Usage:
 *   a7c_soundhook scan  <beep_file_name> [orig_pcm_path]
 *   a7c_soundhook patch <beep_file_name> <new_rel_path> <new_pcm_file> [orig_pcm_path]
 *
 * Target: the single process whose comm is "im.elf". All writes happen with every im.elf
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
#define CHUNK      (64u * 1024u)
#define OVERLAP    256u
#define SIG_LEN    48u
#define NAME_FIELD_MAX 128u

static char proc_dir[32];
static char proc_path_buf[64];
static pid_t tids[MAX_TIDS];
static unsigned tid_count, attached;
static unsigned char owned[MAX_TIDS], stopped[MAX_TIDS];
static int mem_fd = -1;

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
    perms[4] = '\0';
    *lo = (uint32_t)v_lo;
    *hi = (uint32_t)v_hi;
    return 1;
}

static int collect_writable(void) {
    FILE *f = fopen(proc_path("maps"), "r");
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

static void hexdump(const char *tag, uint32_t addr, const unsigned char *p, size_t n) {
    printf("%s @%08x:", tag, addr);
    for (size_t i = 0; i < n; i++) {
        if (i && !(i % 16)) printf("\n    ");
        printf(" %02x", p[i]);
    }
    printf("\n");
}

int main(int argc, char **argv) {
    const char *mode, *beep_name;
    const char *new_rel = 0, *new_pcm = 0, *orig_pcm = 0;
    char orig_pcm_buf[160];
    int do_patch = 0;

    if (argc < 3) {
        fprintf(stderr, "usage: a7c_soundhook scan|patch <beep_file_name> [new_rel_path new_pcm_file] [orig_pcm_path]\n");
        return 2;
    }
    mode = argv[1];
    beep_name = argv[2];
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
        snprintf(orig_pcm_buf, sizeof(orig_pcm_buf), "/usr/share/avsystemsound/%s", beep_name);
        orig_pcm = orig_pcm_buf;
    }
    if (do_patch && strlen(new_rel) > strlen(beep_name)) {
        printf("ERROR new_rel_path too long (%u > %u)\n", (unsigned)strlen(new_rel), (unsigned)strlen(beep_name));
        return 3;
    }

    if (find_im()) return 4;
    /* Read-only: every write goes through ptrace POKEDATA, never through this fd. */
    mem_fd = open(proc_path("mem"), O_RDONLY);
    if (mem_fd < 0) { printf("ERROR open mem: %s\n", strerror(errno)); return 5; }
    if (collect_writable()) return 6;

    uint32_t name_hits[MAX_HITS];
    unsigned n_name = 0;
    find_all((const unsigned char *)beep_name, strlen(beep_name), name_hits, MAX_HITS, &n_name, 1);
    printf("NAME hits=%u target=%s\n", n_name, beep_name);
    for (unsigned i = 0; i < n_name && i < MAX_HITS; i++) {
        unsigned char ctx[64];
        if (!readmem(name_hits[i] > 32 ? name_hits[i] - 32 : 0, ctx, sizeof(ctx))) memset(ctx, 0, sizeof(ctx));
        hexdump("NAMECTX", name_hits[i] > 32 ? name_hits[i] - 32 : 0, ctx, sizeof(ctx));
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
        printf("RESULT mode=scan name_hits=%u pcm_hits=%u\n", n_name, n_pcm);
        return (n_name || n_pcm) ? 0 : 1;
    }

    unsigned char *fresh = 0;
    size_t fresh_len = 0;
    if (read_file(new_pcm, &fresh, &fresh_len)) {
        printf("ERROR cannot read new pcm %s\n", new_pcm);
        return 7;
    }
    if (have_orig && fresh_len > orig_len) {
        printf("ERROR new pcm longer than original (%u > %u)\n", (unsigned)fresh_len, (unsigned)orig_len);
        return 8;
    }

    if (freeze()) return 9;

    unsigned char saved_name[NAME_FIELD_MAX];
    int wrote_name = 0, wrote_pcm = 0;
    int result = 0;

    if (n_name) {
        uint32_t a = name_hits[0];
        size_t keep = strlen(beep_name) + 1;
        if (keep > sizeof(saved_name)) keep = sizeof(saved_name);
        if (readmem(a, saved_name, keep)) { result = -11; goto done; }
        unsigned char patch[NAME_FIELD_MAX];
        memset(patch, 0, sizeof(patch));
        size_t nl = strlen(new_rel);
        memcpy(patch, new_rel, nl);
        patch[nl] = 0;
        if (poke(a, patch, keep)) { result = -12; goto done; }
        unsigned char back[NAME_FIELD_MAX];
        if (readmem(a, back, keep) || memcmp(back, patch, keep)) { result = -13; goto done; }
        wrote_name = 1;
        printf("PATCHED name @%08x -> %s\n", a, new_rel);
    } else {
        printf("WARN no name row found\n");
    }

    if (have_orig && n_pcm) {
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
    } else {
        printf("WARN no loaded pcm buffer found\n");
    }

done:
    if (result && wrote_name) {
        uint32_t a = name_hits[0];
        poke(a, saved_name, strlen(beep_name) + 1);
        printf("ROLLED BACK name\n");
    }
    if (!result && !wrote_name) { result = -18; }
    resume();
    printf("RESULT mode=patch name_hits=%u pcm_hits=%u name_patched=%d pcm_patched=%d result=%d\n",
           n_name, n_pcm, wrote_name, wrote_pcm, result);
    free(orig);
    free(fresh);
    return result ? 1 : 0;
}
