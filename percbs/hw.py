"""Read-only host inspection: PCI cards, drivers, IOMMU, block devices, kit."""
import os
import re
import subprocess

from . import sbr as sbrmod

SYSPCI = "/sys/bus/pci/devices"

# Dell subsystem IDs on LSI 1000:005b (pci.ids). Only 1f35 is accepted.
DELL_SUBSYS = {
    0x1f2d: "PERC H810 Adapter",
    0x1f30: "PERC H710 Embedded",
    0x1f31: "PERC H710P Adapter",
    0x1f33: "PERC H710P Mini (for blades)",
    0x1f34: "PERC H710P Mini (for monolithics)",
    0x1f35: "PERC H710 Adapter",
    0x1f37: "PERC H710 Mini (for blades)",
    0x1f38: "PERC H710 Mini (for monolithics)",
}
TARGET_SUBSYS = (0x1028, 0x1f35)
DEV_MEGARAID = 0x005b   # SAS2208 MegaRAID personality (Dell stock SBR)
DEV_SAS2308 = 0x0087    # personality set by BIGD1MOD / BIGB0MOD SBR


def _read(path, default=None):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return default


def _hex(path):
    v = _read(path)
    return int(v, 16) if v else None


def lspci_lsi_addresses():
    """`lspci -D -n -d 1000:` -> list of full PCI addresses."""
    out = subprocess.run(["lspci", "-D", "-n", "-d", "1000:"], capture_output=True,
                         text=True, check=True).stdout
    return [line.split()[0] for line in out.splitlines() if line.strip()]


def lspci_line(addr):
    r = subprocess.run(["lspci", "-D", "-nn", "-s", addr], capture_output=True, text=True)
    return r.stdout.strip()


class Card:
    def __init__(self, addr):
        base = os.path.join(SYSPCI, addr)
        self.addr = addr
        self.vendor = _hex(base + "/vendor")
        self.device = _hex(base + "/device")
        self.ss_vendor = _hex(base + "/subsystem_vendor")
        self.ss_device = _hex(base + "/subsystem_device")
        self.revision = _hex(base + "/revision")
        self.pci_class = _hex(base + "/class")
        drv = os.path.join(base, "driver")
        self.driver = os.path.basename(os.readlink(drv)) if os.path.islink(drv) else None
        self.iommu_group = (os.path.basename(os.readlink(base + "/iommu_group"))
                            if os.path.islink(base + "/iommu_group") else None)

    @property
    def name(self):
        if self.ss_vendor == 0x1028:
            return DELL_SUBSYS.get(self.ss_device, "Dell %04x" % (self.ss_device or 0))
        return "non-Dell %04x:%04x" % (self.ss_vendor or 0, self.ss_device or 0)

    @property
    def is_target(self):
        return (self.vendor == 0x1000 and self.device in (DEV_MEGARAID, DEV_SAS2308)
                and (self.ss_vendor, self.ss_device) == TARGET_SUBSYS)

    @property
    def personality(self):
        return {DEV_MEGARAID: "MegaRAID (Dell SBR)", DEV_SAS2308: "SAS2308 (IT SBR)"}.get(
            self.device, "unknown")

    def summary(self):
        return ("%s  %04x:%04x rev %02x  subsys %04x:%04x  %s  [%s]  driver=%s  iommu_group=%s"
                % (self.addr, self.vendor, self.device, self.revision or 0, self.ss_vendor or 0,
                   self.ss_device or 0, self.name, self.personality, self.driver or "none",
                   self.iommu_group or "none"))


def lsi_cards():
    return [Card(a) for a in lspci_lsi_addresses()]


def select_card(pci=None):
    """Return (card, all_cards, error)."""
    cards = lsi_cards()
    if pci:
        if not re.match(r"^[0-9a-f]{4}:[0-9a-f]{2}:[0-9a-f]{2}\.[0-7]$", pci):
            return None, cards, "--pci must look like 0000:06:00.0"
        sel = [c for c in cards if c.addr == pci]
        if not sel:
            return None, cards, "no LSI (1000:) device at %s" % pci
        card = sel[0]
    else:
        if not cards:
            return None, cards, "no LSI (vendor 1000) PCI device found by lspci"
        if len(cards) > 1:
            return None, cards, ("%d LSI devices found; pass --pci, and remove the others before "
                                 "flash" % len(cards))
        card = cards[0]
    if not card.is_target:
        return None, cards, ("%s is %s, not a PERC H710 Adapter (1028:1f35). H710 Mini, "
                             "H710P, H810 and others are refused." % (card.addr, card.name))
    return card, cards, None


def iommu_groups():
    try:
        return sorted(os.listdir("/sys/kernel/iommu_groups"), key=lambda x: int(x))
    except OSError:
        return []


def lockdown():
    v = _read("/sys/kernel/security/lockdown")
    if not v:
        return "none"
    m = re.search(r"\[(\w+)\]", v)
    return m.group(1) if m else v


def block_devices_on(addr):
    """Block devices whose sysfs path runs through this PCI function."""
    hits = []
    for name in sorted(os.listdir("/sys/block")):
        try:
            real = os.path.realpath(os.path.join("/sys/block", name))
        except OSError:
            continue
        if "/%s/" % addr in real:
            hits.append(name)
    return hits


def scsi_hosts_on(addr):
    base = os.path.join(SYSPCI, addr)
    try:
        return sorted(n for n in os.listdir(base) if n.startswith("host"))
    except OSError:
        return []


def driver_bound_devices(driver):
    d = "/sys/bus/pci/drivers/%s" % driver
    try:
        return sorted(n for n in os.listdir(d) if re.match(r"^[0-9a-f]{4}:", n))
    except OSError:
        return []


def module_loaded(mod):
    return os.path.isdir("/sys/module/%s" % mod) and os.path.exists("/sys/module/%s/refcnt" % mod)


def hugepages():
    nr = int(_read("/proc/sys/vm/nr_hugepages", "0") or 0)
    size = None
    free = None
    for line in (_read("/proc/meminfo", "") or "").splitlines():
        if line.startswith("Hugepagesize:"):
            size = int(line.split()[1])
        if line.startswith("HugePages_Free:"):
            free = int(line.split()[1])
    return nr, size, free


def cmdline():
    return _read("/proc/cmdline", "")


# ---------------------------------------------------------------- kit

def user_home():
    """Home of the invoking user, also under sudo (never /root by accident)."""
    import pwd
    u = os.environ.get("SUDO_USER")
    if u and u != "root":
        try:
            return pwd.getpwnam(u).pw_dir
        except KeyError:
            pass
    return os.path.expanduser("~")


DEFAULT_KIT = os.path.join(user_home(), "Documents", "Grok_Automation", "perc-lsirec")
DEFAULT_OUT = os.path.join(DEFAULT_KIT, "backups")
CACHE = os.path.join(user_home(), "Documents", "IndianaDell", ".cache", "perc-crossflash")
LINUX_ISO = os.path.join(CACHE, "extract", "PERC Mini Crossflashing", "deesh-Linux-v2.3.iso")
FREEDOS_ISO = os.path.join(CACHE, "extract", "PERC Mini Crossflashing", "deesh-FreeDOS-v2.5.iso")


class Kit:
    """Paths into an extracted Fohdeesha kit.

    Expected (what tonight's extraction produced):
      KIT/kit/root/lsiutil/lsiutil      (Linux ISO /root/lsiutil)
      KIT/kit/root/sas2flash            (Linux ISO /root/sas2flash)
      KIT/kit/root/H710/9207-8.bin      (D1)  9205-8e.bin (B0)
      KIT/sbr/BIG{D1,B0}{STK,MOD}.sbr   (FreeDOS image)
    """

    def __init__(self, root):
        self.root = os.path.abspath(os.path.expanduser(root))
        self.iso_root = os.path.join(self.root, "kit", "root")
        self.lsiutil = os.path.join(self.iso_root, "lsiutil", "lsiutil")
        self.sas2flash = os.path.join(self.iso_root, "sas2flash")

    def sbr_path(self, name):
        for d in (os.path.join(self.root, "sbr"), os.path.join(self.root, "dosfat"), "/tmp/dosfat"):
            p = os.path.join(d, name)
            if os.path.isfile(p):
                return p
        return os.path.join(self.root, "sbr", name)

    def rom_path(self):
        """BIG710.rom from the DOS kit: kit/rom, kit/sbr, kit/dosfat, /tmp/dosfat."""
        for d in (os.path.join(self.root, "rom"), os.path.join(self.root, "sbr"),
                  os.path.join(self.root, "dosfat"), "/tmp/dosfat"):
            p = os.path.join(d, sbrmod.ROM_NAME)
            if os.path.isfile(p):
                return p
        return os.path.join(self.root, "rom", sbrmod.ROM_NAME)

    def fw_path(self, rev):
        return os.path.join(self.iso_root, "H710", sbrmod.FIRMWARE[rev][0])

    def load_templates(self):
        """Return (templates dict, errors list)."""
        tpl, errs = {}, []
        for name in sbrmod.TEMPLATES:
            p = self.sbr_path(name)
            try:
                data = sbrmod.read_bytes(p)
            except OSError as e:
                errs.append("%s: %s" % (p, e.strerror))
                continue
            e = sbrmod.check_template(name, data)
            if e:
                errs.append("%s: %s" % (p, e))
            else:
                tpl[name] = data
        return tpl, errs

    def check(self, rev=None):
        """Return list of error strings (empty = kit usable for rev)."""
        errs = []
        _, terrs = self.load_templates()
        errs += terrs
        for tool in (self.lsiutil, self.sas2flash):
            if not os.access(tool, os.X_OK):
                errs.append("missing or not executable: %s" % tool)
        for r in ([rev] if rev else sbrmod.FIRMWARE):
            p = self.fw_path(r)
            try:
                d = sbrmod.sha256(sbrmod.read_bytes(p))
            except OSError as e:
                errs.append("%s: %s" % (p, e.strerror))
                continue
            if d != sbrmod.FIRMWARE[r][1]:
                errs.append("%s sha256 %s, expected %s" % (p, d, sbrmod.FIRMWARE[r][1]))
        return errs
