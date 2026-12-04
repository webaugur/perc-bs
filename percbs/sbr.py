"""SBR image identification for Dell PERC H710 Adapter (LSI SAS2208).

Pure functions, no hardware access. Used by perc-bs and the unit tests.

Layout notes (derived from the Fohdeesha BIG* images, not from LSI docs):
  * D1 images are 512 bytes: a 0xE0-byte block, an identical second copy at
    0xE0, then zero padding to 0x200.
  * B0 images are 256 bytes: a 0x80-byte block and an identical copy at 0x80.
  * Each block's bytes sum to 0x5B mod 256 (same rule as lsirec sbrtool.py).
  * Offsets inside a block: 0x12 PCI vendor, 0x14 PCI device,
    0x16..0x18 class code (LE, 3 bytes), 0x19 subsystem vendor,
    0x1B subsystem device.
  * There is no SAS address in the Dell MegaRAID SBR. The MegaRAID SAS
    address lives in controller flash, which the crossflash erases.
"""
import hashlib

# name -> (revision, kind, size, sha256) of the Fohdeesha v2.x full-size H710 SBRs
TEMPLATES = {
    "BIGD1STK.sbr": ("D1", "STK", 512, "529b6262255bd8e7bc788bc9fd7eb1e764ea2135b6a9b4a2d5b047dc90aaf39f"),
    "BIGD1MOD.sbr": ("D1", "MOD", 512, "c4037bbf902f08d62cd41fbd6c8627255643fb1d90abab26351fb98f95aac128"),
    "BIGB0STK.sbr": ("B0", "STK", 256, "147c4664ae486e03e7657fba53bc2680a05aa40b88730fa0d64f922b0e0e3c0c"),
    "BIGB0MOD.sbr": ("B0", "MOD", 256, "e1669af34d0b5ec49be6464e63c96f076fa714ba2670fa05173dd2847dc33584"),
}
BLOCK_SIZE = {"D1": 0xE0, "B0": 0x80}
SBR_SUM = 0x5B

# revision -> IT firmware file in the Fohdeesha Linux ISO /root/H710 (never p16-*)
# DOS revert image (BIGD1RVT/BIGB0RVT: megarec -cleanflash 0 BIG710.rom)
ROM_NAME = "BIG710.rom"
ROM_SHA256 = "1a07b5c07f57c5bbb005357077121a6c40fc3368780d7556d519e7d7190db705"
ROM_SIZE = 4718592

FIRMWARE = {
    "D1": ("9207-8.bin", "f4d63f00cab79042127b1af8aa09225be6d6f53aa925483f2401fd6c752f4970"),
    "B0": ("9205-8e.bin", "626e7bef909901646f0165fdbd2e3a8ea77d5c7421594926bfdb1374635cdac2"),
}


def read_bytes(path):
    with open(path, "rb") as f:
        return f.read()


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def template_name(rev, kind):
    for name, (r, k, _, _) in TEMPLATES.items():
        if r == rev and k == kind:
            return name
    raise KeyError((rev, kind))


def check_template(name, data):
    """Return None if data is the expected template, else an error string."""
    rev, kind, size, digest = TEMPLATES[name]
    if len(data) != size:
        return "%s is %d bytes, expected %d" % (name, len(data), size)
    if sha256(data) != digest:
        return "%s sha256 %s does not match expected %s" % (name, sha256(data), digest)
    return None


def block_ok(block):
    return (sum(block) & 0xFF) == SBR_SUM


def fields(data):
    """Decode the PCI identity fields from the first SBR block."""
    if len(data) < 0x1D:
        return {}
    le16 = lambda o: data[o] | (data[o + 1] << 8)
    return {
        "vendor": le16(0x12),
        "device": le16(0x14),
        "class": data[0x16] | (data[0x17] << 8) | (data[0x18] << 16),
        "subsys_vendor": le16(0x19),
        "subsys_device": le16(0x1B),
    }


def identify(data, templates):
    """Classify an SBR dump.

    templates: dict name -> bytes (already checked with check_template).
    Returns dict with keys:
      match: template name of an exact full-length match, or None
      partial: template name whose first len(data) bytes equal data, or None
      rev, kind: from match or partial, else None
      wrapped: True if a 512-byte read has second half == first half
               (EEPROM smaller than 512 or address wrap)
      blocks: {rev: (copy1_ok, copy2_ok, copies_equal)} checksum view
      fields: decoded PCI identity
    """
    out = {"match": None, "partial": None, "rev": None, "kind": None,
           "wrapped": False, "blocks": {}, "fields": fields(data),
           "size": len(data), "sha256": sha256(data)}
    for name, tdata in sorted(templates.items()):
        if data == tdata:
            out["match"] = name
        elif len(data) < len(tdata) and tdata[:len(data)] == data:
            out["partial"] = name
    hit = out["match"] or out["partial"]
    if hit:
        out["rev"], out["kind"] = TEMPLATES[hit][0], TEMPLATES[hit][1]
    if len(data) == 512 and data[256:] == data[:256]:
        out["wrapped"] = True
    for rev, bs in BLOCK_SIZE.items():
        if len(data) >= 2 * bs:
            a, b = data[:bs], data[bs:2 * bs]
            out["blocks"][rev] = (block_ok(a), block_ok(b), a == b)
    return out


def describe(info):
    f = info["fields"]
    lines = ["size %d bytes, sha256 %s" % (info["size"], info["sha256"])]
    if f:
        lines.append("PCI %04x:%04x class %06x subsystem %04x:%04x" % (
            f["vendor"], f["device"], f["class"], f["subsys_vendor"], f["subsys_device"]))
    if info["match"]:
        lines.append("EXACT match: %s (%s %s)" % (info["match"], info["rev"], info["kind"]))
    elif info["partial"]:
        lines.append("PARTIAL match: first %d bytes of %s (%s %s); read the full size to confirm"
                     % (info["size"], info["partial"], info["rev"], info["kind"]))
    else:
        lines.append("NO template match")
    if info["wrapped"]:
        lines.append("WARNING: second 256 bytes repeat the first 256 (EEPROM wrap?)")
    for rev, (a, b, eq) in sorted(info["blocks"].items()):
        lines.append("%s layout (block 0x%02x): copy1 sum %s, copy2 sum %s, copies %s" % (
            rev, BLOCK_SIZE[rev], "ok" if a else "bad", "ok" if b else "bad",
            "equal" if eq else "differ"))
    return "\n".join(lines)


def parse_sas_address(text):
    """Accept 16 hex digits, optional 0x, optional '-' or ':' separators.

    Returns the lowercase 16-digit form sas2flash -sasadd takes, or raises
    ValueError. Does not invent or derive an address.
    """
    s = text.strip().lower()
    if s.startswith("0x"):
        s = s[2:]
    s = s.replace("-", "").replace(":", "")
    if len(s) != 16 or any(c not in "0123456789abcdef" for c in s):
        raise ValueError("SAS address must be 16 hex digits, e.g. 500605b0xxxxxxxx (got %r)" % text)
    if s == "0" * 16:
        raise ValueError("SAS address of all zeros refused")
    return s
