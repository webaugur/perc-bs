"""Non-root tests. No hardware access. Kit-dependent tests skip without a kit.

    make test                       # uses ~/Documents/Grok_Automation/perc-lsirec
    make test KIT=/path/to/kit
"""
import os
import subprocess
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

from percbs import sbr, hw, cli, __version__  # noqa: E402

KIT = os.environ.get("PERC_BS_KIT", hw.DEFAULT_KIT)
LIVE_256 = os.path.join(KIT, "sbr", "sbr-backup-2026-12-04.bin")
LIVE_256_SHA = "73b719230d01009fb7134428227594a662a5d9380d94be82a75b0a817c64b233"


def fake_block(size, dev=0x005B, cls=0x010400):
    b = bytearray(size)
    b[0x12:0x14] = (0x1000).to_bytes(2, "little")
    b[0x14:0x16] = dev.to_bytes(2, "little")
    b[0x16:0x19] = cls.to_bytes(3, "little")
    b[0x19:0x1B] = (0x1028).to_bytes(2, "little")
    b[0x1B:0x1D] = (0x1F35).to_bytes(2, "little")
    b[-1] = (sbr.SBR_SUM - sum(b[:-1])) & 0xFF
    return bytes(b)


class TestPure(unittest.TestCase):
    def test_version(self):
        r = subprocess.run([sys.executable, os.path.join(REPO, "perc-bs"), "--version"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0)
        self.assertIn(__version__, r.stdout + r.stderr)

    def test_checksum_rule(self):
        blk = fake_block(0xE0)
        self.assertTrue(sbr.block_ok(blk))
        self.assertFalse(sbr.block_ok(blk[:-1] + bytes([(blk[-1] + 1) & 0xFF])))

    def test_fields(self):
        f = sbr.fields(fake_block(0xE0, dev=0x0087, cls=0x010700))
        self.assertEqual((f["vendor"], f["device"], f["class"]), (0x1000, 0x0087, 0x010700))
        self.assertEqual((f["subsys_vendor"], f["subsys_device"]), (0x1028, 0x1F35))

    def test_identify_exact_partial_none(self):
        blk = fake_block(0xE0)
        full = blk + blk + bytes(0x200 - 0x1C0)
        tpl = {"BIGD1STK.sbr": full}
        self.assertEqual(sbr.identify(full, tpl)["match"], "BIGD1STK.sbr")
        part = sbr.identify(full[:256], tpl)
        self.assertIsNone(part["match"])
        self.assertEqual(part["partial"], "BIGD1STK.sbr")
        self.assertEqual((part["rev"], part["kind"]), ("D1", "STK"))
        other = sbr.identify(bytes(512), tpl)
        self.assertIsNone(other["match"])
        self.assertIsNone(other["partial"])

    def test_wrap_detection(self):
        half = fake_block(0x100)
        self.assertTrue(sbr.identify(half + half, {})["wrapped"])

    def test_sas_address(self):
        self.assertEqual(sbr.parse_sas_address("0x500605B0-1234-5678"), "500605b012345678")
        self.assertEqual(sbr.parse_sas_address("50:06:05:b0:12:34:56:78"), "500605b012345678")
        for bad in ("", "500605b0", "500605b0123456789", "zz0605b012345678", "0" * 16):
            with self.assertRaises(ValueError):
                sbr.parse_sas_address(bad)


@unittest.skipUnless(os.path.isdir(os.path.join(KIT, "sbr")), "no kit at %s" % KIT)
class TestKit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kit = hw.Kit(KIT)
        cls.tpl, cls.errs = cls.kit.load_templates()

    def test_templates_hash(self):
        self.assertEqual(self.errs, [])
        self.assertEqual(set(self.tpl), set(sbr.TEMPLATES))

    def test_template_layouts(self):
        for name, data in self.tpl.items():
            rev = sbr.TEMPLATES[name][0]
            bs = sbr.BLOCK_SIZE[rev]
            self.assertTrue(sbr.block_ok(data[:bs]), name)
            self.assertEqual(data[:bs], data[bs:2 * bs], name)
            self.assertEqual(sbr.identify(data, self.tpl)["match"], name)
        d1 = self.tpl["BIGD1STK.sbr"]
        self.assertEqual(d1[0x1C0:], bytes(0x40))
        self.assertNotEqual(d1[256:], bytes(256), "second half of D1 STK is not empty")
        self.assertEqual(sbr.fields(self.tpl["BIGD1MOD.sbr"])["device"], 0x0087)
        self.assertEqual(sbr.fields(self.tpl["BIGD1STK.sbr"])["device"], 0x005B)

    def test_no_sas_address_in_d1(self):
        # bytes sbrtool.py treats as SAS address (0xd8..0xdf) are zero + block checksum
        d1 = self.tpl["BIGD1STK.sbr"]
        self.assertEqual(d1[0xD8:0xDF], bytes(7))

    @unittest.skipUnless(os.path.isfile(LIVE_256), "no live 256-byte backup")
    def test_live_backup_is_d1_partial(self):
        data = sbr.read_bytes(LIVE_256)
        self.assertEqual(sbr.sha256(data), LIVE_256_SHA)
        info = sbr.identify(data, self.tpl)
        self.assertIsNone(info["match"])
        self.assertEqual(info["partial"], "BIGD1STK.sbr")
        self.assertNotEqual(data, self.tpl["BIGB0STK.sbr"])

    def test_plan_order(self):
        class FakeCard:
            addr = "0000:06:00.0"
        for resume in (False, True):
            steps = cli.build_plan(FakeCard(), self.kit, "D1", resume, "/nonexistent", "TS", None)
            shows = [s.show for s in steps]
            idx = lambda key: next(i for i, s in enumerate(shows) if key in s)
            self.assertLess(idx(" readsbr "), idx(" halt"))
            self.assertLess(idx("iommu_groups"), idx(" hostboot "))
            self.assertLess(idx(" hostboot "), idx(" 33"))
            self.assertLess(idx(" 33"), idx(" -y 2"))
            self.assertTrue(any("9207-8.bin" in s for s in shows))
            self.assertFalse(any("p16-" in s for s in shows))
            has_write = any(" writesbr " in s for s in shows)
            self.assertEqual(has_write, not resume)
            if not resume:
                self.assertLess(idx(" halt"), idx(" writesbr "))
                self.assertLess(idx(" writesbr "), idx(" hostboot "))
                self.assertIn("BIGD1MOD.sbr", shows[idx(" writesbr ")])


class TestLsirecArgs(unittest.TestCase):
    """Argument checks run before lsirec-bs opens any device."""
    BIN = os.path.join(REPO, "lsirec", "lsirec-bs")

    @unittest.skipUnless(os.access(os.path.join(REPO, "lsirec", "lsirec-bs"), os.X_OK), "run make")
    def test_rejects_bad_size_without_device(self):
        r = subprocess.run([self.BIN, "0000:ff:1f.7", "readsbr", "/nonexistent/x", "300"],
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("256 or 512", r.stderr)
        self.assertNotIn("open bar1", r.stderr)

    @unittest.skipUnless(os.access(os.path.join(REPO, "lsirec", "lsirec-bs"), os.X_OK), "run make")
    def test_usage(self):
        r = subprocess.run([self.BIN], capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        self.assertIn("readsbr <sbr.bin> [256|512]", r.stderr)
        self.assertIn("verifysbr", r.stderr)


if __name__ == "__main__":
    unittest.main()
