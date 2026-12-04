/*
 * Software model used only by the unit tests (megarec-bs-sim). No PCI access.
 * Models: BAR1 registers (window latch at 0x1030, enable bit 0x1038, OIM probe
 * at 0x34, MPI2 diag/RW at 0x04-0x18) and an AMD command set (0x0002) x16 NOR
 * chip addressed in bytes through a 256 KB window, with CFI at word 0x55.
 * Geometry: region 0 = 8 x 8 KB, region 1 = 64 KB blocks; total 2 MB, or
 * SIM_SIZE_MB (2..32). Word program (AA 55 A0, data) ANDs into the array.
 * SIM_FAIL=nocfi makes the chip ignore 0x98; SIM_FAIL=nolatch makes 0x1030 stick;
 * SIM_FAIL=noprogram drops programmed data (verify must fail).
 * SIM_FINAL=<file> writes the final array to a new file.
 */
#define SIM_WIN   0x40000u
static uint32_t SIM_SIZE = 0x200000u;
static int sim_noprogram;

static uint32_t sim_regs[0x4000 / 4];
static uint8_t *sim_mem;
static int sim_state;      /* 0 read, 1 cfi */
static int sim_cyc;        /* unlock cycle counter */
static int sim_busy;       /* status reads left during erase */
static uint32_t sim_erase_lo, sim_erase_len;
static uint8_t sim_tog;
static int sim_nocfi, sim_nolatch;
static unsigned long sim_erases, sim_programs;
static uint32_t sim_iop[2];

static uint8_t sim_cfi_byte(uint32_t word)
{
    static uint8_t t[0x40];
    static int init;
    if (!init) {
        init = 1;
        t[0x10] = 'Q'; t[0x11] = 'R'; t[0x12] = 'Y';
        t[0x13] = 0x02; t[0x14] = 0x00;        /* AMD standard */
        t[0x15] = 0x40;
        uint32_t blocks = (SIM_SIZE - 0x10000) / 0x10000 - 1;
        int lg = 0;
        while ((1u << lg) < SIM_SIZE) lg++;
        t[0x27] = lg;
        t[0x28] = 0x02;                        /* x8/x16 */
        t[0x2c] = 2;
        t[0x2d] = 7;  t[0x2e] = 0; t[0x2f] = 0x20; t[0x30] = 0x00;   /* 8 x 8K */
        t[0x31] = blocks & 0xff; t[0x32] = blocks >> 8; t[0x33] = 0x00; t[0x34] = 0x01;   /* N x 64K */
    }
    return word < sizeof t ? t[word] : 0;
}

static uint32_t sim_sector_of(uint32_t off, uint32_t *len)
{
    if (off < 0x10000) { *len = 0x2000; return off & ~0x1fffu; }
    *len = 0x10000; return off & ~0xffffu;
}

static uint32_t sim_chip_off(uint32_t local)
{
    uint32_t win = sim_regs[0x1030 / 4];
    return (win - 0xfe000000u) + local;
}

static uint8_t sim_rd8(uint32_t off)
{
    if (sim_busy) {
        uint8_t s = 0x08 | sim_tog;            /* DQ7=0, DQ6 toggles, DQ3 set */
        sim_tog ^= 0x40;
        if (--sim_busy == 0 && sim_erase_len) {
            memset(sim_mem + sim_erase_lo, 0xff, sim_erase_len);
            sim_erases++;
        }
        return s;
    }
    if (sim_state == 1) return (off & 1) ? 0 : sim_cfi_byte(off >> 1);
    return off < SIM_SIZE ? sim_mem[off] : 0xff;
}

static uint32_t sim_fl_rd(int w, uint32_t local)
{
    uint32_t off = sim_chip_off(local), v = 0;
    if (sim_busy) { uint8_t s = sim_rd8(off); return s | (s << 8) | (s << 16) | (s << 24); }
    for (int i = 0; i < w; i++) v |= (uint32_t)sim_rd8(off + i) << (8 * i);
    return v;
}

static void sim_fl_wr(int w, uint32_t local, uint32_t v)
{
    uint32_t off = sim_chip_off(local), word = off >> 1;
    uint8_t b = v & 0xff;
    if (sim_cyc == 6) {                         /* program data */
        sim_cyc = 0;
        if (!sim_noprogram && off < SIM_SIZE) {
            sim_mem[off] &= v & 0xff;
            if (w > 1 && off + 1 < SIM_SIZE) sim_mem[off + 1] &= (v >> 8) & 0xff;
        }
        sim_programs++;
        sim_busy = 2;
        sim_erase_len = 0;
        return;
    }
    if (b == 0xf0 || b == 0xff) { sim_state = 0; sim_cyc = 0; return; }
    if (b == 0x98 && word == 0x55 && !(off & 1) && !sim_nocfi) { sim_state = 1; return; }
    switch (sim_cyc) {
    case 0: case 3: sim_cyc = (word == 0x555 && b == 0xaa) ? sim_cyc + 1 : 0; break;
    case 1: case 4: sim_cyc = (word == 0x2aa && b == 0x55) ? sim_cyc + 1 : 0; break;
    case 2: sim_cyc = (word == 0x555 && b == 0x80) ? 3 : (word == 0x555 && b == 0xa0) ? 6 : 0; break;
    case 5:
        if (b == 0x30) {
            sim_erase_lo = sim_sector_of(off, &sim_erase_len);
            sim_busy = 6;
        }
        sim_cyc = 0;
        break;
    }
}

static uint32_t sim_reg_rd(uint32_t off) { return sim_regs[off / 4]; }
static void sim_reg_wr(uint32_t off, uint32_t v)
{
    if (off == 0x1030 && sim_nolatch) return;
    if (off == 0x04) { sim_regs[0x08 / 4] |= 0x80; return; }        /* fusion unlock after key */
    if (off == 0xfc) { sim_regs[0xf8 / 4] |= 0x80; return; }        /* i2o unlock after key */
    if (off == 0x14 || off == 0x28) { sim_iop[0] = v; return; }
    if (off == 0x10 || off == 0x24) {
        if (sim_iop[0] == 0xc20c2200) sim_iop[1] = v;
        return;
    }
    sim_regs[off / 4] = v;
    if (off == 0x18) sim_regs[0x10 / 4] = sim_iop[0] == 0xc20c2200 ? sim_iop[1] : 2;
    if (off == 0x2c) sim_regs[0x24 / 4] = sim_iop[0] == 0xc20c2200 ? sim_iop[1] : 2;
}
static void sim_msleep(unsigned ms) { (void)ms; }

static void sim_init(void)
{
    const char *f = getenv("SIM_FAIL");
    sim_nocfi = f && !strcmp(f, "nocfi");
    sim_nolatch = f && !strcmp(f, "nolatch");
    sim_noprogram = f && !strcmp(f, "noprogram");
    const char *mb = getenv("SIM_SIZE_MB");
    if (mb) {
        int m = atoi(mb);
        if (m < 2 || m > 32) die("SIM_SIZE_MB must be 2..32");
        SIM_SIZE = (uint32_t)m << 20;
    }
    sim_mem = malloc(SIM_SIZE);
    if (!sim_mem) die("malloc");
    for (uint32_t i = 0; i < SIM_SIZE; i++) sim_mem[i] = (uint8_t)(i * 7 + 3);
    sim_regs[0x1030 / 4] = sim_nolatch ? 0 : 0xfe000000u;
    sim_iop[1] = 0x00000001;
}

static void sim_report(void)
{
    uint32_t bad = 0;
    for (uint32_t i = 0; i < SIM_SIZE; i++) bad += sim_mem[i] != 0xff;
    printf("SIM: %lu sector erases, %lu word programs, %u non-0xFF bytes\n", sim_erases, sim_programs, bad);
    const char *f = getenv("SIM_FINAL");
    if (f) {
        int fd = open(f, O_CREAT | O_EXCL | O_WRONLY, 0644);
        if (fd < 0 || write(fd, sim_mem, SIM_SIZE) != (ssize_t)SIM_SIZE) die("SIM_FINAL %s", f);
        close(fd);
    }
}

#define B_REG_RD sim_reg_rd
#define B_REG_WR sim_reg_wr
#define B_FL_RD  sim_fl_rd
#define B_FL_WR  sim_fl_wr
#define B_SLEEP  sim_msleep
