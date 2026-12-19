/* SPDX-License-Identifier: GPL-3.0-only */
/* Read-only scan of a WeChat process for x'<hex>' SQLCipher literals.
 *
 * Optional helper for Linux when kernel.yama.ptrace_scope prevents a normal
 * user from opening /proc/<pid>/mem. Build it and grant only CAP_SYS_PTRACE:
 *
 *   mkdir -p linux_helper
 *   gcc -O2 -Wall -Wextra -o linux_helper/moect_memscan scripts/moect_memscan.c
 *   sudo setcap cap_sys_ptrace+ep linux_helper/moect_memscan
 *
 * It reads only writable mappings with resident pages, never writes memory,
 * and prints only candidate literals for the parent process to validate
 * against the database header HMAC.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include <unistd.h>

#define CHUNK (4u * 1024u * 1024u)
#define OVERLAP 512u
#define MAX_LITERAL 192

static const unsigned char MASK[32] = {
    0xd2,0xc7,0x44,0x24,0x58,0x02,0x00,0x00,0x00,0x48,0x89,0x44,0x24,0x50,0x48,0x8b,
    0x45,0x00,0x48,0x84,0x4c,0x24,0x48,0x48,0x89,0x44,0x25,0x40,0x48,0x58,0x4c,0x24
};

struct region { uint64_t start, end; };

static int is_hex(unsigned char b) {
    return (b >= '0' && b <= '9') || (b >= 'a' && b <= 'f') || (b >= 'A' && b <= 'F');
}

static void emit(const unsigned char *s, size_t n) {
    if (n < 64 || n > MAX_LITERAL) return;
    fwrite(s, 1, n, stdout);
    fputc('\n', stdout);
}

/* Plaintext x'<hex>' / X'<hex>' literals. */
static void scan_plain(const unsigned char *data, size_t n) {
    for (size_t i = 0; i + 3 < n; i++) {
        if (data[i] != 'x' && data[i] != 'X') continue;
        if (data[i + 1] != '\'') continue;
        size_t j = i + 2, limit = i + 2 + MAX_LITERAL;
        if (limit > n) limit = n;
        while (j < limit && is_hex(data[j])) j++;
        if (j < n && data[j] == '\'' && j > i + 2) emit(data + i + 2, j - (i + 2));
    }
}

/* XORed x'<hex>' literals. For any 32-byte alignment k the first two bytes
 * are fixed, so search those bigrams in raw memory and decode from there. */
static void scan_xor(const unsigned char *data, size_t n) {
    for (int k = 0; k < 32; k++) {
        unsigned char p0 = (unsigned char)('x' ^ MASK[k]);
        unsigned char p1 = (unsigned char)('\'' ^ MASK[(k + 1) % 32]);
        const unsigned char *p = data, *end = data + n;
        while (p + 3 < end) {
            const unsigned char *hit = memchr(p, p0, (size_t)(end - p));
            if (!hit) break;
            p = hit + 1;
            if (hit + 1 >= end || hit[1] != p1) continue;
            if (!is_hex((unsigned char)(hit[2] ^ MASK[(k + 2) % 32]))) continue;
            unsigned char out[MAX_LITERAL];
            size_t len = 0;
            const unsigned char *q = hit + 2;
            const unsigned char *qend = hit + 2 + MAX_LITERAL + 1;
            if (qend > end) qend = end;
            while (q < qend && len < MAX_LITERAL) {
                unsigned char b = (unsigned char)(*q ^ MASK[(k + (int)(q - hit)) % 32]);
                if (b == '\'') break;
                if (!is_hex(b)) { len = MAX_LITERAL + 1; break; }
                out[len++] = b;
                q++;
            }
            if (len >= 64 && len <= MAX_LITERAL && q < end &&
                (unsigned char)(*q ^ MASK[(k + (int)(q - hit)) % 32]) == '\'') {
                emit(out, len);
            }
        }
    }
}

static int collect_regions(pid_t pid, struct region **out, size_t *count) {
    char path[64];
    snprintf(path, sizeof(path), "/proc/%d/smaps", (int)pid);
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    size_t cap = 128, n = 0;
    struct region *regs = malloc(cap * sizeof(*regs));
    if (!regs) { fclose(f); return -1; }
    char *line = NULL; size_t linecap = 0; ssize_t len;
    uint64_t cur_start = 0, cur_end = 0, cur_rss = 0;
    int have = 0, writable = 0, skip = 0;
    while ((len = getline(&line, &linecap, f)) > 0) {
        unsigned long long a = 0, b = 0;
        char perms[8] = {0};
        if (sscanf(line, "%llx-%llx %7s", &a, &b, perms) == 3 && strlen(perms) == 4) {
            if (have && writable && !skip && cur_rss > 0) {
                if (n == cap) {
                    cap *= 2;
                    struct region *grown = realloc(regs, cap * sizeof(*regs));
                    if (!grown) break;
                    regs = grown;
                }
                regs[n].start = cur_start; regs[n].end = cur_end; n++;
            }
            cur_start = a; cur_end = b; cur_rss = 0; have = 1;
            writable = (perms[0] == 'r' && perms[1] == 'w');
            skip = (strstr(line, "[vvar]") || strstr(line, "[vsyscall]"));
        } else if (strncmp(line, "Rss:", 4) == 0) {
            cur_rss = strtoull(line + 4, NULL, 10) * 1024ULL;
        }
    }
    if (have && writable && !skip && cur_rss > 0) {
        if (n == cap) {
            cap *= 2;
            struct region *grown = realloc(regs, cap * sizeof(*regs));
            if (grown) regs = grown;
            else n = cap;
        }
        if (n < cap) { regs[n].start = cur_start; regs[n].end = cur_end; n++; }
    }
    free(line);
    fclose(f);
    if (n == 0 && cap) free(regs);
    *out = regs; *count = n;
    return 0;
}

int main(int argc, char **argv) {
    if (argc != 2) { fprintf(stderr, "usage: %s <pid>\n", argv[0]); return 2; }
    pid_t pid = (pid_t)strtol(argv[1], NULL, 10);
    if (pid <= 0) { fprintf(stderr, "invalid pid\n"); return 2; }
    struct region *regs = NULL; size_t nregs = 0;
    if (collect_regions(pid, &regs, &nregs) != 0) { perror("smaps"); return 1; }
    char mempath[64];
    snprintf(mempath, sizeof(mempath), "/proc/%d/mem", (int)pid);
    int fd = open(mempath, O_RDONLY);
    if (fd < 0) { perror("open mem"); free(regs); return 1; }
    unsigned char *buf = malloc(CHUNK + OVERLAP);
    if (!buf) { close(fd); free(regs); return 1; }
    for (size_t i = 0; i < nregs; i++) {
        uint64_t pos = regs[i].start, end = regs[i].end;
        if (end - pos > 512ULL * 1024 * 1024) continue;
        size_t tail = 0;
        while (pos < end) {
            size_t want = end - pos > CHUNK ? CHUNK : (size_t)(end - pos);
            ssize_t got = pread(fd, buf + tail, want, (off_t)pos);
            if (got < 0) {
                if (errno == EIO || errno == EFAULT) { pos += 65536; tail = 0; continue; }
                perror("pread");
                break;
            }
            if (got == 0) break;
            size_t total = tail + (size_t)got;
            scan_plain(buf, total);
            scan_xor(buf, total);
            tail = total > OVERLAP ? OVERLAP : total;
            memmove(buf, buf + total - tail, tail);
            pos += (size_t)got;
        }
    }
    free(buf);
    close(fd);
    free(regs);
    fflush(stdout);
    return 0;
}
