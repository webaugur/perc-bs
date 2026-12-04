#!/usr/bin/env python3
"""Read the H710 flash window only. Does not send CFI/program/erase commands.
Pages regs 0x1034/0x1030 (same window megarec uses). Refuses unless 1000:005b or
1000:0087, subsystem 1028:1f35, no driver. Usage:
  sudo python3 ./megarec/dump-window.py 0000:06:00.0 OUT.bin [bytes]
Default size 33554432 (32 MiB)."""
import mmap, os, struct, sys, hashlib, time

pci = sys.argv[1]
out = sys.argv[2]
size = int(sys.argv[3]) if len(sys.argv) > 3 else 33554432
sysfs = "/sys/bus/pci/devices/%s" % pci

def u32(path):
    return int(open(os.path.join(sysfs, path)).read().strip(), 16)

if os.geteuid() != 0:
    sys.exit("need root")
if u32("vendor") != 0x1000 or u32("device") not in (0x005b, 0x0087):
    sys.exit("not 1000:005b/0087")
if u32("subsystem_vendor") != 0x1028 or u32("subsystem_device") != 0x1f35:
    sys.exit("not 1028:1f35 H710 Adapter")
if os.path.islink(os.path.join(sysfs, "driver")):
    sys.exit("driver bound; unbind first")
if os.path.exists(out):
    sys.exit("refusing to overwrite %s" % out)

def mapres(name):
    fd = os.open(os.path.join(sysfs, name), os.O_RDWR | os.O_SYNC)
    st = os.fstat(fd)
    m = mmap.mmap(fd, st.st_size, mmap.MAP_SHARED, mmap.PROT_READ | mmap.PROT_WRITE)
    os.close(fd)
    return m, st.st_size

regs, _ = mapres("resource1")
flash, win = mapres("resource3")
if win != 0x40000:
    sys.exit("unexpected flash BAR size %u" % win)

def reg_rd(off):
    return struct.unpack_from("<I", regs, off)[0]

def reg_wr(off, v):
    struct.pack_into("<I", regs, off, v)

en = reg_rd(0x1038)
print("REG 0x1038 = 0x%08x" % en)
if not (en & 1):
    sys.exit("flash window bit0 is clear; not touching it. Use megarec-bs identify first.")

def setwin(iop):
    for _ in range(1000):
        reg_wr(0x1034, 0)
        reg_wr(0x1030, iop)
        if reg_rd(0x1030) == iop:
            return
        time.sleep(0.01)
    sys.exit("window 0x1030 never latched 0x%08x" % iop)

setwin(0xfe000000)
b0 = flash[0:0x50]
print("flash+0x00 %s" % b0[0:4])
print("flash+0x10 %02x  +0x20 %02x  +0x40 %02x" % (b0[0x10], b0[0x20], b0[0x40]))
if b0[0:4] == b"2208" and b0[0x10:0x14] == b"BIOS":
    print("page 0 looks like the Dell 2208 BIOS header (same as BIG710.rom at flash 0)")
else:
    print("page 0 does not look like the BIG710 BIOS header; still reading")

buf = bytearray(size)
pages = (size + win - 1) // win
for p in range(pages):
    iop = 0xfe000000 + p * win
    off = p * win
    n = min(win, size - off)
    setwin(iop)
    buf[off:off + n] = flash[0:n]
    if p % 16 == 0 or p + 1 == pages:
        print("page %u/%u iop 0x%08x" % (p + 1, pages, iop), flush=True)

tmp = out + ".partial"
with open(tmp, "wb") as f:
    f.write(buf)
    f.flush()
    os.fsync(f.fileno())
os.rename(tmp, out)
h = hashlib.sha256(buf).hexdigest()
open(out + ".sha256", "w").write("%s  %s\n" % (h, out))
print("wrote %u bytes %s" % (size, out))
print("sha256 %s" % h)
# wrap check: 16 MiB chip would repeat
if size >= 0x2000000 and buf[0:0x1000000] == buf[0x1000000:0x2000000]:
    print("WARNING: first 16 MiB equals second 16 MiB (chip may be 16 MiB, window wrapped)")
else:
    print("first 16 MiB != second 16 MiB (not a 16 MiB wrap)")
setwin(0xfe000000)
print("window left at 0xfe000000")
