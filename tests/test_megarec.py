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
]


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

    def test_cleanflash_erases_every_sector(self):
        r = sim("cleanflash", "ERASE", "--trace")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("SIM: 39 sector erases, 0 non-0xFF bytes left", r.stdout)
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

    def test_cleanflash_image_refused(self):
        self.assertEqual(cli.main(["cleanflash", "--image", "x.rom", "--dry-run"]), 1)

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
