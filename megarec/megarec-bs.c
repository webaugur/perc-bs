/*
 * megarec-bs: Linux port of the parts of LSI "MegaRAID HWR Controller
 * Recovery" megarec.exe 01.02-008 (DOS, Watcom LE) that were verified from
 * its disassembly, for the SAS2208 (PCI device 0x005b, megarec type 3) on a
 * Dell PERC H710 Adapter (subsystem 1028:1f35) only.
 *
 * Ported (addresses are megarec.exe code addresses, see megarec/PORTING.md):
 *   identify    0x13af2 -> 0x13709(dl=1): flash BAR, enable, window, CFI query 0x12e0b
 *   prepare     0x16573 only (the cleanflash step before identify). No window, CFI, erase, or program.
 *   cleanflash  0x173c4 with no image: prepare 0x16573, identify, erase 0x13b34/0x10e11
 *               (AMD command set 0x0002 only)
 *   dump        NOT a megarec operation: read the whole chip through the same
 *               window mechanism (0x1023e) so there is a backup before erase.
 *
 *   cleanflash <image>: then image walk 0x1234f, component program 0x11f05 ->
 *               0x11bda -> 0x112a6 (AMD word program) and byte verify.
 *
 * Not ported: m0flash (per-component erase), Intel command set erase/program,
 * FlashId fallback 0x12a31, secondary iMR 0x13cb1, SPD, SBR (use lsirec-bs), recover.
 *
 * Copyright (c) 2026 David L Norris. BSD-2-Clause (see ../LICENSE).
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#define FLASH_WINDOW_IOP   0xfe000000u  /* [0x32cec] */
#define REG_WIN_HI         0x1034       /* written 0 for type 3 (0x60 for type 4) */
#define REG_WIN_BASE       0x1030
#define REG_FLASH_ENABLE   0x1038       /* bit0, 0x1068a "Enabling BAR 2" */
#define REG_OIM            0x34         /* probed by 0x141c3 to pick i2o/fusion */
#define FL_WIDTH           2            /* [0x3242f] = 2 for types 1,3,4 */
#define TIMEOUT_MS         20000        /* 0x4e20 */

static int trace;
static int mode_override;              /* 1 = -i2o, 2 = -fusion (0x32948) */
static int mode_cached;                /* 0x32949 */
static int aligned_reads = 1;          /* [0x32432] initial 1, cleared after CFI if cmdset 2 */
static uint32_t win_size;              /* [0x32cf0] = flash BAR size */

static void die(const char *fmt, ...)
{
    va_list ap;
    va_start(ap, fmt);
    fprintf(stderr, "megarec-bs: ");
    vfprintf(stderr, fmt, ap);
    fprintf(stderr, "\n");
    va_end(ap);
    exit(1);
}

static uint64_t now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (uint64_t)ts.tv_sec * 1000 + ts.tv_nsec / 1000000;
}

/* ------------------------------------------------------------ backends */
#ifdef MEGAREC_SIM
#include "sim.h"
#else
static volatile uint8_t *regs;   /* resource1 (cfg 0x14), megarec dev+0x18 */
static size_t regs_len;
static volatile uint8_t *flash;  /* resource3 (cfg 0x1C), megarec [0x32cf8] */

typedef struct __attribute__((packed)) { uint16_t v; } u16p;
typedef struct __attribute__((packed)) { uint32_t v; } u32p;

static uint32_t hw_reg_rd(uint32_t off) { return *(volatile uint32_t *)(regs + off); }
static void hw_reg_wr(uint32_t off, uint32_t v) { *(volatile uint32_t *)(regs + off) = v; }
static uint32_t hw_fl_rd(int w, uint32_t local)
{
    volatile uint8_t *p = flash + local;
    if (w == 1) return *p;
    if (w == 2) return ((volatile u16p *)p)->v;
    return ((volatile u32p *)p)->v;
}
static void hw_fl_wr(int w, uint32_t local, uint32_t v)
{
    volatile uint8_t *p = flash + local;
    if (w == 1) *p = (uint8_t)v;
    else if (w == 2) ((volatile u16p *)p)->v = (uint16_t)v;   /* one 16-bit store, may be unaligned (0x55) */
    else ((volatile u32p *)p)->v = v;
}
static void hw_msleep(unsigned ms) { usleep(ms * 1000u); }
#define B_REG_RD hw_reg_rd
#define B_REG_WR hw_reg_wr
#define B_FL_RD  hw_fl_rd
#define B_FL_WR  hw_fl_wr
#define B_SLEEP  hw_msleep
#endif

static uint32_t reg_rd(uint32_t off)
{
    uint32_t v = B_REG_RD(off);
    if (trace) fprintf(stderr, "REG R32 0x%04x -> 0x%08x\n", off, v);
    return v;
}
static void reg_wr(uint32_t off, uint32_t v)
{
    if (trace) fprintf(stderr, "REG W32 0x%04x 0x%08x\n", off, v);
    B_REG_WR(off, v);
}
static void msleep(unsigned ms) { B_SLEEP(ms); }

/* 0x1023e, cfg-0x1C-allocated branch, type != 1, != 4 */
static uint32_t translate(uint32_t off)
{
    uint32_t win = FLASH_WINDOW_IOP;
    while (off >= win_size) { win += win_size; off -= win_size; }
    reg_wr(REG_WIN_HI, 0);
    reg_wr(REG_WIN_BASE, win);
    int tries = 0;
    while (reg_rd(REG_WIN_BASE) != win) {
        if (++tries > 1000)   /* megarec loops forever; we stop */
            die("flash window register 0x1030 never latched 0x%08x", win);
        reg_wr(REG_WIN_HI, 0);
        reg_wr(REG_WIN_BASE, win);
        msleep(10);
    }
    return off;
}

/* 0x10469 */
static void fl_wr(int w, uint32_t off, uint32_t v)
{
    uint32_t local = translate(off);
    if (trace) fprintf(stderr, "FL W%d 0x%06x 0x%04x\n", w, off, v);
    B_FL_WR(w, local, v);
}

/* 0x104ce */
static uint32_t fl_rd(int w, uint32_t off)
{
    uint32_t v;
    if (!aligned_reads) {
        uint32_t local = translate(off);
        v = B_FL_RD(w, local);
    } else {
        uint32_t sh = (off & 3) * 8;
        uint32_t local = translate(off & ~3u);
        v = B_FL_RD(4, local) >> sh;
        if (w == 1) v &= 0xff;
        else if (w == 2) v &= 0xffff;
    }
    if (trace > 1) fprintf(stderr, "FL R%d 0x%06x -> 0x%x\n", w, off, v);
    return v;
}

static void cmd(uint32_t off, uint32_t v) { fl_wr(FL_WIDTH, off, v); }

/* --------------------------------------------------------- message unit */
/* 0x141c3 */
static int mu_mode(void)
{
    if (mode_override) return mode_override;
    if (mode_cached) return mode_cached;
    uint32_t save = reg_rd(REG_OIM);
    reg_wr(REG_OIM, 0xffffffff);
    uint32_t v = reg_rd(REG_OIM);
    mode_cached = (v & 0xf0000000) ? 2 : 1;
    reg_wr(REG_OIM, save);
    return mode_cached;
}

/* 0x181f6: diagnostic unlock. 0 = unlocked. */
static int diag_unlock(void)
{
    static const uint32_t key[5] = { 4, 0xb, 2, 7, 0xd };
    int m = mu_mode();
    if (m == 2) {
        if (reg_rd(0x08) & 0x80) return 0;
        for (int i = 0; i < 5; i++) reg_wr(0x04, key[i]);
        if (reg_rd(0x08) & 0x80) { printf(" Chip is in FUSION mode\n "); return 0; }
    } else if (m != 1) {
        return -1;
    }
    if (reg_rd(0xf8) & 0x80) return 0;
    for (int i = 0; i < 5; i++) reg_wr(0xfc, key[i]);
    return (reg_rd(0xf8) & 0x80) ? 0 : -1;
}

/* 0x14a02 */
static void diag_rw_enable(void)
{
    if (diag_unlock()) die("Not able to unlock the Diagnostic registers");
    uint32_t d = mu_mode() == 2 ? 0x08 : 0xf8;
    reg_wr(d, reg_rd(d) | 0x10);
}

/* 0x14a93 / 0x14b20: IOP address space through the diag RW window */
static uint32_t iop_rd(uint32_t hi, uint32_t lo)
{
    diag_rw_enable();
    if (mu_mode() == 2) { reg_wr(0x14, lo); reg_wr(0x18, hi); return reg_rd(0x10); }
    reg_wr(0x28, lo); reg_wr(0x2c, hi); return reg_rd(0x24);
}
static void iop_wr(uint32_t hi, uint32_t lo, uint32_t v)
{
    diag_rw_enable();
    if (mu_mode() == 2) { reg_wr(0x14, lo); reg_wr(0x18, hi); reg_wr(0x10, v); return; }
    reg_wr(0x28, lo); reg_wr(0x2c, hi); reg_wr(0x24, v);
}

/* 0x16573 for type 3. Returns 1 on success (megarec convention). */
static uint32_t prepare(void)
{
    int m = mu_mode();
    uint32_t diag = m == 1 ? 0xf8 : 0x08;
    printf("Message unit: %s%s\n", m == 2 ? "FUSION" : "I2O", mode_override ? " (forced)" : "");
    uint32_t v = reg_rd(diag);
    if (v & 0x40) {
        printf("Flash Signature Error. Trying to clear it.....\n");
        diag_unlock();
        v = reg_rd(diag);
        printf("Step1: Host diag reg reads %x\n", v);
        reg_wr(diag, v | 0x400);
        v = reg_rd(diag);
        printf("Step 2: Host diag reg reads %x\n", v);
        if (v & 0x40) { printf("Clearing flash sig error failed\n"); return 0x200; }
        msleep(3000);
    }
    v = iop_rd(0, 0xc20c2200);
    printf("IOP R32 0xc20c2200 -> 0x%08x\n", v);
    if (v == 0xffffffff) die("Please do a Power Cycle and try the command again.");
    iop_wr(0, 0xc20c2200, v | 0x3371011f);
    printf("IOP W32 0xc20c2200 0x%08x\n", v | 0x3371011f);
    msleep(300);
    printf("IOP R32 0xc20c2200 -> 0x%08x\n", iop_rd(0, 0xc20c2200));
    msleep(300);
    v = iop_rd(0, 0xc20c2060);
    printf("IOP R32 0xc20c2060 -> 0x%08x\n", v);
    iop_wr(0, 0xc20c2060, 2);
    printf("IOP W32 0xc20c2060 0x00000002\n");
    msleep(300);
    printf("IOP R32 0xc20c2060 -> 0x%08x\n", iop_rd(0, 0xc20c2060));
    return 1;
}

/* ------------------------------------------------------------------ CFI */
static uint8_t cfi[0x55];   /* 0x32cfe, indexed by CFI byte address */

static unsigned cfi_w(int off) { return cfi[off] | (cfi[off + 1] << 8); }
static unsigned cfi_cmdset(void) { return cfi_w(0x13); }
static uint32_t region_block(int i) { unsigned s = cfi_w(0x2f + 4 * i); return s ? s * 256u : 0x80; }
static uint32_t region_count(int i) { return cfi_w(0x2d + 4 * i) + 1u; }

/* 0x10931 */
static uint32_t cfi_size(void)
{
    uint32_t t = 0;
    for (int i = 0; i < cfi[0x2c]; i++) t += region_count(i) * region_block(i);
    return t;
}

static int qry_stride(void)
{
    if (fl_rd(1, 0x10) == 'Q' && fl_rd(1, 0x11) == 'R' && fl_rd(1, 0x12) == 'Y') return 1;
    if (fl_rd(1, 0x20) == 'Q' && fl_rd(1, 0x22) == 'R' && fl_rd(1, 0x24) == 'Y') return 2;
    if (fl_rd(1, 0x40) == 'Q' && fl_rd(1, 0x44) == 'R' && fl_rd(1, 0x48) == 'Y') return 4;
    return 0;
}

/* 0x13521 + 0x12e0b. 0 = ok. */
static int cfi_query(void)
{
    int stride;
    memset(cfi, 0, sizeof cfi);
    cmd(0, 0xff); cmd(0, 0xff); cmd(0, 0xf0); cmd(0, 0xf0);
    cmd(0x55, 0x98);
    stride = qry_stride();
    if (!stride) {
        cmd(0, 0xf0); cmd(0, 0xff);
        cmd(0, 0xff); cmd(0, 0xff); cmd(0, 0xf0); cmd(0, 0xf0);
        cmd(0xaa, 0x98);
        stride = qry_stride();
        if (!stride) {
            cmd(0, 0xf0); cmd(0, 0xff);
            printf("CFI Query failed\n");
            printf("(megarec would now try its FlashId table, 0x12a31; not ported)\n");
            return 9;
        }
    }
    for (int i = 0; i < 0x2d; i++) cfi[i] = fl_rd(1, stride * i);
    for (int i = 0x2d; i < 0x55; i++)
        cfi[i] = (0x2d + 4 * cfi[0x2c] > i) ? fl_rd(1, stride * i) : 0;
    if (cfi_cmdset() == 2) cmd(0, 0xf0); else cmd(0, 0xff);
    if (cfi_cmdset() == 2) aligned_reads = 0;
    printf("CFI: QRY found, stride %d\n", stride);
    return 0;
}

static void print_cfi(void)
{
    static const char *cs[] = { "none", "Intel/Sharp extended", "AMD/Fujitsu standard", "Intel standard" };
    unsigned c = cfi_cmdset();
    printf("CFI raw:");
    for (int i = 0; i < 0x55; i++) printf("%s%02x", (i % 16) ? " " : "\n  ", cfi[i]);
    printf("\nPrimary command set: 0x%04x (%s)\n", c, c < 4 ? cs[c] : "other");
    printf("Device size (CFI 0x27): 2^%u = %u bytes\n", cfi[0x27], cfi[0x27] < 32 ? 1u << cfi[0x27] : 0);
    printf("Interface (CFI 0x28): 0x%04x\n", cfi_w(0x28));
    printf("Erase regions: %u\n", cfi[0x2c]);
    for (int i = 0; i < cfi[0x2c] && i < 9; i++)
        printf("  region %d: %u x %u bytes\n", i, region_count(i), region_block(i));
    printf("Size from regions (megarec 0x10931): %u bytes (%u MB)\n", cfi_size(), cfi_size() >> 20);
    printf("Erase supported by this port: %s\n", c == 2 ? "yes (AMD 0x30 sector erase)" : "NO (not ported)");
}

/* -------------------------------------------------------------- erase */
static int dq6_toggling(uint32_t a)          /* 0x10acf */
{
    uint8_t x = fl_rd(1, a), y = fl_rd(1, a);
    return ((x ^ y) & 0x40) != 0;
}
static int dq5(uint32_t a) { return (fl_rd(1, a) & 0x20) != 0; }   /* 0x10a81 */

static int toggle_wait(uint32_t a, uint32_t to)   /* 0x10b3a */
{
    uint64_t t0 = now_ms();
    for (;;) {
        if (!dq6_toggling(a)) return 0;
        if (dq5(a) && dq6_toggling(a)) return 4;
        if (now_ms() - t0 >= to) return 5;
    }
}

/* 0x10e11, AMD branch (cmdset 2). 0 = ok. */
static int sector_erase(uint32_t sec)
{
    const uint32_t mask = FL_WIDTH > 1 ? 0xfffe : 0xffff;   /* shift [ebp-0x34] = 0 */
    int err = 0;
    if (cfi_cmdset() != 2) return 0xe;
    cmd(0xaaa & mask, 0xaa);
    cmd(0x555 & mask, 0x55);
    cmd(0xaaa & mask, 0x80);
    cmd(0xaaa & mask, 0xaa);
    cmd(0x555 & mask, 0x55);
    cmd(sec, 0x30);
    if (!dq6_toggling(sec)) {
        err = 2;
    } else {
        uint64_t t0 = now_ms();
        while (!(fl_rd(1, sec) & 0x08))
            if (now_ms() - t0 >= TIMEOUT_MS) { err = 3; break; }
        if (!err) err = toggle_wait(sec, TIMEOUT_MS);
        if (!err)
            while (!(fl_rd(1, sec) & 0x80))
                if (now_ms() - t0 >= TIMEOUT_MS) { err = 3; break; }
    }
    cmd(0, 0xf0);
    return err;
}

/* 0x13b34 */
static int erase_chip(void)
{
    uint32_t size = cfi_size(), done = 0, addr = 0, c = 0;
    int r = 0, err, last = -1;
    printf("\nErasing Flash Chip (%u MB)....\n", size >> 20);
    while (done < size) {
        if (r >= cfi[0x2c]) die("CFI regions exhausted before size; refusing");
        err = sector_erase(addr);
        if (err) {
            printf("\nFlash Chip Erasing Error (sector 0x%06x, code %d)\n", addr, err);
            return err;
        }
        uint32_t bs = region_block(r);
        done += bs; addr += bs;
        if (c++ >= cfi_w(0x2d + 4 * r)) { c = 0; r++; }
        int pct = (int)((uint64_t)done * 100 / size) / 10 * 10;
        if (pct != last) { printf(" Completed: %d%% \r", pct); fflush(stdout); last = pct; }
    }
    printf("\nFlash erased: %u bytes\n", size);
    return 0;
}

/* ------------------------------------------------------- device open */
static char sys[256];

static __attribute__((unused)) unsigned long sysfs_hex(const char *name)
{
    char p[320], buf[64];
    snprintf(p, sizeof p, "%s/%s", sys, name);
    FILE *f = fopen(p, "r");
    if (!f || !fgets(buf, sizeof buf, f)) die("cannot read %s", p);
    fclose(f);
    return strtoul(buf, NULL, 16);
}

#ifndef MEGAREC_SIM
static void *map_res(const char *name, size_t *len)
{
    char p[320];
    struct stat st;
    snprintf(p, sizeof p, "%s/%s", sys, name);
    int fd = open(p, O_RDWR | O_SYNC);
    if (fd < 0) die("open %s: %s", p, strerror(errno));
    if (fstat(fd, &st) || st.st_size <= 0) die("%s has no size", p);
    void *m = mmap(NULL, st.st_size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (m == MAP_FAILED) die("mmap %s: %s", p, strerror(errno));
    close(fd);
    *len = st.st_size;
    return m;
}
#endif

static void dev_open(const char *pci)
{
#ifdef MEGAREC_SIM
    (void)pci;
    sim_init();
    win_size = SIM_WIN;
#else
    char p[320];
    struct stat st;
    if (strchr(pci, '/') || strlen(pci) > 32) die("bad PCI address");
    snprintf(sys, sizeof sys, "/sys/bus/pci/devices/%s", pci);
    if (stat(sys, &st)) die("%s not found", sys);
    /* 0x1500b: 0x5b and 0x80-0x8f are type 3; we accept only the two H710 Adapter
       personalities: 0x005b (Dell MegaRAID SBR) and 0x0087 (IT SBR). */
    unsigned long dev = sysfs_hex("device");
    if (sysfs_hex("vendor") != 0x1000 || (dev != 0x005b && dev != 0x0087))
        die("%s is not 1000:005b or 1000:0087 (SAS2208); refusing", pci);
    if (sysfs_hex("subsystem_vendor") != 0x1028 || sysfs_hex("subsystem_device") != 0x1f35)
        die("%s is not a Dell PERC H710 Adapter (1028:1f35); refusing", pci);
    snprintf(p, sizeof p, "%s/driver", sys);
    if (!lstat(p, &st)) die("a kernel driver is bound to %s; unbind it first", pci);

    /* 0x108e9 sets COMMAND |= 6. We only need memory decode: use sysfs enable. */
    snprintf(p, sizeof p, "%s/config", sys);
    int fd = open(p, O_RDONLY);
    uint8_t c[2] = { 0, 0 };
    if (fd < 0 || pread(fd, c, 2, 4) != 2) die("read %s", p);
    close(fd);
    if (!(c[0] & 2)) {
        printf("PCI COMMAND 0x%02x%02x lacks memory decode; writing 1 to %s/enable\n", c[1], c[0], sys);
        snprintf(p, sizeof p, "%s/enable", sys);
        fd = open(p, O_WRONLY);
        if (fd < 0 || write(fd, "1", 1) != 1) die("enable %s", pci);
        close(fd);
    }
    size_t flen;
    regs = map_res("resource1", &regs_len);           /* cfg 0x14, 0x16a40 */
    if (regs_len < 0x2000) die("resource1 too small (%zu)", regs_len);
    snprintf(p, sizeof p, "%s/resource3", sys);        /* cfg 0x1C, 0x10701 */
    if (stat(p, &st) || st.st_size == 0)
        die("flash BAR (cfg 0x1C = resource3) not assigned. megarec would fall back to the "
            "expansion ROM BAR (cfg 0x30, 'Using BAR2 mem space'); that path is not ported");
    flash = map_res("resource3", &flen);
    win_size = flen;
#endif
}

/* 0x13709 with dl = 1 */
static int flash_open(void)
{
    uint32_t v = reg_rd(REG_FLASH_ENABLE);
    reg_wr(REG_FLASH_ENABLE, v | 1);
    if (!(reg_rd(REG_FLASH_ENABLE) & 1)) {
        printf("Enabling PCI resource BAR 2 failed! Flash access failed\n");
        return 0xa;
    }
    printf("Flash window: %u KB per page at IOP 0x%08x\n", win_size >> 10, FLASH_WINDOW_IOP);
    reg_wr(REG_WIN_HI, 0);
    reg_wr(REG_WIN_BASE, FLASH_WINDOW_IOP);
    return cfi_query();
}

/* ------------------------------------------------------------ image */
/*
 * Image walk = 0x1234f (cleanflash/m0flash "Flashing Image"), component
 * program = 0x11f05 -> 0x11bda -> 0x112a6 (AMD branch 0x11695).
 */
#define COMP_STEP        0x10000      /* 0x12467: no header -> next 64 KB */
#define SIG_2208         0x38303232u  /* "2208" */
#define SIG_FEXP         0x50584546u  /* "FEXP" at hdr+0x30 */

static const uint16_t hdr_offsets[4] = { 0x0000, 0x0020, 0x2020, 0xff80 };  /* 0x32328 */
static const char sig_table[] = "DOB2P471P511P518P523VRD1VRD21078DOB1LIN1PDRBEVRS2108SKIN22083108"; /* 0x320dc */

static uint32_t le32(const uint8_t *b) { return b[0] | b[1] << 8 | b[2] << 16 | (uint32_t)b[3] << 24; }

/* 0x10010: table CRC-32 (poly 0xEDB88320 reflected), caller-supplied init, no final xor */
static uint32_t crc_tab[256];
static uint32_t img_crc(const uint8_t *b, uint32_t n, uint32_t c)
{
    if (!crc_tab[1])
        for (uint32_t i = 0; i < 256; i++) {
            uint32_t x = i;
            for (int k = 0; k < 8; k++) x = (x & 1) ? (x >> 1) ^ 0xEDB88320u : x >> 1;
            crc_tab[i] = x;
        }
    while (n--) c = crc_tab[(*b++ ^ c) & 0xff] ^ (c >> 8);
    return c;
}

/* strcmp(hdr+0x10, s) == 0, the way megarec compares component names */
static int name_is(const uint8_t *hdr, const char *s)
{
    size_t n = strlen(s);
    return !memcmp(hdr + 0x10, s, n) && hdr[0x10 + n] == 0;
}

typedef struct {
    uint32_t p, hdr, addr, len, off;
    char name[5];
} comp_t;

/* 0x10191 */
static int find_hdr(const uint8_t *img, uint32_t size, uint32_t p, uint32_t *hdr)
{
    for (int i = 0; i < 4; i++) {
        uint32_t h = p + hdr_offsets[i];
        if (h + 0x40 > size) continue;
        for (int j = 0; j < 16; j++)
            if (!memcmp(img + h, sig_table + 4 * j, 4)) { *hdr = h; return 1; }
    }
    return 0;
}

/* 0x100ae */
static int comp_crc_ok(const uint8_t *img, const uint8_t *h, uint32_t p)
{
    uint32_t len = le32(h + 0x18), c;
    if (le32(h + 0x30) == SIG_FEXP) {
        uint32_t off = (uint32_t)(h + 0x38 - (img + p));
        c = img_crc(img + p, off, 0);
        c = img_crc(img + p + off + 4, len - off - 4, c);
        return c == le32(h + 0x38);
    }
    c = img_crc(img + p, len - 4, 0);
    return c == le32(img + p + len - 4);
}

/*
 * Walk the image like 0x1234f + the offset rules of 0x11f05.
 * flash_size = CFI size (0 = not known yet: skip offset rules).
 * Returns component count, or -1 on "Invalid Flash Image".
 */
static int image_walk(const uint8_t *img, uint32_t size, uint32_t flash_size, comp_t *out, int max, int verbose)
{
    uint32_t p = 0;
    int n = 0;
    while (p < size) {
        uint32_t ho;
        if (!find_hdr(img, size, p, &ho)) { p += COMP_STEP; continue; }
        const uint8_t *h = img + ho;
        if (le32(h + 0x30) == SIG_FEXP && h[0x3c]) {
            if (verbose) printf("Skipping the non-controller component = %.4s at 0x%x\n", h + 0x10, p);
            p += COMP_STEP;
            continue;
        }
        uint32_t addr = le32(h + 0x14), len = le32(h + 0x18);
        int bad = 0;
        if (le32(h) != SIG_2208) {        /* 0x124c6: only "2208" is valid for device 0x5b */
            printf("component at 0x%x has signature %.4s, not 2208\n", p, h);
            bad = 1;
        }
        if (len == 0 || (len & 0x1ffff)) bad = 1;                 /* 0x12843 */
        if (!bad && (uint64_t)p + len > size) bad = 1;             /* 0x12853 */
        if (addr < FLASH_WINDOW_IOP) bad = 1;                     /* 0x1286a; 2208 skips the upper bound */
        if (!bad && !comp_crc_ok(img, h, p)) {                    /* 0x129bb */
            printf("component at 0x%x (%.4s): checksum mismatch\n", p, h + 0x10);
            bad = 1;
        }
        if (bad) { printf("Invalid Flash Image\n"); return -1; }
        comp_t c = { p, ho, addr, len, addr - FLASH_WINDOW_IOP, "" };
        memcpy(c.name, h + 0x10, 4);
        if (name_is(h, "APP ") && le32(h + 0x2c)) {     /* 0x121c0 -> 0x13cb1 */
            printf("APP component has a secondary iMR image (hdr+0x2c = 0x%x); megarec 0x13cb1 is not ported\n",
                   le32(h + 0x2c));
            return -1;
        }
        if (flash_size) {                                         /* 0x11f05 */
            if (c.off > flash_size) {
                if (name_is(h, "BTBL") || name_is(h, "BOOT")) c.off %= flash_size;
                else {
                    printf("\nInvalid Flash Image. flashOffset: %x, flash_part_size: %x\n", c.off, flash_size);
                    return -1;
                }
            }
            if ((uint64_t)c.off + len > flash_size) {             /* extra check, megarec has none */
                printf("component %.4s 0x%x+0x%x runs past the %u-byte flash; refusing\n", c.name, c.off, len, flash_size);
                return -1;
            }
        }
        if (verbose)
            printf("  component %-4s file 0x%07x hdr+0x%04x  IOP 0x%08x  flash 0x%07x  len 0x%06x  %s\n",
                   c.name, p, ho - p, addr, c.off, len, le32(h + 0x30) == SIG_FEXP ? "FEXP crc@hdr+0x38" : "crc@end");
        if (n < max) out[n] = c;
        n++;
        p += len;
    }
    return n;
}

/* image problems exit 2 like other "nothing done" refusals */
#define img_die(...) do { printf(__VA_ARGS__); printf("; image rejected, nothing done\n"); exit(2); } while (0)

static uint8_t *load_image(const char *file, uint32_t *size)
{
    int fd = open(file, O_RDONLY);
    struct stat st;
    if (fd < 0 || fstat(fd, &st)) img_die("Opening image file %s failed", file);
    if (st.st_size <= 0 || st.st_size > 0x4000000) img_die("image %s: bad size", file);
    if (st.st_size & 0xffff) img_die("Image file %s size is not multiple of 64KB", file);   /* 0x123a1 */
    uint8_t *b = malloc(st.st_size);
    if (!b || read(fd, b, st.st_size) != st.st_size) img_die("Loading image file %s into memory failed", file);
    close(fd);
    *size = st.st_size;
    return b;
}

/* 0x112a6, AMD command set 2: one 0x400-byte chunk, 16-bit words */
static int program_chunk(uint32_t dst, const uint8_t *src)
{
    const uint32_t mask = FL_WIDTH > 1 ? 0xfffe : 0xffff;
    int err = 0;
    for (uint32_t i = 0; i < 0x400; i += FL_WIDTH) {
        uint32_t val = src[i] | (src[i + 1] << 8);
        if (val == 0xffff) continue;                     /* 0x11725: erased value, skip */
        cmd(0xaaa & mask, 0xaa);
        cmd(0x555 & mask, 0x55);
        cmd(0xaaa & mask, 0xa0);
        fl_wr(FL_WIDTH, dst + i, val);
        int r = toggle_wait(dst + i, TIMEOUT_MS);
        if (r) {
            cmd(0, 0xf0);
            uint32_t rb = fl_rd(FL_WIDTH, dst + i);
            if (rb != val) {
                printf("flashAddr %x, Written Data %x, Read Data %x\n", dst + i, val, rb);
                err = r;
                break;
            }
        }
        cmd(0, 0xf0);
    }
    cmd(0, 0xf0);
    return err;
}

/* 0x11f05 -> 0x11bda (cleanflash: [0x32940] = 2, so no per-component erase) */
static int program_component(const uint8_t *img, const comp_t *c)
{
    printf("\nCurrently flashing component = %s", c->name);
    reg_wr(REG_WIN_HI, 0);
    reg_wr(REG_WIN_BASE, FLASH_WINDOW_IOP);
    msleep(300);
    printf("\nProgramming Flash....\n");
    const uint8_t *src = img + c->p;
    int last = -1;
    for (uint32_t done = 0; done < c->len; done += 0x400) {
        int pct = (int)(done / (c->len / 10)) * 10;
        if (pct != last) { printf(" Completed: %d%% \r", pct); fflush(stdout); last = pct; }
        int err = program_chunk(c->off + done, src + done);
        if (err) return err;
    }
    printf(" Completed: 100%% \n");
    printf("Verifying the Flashed Data...\n");
    for (uint32_t i = 0; i < c->len; i++) {
        uint8_t got = fl_rd(1, c->off + i);
        if (got != src[i]) {
            printf("Verify failed\n");
            printf("Address %x, Flash Address %x, Expected data %x, Read data %x\n", c->p + i, c->off + i, src[i], got);
            return 6;
        }
    }
    printf("component %s verified (%u bytes)\n", c->name, c->len);
    return 0;
}

static int do_imageinfo(const char *file)
{
    uint32_t size;
    uint8_t *img = load_image(file, &size);
    comp_t comps[64];
    printf("image %s: %u bytes\n", file, size);
    int n = image_walk(img, size, 0, comps, 64, 1);
    if (n < 0) return 2;
    uint32_t hi = 0;
    for (int i = 0; i < n && i < 64; i++) if (comps[i].off + comps[i].len > hi) hi = comps[i].off + comps[i].len;
    printf("%d components, all checksums OK; highest flash offset used 0x%x (needs a %u MB chip)\n", n, hi, (hi + 0xfffff) >> 20);
    free(img);
    return 0;
}

static int do_dump(const char *file)
{
    uint32_t size = cfi_size();
    if (!size || size > 0x4000000) die("implausible CFI size %u", size);
    int fd = open(file, O_CREAT | O_EXCL | O_WRONLY, 0644);
    if (fd < 0) die("create %s: %s", file, strerror(errno));
    uint8_t *buf = malloc(size);
    if (!buf) die("malloc");
    uint32_t w = (uint32_t)-1;
    for (uint32_t off = 0; off < size; off += 4) {
        uint32_t local;
        if (off / win_size != w) { local = translate(off); w = off / win_size; }
        else local = off % win_size;
        uint32_t v = B_FL_RD(4, local);
        memcpy(buf + off, &v, 4);
    }
    if (write(fd, buf, size) != (ssize_t)size || fsync(fd)) die("write %s", file);
    close(fd);
    free(buf);
    printf("Flash dump saved to %s (%u bytes)\n", file, size);
    return 0;
}

static void usage(const char *a)
{
    fprintf(stderr,
        "usage: %s <pci> identify               CFI query (writes window regs + CFI/reset commands only)\n"
        "       %s <pci> prepare                megarec prepare 0x16573 only (diag + IOP 0xc20c2200 / 0xc20c2060). No CFI, erase, or program\n"
        "       %s <pci> dump <file>            identify, then read the whole chip to a new file\n"
        "       %s <pci> cleanflash ERASE [image] = megarec -cleanflash <n> [image]: ERASES THE FLASH, then programs image\n"
        "       %s imageinfo <image>             parse an image the way megarec does (no device)\n"
        "options after the op: --i2o | --fusion (= megarec -i2o/-fusion), --trace, --trace-reads\n"
        "Only 1000:005b or 1000:0087, subsystem 1028:1f35, with no driver bound is accepted.\n"
        "Not ported: m0flash, Intel command sets, readspd, writespd, readsbr/writesbr (use lsirec-bs), recover.\n",
        a, a, a, a, a);
}

int main(int argc, char **argv)
{
    if (argc == 3 && !strcmp(argv[1], "imageinfo")) {
        setvbuf(stdout, NULL, _IOLBF, 0);
        return do_imageinfo(argv[2]);
    }
    if (argc < 3) { usage(argv[0]); return 1; }
    const char *pci = argv[1], *op = argv[2], *arg = NULL, *image = NULL;
    int i = 3;
    if (!strcmp(op, "dump") || !strcmp(op, "cleanflash")) {
        if (argc < 4) { usage(argv[0]); return 1; }
        arg = argv[i++];
        if (!strcmp(op, "cleanflash") && i < argc && strncmp(argv[i], "--", 2)) image = argv[i++];
    } else if (strcmp(op, "identify") && strcmp(op, "prepare")) { usage(argv[0]); return 1; }
    for (; i < argc; i++) {
        if (!strcmp(argv[i], "--i2o")) mode_override = 1;
        else if (!strcmp(argv[i], "--fusion")) mode_override = 2;
        else if (!strcmp(argv[i], "--trace")) trace = trace > 1 ? trace : 1;
        else if (!strcmp(argv[i], "--trace-reads")) trace = 2;
        else { usage(argv[0]); return 1; }
    }
    if (!strcmp(op, "cleanflash") && strcmp(arg, "ERASE")) {
        fprintf(stderr, "cleanflash needs the literal argument ERASE.\n");
        return 1;
    }
    setvbuf(stdout, NULL, _IOLBF, 0);
    uint8_t *img = NULL;
    uint32_t img_size = 0;
    comp_t comps[64];
    int ncomp = 0;
    if (image) {          /* parse before touching the device */
        img = load_image(image, &img_size);
        printf("image %s: %u bytes\n", image, img_size);
        ncomp = image_walk(img, img_size, 0, comps, 64, 1);
        if (ncomp <= 0 || ncomp > 64) { printf("image rejected; nothing done\n"); return 2; }
    }
    dev_open(pci);
    if (!strcmp(op, "prepare") || !strcmp(op, "cleanflash")) {
        uint32_t r = prepare();
        if (r != 1) {
            printf("prepare failed (0x%x); %s\n", r,
                   !strcmp(op, "prepare") ? "did not CFI, erase, or program" : "nothing erased");
            return 2;
        }
    }
    if (!strcmp(op, "prepare")) {
        printf("prepare done; did not CFI, erase, or program\n");
        return 0;
    }
    int err = flash_open();
    if (err) { printf("Flash is Not Programmable\n"); return 2; }
    print_cfi();
    if (!strcmp(op, "identify")) { printf("identify done; flash contents unchanged\n"); return 0; }
    if (!strcmp(op, "dump")) return do_dump(arg);
    if (cfi_cmdset() != 2) { printf("command set 0x%04x erase is not ported; nothing erased\n", cfi_cmdset()); return 2; }
    if (img && image_walk(img, img_size, cfi_size(), comps, 64, 0) != ncomp) {
        printf("image does not fit this %u-byte flash; nothing erased\n", cfi_size());
        return 2;
    }
    err = erase_chip();
    if (err) return 3;
    if (img) {
        printf("Flashing Image. Please wait...\n");
        for (int k = 0; k < ncomp; k++) {
            err = program_component(img, &comps[k]);
            if (err) {
                printf("\nFlashing image failed (component %s, code %d). Flash is now partly programmed.\n",
                       comps[k].name, err);
#ifdef MEGAREC_SIM
                sim_report();
#endif
                return 4;
            }
        }
        printf("\ncleanflash done: %d components programmed and verified\n", ncomp);
    } else {
        printf("cleanflash done (no image programmed)\n");
    }
#ifdef MEGAREC_SIM
    sim_report();
#endif
    return 0;
}
