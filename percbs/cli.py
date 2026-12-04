"""perc-bs command line. See README.md."""
import argparse
import datetime
import os
import shlex
import shutil
import subprocess
import sys
import time

from . import hw
from . import sbr as sbrmod

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LSIREC = os.path.join(REPO, "lsirec", "lsirec-bs")
ME = os.path.join(REPO, "perc-bs")


class Abort(Exception):
    pass


# ---------------------------------------------------------------- helpers

def stamp():
    return datetime.datetime.now().strftime("%Y%m%d-%H%M%S")


def is_root():
    return os.geteuid() == 0


def sudo_hint(args_list):
    return "sudo " + shlex.join([ME] + args_list)


def need_root(argv):
    if not is_root():
        print("This step needs root. Run exactly:\n  " + sudo_hint(argv))
        raise SystemExit(2)


def give_to_user(path):
    """Under sudo, hand files back to the invoking user."""
    uid, gid = os.environ.get("SUDO_UID"), os.environ.get("SUDO_GID")
    if is_root() and uid and gid:
        try:
            os.chown(path, int(uid), int(gid))
        except OSError:
            pass


def outdir(args):
    d = os.path.abspath(os.path.expanduser(args.out))
    os.makedirs(d, exist_ok=True)
    give_to_user(d)
    return d


class Log:
    def __init__(self, path):
        self.path = path
        self.f = open(path, "a")
        give_to_user(path)

    def w(self, text):
        self.f.write(text + ("" if text.endswith("\n") else "\n"))
        self.f.flush()


def say(log, text):
    print(text)
    if log:
        log.w(text)


def run(argv, log=None, check=True, expect=None, refuse=None):
    """Run a non-interactive command, show and log its output."""
    say(log, "+ " + shlex.join(argv))
    r = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                       stderr=subprocess.STDOUT, text=True)
    sys.stdout.write(r.stdout)
    if log:
        log.w(r.stdout)
    if check and r.returncode != 0:
        raise Abort("command failed (exit %d): %s" % (r.returncode, shlex.join(argv)))
    if expect and expect not in r.stdout:
        raise Abort("expected %r in output of %s" % (expect, shlex.join(argv)))
    if refuse and refuse in r.stdout:
        raise Abort("found %r in output of %s" % (refuse, shlex.join(argv)))
    return r


def run_tty(argv, transcript, log=None):
    """Run an interactive LSI tool on the terminal, recording a transcript.

    lsiutil may prompt (e.g. 'Enter board identity filename, or RETURN for
    none'); stdin stays on the terminal so David can answer.
    """
    cmd = shlex.join(argv)
    say(log, "+ " + cmd)
    r = subprocess.run(["script", "-q", "-e", "-f", "-c", cmd, transcript])
    give_to_user(transcript)
    with open(transcript, errors="replace") as fh:
        text = fh.read()
    if log:
        log.w(text)
    return r.returncode, text


def lsirec_argv(pci, *op):
    return [LSIREC, pci] + list(op)


def need_lsirec():
    if not os.access(LSIREC, os.X_OK):
        raise Abort("%s not built. Run: make -C %s" % (LSIREC, shlex.quote(REPO)))


# ---------------------------------------------------------------- reports

def preflight(card, kit, rev=None, for_hostboot=False):
    """Read-only checks. Returns (errors, warnings)."""
    errs, warns = [], []
    if card is None:
        return ["no target card"], warns
    if card.vendor != 0x1000 or (card.ss_vendor, card.ss_device) != hw.TARGET_SUBSYS:
        errs.append("%s is not a PERC H710 Adapter (1028:1f35)" % card.addr)
    blk = hw.block_devices_on(card.addr)
    if blk:
        errs.append("block devices attached through %s: %s" % (card.addr, " ".join(blk)))
    hosts = hw.scsi_hosts_on(card.addr)
    if hosts:
        errs.append("SCSI hosts registered on %s: %s (driver in use)" % (card.addr, " ".join(hosts)))
    lk = hw.lockdown()
    if lk not in ("none",):
        errs.append("kernel lockdown is [%s]; sysfs BAR access will be refused" % lk)
    groups = hw.iommu_groups()
    if groups:
        msg = ("IOMMU is ON (%d groups in /sys/kernel/iommu_groups, card in group %s). "
               "hostboot needs it off: BIOS 'Enable VT for Direct I/O' off, or boot once with "
               "intel_iommu=off" % (len(groups), card.iommu_group or "?"))
        (errs if for_hostboot else warns).append(msg)
    nr, size, _ = hw.hugepages()
    if size != 2048:
        (errs if for_hostboot else warns).append("Hugepagesize is %s kB, lsirec hostboot needs 2048 kB" % size)
    for drv in ("megaraid_sas", "mpt3sas"):
        others = [a for a in hw.driver_bound_devices(drv) if a != card.addr]
        if others:
            errs.append("%s is bound to other devices (%s); refusing to unload it"
                        % (drv, " ".join(others)))
    if "iomem=relaxed" not in hw.cmdline():
        warns.append("kernel cmdline lacks iomem=relaxed (Fohdeesha ISO sets it). Only needed if "
                     "lsirec reports 'mmap bar1' errors.")
    kerrs = kit.check(rev)
    errs += ["kit: " + e for e in kerrs]
    return errs, warns


def print_cards(cards):
    if not cards:
        print("No LSI (vendor 1000) PCI devices found.")
    for c in cards:
        print("  " + c.summary())
        print("    " + hw.lspci_line(c.addr))


def cmd_status(args):
    kit = hw.Kit(args.kit)
    cards = hw.lsi_cards()
    print("LSI PCI devices (lspci -D -n -d 1000:):")
    print_cards(cards)
    card, _, err = hw.select_card(args.pci)
    if err:
        print("Target: NONE: " + err)
    else:
        print("Target: %s (%s)" % (card.addr, card.personality))
    errs, warns = preflight(card, kit, for_hostboot=True)
    print("IOMMU groups: %d   lockdown: %s   hugepages: nr=%d size=%s kB" % (
        len(hw.iommu_groups()), hw.lockdown(), *hw.hugepages()[:2]))
    print("Kit: %s" % kit.root)
    print("lsirec-bs: %s" % ("built" if os.access(LSIREC, os.X_OK) else "NOT BUILT (run make)"))
    for e in errs:
        print("BLOCKER: " + e)
    for w in warns:
        print("note: " + w)
    if not errs:
        print("No blockers for flash. Writes still need: sudo ./perc-bs flash ... --yes")
    print("\nNext read-only step (512-byte SBR backup):\n  " + sudo_hint((["--pci", args.pci] if args.pci else []) + ["probe"]))
    return 0


def cmd_kit(args):
    kit = hw.Kit(args.kit)
    if args.extract:
        if is_root():
            raise Abort("run kit --extract as your user, not root")
        extract_kit(kit)
    errs = kit.check()
    print("Kit root: " + kit.root)
    for name in sbrmod.TEMPLATES:
        print("  SBR  %-14s %s" % (name, kit.sbr_path(name)))
    for rev in sbrmod.FIRMWARE:
        print("  FW   %-14s %s" % (rev, kit.fw_path(rev)))
    print("  TOOL lsiutil        " + kit.lsiutil)
    print("  TOOL sas2flash      " + kit.sas2flash)
    for e in errs:
        print("ERROR: " + e)
    print("Kit OK (sha256 verified)" if not errs else "Kit NOT usable")
    return 0 if not errs else 1


def extract_kit(kit):
    """Extract the needed files from the Fohdeesha ISOs (user-level, no root)."""
    os.makedirs(kit.root, exist_ok=True)
    if not os.path.isdir(kit.iso_root):
        if not os.path.isfile(hw.LINUX_ISO):
            raise Abort("Linux ISO not found: " + hw.LINUX_ISO)
        run(["7z", "e", "-y", "-o" + kit.root, hw.LINUX_ISO, "live/filesystem.squashfs"])
        run(["unsquashfs", "-d", os.path.join(kit.root, "kit"),
             os.path.join(kit.root, "filesystem.squashfs"),
             "root/lsirec", "root/lsiutil", "root/H710", "root/sas2flash",
             "usr/local/bin/B0-H710", "usr/local/bin/D1-H710",
             "usr/local/bin/setsas", "usr/local/bin/info"])
    sbrdir = os.path.join(kit.root, "sbr")
    if not all(os.path.isfile(os.path.join(sbrdir, n)) for n in sbrmod.TEMPLATES):
        if not os.path.isfile(hw.FREEDOS_ISO):
            raise Abort("FreeDOS ISO not found: " + hw.FREEDOS_ISO)
        tmp = os.path.join(kit.root, "freedos-extract")
        run(["7z", "e", "-y", "-o" + tmp, hw.FREEDOS_ISO, "isolinux/good.img"])
        run(["7z", "e", "-y", "-o" + os.path.join(tmp, "img"), os.path.join(tmp, "good.img")])
        run(["7z", "e", "-y", "-o" + os.path.join(tmp, "fat"),
             os.path.join(tmp, "img", "0.fat")] + list(sbrmod.TEMPLATES) + ["BIGD1RVT.bat", "BIGB0RVT.bat",
                                                                           "BIGD1CRS.bat", "BIGB0CRS.bat"])
        os.makedirs(sbrdir, exist_ok=True)
        for n in sbrmod.TEMPLATES:
            dst = os.path.join(sbrdir, n)
            if not os.path.exists(dst):
                shutil.copy2(os.path.join(tmp, "fat", n), dst)


def cmd_identify(args):
    kit = hw.Kit(args.kit)
    tpl, terrs = kit.load_templates()
    for e in terrs:
        print("kit: " + e)
    data = sbrmod.read_bytes(args.file)
    info = sbrmod.identify(data, tpl)
    print(args.file)
    print(sbrmod.describe(info))
    return 0 if info["match"] or info["partial"] else 1


def read_sbr(card, path, size, log):
    run(lsirec_argv(card.addr, "readsbr", path, str(size)), log, expect="SBR saved to")
    give_to_user(path)
    return sbrmod.read_bytes(path)


def cmd_probe(args):
    """info + readsbr (512) + sha256 + identify. No halt, no write."""
    argv = (["--pci", args.pci] if args.pci else []) + ["probe"] + (["--size", str(args.size)] if args.size != 512 else [])
    need_root(argv)
    need_lsirec()
    card, cards, err = hw.select_card(args.pci)
    if err:
        print_cards(cards)
        raise Abort(err)
    kit = hw.Kit(args.kit)
    tpl, terrs = kit.load_templates()
    out = outdir(args)
    ts = stamp()
    log = Log(os.path.join(out, "probe-%s.log" % ts))
    say(log, "perc-bs probe %s  %s" % (ts, card.summary()))
    if hw.block_devices_on(card.addr):
        raise Abort("block devices on this controller; refusing even a read")
    run(lsirec_argv(card.addr, "info"), log)
    path = os.path.join(out, "sbr-%s-%s-%d.bin" % (card.addr.replace(":", "_"), ts, args.size))
    data = read_sbr(card, path, args.size, log)
    info = sbrmod.identify(data, tpl)
    say(log, "sha256 %s  %s" % (info["sha256"], path))
    with open(path + ".sha256", "w") as f:
        f.write("%s  %s\n" % (info["sha256"], os.path.basename(path)))
    give_to_user(path + ".sha256")
    for e in terrs:
        say(log, "kit: " + e)
    say(log, sbrmod.describe(info))
    if info["match"] and info["kind"] == "STK":
        say(log, "RESULT: stock Dell %s SBR, full %d bytes verified. flash will use %s."
            % (info["rev"], info["size"], sbrmod.template_name(info["rev"], "MOD")))
    elif info["match"] and info["kind"] == "MOD":
        say(log, "RESULT: IT (%s MOD) SBR already written. Use: flash --resume" % info["rev"])
    else:
        say(log, "RESULT: SBR not recognized as a full template; flash will refuse.")
    say(log, "Log: " + log.path)
    return 0


# ---------------------------------------------------------------- flash plan

class Step:
    def __init__(self, title, show, action=None, danger=False):
        self.title, self.show, self.action, self.danger = title, show, action, danger


def wait_for(card_addr, device_id, driver, seconds, log):
    say(log, "waiting up to %ds for %s to return as 1000:%04x with driver %s"
        % (seconds, card_addr, device_id, driver))
    t0 = time.time()
    while time.time() - t0 < seconds:
        if os.path.exists(os.path.join(hw.SYSPCI, card_addr, "device")):
            c = hw.Card(card_addr)
            if c.device == device_id and c.driver == driver:
                say(log, "  %s" % c.summary())
                return c
        time.sleep(2)
    c = hw.Card(card_addr) if os.path.exists(os.path.join(hw.SYSPCI, card_addr)) else None
    say(log, "  timeout; now: %s" % (c.summary() if c else "device not present"))
    return c


def build_plan(card, kit, rev, resume, out, ts, log):
    stk = kit.sbr_path(sbrmod.template_name(rev, "STK"))
    mod = kit.sbr_path(sbrmod.template_name(rev, "MOD"))
    size = sbrmod.TEMPLATES[sbrmod.template_name(rev, "STK")][2]
    fw = kit.fw_path(rev)
    pci = card.addr
    pre = os.path.join(out, "sbr-%s-%s-preflash-%d.bin" % (pci.replace(":", "_"), ts, size))
    flash_bak = os.path.join(out, "flash-%s-%s-before-erase.bin" % (pci.replace(":", "_"), ts))
    steps = []

    def unload():
        for m in ("megaraid_sas", "mpt3sas"):
            if hw.module_loaded(m):
                run(["modprobe", "-r", m], log)
    steps.append(Step("Unload megaraid_sas and mpt3sas if loaded (only this card uses them)",
                      "modprobe -r megaraid_sas; modprobe -r mpt3sas", unload))
    def unbind():
        # lsirec unbind exits 1 when it did unbind a driver, 0 when none was bound
        run(lsirec_argv(pci, "unbind"), log, check=False)
        if os.path.islink(os.path.join(hw.SYSPCI, pci, "driver")):
            raise Abort("a kernel driver is still bound to %s" % pci)
    steps.append(Step("Unbind any kernel driver from the card",
                      shlex.join(lsirec_argv(pci, "unbind")), unbind))

    want = "MOD" if resume else "STK"

    def backup_and_match():
        data = read_sbr(card, pre, size, log)
        tpl, _ = kit.load_templates()
        info = sbrmod.identify(data, tpl)
        say(log, sbrmod.describe(info))
        if info["match"] != sbrmod.template_name(rev, want):
            raise Abort("current SBR is not %s; nothing written. Stop."
                        % sbrmod.template_name(rev, want))
    steps.append(Step("Back up the full %d-byte SBR and require an exact %s match"
                      % (size, sbrmod.template_name(rev, want)),
                      shlex.join(lsirec_argv(pci, "readsbr", pre, str(size))), backup_and_match))
    steps.append(Step("Halt the IOP (HCB reset, IOC must stay RESET)",
                      shlex.join(lsirec_argv(pci, "halt")),
                      lambda: run(lsirec_argv(pci, "halt"), log, expect="IOC is RESET")))
    if not resume:
        steps.append(Step("WRITE IT-mode SBR %s (%d bytes), with read-back verify" % (os.path.basename(mod), size),
                          shlex.join(lsirec_argv(pci, "writesbr", mod)),
                          lambda: run(lsirec_argv(pci, "writesbr", mod), log, expect="SBR verify OK"),
                          danger=True))
        steps.append(Step("Verify SBR again against %s" % os.path.basename(mod),
                          shlex.join(lsirec_argv(pci, "verifysbr", mod)),
                          lambda: run(lsirec_argv(pci, "verifysbr", mod), log, expect="SBR MATCHES")))

    def huge():
        nr, _, _ = hw.hugepages()
        if nr < 16:
            say(log, "+ echo 16 > /proc/sys/vm/nr_hugepages")
            with open("/proc/sys/vm/nr_hugepages", "w") as f:
                f.write("16\n")
        nr, size_kb, free = hw.hugepages()
        say(log, "  nr_hugepages=%d size=%s kB free=%s" % (nr, size_kb, free))
        if not free:
            raise Abort("no free 2 MB hugepage; hostboot would fail")
    steps.append(Step("Reserve hugepages for the host-boot window",
                      "echo 16 > /proc/sys/vm/nr_hugepages   (only if below 16)", huge))

    def iommu_gate():
        g = hw.iommu_groups()
        if g:
            raise Abort("IOMMU groups present (%d); refusing hostboot" % len(g))
    steps.append(Step("Re-check /sys/kernel/iommu_groups is empty", "ls /sys/kernel/iommu_groups", iommu_gate))
    steps.append(Step("Host-boot LSI IT firmware %s from RAM (writes nothing to flash)" % os.path.basename(fw),
                      shlex.join(lsirec_argv(pci, "hostboot", fw)),
                      lambda: run(lsirec_argv(pci, "hostboot", fw), log, expect="IOC Host Boot successful"),
                      danger=True))
    steps.append(Step("Load mpt3sas", "modprobe mpt3sas", lambda: run(["modprobe", "mpt3sas"], log)))
    steps.append(Step("Remove and rescan the PCI device so the kernel sees the IT personality",
                      shlex.join(lsirec_argv(pci, "rescan")),
                      lambda: run(lsirec_argv(pci, "rescan"), log)))

    def wait_it():
        c = wait_for(pci, hw.DEV_SAS2308, "mpt3sas", 90, log)
        if not c or c.device != hw.DEV_SAS2308 or c.driver != "mpt3sas":
            raise Abort("card did not come back as 1000:0087 on mpt3sas. Flash NOT erased. "
                        "Power the machine off (cold), boot Ubuntu, then run: "
                        + sudo_hint(["flash", "--resume", "--sas-address", "<same>", "--yes"]))
        if hw.block_devices_on(pci):
            raise Abort("disks appeared on the controller; stop (SAS cables must be unplugged)")
        others = [x for x in hw.lsi_cards() if x.addr != pci]
        if others:
            raise Abort("another LSI device appeared; lsiutil -p1 would be ambiguous")
    steps.append(Step("Wait for 1000:0087 bound to mpt3sas (Fohdeesha sleeps 30 s)",
                      "poll /sys/bus/pci/devices/%s/{device,driver} up to 90 s" % pci, wait_it))

    def flash_backup():
        lk = kit.lsiutil
        rc, text = run_tty([lk, "-p1", "-a", "5", "-f", flash_bak, "46"],
                           flash_bak + ".typescript", log)
        if os.path.isfile(flash_bak) and os.path.getsize(flash_bak) > 0:
            give_to_user(flash_bak)
            say(log, "flash backup %d bytes sha256 %s" % (
                os.path.getsize(flash_bak), sbrmod.sha256(sbrmod.read_bytes(flash_bak))))
        else:
            say(log, "WARNING: flash upload produced no file; continuing (BIG710.rom is the revert image)")
    steps.append(Step("Upload whole flash to a file before erasing (read; failure is not fatal)",
                      shlex.join([kit.lsiutil, "-p1", "-a", "5", "-f", flash_bak, "46"]), flash_backup))

    def erase():
        rc, text = run_tty([kit.lsiutil, "-p1", "-a", "3,8,", "33"],
                           os.path.join(out, "lsiutil-erase-%s.typescript" % ts), log)
        if "Erase failed" in text or "Erasing..." not in text:
            raise Abort("lsiutil erase did not report success; do not reboot, read the typescript")
    steps.append(Step("ERASE flash (3 = FLASH, 8 = persistent manufacturing pages). Press Enter if asked for a board identity filename",
                      shlex.join([kit.lsiutil, "-p1", "-a", "3,8,", "33"]), erase, danger=True))

    def program():
        rc, text = run_tty([kit.lsiutil, "-p1", "-f", fw, "-y", "2"],
                           os.path.join(out, "lsiutil-flash-%s.typescript" % ts), log)
        if "Download failed" in text or "Verification succeeded" not in text:
            raise Abort("lsiutil firmware download did not report 'Verification succeeded'. "
                        "Do NOT power off. Re-run the same command by hand: "
                        + shlex.join([kit.lsiutil, "-p1", "-f", fw, "-y", "2"]))
    steps.append(Step("PROGRAM IT firmware %s into flash" % os.path.basename(fw),
                      shlex.join([kit.lsiutil, "-p1", "-f", fw, "-y", "2"]), program, danger=True))
    return steps


def cmd_flash(args):
    argv = (["--pci", args.pci] if args.pci else []) + ["flash"] + (["--resume"] if args.resume else [])
    kit = hw.Kit(args.kit)
    cards = hw.lsi_cards()
    card, _, err = hw.select_card(args.pci)
    if err:
        print_cards(cards)
        raise Abort(err)
    if len(cards) != 1:
        print_cards(cards)
        raise Abort("flash needs exactly one LSI device in the machine (lsiutil -p1 / sas2flash -c 0). Remove the others.")
    if not args.sas_address:
        raise Abort("--sas-address is required (16 hex digits from the card sticker or your notes). "
                    "The Dell SBR does not contain it and megacli cannot read it while the firmware is in FAULT.")
    sas = sbrmod.parse_sas_address(args.sas_address)
    rev = args.rev
    tpl, terrs = kit.load_templates()
    if terrs:
        raise Abort("kit SBR templates: " + "; ".join(terrs))
    if rev == "B0" and card.revision == 0x05:
        print("note: PCI revision 05; this card's SBR identified as D1 tonight.")
    errs, warns = preflight(card, kit, rev, for_hostboot=True)
    out = os.path.abspath(os.path.expanduser(args.out))
    ts = stamp()
    steps = build_plan(card, kit, rev, args.resume, out, ts, None)
    print("perc-bs flash plan: %s  rev %s  %s" % (card.addr, rev, "RESUME (SBR already MOD)" if args.resume else "FULL"))
    print("card: " + card.summary())
    print("SAS address to restore after reboot: %s" % sas)
    for i, s in enumerate(steps, 1):
        print("%2d. %s%s\n      %s" % (i, "[CHANGES CARD] " if s.danger else "", s.title, s.show))
    print("%2d. Power off (cold), boot Ubuntu again, then: %s" % (len(steps) + 1, sudo_hint(["setsas", "--sas-address", sas, "--yes"])))
    print("%2d. %s   (must show Firmware Product ID 0x2214 (IT) before any SAS cable goes on)"
          % (len(steps) + 2, sudo_hint(["verify"])))
    for w in warns:
        print("note: " + w)
    for e in errs:
        print("BLOCKER: " + e)
    if args.dry_run:
        print("\nDRY RUN: nothing was executed.")
        return 0 if not errs else 1
    if errs:
        raise Abort("preflight blockers; nothing executed")
    need_root(argv + ["--sas-address", sas, "--yes"])
    need_lsirec()
    out = outdir(args)
    log = Log(os.path.join(out, "flash-%s.log" % ts))
    steps = build_plan(card, kit, rev, args.resume, out, ts, log)
    want = "FLASH %s %s" % (rev, card.addr)
    if not args.yes:
        got = input("\nType exactly '%s' to start: " % want)
        if got.strip() != want:
            raise Abort("confirmation did not match; nothing executed")
    with open(os.path.join(out, "sas-address-%s.txt" % ts), "w") as f:
        f.write(sas + "\n")
    give_to_user(os.path.join(out, "sas-address-%s.txt" % ts))
    say(log, "perc-bs flash %s start %s; SAS address recorded %s" % (want, ts, sas))
    for i, s in enumerate(steps, 1):
        say(log, "\n== step %d/%d: %s" % (i, len(steps), s.title))
        s.action()
    say(log, "\nDONE. Flash programmed. Now: power off (cold), boot Ubuntu, then\n  %s\n  %s"
        % (sudo_hint(["setsas", "--sas-address", sas, "--yes"]), sudo_hint(["verify"])))
    say(log, "Fohdeesha: the first boot after crossflash may kernel-panic; power-cycle once more.")
    say(log, "Log: " + log.path)
    return 0


def it_card(args):
    cards = hw.lsi_cards()
    card, _, err = hw.select_card(args.pci)
    if err:
        print_cards(cards)
        raise Abort(err)
    if len(cards) != 1:
        raise Abort("exactly one LSI device required for sas2flash -c 0")
    if card.device != hw.DEV_SAS2308 or card.driver != "mpt3sas":
        raise Abort("%s is %s with driver %s; expected 1000:0087 on mpt3sas (IT)" % (
            card.addr, card.personality, card.driver))
    return card


def cmd_setsas(args):
    sas = sbrmod.parse_sas_address(args.sas_address)
    kit = hw.Kit(args.kit)
    print("Will run: %s -o -sasadd %s" % (kit.sas2flash, sas))
    if args.dry_run:
        return 0
    need_root(["setsas", "--sas-address", sas, "--yes"])
    it_card(args)
    if not args.yes:
        got = input("Type exactly 'SETSAS %s' to continue: " % sas)
        if got.strip() != "SETSAS %s" % sas:
            raise Abort("confirmation did not match; nothing executed")
    out = outdir(args)
    ts = stamp()
    log = Log(os.path.join(out, "setsas-%s.log" % ts))
    rc, text = run_tty([kit.sas2flash, "-o", "-sasadd", sas], os.path.join(out, "setsas-%s.typescript" % ts), log)
    if rc != 0:
        raise Abort("sas2flash -sasadd exit %d" % rc)
    return cmd_verify(args)


def cmd_verify(args):
    need_root(["verify"])
    kit = hw.Kit(args.kit)
    card = it_card(args)
    r = run([kit.sas2flash, "-c", "0", "-list"], check=False)
    pid = [l for l in r.stdout.splitlines() if "Firmware Product ID" in l]
    sasl = [l for l in r.stdout.splitlines() if "SAS Address" in l]
    print("card: " + card.summary())
    if pid and "0x2214" in pid[0] and "(IT)" in pid[0]:
        print("VERIFIED IT: %s | %s" % (pid[0].strip(), sasl[0].strip() if sasl else "no SAS line"))
        print("SAS cables may be attached now.")
        return 0
    print("NOT VERIFIED: Firmware Product ID line: %r. Do not attach SAS cables." % (pid[0] if pid else None))
    return 1


def cmd_restore_sbr(args):
    """Write a stock Dell SBR back (part of revert; firmware revert is DOS-only)."""
    kit = hw.Kit(args.kit)
    tpl, terrs = kit.load_templates()
    data = sbrmod.read_bytes(args.file)
    info = sbrmod.identify(data, tpl)
    print(sbrmod.describe(info))
    if not (info["match"] and info["kind"] == "STK"):
        raise Abort("restore-sbr only writes a file that exactly equals BIGD1STK.sbr or BIGB0STK.sbr")
    card, cards, err = hw.select_card(args.pci)
    if err:
        print_cards(cards)
        raise Abort(err)
    show = [shlex.join(lsirec_argv(card.addr, "unbind")), shlex.join(lsirec_argv(card.addr, "halt")),
            shlex.join(lsirec_argv(card.addr, "writesbr", os.path.abspath(args.file)))]
    print("Plan:\n  " + "\n  ".join(show))
    if args.dry_run:
        return 0
    if hw.block_devices_on(card.addr):
        raise Abort("block devices on this controller")
    need_root(["restore-sbr", "--file", os.path.abspath(args.file), "--yes"])
    need_lsirec()
    want = "RESTORE %s %s" % (info["rev"], card.addr)
    if not args.yes and input("Type exactly '%s': " % want).strip() != want:
        raise Abort("confirmation did not match")
    out = outdir(args)
    log = Log(os.path.join(out, "restore-sbr-%s.log" % stamp()))
    run(lsirec_argv(card.addr, "unbind"), log, check=False)
    if os.path.islink(os.path.join(hw.SYSPCI, card.addr, "driver")):
        raise Abort("a kernel driver is still bound to %s" % card.addr)
    run(lsirec_argv(card.addr, "halt"), log, expect="IOC is RESET")
    run(lsirec_argv(card.addr, "writesbr", os.path.abspath(args.file)), log, expect="SBR verify OK")
    say(log, "Stock SBR restored. Flash still holds whatever was last programmed; the Dell "
        "MegaRAID image (BIG710.rom) can only be put back with DOS: BIGD1RVT / BIGB0RVT.")
    return 0


# ---------------------------------------------------------------- main

def main(argv=None):
    p = argparse.ArgumentParser(prog="perc-bs", description="Dell PERC H710 Adapter -> LSI IT crossflash from Linux (no FreeDOS).")
    p.add_argument("--kit", default=hw.DEFAULT_KIT, help="extracted Fohdeesha kit (default %(default)s)")
    p.add_argument("--out", default=hw.DEFAULT_OUT, help="backups and logs (default %(default)s)")
    p.add_argument("--pci", help="PCI address, e.g. 0000:06:00.0 (default: the only LSI device)")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("status", help="read-only: cards, IOMMU, blockers (default)")
    k = sub.add_parser("kit", help="verify kit hashes; --extract pulls files from the ISOs")
    k.add_argument("--extract", action="store_true")
    i = sub.add_parser("identify", help="classify an SBR file (no hardware)")
    i.add_argument("file")
    for name in ("probe", "backup"):
        pr = sub.add_parser(name, help="root: lsirec info + readsbr (512) + sha256 + identify. Writes nothing to the card.")
        pr.add_argument("--size", type=int, choices=(256, 512), default=512)
    f = sub.add_parser("flash", help="root: full crossflash (default dry-run unless --yes or typed confirmation)")
    f.add_argument("--rev", choices=("D1", "B0"), default="D1")
    f.add_argument("--resume", action="store_true", help="SBR already MOD: hostboot + erase + program only (= D1-H710)")
    f.add_argument("--sas-address", help="16 hex digits to restore after flash (required)")
    f.add_argument("--dry-run", action="store_true")
    f.add_argument("--yes", action="store_true")
    s = sub.add_parser("setsas", help="root: sas2flash -o -sasadd after the post-flash reboot")
    s.add_argument("--sas-address", required=True)
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--yes", action="store_true")
    sub.add_parser("verify", help="root: sas2flash -c 0 -list, require 0x2214 (IT)")
    r = sub.add_parser("restore-sbr", help="root: write a stock Dell SBR back (revert helper)")
    r.add_argument("--file", required=True)
    r.add_argument("--dry-run", action="store_true")
    r.add_argument("--yes", action="store_true")
    args = p.parse_args(argv)
    cmd = args.cmd or "status"
    fn = {"status": cmd_status, "kit": cmd_kit, "identify": cmd_identify, "probe": cmd_probe,
          "backup": cmd_probe, "flash": cmd_flash, "setsas": cmd_setsas, "verify": cmd_verify,
          "restore-sbr": cmd_restore_sbr}[cmd]
    try:
        return fn(args)
    except Abort as e:
        print("ABORT: %s" % e, file=sys.stderr)
        return 1
    except ValueError as e:
        print("ERROR: %s" % e, file=sys.stderr)
        return 1
