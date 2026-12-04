"""Synthetic 2208 flash image in the layout megarec.exe parses (0x1234f).

Built from the parser rules, not from BIG710.rom (which is never committed):
components are found by a known signature at +0, +0x20, +0x2020 or +0xff80 of a
64 KB step; header: +0 "2208", +0x10 name, +0x14 IOP address, +0x18 length,
+0x30 "FEXP" (checksum at +0x38, +0x3c != 0 = skip) or else checksum in the last
4 bytes. Checksum = table CRC-32 (0xEDB88320), init 0, no final xor.
"""
import struct

_T = []
for _i in range(256):
    _c = _i
    for _ in range(8):
        _c = (_c >> 1) ^ 0xEDB88320 if _c & 1 else _c >> 1
    _T.append(_c)


def crc(data, c=0):
    for b in data:
        c = _T[(b ^ c) & 0xFF] ^ (c >> 8)
    return c


def component(name, addr, length, fexp=False, flag=0, seed=1):
    b = bytearray(length)
    x = seed
    for i in range(0x40, length):
        x = (x * 1103515245 + 12345) & 0x7FFFFFFF
        b[i] = (x >> 16) & 0xFF
    # runs of erased words (skipped by the programmer) and command-looking data
    b[0x1000:0x1400] = b"\xff" * 0x400
    b[0x2000:0x2008] = bytes([0xF0, 0x00, 0xFF, 0x00, 0x98, 0x00, 0xAA, 0x00])
    b[0:4] = b"2208"
    b[4:0x10] = bytes(12)
    b[0x10:0x14] = name.encode()
    b[0x14:0x1C] = struct.pack("<II", addr, length)
    b[0x1C:0x40] = bytes(0x24)
    if fexp:
        b[0x30:0x34] = b"FEXP"
        b[0x3C] = flag
        c = crc(b[0:0x38])
        c = crc(b[0x3C:length], c)
        b[0x38:0x3C] = struct.pack("<I", c)
    else:
        b[0x30:0x34] = b"17:5"
        b[0x3C] = 0x4A
        b[length - 4:] = struct.pack("<I", crc(b[:length - 4]))
    return bytes(b)


BASE = 0xFE000000


def image():
    """Returns (bytes, expected) with expected = [(name, file_off, flash_off, len)]."""
    parts, expected, off = [], [], 0

    def add(blob, name=None, flash=None):
        nonlocal off
        if name:
            expected.append((name, off, flash, len(blob)))
        parts.append(blob)
        off += len(blob)
    add(component("APP ", BASE + 0x80000, 0x40000, seed=3), "APP ", 0x80000)
    add(component("BIOS", BASE + 0x00000, 0x20000, seed=5), "BIOS", 0x00000)
    add(b"\xff" * 0x10000)                                      # no header: 64 KB step
    add(component("XTRA", BASE + 0x140000, 0x10000, fexp=True, flag=1, seed=7)[:0x10000])  # non-controller: skipped
    add(component("NVDT", BASE + 0x100000, 0x20000, fexp=True, seed=9), "NVDT", 0x100000)
    add(component("BOOT", BASE + 0x1E0000, 0x20000, fexp=True, seed=11), "BOOT", 0x1E0000)
    return b"".join(parts), expected


if __name__ == "__main__":
    import sys
    data, _ = image()
    open(sys.argv[1], "xb").write(data)
