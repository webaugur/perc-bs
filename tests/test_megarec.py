"""megarec-bs tests. No PCI access: the C code runs against the software model
(megarec-bs-sim), and megarec.exe is only read as bytes to pin the instructions
the port is based on.

    make test
    PERC_BS_MEGAREC=/path/to/megarec.exe make test
"""
import os
import subprocess
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from percbs import cli, hw  # noqa: E402

SIM = os.path.join(REPO, "megarec", "megarec-bs-sim")
HWBIN = os.path.join(REPO, "megarec", "megarec-bs")
KIT = os.environ.get("PERC_BS_KIT", hw.DEFAULT_KIT)
MEGAREC_SHA = "c31fa6c895fde48a8d68f1b425fe8aad008095c439b441bd54a1cb12bcf0102d"
EXE = next((p for p in (os.environ.get("PERC_BS_MEGAREC"), os.path.join(KIT, "dosfat", "megarec.exe"),
                        "/tmp/dosfat/megarec.exe", "/tmp/megarec.exe") if p and os.path.isfile(p)), None)

# Code address -> file offset for megarec.exe 01.02-008 (LE object 1 at 0x10000).
LE_DELTA = 0xAB84
# (code address, instruction bytes as in the file before fixups, what the port uses it for)
PINNED = [
    (0x10f58, "c745c8feff0000", "AMD command address mask 0xfffe for 16-bit flash"),
    (0x10f72, "b8aa0a0000", "unlock address 0xaaa"),
    (0x10f8d, "c745b8aa000000", "unlock data 0xaa"),
    (0x10fdf, "c745ac55000000", "unlock data 0x55"),
    (0x11031, "c745a080000000", "erase setup 0x80"),
    (0x1110e, "c7458030000000", "SECTOR erase 0x30 (no 0x10 chip erase exists)"),
    (0x1116b, "a808", "DQ3 erase-timer poll"),
    (0x11179, "3d204e0000", "20000 ms timeout"),
    (0x11204, "c78570fffffff0000000", "AMD reset 0xf0 after erase"),
    (0x12f20, "83c055", "CFI query address +0x55 (first try)"),
    (0x12f2c, "c745f098000000", "CFI query command 0x98"),
    (0x12f6f, "3c51", "'Q' of QRY"),
    (0x131c9, "05aa000000", "CFI query address +0xaa (second try)"),
    (0x106b4, "834df801", "flash enable bit0"),
    (0x106c1, "898238100000", "... written to BAR1 + 0x1038"),
    (0x13875, "c705ec2c0000000000fe", "flash window base 0xfe000000"),
    (0x1390c, "c7803410000000000000", "BAR1 + 0x1034 = 0"),
    (0x138b9, "66c7052f2400000200", "flash width 2 (16-bit) for type 3"),
    (0x1423c, "f745f0000000f0", "i2o/fusion probe mask 0xf0000000"),
    (0x16609, "80ce04", "clear flash bad signature: diag |= 0x400"),
    (0x16742, "bb00220cc2", "IOP register 0xc20c2200"),
    (0x16770, "b91f017133", "... |= 0x3371011f"),
    (0x167bf, "b902000000", "value 2"),
    (0x167c4, "bb60200cc2", "... to IOP register 0xc20c2060"),
    (0x1825b, "c7400404000000", "diag key 4"),
    (0x18265, "c740040b000000", "diag key 0xb"),
    (0x1826f, "c7400402000000", "diag key 2"),
    (0x18279, "c7400407000000", "diag key 7"),
    (0x18283, "c740040d000000", "diag key 0xd"),
    (0x14a56, "834dfc10", "diag RW enable 0x10"),
    (0x14acf, "894214", "fusion RW address low at 0x14"),
    (0x14adb, "894218", "fusion RW address high at 0x18"),
    (0x14ae4, "8b4010", "fusion RW data at 0x10"),
    (0x172e0, "80781003", "-readsbr: revision >= 3 ..."),
    (0x172e6, "c745f400020000", "... -> 512 bytes"),
    # image walk 0x1234f
    (0x123a1, "f745dcffff0000", "image size must be a multiple of 64 KB"),
    (0x12467, "8145e800000100", "no header here: step 64 KB"),
    (0x12476, "81783046455850", "hdr+0x30 == 'FEXP' ..."),
    (0x12482, "80783c00", "... and hdr+0x3c != 0: skip non-controller component"),
    (0x124c6, "81bdccfeffff32323038", "signature '2208'"),
    (0x12843, "f785e4feffffffff0100", "2208 component length must be a multiple of 128 KB"),
    (0x101c0, "0fb78028230000", "header offset table {0,0x20,0x2020,0xff80} (0x32328)"),
    (0x101e5, "3b82dc200000", "signature table (0x320dc)"),
    (0x10048, "3345f4", "CRC-32: index = byte ^ crc"),
    (0x10059, "8b8033240000", "CRC-32 table at 0x32433"),
    # component program 0x11f05 / 0x11bda
    (0x12039, "f775e8", "BTBL/BOOT: offset %= flash size"),
    (0x121d7, "83782c00", "APP: hdr+0x2c != 0 -> secondary iMR (not ported, refused)"),
    (0x162d4, "c6054029000002", "cleanflash sets [0x32940] = 2 ..."),
    (0x11cbb, "803d4029000002", "... so 0x11bda skips the per-component erase"),
    (0x11dca, "c745a400400000", "program chunk 0x4000 (Intel cmdset 1, not ported)"),
    (0x11dd3, "c745a400040000", "program chunk 0x400 (AMD)"),
    (0x11ead, "3a45f4", "verify: byte compare flash vs image"),
    # AMD word program 0x11695 (inside 0x112a6)
    (0x116b7, "c78574fffffffeff0000", "address mask 0xfffe"),
    (0x116e0, "817dec00040000", "loop over 0x400 bytes"),
    (0x11739, "b8aa0a0000", "unlock address 0xaaa"),
    (0x117a9, "b855050000", "unlock address 0x555 (word) = 0x554 bytes"),
    (0x11840, "c78548ffffffa0000000", "program command 0xa0"),
    (0x118cf, "ba204e0000", "toggle wait 20000"),
    (0x1191f, "c78530fffffff0000000", "reset 0xf0 after each word"),
]
# Data object (0x30000): file offset = address - DATA_DELTA
DATA_DELTA = 0x19B84
PINNED_DATA = [
    (0x320dc, b"DOB2P471P511P518P523VRD1VRD21078DOB1LIN1PDRBEVRS2108SKIN22083108", "signature table"),
    (0x32328, bytes.fromhex("000020002020 80ff".replace(" ", "")), "header offsets"),
    (0x32433, bytes.fromhex("00000000963007772c610eeeba51099919c46d07"), "CRC-32 0xEDB88320 table"),
    (0x3215c + 4 * 13, bytes.fromhex("00105b00"), "device list entry 1000:005b"),
    (0x3215c + 4 * 21, bytes.fromhex("00108700"), "device list entry 1000:0087 (IT SBR)"),
]
PINNED += [
    (0x15178, "668178068000", "device 0x80.. (incl. 0x87 IT) ..."),
    (0x15183, "668178068f00", "... ..0x8f"),
    (0x1518e, "668378065b", "and 0x5b"),
    (0x151a2, "c6401603", "-> type 3 (2208)"),
]
ROM = next((p for p in (os.environ.get("PERC_BS_ROM"), os.path.join(KIT, "rom", "BIG710.rom"),
                        "/tmp/dosfat/BIG710.rom") if p and os.path.isfile(p)), None)
ROM_SHA = "1a07b5c07f57c5bbb005357077121a6c40fc3368780d7556d519e7d7190db705"
BIG710 = [  # name, file offset, flash offset, length, FEXP  (parsed, never copied)
    ("APP ", 0x000000, 0x0800000, 0x200000, False), ("BIOS", 0x200000, 0x0000000, 0x040000, False),
    ("HIIM", 0x240000, 0x0040000, 0x080000, False), ("PCLI", 0x2c0000, 0x1340000, 0x080000, False),
    ("CTLR", 0x340000, 0x1200000, 0x080000, False), ("DBMU", 0x3c0000, 0x1ec0000, 0x040000, False),
    ("NVDT", 0x400000, 0x0f00000, 0x040000, True), ("BTBL", 0x440000, 0x1fc0000, 0x020000, True),
    ("BOOT", 0x460000, 0x1fe0000, 0x020000, True)]


def sim(*args, env=None):
    e = dict(os.environ)
    e.pop("SIM_FAIL", None)
    e.update(env or {})
    return subprocess.run([SIM, "sim"] + list(args), capture_output=True, text=True, env=e)


def flash_writes(stderr):
    out = []
    for line in stderr.splitlines():
        if line.startswith("FL W"):
            _, w, off, val = line.split()
            out.append((w, int(off, 16), int(val, 16)))
    return out


IDENTIFY_WRITES = [
    ("W2", 0, 0xff), ("W2", 0, 0xff), ("W2", 0, 0xf0), ("W2", 0, 0xf0), ("W2", 0x55, 0x98),
    ("W2", 0, 0xf0), ("W2", 0, 0xff),
    ("W2", 0, 0xff), ("W2", 0, 0xff), ("W2", 0, 0xf0), ("W2", 0, 0xf0), ("W2", 0xaa, 0x98),
    ("W2", 0, 0xf0),
]


@unittest.skipUnless(EXE, "megarec.exe not found (set PERC_BS_MEGAREC)")
class TestPinnedInstructions(unittest.TestCase):
    def test_exe_identity(self):
        import hashlib
        with open(EXE, "rb") as fh:
            data = fh.read()
        self.assertEqual(hashlib.sha256(data).hexdigest(), MEGAREC_SHA)
        self.assertIn(b"MegaRec -readsbr <n> <image> [<byteCount>]", data)

    def test_pinned_bytes(self):
        with open(EXE, "rb") as fh:
            data = fh.read()
        for addr, hexb, why in PINNED:
            b = bytes.fromhex(hexb)
            off = addr - LE_DELTA
            self.assertEqual(data[off:off + len(b)].hex(), hexb, "0x%05x %s" % (addr, why))
        for addr, b, why in PINNED_DATA:
            off = addr - DATA_DELTA
            self.assertEqual(data[off:off + len(b)], b, "0x%05x %s" % (addr, why))

    def test_no_chip_erase_command(self):
        # an AMD chip erase would store 0x10 after the 0x80/0xaa/0x55 prefix; the only
        # 0x80 store is the sector-erase one at 0x11031
        with open(EXE, "rb") as fh:
            data = fh.read()
        code = data[0x10000 - LE_DELTA:0x200e0 - LE_DELTA]
        self.assertEqual(code.count(bytes.fromhex("c745a080000000")), 1)


@unittest.skipUnless(os.access(SIM, os.X_OK), "run make")
class TestSim(unittest.TestCase):
    def test_identify_sequence(self):
        r = sim("identify", "--trace")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(flash_writes(r.stderr), IDENTIFY_WRITES)
        self.assertIn("CFI: QRY found, stride 2", r.stdout)
        self.assertIn("Primary command set: 0x0002", r.stdout)
        self.assertIn("region 1: 31 x 65536 bytes", r.stdout)
        self.assertIn("2097152 bytes (2 MB)", r.stdout)
        self.assertIn("flash contents unchanged", r.stdout)
        # identify never runs the prepare step (no IOP register writes)
        self.assertNotIn("0xc20c2200", r.stderr)
        # window programming: 0x1038 bit0, 0x1034 = 0, 0x1030 = 0xfe000000
        self.assertIn("REG W32 0x1038 0x00000001", r.stderr)
        self.assertIn("REG W32 0x1034 0x00000000", r.stderr)
        self.assertIn("REG W32 0x1030 0xfe000000", r.stderr)

    def test_prepare_alone_does_not_touch_flash(self):
        r = sim("prepare", "--trace")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("prepare done; did not CFI, erase, or program", r.stdout)
        self.assertIn("IOP W32 0xc20c2200", r.stdout)
        self.assertIn("IOP W32 0xc20c2060 0x00000002", r.stdout)
        self.assertEqual(flash_writes(r.stderr), [])
        self.assertNotIn("CFI Query", r.stdout)
        self.assertNotIn("Flash window:", r.stdout)
        self.assertNotIn("FL W", r.stderr)
        self.assertIn("REG W32 0x0014 0xc20c2200", r.stderr)
        self.assertIn("REG W32 0x0014 0xc20c2060", r.stderr)

    def test_cleanflash_erases_every_sector(self):
        r = sim("cleanflash", "ERASE", "--trace")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SIM: 39 sector erases, 0 word programs, 0 non-0xFF bytes", r.stdout)
        self.assertIn("cleanflash done (no image programmed)", r.stdout)
        w = flash_writes(r.stderr)
        self.assertEqual(w[:len(IDENTIFY_WRITES)], IDENTIFY_WRITES)
        rest = w[len(IDENTIFY_WRITES):]
        self.assertEqual(len(rest), 39 * 7)
        sectors = [0x2000 * i for i in range(8)] + [0x10000 * (i + 1) for i in range(31)]
        for n, sec in enumerate(sectors):
            self.assertEqual(rest[7 * n:7 * n + 7], [
                ("W2", 0xaaa, 0xaa), ("W2", 0x554, 0x55), ("W2", 0xaaa, 0x80),
                ("W2", 0xaaa, 0xaa), ("W2", 0x554, 0x55), ("W2", sec, 0x30), ("W2", 0, 0xf0)])
        # sectors past the first 256 KB move the window
        self.assertIn("REG W32 0x1030 0xfe040000", r.stderr)

    def test_cleanflash_prepare_sequence(self):
        r = sim("cleanflash", "ERASE", "--trace")
        regs = [l for l in r.stderr.splitlines() if l.startswith("REG W32 0x00")]
        self.assertIn("REG W32 0x0034 0xffffffff", regs)          # i2o/fusion probe
        i = regs.index("REG W32 0x0014 0xc20c2200")
        self.assertIn("REG W32 0x0010 0x3371011f", regs[i:])     # sim returns 0x1, | 0x3371011f
        j = regs.index("REG W32 0x0014 0xc20c2060")
        self.assertIn("REG W32 0x0010 0x00000002", regs[j:])
        self.assertLess(r.stderr.index("0xc20c2060"), r.stderr.index("FL W2 0x000055"))

    def test_forced_mode(self):
        r = sim("cleanflash", "ERASE", "--i2o", "--trace")
        self.assertIn("Message unit: I2O (forced)", r.stdout)
        self.assertNotIn("REG W32 0x0034 0xffffffff", r.stderr)
        self.assertIn("REG W32 0x0028 0xc20c2200", r.stderr)

    def test_cfi_failure_erases_nothing(self):
        r = sim("cleanflash", "ERASE", "--trace", env={"SIM_FAIL": "nocfi"})
        self.assertEqual(r.returncode, 2)
        self.assertIn("CFI Query failed", r.stdout)
        self.assertIn("Flash is Not Programmable", r.stdout)
        self.assertFalse(any(v == 0x30 for _, _, v in flash_writes(r.stderr)))

    def test_window_latch_failure(self):
        r = sim("identify", env={"SIM_FAIL": "nolatch"})
        self.assertEqual(r.returncode, 1)
        self.assertIn("never latched", r.stderr)

    def test_dump(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "f.bin")
            r = sim("dump", p)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            with open(p, "rb") as fh:
                data = fh.read()
            self.assertEqual(len(data), 0x200000)
            self.assertEqual(data[:4], bytes((i * 7 + 3) & 0xff for i in range(4)))
            self.assertEqual(data[0x40000:0x40004], bytes(((0x40000 + i) * 7 + 3) & 0xff for i in range(4)))
            self.assertEqual(sim("dump", p).returncode, 1)   # never overwrites


def write_fixture(d, mutate=None):
    import fixture2208
    data, expected = fixture2208.image()
    if mutate:
        data = mutate(bytearray(data))
    p = os.path.join(d, "fx.bin")
    with open(p, "xb") as fh:
        fh.write(data)
    return p, bytes(data), expected


sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


@unittest.skipUnless(os.access(SIM, os.X_OK), "run make")
class TestImage(unittest.TestCase):
    def setUp(self):
        import tempfile
        self._d = tempfile.TemporaryDirectory()
        self.d = self._d.name

    def tearDown(self):
        self._d.cleanup()

    def test_imageinfo_fixture(self):
        p, _, expected = write_fixture(self.d)
        r = subprocess.run([SIM, "imageinfo", p], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        names = [l.split()[1] for l in r.stdout.splitlines() if l.strip().startswith("component")]
        self.assertEqual(names, [n.strip() for n, *_ in expected])
        self.assertIn("Skipping the non-controller component", r.stdout)
        self.assertIn("4 components, all checksums OK", r.stdout)

    def test_program_and_verify(self):
        p, data, expected = write_fixture(self.d)
        final = os.path.join(self.d, "final.bin")
        r = sim("cleanflash", "ERASE", p, "--trace", env={"SIM_FINAL": final})
        self.assertEqual(r.returncode, 0, r.stdout[-2000:])
        self.assertIn("cleanflash done: 4 components programmed and verified", r.stdout)
        with open(final, "rb") as fh:
            fl = fh.read()
        used = bytearray(len(fl))
        for name, foff, flo, ln in expected:
            self.assertEqual(fl[flo:flo + ln], data[foff:foff + ln], name)
            used[flo:flo + ln] = b"\x01" * ln
        self.assertTrue(all(b == 0xff for b, u in zip(fl, used) if not u))   # XTRA skipped, rest erased
        w = flash_writes(r.stderr)
        first = next(i for i, x in enumerate(w) if x == ("W2", 0xaaa, 0xa0))
        self.assertEqual(w[first - 2:first + 3], [("W2", 0xaaa, 0xaa), ("W2", 0x554, 0x55),
                                                  ("W2", 0xaaa, 0xa0), ("W2", 0x80000, 0x3232),
                                                  ("W2", 0, 0xf0)])
        # erased words (APP 0x1000..0x13ff) are never programmed
        self.assertFalse(any(0x81000 <= off < 0x81400 for _, off, _ in w))
        # no erase is issued after programming has started
        after = w[first:]
        self.assertFalse(any(after[i:i + 3] == [("W2", 0xaaa, 0xaa), ("W2", 0x554, 0x55), ("W2", 0xaaa, 0x80)]
                             for i in range(len(after))))

    def test_verify_failure(self):
        p, _, _ = write_fixture(self.d)
        r = sim("cleanflash", "ERASE", p, env={"SIM_FAIL": "noprogram"})
        self.assertEqual(r.returncode, 4)
        self.assertIn("Verify failed", r.stdout)
        self.assertIn("Flash is now partly programmed", r.stdout)

    def test_bad_checksum_does_nothing(self):
        def bad(b):
            b[0x30000] ^= 1
            return b
        p, _, _ = write_fixture(self.d, bad)
        r = subprocess.run([SIM, "imageinfo", p], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("Invalid Flash Image", r.stdout + r.stderr)
        r = sim("cleanflash", "ERASE", p, "--trace")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(flash_writes(r.stderr), [])
        self.assertNotIn("REG W32", r.stderr)

    def test_not_64k_multiple(self):
        p, _, _ = write_fixture(self.d, lambda b: b + b"\xff" * 0x100)
        r = subprocess.run([SIM, "imageinfo", p], capture_output=True, text=True)
        self.assertEqual(r.returncode, 2)
        self.assertIn("64KB", r.stdout + r.stderr)


@unittest.skipUnless(ROM and os.access(SIM, os.X_OK), "BIG710.rom not found (set PERC_BS_ROM)")
class TestBig710(unittest.TestCase):
    def test_layout(self):
        import hashlib
        with open(ROM, "rb") as fh:
            self.assertEqual(hashlib.sha256(fh.read()).hexdigest(), ROM_SHA)
        r = subprocess.run([SIM, "imageinfo", ROM], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        got = []
        for l in r.stdout.splitlines():
            f = l.split()
            if f and f[0] == "component":
                got.append((f[1], int(f[3], 16), int(f[8], 16), int(f[10], 16), "FEXP" in f))
        self.assertEqual(got, [(n.strip(), a, b, c, e) for n, a, b, c, e in BIG710])
        self.assertIn("needs a 32 MB chip", r.stdout)

    def test_refused_on_16mb_before_erase(self):
        r = sim("cleanflash", "ERASE", ROM, "--trace", env={"SIM_SIZE_MB": "16"})
        self.assertEqual(r.returncode, 2)
        self.assertIn("nothing erased", r.stdout)
        self.assertFalse(any(v in (0x30, 0x80, 0xa0) for _, _, v in flash_writes(r.stderr)))

    def test_program_32mb_exact(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d, open(ROM, "rb") as fh:
            data = fh.read()
            final = os.path.join(d, "final.bin")
            r = sim("cleanflash", "ERASE", ROM, env={"SIM_SIZE_MB": "32", "SIM_FINAL": final})
            self.assertEqual(r.returncode, 0, r.stdout[-2000:])
            self.assertIn("9 components programmed and verified", r.stdout)
            with open(final, "rb") as f2:
                fl = f2.read()
            for n, a, b, c, _ in BIG710:
                self.assertEqual(fl[b:b + c], data[a:a + c], n)


@unittest.skipUnless(os.access(HWBIN, os.X_OK), "run make")
class TestHwBinaryArgs(unittest.TestCase):
    def test_cleanflash_needs_erase_word(self):
        r = subprocess.run([HWBIN, "0000:ff:1f.7", "cleanflash", "yes"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("literal argument ERASE", r.stderr)

    def test_usage_lists_not_ported(self):
        r = subprocess.run([HWBIN], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("Not ported: m0flash", r.stderr)

    def test_missing_device(self):
        r = subprocess.run([HWBIN, "0000:ff:1f.7", "identify"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("not found", r.stderr)


class TestCli(unittest.TestCase):
    def test_sbr_size_rule(self):
        self.assertEqual(cli.megarec_sbr_size(0x05), 512)
        self.assertEqual(cli.megarec_sbr_size(0x03), 512)
        self.assertEqual(cli.megarec_sbr_size(0x02), 256)
        self.assertEqual(cli.megarec_sbr_size(None), 256)

    def test_not_ported_exit(self):
        for name in ("m0flash", "readspd", "writespd", "recover"):
            self.assertEqual(cli.main([name]), 3)

    def test_cleanflash_image_missing(self):
        self.assertEqual(cli.main(["cleanflash", "--image", "/nonexistent/x.rom", "--dry-run"]), 1)

    def test_cleanflash_image_steps(self):
        steps = cli.cleanflash_steps("0000:06:00.0", "/nonexistent", "TS", None, 2, "/x/BIG710.rom")
        shows = [s.show for s in steps]
        self.assertTrue(shows[-1].endswith(" 0000:06:00.0 cleanflash ERASE /x/BIG710.rom"))
        self.assertEqual(sum(" cleanflash " in s for s in shows), 1)   # BIGD1RVT: one pass
        self.assertTrue(steps[-1].danger)

    def test_check_image_fixture(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p, _, _ = write_fixture(d)
            self.assertEqual(cli.check_image(p), p)
            with self.assertRaises(cli.Abort):
                cli.check_image(p, require_rom=True)     # not the BIG710 hash

    def test_revert_missing_rom(self):
        self.assertEqual(cli.main(["revert", "--rom", "/nonexistent/BIG710.rom", "--dry-run"]), 1)

    def test_revert_help(self):
        import contextlib, io
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), self.assertRaises(SystemExit):
            cli.main(["revert", "--help"])
        for opt in ("--rev", "--rom", "--dry-run", "--yes"):
            self.assertIn(opt, buf.getvalue())

    @unittest.skipUnless(os.path.isdir(os.path.join(KIT, "sbr")), "no kit")
    def test_plan_with_cleanflash(self):
        class FakeCard:
            addr = "0000:06:00.0"
        kit = hw.Kit(KIT)
        steps = cli.build_plan(FakeCard(), kit, "D1", False, "/nonexistent", "TS", None, cleanflash=True)
        shows = [s.show for s in steps]
        clean = [i for i, s in enumerate(shows) if s.endswith(" cleanflash ERASE")]
        idx = lambda key: next(i for i, s in enumerate(shows) if key in s)
        self.assertEqual(len(clean), 2)
        self.assertLess(idx(" readsbr "), idx(" dump "))
        self.assertLess(idx(" dump "), clean[0])
        self.assertLess(clean[1], idx(" halt"))
        self.assertLess(idx(" halt"), idx(" writesbr "))
        self.assertLess(idx(" writesbr "), idx(" hostboot "))
        self.assertTrue(all(steps[i].danger for i in clean))
        with self.assertRaises(cli.Abort):
            cli.build_plan(FakeCard(), kit, "D1", True, "/nonexistent", "TS", None, cleanflash=True)


if __name__ == "__main__":
    unittest.main()
