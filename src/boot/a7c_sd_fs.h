/* MIT License - See NOTICE in src/boot/
 * Read-only SD filesystem reader (mounted VFS + raw MBR/FAT32/64-bit exFAT)
 * for Sony ILCE-7C FW 2.00 Stage 2.3 boot daemon. Zero libc, zero SD writes.
 */
#ifndef A7C_SD_FS_H
#define A7C_SD_FS_H

#include "a7c_boot_proto.h"

#define SD_SECTOR       512u
#define SD_FAT32_EOC    0x0ffffff8u
#define SD_EXFAT_EOC    0xfffffff8u

#define SD_O_RDONLY     0
#define SD_O_NONBLOCK   0x0800
#define SD_O_DIRECTORY  0x4000
#define SD_O_NOFOLLOW   0x8000
#define SD_O_LARGEFILE  0x20000

#define SD_NR_READ      3
#define SD_NR_OPEN      5
#define SD_NR_CLOSE     6
#define SD_NR_LLSEEK    140
#define SD_NR_GETDENTS64 217

#define SD_KIND_NONE    0u
#define SD_KIND_VFS     1u
#define SD_KIND_FAT32   2u
#define SD_KIND_EXFAT   3u

struct a7c_sd_fs_info {
    uint8_t  is_exfat;
    uint8_t  pad[3];
    uint32_t part_lba;
    uint32_t total_sectors;
    uint32_t fat_lba;
    uint32_t fat_sectors;
    uint32_t data_lba;
    uint32_t spc;
    uint32_t max_cluster;
    uint32_t root_cluster;
};

struct a7c_sd_dir_ent {
    char     name[64];
    uint32_t cluster;
    uint32_t size;
    uint8_t  is_dir;
    uint8_t  no_fat_chain;
    uint8_t  pad[2];
};

struct a7c_sd_source {
    uint8_t  kind;
    uint8_t  pad[3];
    int      blk_fd;
    char     root_dir[128];
    struct a7c_sd_fs_info fs;
    uint8_t  sec_buf[SD_SECTOR];
    uint8_t  dent_buf[1024];
};

static long sd_sc1(long n, long a) {
    register long r0 __asm__("r0") = a;
    register long r7 __asm__("r7") = n;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r7) : "memory", "cc");
    return r0;
}

static long sd_sc3(long n, long a, long b, long c) {
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    register long r7 __asm__("r7") = n;
    __asm__ volatile("svc #0" : "+r"(r0) : "r"(r1), "r"(r2), "r"(r7) : "memory", "cc");
    return r0;
}

static long sd_sc5(long n, long a, long b, long c, long d, long e) {
    register long r0 __asm__("r0") = a;
    register long r1 __asm__("r1") = b;
    register long r2 __asm__("r2") = c;
    register long r3 __asm__("r3") = d;
    register long r4 __asm__("r4") = e;
    register long r7 __asm__("r7") = n;
    __asm__ volatile("svc #0"
                     : "+r"(r0)
                     : "r"(r1), "r"(r2), "r"(r3), "r"(r4), "r"(r7)
                     : "memory", "cc");
    return r0;
}

static void sd_zero(void *dst, uint32_t n) {
    uint8_t *p = (uint8_t *)dst;
    for (uint32_t i = 0u; i < n; i++) p[i] = 0u;
}

static int sd_str_len(const char *s) {
    int n = 0;
    while (s[n]) n++;
    return n;
}

static char sd_tolower(char c) {
    return (c >= 'A' && c <= 'Z') ? (char)(c + ('a' - 'A')) : c;
}

static int sd_streq_ci(const char *a, const char *b) {
    while (*a && *b) {
        if (sd_tolower(*a) != sd_tolower(*b)) return 0;
        a++;
        b++;
    }
    return *a == '\0' && *b == '\0';
}

static int sd_strcmp(const char *a, const char *b) {
    while (*a && *a == *b) {
        a++;
        b++;
    }
    return (int)(uint8_t)*a - (int)(uint8_t)*b;
}

static void sd_copy_cstr(char *dst, int cap, const char *src) {
    int i = 0;
    if (cap <= 0) return;
    while (src[i] && i < cap - 1) {
        dst[i] = src[i];
        i++;
    }
    dst[i] = '\0';
}

static int sd_append_str(char *dst, int pos, int cap, const char *s) {
    if (cap <= 0) return 0;
    int i = 0;
    while (s[i] && pos < cap - 1) dst[pos++] = s[i++];
    dst[pos] = '\0';
    return pos;
}

static int sd_ends_with_mod(const char *s) {
    int n = sd_str_len(s);
    if (n < 5) return 0;
    return sd_tolower(s[n - 4]) == '.' &&
           sd_tolower(s[n - 3]) == 'm' &&
           sd_tolower(s[n - 2]) == 'o' &&
           sd_tolower(s[n - 1]) == 'd';
}

static int sd_is_off_flag_name(const char *s) {
    return sd_streq_ci(s, "A7C_OFF") || sd_streq_ci(s, "A7C_OFF.TXT");
}

static uint16_t sd_le16(const uint8_t *p) {
    return (uint16_t)p[0] | ((uint16_t)p[1] << 8);
}

static uint32_t sd_le32(const uint8_t *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t sd_le64(const uint8_t *p) {
    return (uint64_t)sd_le32(p) | ((uint64_t)sd_le32(p + 4) << 32);
}

static int sd_eq_bytes(const void *a, const void *b, uint32_t n) {
    const uint8_t *pa = (const uint8_t *)a;
    const uint8_t *pb = (const uint8_t *)b;
    for (uint32_t i = 0u; i < n; i++) {
        if (pa[i] != pb[i]) return 0;
    }
    return 1;
}

static void sd_utf16_to_utf8(const uint16_t *in, int in_cap, char *out, int out_cap) {
    int o = 0;
    for (int i = 0; i < in_cap && in[i] != 0u; i++) {
        uint16_t ch = in[i];
        if (ch < 0x80u) {
            if (o + 1 >= out_cap) break;
            out[o++] = (char)ch;
        } else if (ch < 0x800u) {
            if (o + 2 >= out_cap) break;
            out[o++] = (char)(0xc0u | (ch >> 6));
            out[o++] = (char)(0x80u | (ch & 0x3fu));
        } else {
            if (o + 3 >= out_cap) break;
            out[o++] = (char)(0xe0u | (ch >> 12));
            out[o++] = (char)(0x80u | ((ch >> 6) & 0x3fu));
            out[o++] = (char)(0x80u | (ch & 0x3fu));
        }
    }
    out[o] = '\0';
}

static void sd_decode_short_name(const uint8_t *e, char *out) {
    int p = 0;
    int base_len = 8;
    while (base_len > 0 && e[base_len - 1] == ' ') base_len--;
    int ext_len = 3;
    while (ext_len > 0 && e[8 + ext_len - 1] == ' ') ext_len--;
    for (int i = 0; i < base_len; i++) {
        uint8_t c = e[i];
        if (i == 0 && c == 0x05u) c = 0xe5u;
        if (e[12] & 0x08u) c = (uint8_t)sd_tolower((char)c);
        out[p++] = (char)c;
    }
    if (ext_len > 0) {
        out[p++] = '.';
        for (int i = 0; i < ext_len; i++) {
            uint8_t c = e[8 + i];
            if (e[12] & 0x10u) c = (uint8_t)sd_tolower((char)c);
            out[p++] = (char)c;
        }
    }
    out[p] = '\0';
}

static int sd_read_sectors(int fd, uint8_t *buf, uint32_t part_lba, uint32_t lba,
                           uint32_t count, uint32_t total_secs) {
    if (total_secs && (lba >= total_secs || count > total_secs - lba)) return -1;
    uint64_t abs_lba = (uint64_t)part_lba + (uint64_t)lba;
    if (abs_lba > (0xffffffffffffffffULL / (uint64_t)SD_SECTOR)) return -1;
    uint64_t byte_off = abs_lba * (uint64_t)SD_SECTOR;
    uint64_t res = 0ULL;
    if (sd_sc5(SD_NR_LLSEEK, (long)fd, (long)(uint32_t)(byte_off >> 32),
               (long)(uint32_t)(byte_off & 0xffffffffu), (long)&res, 0) < 0) {
        return -1;
    }
    uint32_t want = count * SD_SECTOR;
    uint32_t got = 0u;
    while (got < want) {
        long r = sd_sc3(SD_NR_READ, (long)fd, (long)(buf + got), (long)(want - got));
        if (r == -4 || r == -11) continue; /* EINTR / EAGAIN */
        if (r <= 0) return -1;
        got += (uint32_t)r;
    }
    return 0;
}

static int sd_valid_cluster(const struct a7c_sd_fs_info *fs, uint32_t c) {
    return c >= 2u && c <= fs->max_cluster;
}

static uint32_t sd_cluster_lba(const struct a7c_sd_fs_info *fs, uint32_t c) {
    return fs->data_lba + (c - 2u) * fs->spc;
}

static int sd_next_cluster(struct a7c_sd_source *src, uint32_t *cluster) {
    uint32_t cur = *cluster;
    if (!sd_valid_cluster(&src->fs, cur)) return -1;
    uint32_t fat_sec = cur >> 7;
    uint32_t ent_off = (cur & 127u) * 4u;
    if (fat_sec >= src->fs.fat_sectors) return -1;
    if (sd_read_sectors(src->blk_fd, src->sec_buf, src->fs.part_lba,
                        src->fs.fat_lba + fat_sec, 1u, src->fs.total_sectors) != 0) {
        return -1;
    }
    uint32_t v = sd_le32(src->sec_buf + ent_off);
    *cluster = src->fs.is_exfat ? v : (v & 0x0fffffffu);
    return 0;
}

static int sd_try_parse_vbr(struct a7c_sd_fs_info *fs, const uint8_t *sec, uint32_t part_lba) {
    if (sd_le16(sec + 510) != 0xaa55u) return -1;

    if (sd_eq_bytes(sec + 3, "EXFAT   ", 8u)) {
        uint32_t bps_shift = sec[108], spc_shift = sec[109], nfats = sec[110];
        uint64_t vol_len = sd_le64(sec + 72);
        uint32_t fat_off = sd_le32(sec + 80), fat_len = sd_le32(sec + 84);
        uint32_t heap_off = sd_le32(sec + 88), clu_cnt = sd_le32(sec + 92), root_clu = sd_le32(sec + 96);
        if (bps_shift != 9u || spc_shift > 12u || (nfats != 1u && nfats != 2u)) return -1;
        if (fat_off < 24u || !fat_len || !clu_cnt || root_clu < 2u || root_clu > clu_cnt + 1u) return -1;
        uint64_t min_heap = (uint64_t)fat_off + (uint64_t)nfats * (uint64_t)fat_len;
        uint64_t end_lba = (uint64_t)heap_off + ((uint64_t)clu_cnt << spc_shift);
        if (heap_off < min_heap || end_lba > 0xffffffffULL || (vol_len && end_lba > vol_len)) return -1;
        fs->is_exfat = 1u;
        fs->part_lba = part_lba;
        fs->total_sectors = (vol_len && vol_len <= 0xffffffffULL) ? (uint32_t)vol_len : (uint32_t)end_lba;
        fs->fat_lba = fat_off;
        fs->fat_sectors = fat_len;
        fs->data_lba = heap_off;
        fs->spc = 1u << spc_shift;
        fs->max_cluster = clu_cnt + 1u;
        fs->root_cluster = root_clu;
        return 0;
    }

    uint32_t bps = sd_le16(sec + 11), spc = sec[13], rsvd = sd_le16(sec + 14);
    uint32_t nfats = sec[16], root_ent = sd_le16(sec + 17), tot16 = sd_le16(sec + 19);
    uint32_t fatsz16 = sd_le16(sec + 22), tot32 = sd_le32(sec + 32);
    uint32_t tot_sec = tot32 ? tot32 : tot16;
    uint32_t fatsz32 = sd_le32(sec + 36), root_clu = sd_le32(sec + 44);
    if (bps != SD_SECTOR || !spc || (spc & (spc - 1u)) || spc > 128u) return -1;
    if (!rsvd || (nfats != 1u && nfats != 2u) || root_ent != 0u || (tot16 && tot32) || fatsz16 != 0u) return -1;
    if (tot_sec < 2048u || !fatsz32 || root_clu < 2u) return -1;
    uint64_t data_lba = (uint64_t)rsvd + (uint64_t)nfats * (uint64_t)fatsz32;
    if (data_lba >= tot_sec) return -1;
    uint32_t data_secs = tot_sec - (uint32_t)data_lba;
    for (uint32_t s = spc; s > 1u; s >>= 1) data_secs >>= 1;
    if (data_secs < 1u || root_clu > data_secs + 1u) return -1;
    fs->is_exfat = 0u;
    fs->part_lba = part_lba;
    fs->total_sectors = tot_sec;
    fs->fat_lba = rsvd;
    fs->fat_sectors = fatsz32;
    fs->data_lba = (uint32_t)data_lba;
    fs->spc = spc;
    fs->max_cluster = data_secs + 1u;
    fs->root_cluster = root_clu;
    return 0;
}

static int sd_parse_block_fs(struct a7c_sd_source *src) {
    sd_zero(&src->fs, sizeof(src->fs));
    if (sd_read_sectors(src->blk_fd, src->sec_buf, 0u, 0u, 1u, 0u) != 0) return -1;
    if (sd_try_parse_vbr(&src->fs, src->sec_buf, 0u) == 0) return 0;
    if (sd_le16(src->sec_buf + 510) != 0xaa55u) return -1;

    uint32_t part_lbas[4];
    uint8_t part_types[4];
    for (int i = 0; i < 4; i++) {
        const uint8_t *pe = src->sec_buf + 446 + i * 16;
        part_types[i] = pe[4];
        part_lbas[i] = sd_le32(pe + 8);
    }
    for (int i = 0; i < 4; i++) {
        uint8_t pt = part_types[i];
        uint32_t lba = part_lbas[i];
        if (!lba) continue;
        if (pt != 0x07u && pt != 0x0bu && pt != 0x0cu && pt != 0x0eu) continue;
        if (sd_read_sectors(src->blk_fd, src->sec_buf, 0u, lba, 1u, 0u) != 0) continue;
        if (sd_try_parse_vbr(&src->fs, src->sec_buf, lba) == 0) return 0;
    }
    return -1;
}

typedef int (*sd_ent_cb)(const struct a7c_sd_dir_ent *ent, void *ctx);

static int sd_iter_fat32_dir(struct a7c_sd_source *src, uint32_t start_clu,
                             sd_ent_cb cb, void *ctx) {
    static const uint8_t lfn_off[13] = {1, 3, 5, 7, 9, 14, 16, 18, 20, 22, 24, 28, 30};
    uint16_t lfn16[65];
    char name_utf8[96];
    sd_zero(lfn16, sizeof(lfn16));
    uint32_t remaining = 0u, sequence = 0u;
    uint8_t checksum = 0u;
    uint32_t cluster = start_clu;
    uint32_t secs_seen = 0u;

    while (cluster < SD_FAT32_EOC && secs_seen < 256u) {
        if (!sd_valid_cluster(&src->fs, cluster)) return -1;
        uint32_t base_lba = sd_cluster_lba(&src->fs, cluster);
        for (uint32_t s = 0u; s < src->fs.spc && secs_seen < 256u; s++, secs_seen++) {
            if (sd_read_sectors(src->blk_fd, src->sec_buf, src->fs.part_lba,
                                base_lba + s, 1u, src->fs.total_sectors) != 0) {
                return -1;
            }
            for (uint32_t off = 0u; off < SD_SECTOR; off += 32u) {
                const uint8_t *e = src->sec_buf + off;
                if (e[0] == 0x00u) return 0;
                if (e[0] == 0xe5u) { sequence = 0u; continue; }
                if (e[11] == 0x0fu) {
                    uint32_t order = (uint32_t)(e[0] & 31u);
                    if (e[0] & 0x40u) {
                        sequence = remaining = (order <= 5u) ? order : 0u;
                        checksum = e[13];
                        sd_zero(lfn16, sizeof(lfn16));
                    }
                    if (!order || order != remaining || e[13] != checksum) {
                        sequence = 0u;
                        continue;
                    }
                    for (uint32_t i = 0u; i < 13u; i++) {
                        uint16_t ch = sd_le16(e + lfn_off[i]);
                        uint32_t idx = (order - 1u) * 13u + i;
                        if (idx < 64u) lfn16[idx] = (ch == 0xffffu) ? 0u : ch;
                    }
                    remaining--;
                    continue;
                }
                uint8_t actual = 0u;
                for (uint32_t i = 0u; i < 11u; i++) {
                    actual = (uint8_t)(((actual & 1u ? 128u : 0u) | (actual >> 1)) + e[i]);
                }
                if (sequence && !remaining && actual == checksum) {
                    sd_utf16_to_utf8(lfn16, 64, name_utf8, (int)sizeof(name_utf8));
                } else {
                    sd_decode_short_name(e, name_utf8);
                }
                sequence = 0u;
                if (e[11] & 0x08u) continue; /* volume label */

                struct a7c_sd_dir_ent ent;
                sd_zero(&ent, sizeof(ent));
                sd_copy_cstr(ent.name, (int)sizeof(ent.name), name_utf8);
                ent.cluster = ((uint32_t)sd_le16(e + 20) << 16) | sd_le16(e + 26);
                ent.size = sd_le32(e + 28);
                ent.is_dir = (e[11] & 0x10u) ? 1u : 0u;
                int stop = cb(&ent, ctx);
                if (stop) return stop;
            }
        }
        if (sd_next_cluster(src, &cluster) != 0) return -1;
    }
    return 0;
}

/* exFAT directory entries come in three kinds:
 *   0x85 File entry   : SecondaryCount, FileAttributes and - in the Microsoft
 *                        layout - FirstCluster (+0x08) and DataLength (+0x0c).
 *   0xC0 Stream entry : the size and the first cluster of the file.
 *   0xC1 Name entry   : up to 15 UTF-16 characters of the name.
 *
 * Three layouts are in the wild and all of them are accepted here:
 *   MS     : FirstCluster in the File entry, DataLength (64 bit) at +0x14 and
 *            the first cluster at +0x10 of the Stream entry.
 *   Sony   : the ILCE-7C firmware writes timestamps where the Microsoft
 *            layout has the cluster; the length sits at +0x08 and the first
 *            cluster at +0x14 of the Stream entry. (Measured on the card of
 *            an ILCE-7C body, 2026-12-15: name length at +0x03, length at
 *            +0x08, first cluster at +0x14, allocated size at +0x18.)
 *   deploy : the layout this project writes (tools/a7c_prepare_sd.py): the
 *            length at +0x10 and the first cluster at +0x14.
 * The Microsoft layout is the only one that repeats the cluster and the
 * length in the File entry, so it is used when the two entries agree.
 * Otherwise the Stream entry decides, and the name is read from the 0xC1
 * entries up to the first NUL, which needs no name length at all.
 */
#define SD_EXFAT_MAX_SIZE 0x40000000u   /* 1 GiB */

static int sd_exfat_clus_ok(const struct a7c_sd_fs_info *fs, uint32_t c) {
    return c >= 2u && c <= fs->max_cluster;
}

static int sd_exfat_emit(sd_ent_cb cb, void *ctx, const uint16_t *name16,
                          uint16_t attrs, uint32_t stream_clus, uint32_t stream_len,
                          uint8_t no_fat_chain) {
    char name_utf8[96];
    struct a7c_sd_dir_ent ent;
    sd_utf16_to_utf8(name16, 64, name_utf8, (int)sizeof(name_utf8));
    sd_zero(&ent, sizeof(ent));
    sd_copy_cstr(ent.name, (int)sizeof(ent.name), name_utf8);
    ent.cluster = stream_clus;
    ent.size = stream_len;
    ent.is_dir = (attrs & 0x10u) ? 1u : 0u;
    ent.no_fat_chain = no_fat_chain;
    return cb(&ent, ctx);
}

static int sd_iter_exfat_dir(struct a7c_sd_source *src, uint32_t start_clu,
                             sd_ent_cb cb, void *ctx) {
    uint16_t name16[65];
    uint32_t name_chars = 0u, name_entries = 0u, name_entries_want = 0u;
    uint16_t attrs = 0u;
    uint8_t have_file = 0u, have_stream = 0u, emitted = 0u, no_fat_chain = 0u;
    uint32_t file_clus = 0u, stream_clus = 0u, stream_len = 0u;
    uint64_t file_len = 0ULL;
    uint32_t cluster = start_clu;
    uint32_t secs_seen = 0u;

    while (cluster < SD_EXFAT_EOC && secs_seen < 256u) {
        if (!sd_valid_cluster(&src->fs, cluster)) return -1;
        uint32_t base_lba = sd_cluster_lba(&src->fs, cluster);
        for (uint32_t s = 0u; s < src->fs.spc && secs_seen < 256u; s++, secs_seen++) {
            if (sd_read_sectors(src->blk_fd, src->sec_buf, src->fs.part_lba,
                                base_lba + s, 1u, src->fs.total_sectors) != 0) {
                return -1;
            }
            for (uint32_t off = 0u; off < SD_SECTOR; off += 32u) {
                const uint8_t *e = src->sec_buf + off;
                uint8_t typ = e[0];
                if (typ == 0x00u) {
                    if (have_file && have_stream && !emitted)
                        return sd_exfat_emit(cb, ctx, name16, attrs, stream_clus,
                                             stream_len, no_fat_chain);
                    return 0;
                }
                if (typ == 0x85u) {
                    /* A new File entry closes the previous entry set. */
                    if (have_file && have_stream && !emitted) {
                        int stop = sd_exfat_emit(cb, ctx, name16, attrs, stream_clus,
                                                 stream_len, no_fat_chain);
                        if (stop) return stop;
                    }
                    uint8_t sec_cnt = e[1];
                    attrs = sd_le16(e + 4);
                    file_clus = sd_le32(e + 8);
                    file_len = sd_le64(e + 0x0c);
                    name_entries_want = (sec_cnt >= 2u && sec_cnt <= 18u)
                                            ? (uint32_t)(sec_cnt - 1u) : 0u;
                    name_chars = 0u;
                    name_entries = 0u;
                    stream_clus = 0u;
                    stream_len = 0u;
                    have_file = 1u;
                    have_stream = 0u;
                    emitted = 0u;
                    sd_zero(name16, sizeof(name16));
                    continue;
                }
                if (typ == 0xc0u) {
                    if (!have_file) continue;
                    uint32_t ms_clus = sd_le32(e + 0x10);
                    uint64_t ms_len = sd_le64(e + 0x14);
                    uint32_t alt_clus = sd_le32(e + 0x14);
                    uint32_t len8 = sd_le32(e + 8);
                    uint32_t len10 = sd_le32(e + 0x10);
                    uint32_t len18 = sd_le32(e + 0x18);
                    no_fat_chain = (e[1] & 0x02u) ? 1u : 0u;
                    if (sd_exfat_clus_ok(&src->fs, file_clus) && file_len &&
                        file_len <= (uint64_t)SD_EXFAT_MAX_SIZE &&
                        ms_clus == file_clus && ms_len == file_len) {
                        stream_clus = file_clus;              /* Microsoft layout */
                        stream_len = (uint32_t)file_len;
                    } else if (len8 && sd_exfat_clus_ok(&src->fs, alt_clus)) {
                        stream_clus = alt_clus;               /* Sony layout */
                        stream_len = len8;
                    } else if (sd_exfat_clus_ok(&src->fs, ms_clus) && ms_len &&
                               ms_len <= (uint64_t)SD_EXFAT_MAX_SIZE) {
                        stream_clus = ms_clus;                /* Microsoft layout */
                        stream_len = (uint32_t)ms_len;
                    } else if (len10 && sd_exfat_clus_ok(&src->fs, alt_clus)) {
                        stream_clus = alt_clus;               /* deploy layout */
                        stream_len = len10;
                    } else if (len18 && sd_exfat_clus_ok(&src->fs, alt_clus)) {
                        stream_clus = alt_clus;
                        stream_len = len18;
                    } else {
                        continue;
                    }
                    have_stream = 1u;
                    continue;
                }
                if (typ == 0xc1u) {
                    if (!have_file || !have_stream) continue;
                    for (uint32_t i = 0u; i < 15u && name_chars < 64u; i++) {
                        uint16_t ch = sd_le16(e + 2u + i * 2u);
                        if (ch == 0u) { name_chars = 64u; break; }
                        name16[name_chars++] = ch;
                    }
                    name_entries++;
                    if (name_entries >= name_entries_want) {
                        int stop = sd_exfat_emit(cb, ctx, name16, attrs, stream_clus,
                                                 stream_len, no_fat_chain);
                        emitted = 1u;
                        if (stop) return stop;
                    }
                    continue;
                }
                /* Any other entry type ends the current entry set. */
                if (have_file && have_stream && !emitted) {
                    int stop = sd_exfat_emit(cb, ctx, name16, attrs, stream_clus,
                                             stream_len, no_fat_chain);
                    emitted = 1u;
                    if (stop) return stop;
                }
            }
        }
        if (sd_next_cluster(src, &cluster) != 0) return -1;
    }
    if (have_file && have_stream && !emitted)
        return sd_exfat_emit(cb, ctx, name16, attrs, stream_clus, stream_len, no_fat_chain);
    return 0;
}

static int sd_iter_blk_dir(struct a7c_sd_source *src, uint32_t cluster,
                           sd_ent_cb cb, void *ctx) {
    if (src->kind == SD_KIND_EXFAT) return sd_iter_exfat_dir(src, cluster, cb, ctx);
    if (src->kind == SD_KIND_FAT32) return sd_iter_fat32_dir(src, cluster, cb, ctx);
    return -1;
}

struct sd_find_ctx {
    const char            *target;
    uint8_t                want_dir;
    uint8_t                found;
    uint8_t                pad[2];
    struct a7c_sd_dir_ent  out;
};

static void sd_copy_bytes(void *dst, const void *src, uint32_t n) {
    uint8_t *d = (uint8_t *)dst;
    const uint8_t *s = (const uint8_t *)src;
    for (uint32_t i = 0u; i < n; i++) d[i] = s[i];
}

static int sd_find_cb(const struct a7c_sd_dir_ent *ent, void *arg) {
    struct sd_find_ctx *fc = (struct sd_find_ctx *)arg;
    if (ent->is_dir == fc->want_dir && sd_streq_ci(ent->name, fc->target)) {
        sd_copy_bytes(&fc->out, ent, (uint32_t)sizeof(*ent));
        fc->found = 1u;
        return 1;
    }
    return 0;
}

static int sd_off_cb(const struct a7c_sd_dir_ent *ent, void *arg) {
    int *found = (int *)arg;
    if (!ent->is_dir && sd_is_off_flag_name(ent->name)) {
        *found = 1;
        return 1;
    }
    return 0;
}

struct sd_mod_list_ctx {
    char     (*names)[64];
    uint32_t *sizes;
    int       count;
};

static int sd_mod_collect_cb(const struct a7c_sd_dir_ent *ent, void *arg) {
    struct sd_mod_list_ctx *mc = (struct sd_mod_list_ctx *)arg;
    if (ent->is_dir) return 0;
    if (ent->name[0] == '.' || !sd_ends_with_mod(ent->name)) return 0;
    if (ent->size < 64u || ent->size > A7C_MAX_MOD_BYTES) return 0;
    if (mc->count >= A7C_MAX_MODS) return 1;
    sd_copy_cstr(mc->names[mc->count], 64, ent->name);
    mc->sizes[mc->count] = ent->size;
    mc->count++;
    return 0;
}

static int sd_read_blk_file(struct a7c_sd_source *src, const struct a7c_sd_dir_ent *ent,
                            uint8_t *out, uint32_t cap, uint32_t *out_len) {
    if (ent->size > cap) return -1;
    uint32_t cluster = ent->cluster;
    uint32_t done = 0u;
    uint32_t eoc = src->fs.is_exfat ? SD_EXFAT_EOC : SD_FAT32_EOC;
    if (ent->size == 0u) {
        *out_len = 0u;
        return 0;
    }
    while (done < ent->size && cluster < eoc) {
        if (!sd_valid_cluster(&src->fs, cluster)) return -1;
        uint32_t base_lba = sd_cluster_lba(&src->fs, cluster);
        for (uint32_t s = 0u; s < src->fs.spc && done < ent->size; s++) {
            if (sd_read_sectors(src->blk_fd, src->sec_buf, src->fs.part_lba,
                                base_lba + s, 1u, src->fs.total_sectors) != 0) {
                return -1;
            }
            uint32_t take = ent->size - done;
            if (take > SD_SECTOR) take = SD_SECTOR;
            for (uint32_t i = 0u; i < take; i++) out[done + i] = src->sec_buf[i];
            done += take;
        }
        if (done >= ent->size) break;
        if (ent->no_fat_chain) cluster++;
        else if (sd_next_cluster(src, &cluster) != 0) return -1;
    }
    if (done != ent->size) return -1;
    *out_len = ent->size;
    return 0;
}

static void sd_close_raw_if_open(struct a7c_sd_source *src) {
    if (src->blk_fd >= 0) {
        (void)sd_sc1(SD_NR_CLOSE, (long)src->blk_fd);
        src->blk_fd = -1;
    }
}

static int sd_try_open_vfs(struct a7c_sd_source *src, const char *dir_path) {
    long dfd = sd_sc3(SD_NR_OPEN, (long)dir_path,
                      SD_O_RDONLY | SD_O_DIRECTORY | SD_O_NONBLOCK | SD_O_NOFOLLOW, 0);
    if (dfd < 0) return -1;
    long n = sd_sc3(SD_NR_GETDENTS64, dfd, (long)src->dent_buf, (long)sizeof(src->dent_buf));
    (void)sd_sc1(SD_NR_CLOSE, dfd);
    if (n <= 0) return -1;
    /* Require directory to look non-empty (at least "."/".." or entries). */
    src->kind = SD_KIND_VFS;
    sd_copy_cstr(src->root_dir, (int)sizeof(src->root_dir), dir_path);
    return 0;
}

static int sd_vfs_has_any_real_entry(struct a7c_sd_source *src, const char *dir_path) {
    long dfd = sd_sc3(SD_NR_OPEN, (long)dir_path,
                      SD_O_RDONLY | SD_O_DIRECTORY | SD_O_NONBLOCK | SD_O_NOFOLLOW, 0);
    if (dfd < 0) return 0;
    int real_ent = 0;
    for (;;) {
        long n = sd_sc3(SD_NR_GETDENTS64, dfd, (long)src->dent_buf, (long)sizeof(src->dent_buf));
        if (n <= 0) break;
        long pos = 0;
        while (pos + 19 < n) {
            uint16_t reclen = sd_le16(src->dent_buf + pos + 16);
            if (reclen < 20u || pos + (long)reclen > n) break;
            const char *name = (const char *)(src->dent_buf + pos + 19);
            if (sd_strcmp(name, ".") != 0 && sd_strcmp(name, "..") != 0) {
                real_ent = 1;
                break;
            }
            pos += (long)reclen;
        }
        if (real_ent) break;
    }
    (void)sd_sc1(SD_NR_CLOSE, dfd);
    return real_ent;
}

static int a7c_sd_open(struct a7c_sd_source *src, const char *override_dev,
                       const char *override_dir, int allow_qemu_img) {
    static const char VFS_CANDS[3][16] = {
        "/mnt/mmca1",
        "/media/mmca1",
        "/mnt/sd"
    };
    static const char BLK_CANDS[4][20] = {
        "/dev/mmca1",
        "/dev/mmca",
        "/dev/mmcblk0p1",
        "/dev/mmcblk0"
    };

    sd_zero(src, sizeof(*src));
    src->blk_fd = -1;

    if (override_dir && override_dir[0]) {
        if (sd_try_open_vfs(src, override_dir) == 0) return 0;
        return -1;
    }

    if (override_dev && override_dev[0]) {
        long fd = sd_sc3(SD_NR_OPEN, (long)override_dev,
                         SD_O_RDONLY | SD_O_NONBLOCK | SD_O_NOFOLLOW | SD_O_LARGEFILE, 0);
        if (fd < 0) return -1;
        src->blk_fd = (int)fd;
        if (sd_parse_block_fs(src) == 0) {
            src->kind = src->fs.is_exfat ? SD_KIND_EXFAT : SD_KIND_FAT32;
            return 0;
        }
        sd_close_raw_if_open(src);
        return -1;
    }

    /* Check QEMU-only SD raw image first if QEMU marker is active. */
    if (allow_qemu_img) {
        long qfd = sd_sc3(SD_NR_OPEN, (long)A7C_QEMU_SD_IMG,
                          SD_O_RDONLY | SD_O_NONBLOCK | SD_O_NOFOLLOW | SD_O_LARGEFILE, 0);
        if (qfd >= 0) {
            src->blk_fd = (int)qfd;
            if (sd_parse_block_fs(src) == 0) {
                src->kind = src->fs.is_exfat ? SD_KIND_EXFAT : SD_KIND_FAT32;
                return 0;
            }
            sd_close_raw_if_open(src);
        }
    }

    /* Try mounted VFS directories ONLY when non-empty (camera often has empty mountpoints). */
    for (int i = 0; i < 3; i++) {
        if (sd_vfs_has_any_real_entry(src, VFS_CANDS[i])) {
            src->kind = SD_KIND_VFS;
            sd_copy_cstr(src->root_dir, (int)sizeof(src->root_dir), VFS_CANDS[i]);
            return 0;
        }
    }

    /* Fallback to read-only raw block devices. */
    for (int i = 0; i < 4; i++) {
        long fd = sd_sc3(SD_NR_OPEN, (long)BLK_CANDS[i],
                         SD_O_RDONLY | SD_O_NONBLOCK | SD_O_NOFOLLOW | SD_O_LARGEFILE, 0);
        if (fd < 0) continue;
        src->blk_fd = (int)fd;
        if (sd_parse_block_fs(src) == 0) {
            src->kind = src->fs.is_exfat ? SD_KIND_EXFAT : SD_KIND_FAT32;
            return 0;
        }
        sd_close_raw_if_open(src);
    }

    src->kind = SD_KIND_NONE;
    return -1;
}

static void a7c_sd_close(struct a7c_sd_source *src) {
    sd_close_raw_if_open(src);
    src->kind = SD_KIND_NONE;
}

static int a7c_sd_root_has_off_flag(struct a7c_sd_source *src) {
    if (src->kind == SD_KIND_VFS) {
        long dfd = sd_sc3(SD_NR_OPEN, (long)src->root_dir,
                          SD_O_RDONLY | SD_O_DIRECTORY | SD_O_NONBLOCK | SD_O_NOFOLLOW, 0);
        if (dfd < 0) return 0;
        int found = 0;
        for (;;) {
            long n = sd_sc3(SD_NR_GETDENTS64, dfd, (long)src->dent_buf, (long)sizeof(src->dent_buf));
            if (n <= 0) break;
            long pos = 0;
            while (pos + 19 < n) {
                uint16_t reclen = sd_le16(src->dent_buf + pos + 16);
                if (reclen < 20u || pos + (long)reclen > n) break;
                const char *name = (const char *)(src->dent_buf + pos + 19);
                if (sd_is_off_flag_name(name)) {
                    found = 1;
                    break;
                }
                pos += (long)reclen;
            }
            if (found) break;
        }
        (void)sd_sc1(SD_NR_CLOSE, dfd);
        return found;
    }

    int found = 0;
    (void)sd_iter_blk_dir(src, src->fs.root_cluster, sd_off_cb, &found);
    return found;
}

static int a7c_sd_read_subfile(struct a7c_sd_source *src, const char *subdir,
                               const char *filename, uint8_t *out, uint32_t cap,
                               uint32_t *out_len) {
    *out_len = 0u;
    if (src->kind == SD_KIND_VFS) {
        char path[256];
        int p = sd_append_str(path, 0, (int)sizeof(path), src->root_dir);
        p = sd_append_str(path, p, (int)sizeof(path), "/");
        p = sd_append_str(path, p, (int)sizeof(path), subdir);
        p = sd_append_str(path, p, (int)sizeof(path), "/");
        (void)sd_append_str(path, p, (int)sizeof(path), filename);

        long fd = sd_sc3(SD_NR_OPEN, (long)path, SD_O_RDONLY | SD_O_NOFOLLOW, 0);
        if (fd < 0) return -1;
        uint32_t got = 0u;
        while (got < cap) {
            long r = sd_sc3(SD_NR_READ, fd, (long)(out + got), (long)(cap - got));
            if (r == -4 || r == -11) continue;
            if (r < 0) {
                (void)sd_sc1(SD_NR_CLOSE, fd);
                return -1;
            }
            if (r == 0) break;
            got += (uint32_t)r;
        }
        if (got == cap) {
            uint8_t extra = 0u;
            long r = sd_sc3(SD_NR_READ, fd, (long)&extra, 1);
            if (r > 0) {
                (void)sd_sc1(SD_NR_CLOSE, fd);
                return -1; /* exceeds cap */
            }
        }
        (void)sd_sc1(SD_NR_CLOSE, fd);
        *out_len = got;
        return 0;
    }

    struct sd_find_ctx dctx;
    sd_zero(&dctx, sizeof(dctx));
    dctx.target = subdir;
    dctx.want_dir = 1u;
    if (sd_iter_blk_dir(src, src->fs.root_cluster, sd_find_cb, &dctx) < 0 || !dctx.found) {
        return -1;
    }

    struct sd_find_ctx fctx;
    sd_zero(&fctx, sizeof(fctx));
    fctx.target = filename;
    fctx.want_dir = 0u;
    if (sd_iter_blk_dir(src, dctx.out.cluster, sd_find_cb, &fctx) < 0 || !fctx.found) {
        return -1;
    }
    return sd_read_blk_file(src, &fctx.out, out, cap, out_len);
}

static void a7c_sd_sort_mods(char names[A7C_MAX_MODS][64], uint32_t sizes[A7C_MAX_MODS], int n) {
    for (int i = 1; i < n; i++) {
        char tmp_name[64];
        uint32_t tmp_sz = sizes[i];
        sd_copy_cstr(tmp_name, 64, names[i]);
        int k = i;
        while (k > 0 && sd_strcmp(names[k - 1], tmp_name) > 0) {
            sd_copy_cstr(names[k], 64, names[k - 1]);
            sizes[k] = sizes[k - 1];
            k--;
        }
        sd_copy_cstr(names[k], 64, tmp_name);
        sizes[k] = tmp_sz;
    }
}

static int a7c_sd_list_mods(struct a7c_sd_source *src, char names[A7C_MAX_MODS][64],
                            uint32_t sizes[A7C_MAX_MODS]) {
    int count = 0;
    if (src->kind == SD_KIND_VFS) {
        char dir_path[256];
        int p = sd_append_str(dir_path, 0, (int)sizeof(dir_path), src->root_dir);
        (void)sd_append_str(dir_path, p, (int)sizeof(dir_path), "/mods");
        long dfd = sd_sc3(SD_NR_OPEN, (long)dir_path,
                          SD_O_RDONLY | SD_O_DIRECTORY | SD_O_NONBLOCK | SD_O_NOFOLLOW, 0);
        if (dfd < 0) return 0;
        for (;;) {
            long n = sd_sc3(SD_NR_GETDENTS64, dfd, (long)src->dent_buf, (long)sizeof(src->dent_buf));
            if (n <= 0) break;
            long pos = 0;
            while (pos + 19 < n && count < A7C_MAX_MODS) {
                uint16_t reclen = sd_le16(src->dent_buf + pos + 16);
                if (reclen < 20u || pos + (long)reclen > n) break;
                const char *fn = (const char *)(src->dent_buf + pos + 19);
                if (fn[0] != '.' && sd_ends_with_mod(fn)) {
                    sd_copy_cstr(names[count], 64, fn);
                    sizes[count] = 0u;
                    count++;
                }
                pos += (long)reclen;
            }
        }
        (void)sd_sc1(SD_NR_CLOSE, dfd);
        a7c_sd_sort_mods(names, sizes, count);
        return count;
    }

    struct sd_find_ctx dctx;
    sd_zero(&dctx, sizeof(dctx));
    dctx.target = "mods";
    dctx.want_dir = 1u;
    if (sd_iter_blk_dir(src, src->fs.root_cluster, sd_find_cb, &dctx) < 0 || !dctx.found) {
        return 0;
    }
    struct sd_mod_list_ctx mc;
    mc.names = names;
    mc.sizes = sizes;
    mc.count = 0;
    (void)sd_iter_blk_dir(src, dctx.out.cluster, sd_mod_collect_cb, &mc);
    a7c_sd_sort_mods(names, sizes, mc.count);
    return mc.count;
}

#endif /* A7C_SD_FS_H */
