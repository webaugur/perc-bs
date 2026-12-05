---
title: "perc-bs 1.1 Manual"
subtitle: "Building the tools, extracting the Fohdeesha kit, and crossflashing a Dell PERC H710 Adapter (D1) to LSI IT firmware from Linux"
author: "David L Norris"
date: "Release 1.1, December 2026"
---

# IMPORTANT NOTICE: READ BEFORE ANYTHING ELSE {-}

**NO WARRANTY.** This software, and this document, are provided "AS IS", without warranty of any kind, express or implied, including but not limited to the warranties of merchantability, fitness for a particular purpose, accuracy, and non-infringement. The licence that governs this repository is the file `LICENSE` (2-clause BSD, Copyright (c) 2026 David L Norris). Nothing in this notice changes or replaces it; this notice only states the practical consequences in plain terms. If this notice and `LICENSE` ever differ, `LICENSE` controls.

**USE AT YOUR OWN RISK.** To the maximum extent permitted by applicable law, the authors and contributors are not liable for any damage, loss of data, loss of use, cost of repair or replacement, or any other direct, indirect, incidental, special, exemplary, or consequential loss arising from the use of, or inability to use, this software or document, however caused and on any theory of liability, even if advised of the possibility of such loss.

**THIS PROCEDURE ERASES AND REPLACES THE CONTROLLER'S FIRMWARE.** It can permanently destroy ("brick") the card, leave the computer unable to start, destroy RAID configuration and metadata, and **destroy data on any disk attached to the card**. It is not reversible by this software. A power loss, crash, or reset while flash is being erased or programmed can leave the card unusable.

**Before you start:**

1. **Disconnect every SAS and SATA data cable from the card.** Do not attach disks to the card until `./perc-bs verify` reports `Firmware Product ID : 0x2214 (IT)`. Do not run this against a controller that holds data you need, unless you have a verified, separate copy of that data.
2. Remove the battery (BBU) from the card.
3. **Do not power off, reboot, suspend, or interrupt (Ctrl-C) while a step is erasing or programming.** Use a machine on stable power; a UPS is advisable.
4. Read the whole of this manual first. Run `--dry-run` first. Stop at the first thing you do not understand.

**Scope.** This is for one card only: the **full-size Dell PERC H710 Adapter** (LSI SAS2208, PCI `1000:005b`, subsystem `1028:1f35`), revision D1 (revision B0 is implemented but has never been run on hardware). **Do not use it on an H710 Mini, H710P, H810, H310, or any other card, and never use the `p16-*` firmware files.** The tools refuse those cards, and you must not try to defeat the refusal. **Verify the flash chip's size (CFI) before writing any image that might not fit it:** `BIG710.rom` does **not** fit a 16 MB chip, which is the chip on the D1 card this was developed on.

**Unofficial, unaffiliated, third-party firmware.** Crossflashing a Dell PERC to LSI IT firmware is unofficial, is not supported by Dell, LSI, Broadcom, or any hardware or software vendor, and may void your warranty or support entitlement. The firmware, the utilities (`lsiutil`, `sas2flash`), the SBR images, `BIG710.rom`, and `megarec.exe` are **not** part of this repository and are **not** supplied by it. You must obtain them yourself, and you alone are responsible for complying with the licences and terms that apply to them. The code in this repository is an independent re-creation. It is **not** affiliated with, authorised by, sponsored by, or endorsed by Dell Technologies, LSI, Broadcom, Fohdeesha, or the authors of `lsirec`. Dell, PERC, LSI, Broadcom, and other names are the property of their owners and are used only to identify the products concerned.

**No professional advice.** This document is technical documentation, not legal advice and not a guarantee of any result. By using the software you accept all risk.

\newpage

\tableofcontents

\newpage

# 1. What this is, and what is in git

`perc-bs` crossflashes a Dell PERC H710 Adapter (D1) to LSI IT firmware from Ubuntu, without FreeDOS. It reproduces the Fohdeesha full-size H710 procedure (DOS `BIGD1CRS`, then Linux `D1-H710` and `setsas`).

## 1.1 Our code (in git; this repository)

| Path | What it is |
|---|---|
| `perc-bs`, `percbs/` | The command-line front end (Python 3, standard library only). It checks the card, builds a plan, asks for confirmation, and calls the tools below. |
| `lsirec/lsirec.c` → `lsirec/lsirec-bs` | Fork of marcan/lsirec (2-clause BSD; see `lsirec/LICENSE`). Adds `readsbr [256\|512]`, size-aware `writesbr` with read-back verify, and `verifysbr`. |
| `megarec/megarec-bs.c` → `megarec/megarec-bs` | A Linux port of the parts of DOS `megarec.exe` that were reverse-engineered: `prepare`, `identify` (CFI), `dump`, `cleanflash ERASE [image]`, `imageinfo`. See `megarec/PORTING.md`. |
| `megarec/dump-window.py` | A window-only flash dump. It sends no CFI, erase, or program command. |
| `tests/`, `Makefile` | Unit tests and a software model of the flash chip. The tests never touch PCI. |

## 1.2 Not in git; you must extract or obtain it, and must never commit it

| File | Used for | Comes from |
|---|---|---|
| `9207-8.bin` (D1) and `9205-8e.bin` (B0) | LSI IT firmware | Linux ISO `/root/H710/` |
| `lsiutil` | Erases and programs flash through the host-booted IT firmware | Linux ISO `/root/lsiutil/lsiutil` |
| `sas2flash` | Sets and verifies the SAS address | Linux ISO `/root/sas2flash` |
| `BIGD1STK.sbr`, `BIGD1MOD.sbr` (512 bytes) | Stock and IT-mode serial boot record (D1) | FreeDOS ISO |
| `BIGB0STK.sbr`, `BIGB0MOD.sbr` (256 bytes) | Same, for revision B0 | FreeDOS ISO |
| `BIG710.rom` | The Dell MegaRAID image `BIGD1RVT` programs. See section 7: it does not fit a 16 MB chip | FreeDOS ISO |
| `megarec.exe` (optional) | Only the tests that pin instruction bytes use it | FreeDOS ISO |
| the two ISOs and the ZIP | Source of all of the above | Fohdeesha (section 4) |

`.gitignore` already excludes `*.bin *.rom *.exe *.sbr`, `p16-*`, `9205-8e*`, `9207-8*`, `BIG710*`, dumps, backups, and logs. Run `git status` before every commit.

# 2. Requirements

An x86-64 Linux machine (developed on Ubuntu 26.04), the target card in a PCIe slot, and root (`sudo`) for the steps that touch the card. Extraction and the build run as your normal user. Do not run them as root.

```bash
sudo apt install build-essential python3 pciutils util-linux unzip squashfs-tools p7zip-full
```

* `7z` must be on `PATH`. On a current Ubuntu the package that provides it may be named `7zip` instead of `p7zip-full`; either is fine. Check with `command -v 7z unsquashfs`.
* `lspci` (pciutils), and `script` (util-linux) are used at run time. `script` records the `lsiutil` transcripts.
* Roughly 2 GB of free disk: the ZIP (0.6 GB), the two ISOs unzipped from it (0.65 GB), and the extracted kit (0.62 GB, which includes a copy of the Linux `filesystem.squashfs`).

# 3. Build

```bash
git clone git@github.com:webaugur/perc-bs.git      # the repository is private; use your own access
cd perc-bs
make
make test
```

`make` builds `lsirec/lsirec-bs`, `megarec/megarec-bs`, and `megarec/megarec-bs-sim` (the software model used by the tests). `make test` runs the unit tests with no hardware and no root. On Tower5810 the same two commands are run through the local build wrapper:

```bash
~/Documents/IndianaDell/bin/run-build -- make
~/Documents/IndianaDell/bin/run-build -- make test
```

(`run-build [-m MEM] [-j JOBS] -- command`.) Tests that need the kit are skipped when it is absent. To point them at a kit elsewhere: `make test KIT=/path/to/kit`. To enable the tests that read `megarec.exe`: `PERC_BS_MEGAREC=/path/megarec.exe make test`.

\newpage

# 4. Getting the kit (the firmware and tools)

## 4.1 Where to download it

The firmware and tools are distributed by Fohdeesha as one ZIP containing two ISOs.

| | |
|---|---|
| Guide page | <https://fohdeesha.com/docs/perc.html> |
| ZIP download | <https://fohdeesha.com/docs/store/perc/perc-crossflash-v2.6.zip> (the link on the guide page is the relative `store/perc/perc-crossflash-v2.6.zip`) |
| Version on the page | `v2.6`, "ZIP Updated: 11-17-2025" |
| MD5 published on the page | `3fa29fe46b879058b3a8db9181cb519e` |
| Size | 609013096 bytes |
| Full-size H710 (D1) guide | <https://fohdeesha.com/docs/H710-D1-full.html> |

Checked on 2026-12-04: the guide page lists the version and MD5 above; the ZIP URL answered HTTP 200 with `content-length: 609013096`; a fresh download of it had MD5 `3fa29fe46b879058b3a8db9181cb519e`, identical to the copy used on Tower5810. The SHA-256 of that ZIP, computed locally (the page does not publish one), is `9f4ed025eedb78fd97666cfaf1b000a99d79ce4e19ee6147216c0044c3dced6d`. If Fohdeesha publishes a newer ZIP later, its contents will differ and the hashes below may no longer match; this manual has only been verified against v2.6.

**Firmware origin.** `9207-8.bin` and `9205-8e.bin` are the LSI IT firmware images Fohdeesha packages in the Linux ISO. The firmware reports itself as `MPTFW-20.00.07.00-IT`. This manual did not locate or verify an original LSI or Broadcom download page for them, and gives none. Fohdeesha's guide also says the revert image comes from the Dell update `21.3.5-0002,A09` (Dell's page, as linked from the guide: `https://www.dell.com/support/home/us/en/04/drivers/driversdetails?driverid=9mhj5&`; not checked here).

Download and verify (into your own directory, never into the git tree):

```bash
mkdir -p ~/Downloads && cd ~/Downloads
curl -fL -O https://fohdeesha.com/docs/store/perc/perc-crossflash-v2.6.zip
md5sum perc-crossflash-v2.6.zip        # must print 3fa29fe46b879058b3a8db9181cb519e
```

The ZIP contains `PERC Mini Crossflashing/` with `deesh-FreeDOS-v2.5.iso`, `deesh-Linux-v2.3.iso` and `v2.6.txt` (release notes). The ISO names are older than the ZIP version; that is how Fohdeesha ships them. SHA-256 of the two ISOs as extracted from that ZIP on Tower5810:

\begingroup\renewcommand{\tablefs}{\scriptsize}

| ISO | Bytes | SHA-256 |
|------------|-------|-------------------------------|
| `deesh-FreeDOS-v2.5.iso` | 60817408 | `0c1bd52fcd34f89948e8761c60e4a1ff0d41263ba8bbb78adb497a1e58268e9e` |
| `deesh-Linux-v2.3.iso` | 586153984 | `a28628603f6466ca41eb1b58be41144aee9ba92fcce38d62ee3f62d997e7b469` |

\endgroup

## 4.2 Put the ISOs where `perc-bs` looks for them

The ISO location is compiled into `percbs/hw.py` (`LINUX_ISO`, `FREEDOS_ISO`); there is no option to change it. It is, relative to the home directory of the user who runs `kit --extract`:

```
~/Documents/IndianaDell/.cache/perc-crossflash/extract/PERC Mini Crossflashing/deesh-Linux-v2.3.iso
~/Documents/IndianaDell/.cache/perc-crossflash/extract/PERC Mini Crossflashing/deesh-FreeDOS-v2.5.iso
```

Create it by unzipping into `.../extract`:

```bash
mkdir -p ~/Documents/IndianaDell/.cache/perc-crossflash/extract
unzip ~/Downloads/perc-crossflash-v2.6.zip -d ~/Documents/IndianaDell/.cache/perc-crossflash/extract
ls -l "$HOME/Documents/IndianaDell/.cache/perc-crossflash/extract/PERC Mini Crossflashing/"
sha256sum "$HOME/Documents/IndianaDell/.cache/perc-crossflash/extract/PERC Mini Crossflashing/"*.iso
```

## 4.3 Extract the kit

Run as your normal user (the tool refuses to run `kit --extract` as root):

```bash
cd ~/path/to/perc-bs
./perc-bs kit --extract
./perc-bs kit
```

The default kit directory is `~/Documents/Grok_Automation/perc-lsirec`. To use another, give `--kit` **before** the subcommand, and use the same value on every later command:

```bash
./perc-bs --kit ~/perc-kit kit --extract
./perc-bs --kit ~/perc-kit kit
```

`kit --extract` does exactly this (the same commands can be run by hand):

```bash
K=~/Documents/Grok_Automation/perc-lsirec                       # your kit directory
ISO="$HOME/Documents/IndianaDell/.cache/perc-crossflash/extract/PERC Mini Crossflashing"

# Linux ISO -> kit/root/{lsiutil,sas2flash,H710,lsirec} and kit/usr/local/bin
7z e -y -o"$K" "$ISO/deesh-Linux-v2.3.iso" live/filesystem.squashfs
unsquashfs -d "$K/kit" "$K/filesystem.squashfs" \
    root/lsirec root/lsiutil root/H710 root/sas2flash \
    usr/local/bin/B0-H710 usr/local/bin/D1-H710 usr/local/bin/setsas usr/local/bin/info

# FreeDOS ISO -> kit/sbr/*.sbr and kit/rom/BIG710.rom
T="$K/freedos-extract"
7z e -y -o"$T" "$ISO/deesh-FreeDOS-v2.5.iso" isolinux/good.img
7z e -y -o"$T/img" "$T/good.img"
7z e -y -o"$T/fat" "$T/img/0.fat" BIGD1STK.sbr BIGD1MOD.sbr BIGB0STK.sbr BIGB0MOD.sbr \
    BIGD1RVT.bat BIGB0RVT.bat BIGD1CRS.bat BIGB0CRS.bat BIG710.rom
mkdir -p "$K/sbr" "$K/rom"
cp "$T"/fat/BIG*.sbr "$K/sbr/"
cp "$T/fat/BIG710.rom" "$K/rom/"
```

The 7-Zip extraction of `good.img` prints a few files (`0.fat`, `1.img`); `0.fat` is the FAT16 volume (label `DEESH`) that holds the DOS files. The step is skipped if `kit/root` already exists (Linux part) or if all four SBR files and `rom/BIG710.rom` already exist (FreeDOS part).

This extraction was repeated on 2026-12-04 from the ZIP above into an empty home directory using `./perc-bs kit --extract`; it finished with `Kit OK (sha256 verified)` and produced the hashes in section 4.4.

## 4.4 What ends up where, and what is verified

\begingroup\renewcommand{\tablefs}{\scriptsize}

| Kit path (source) | SHA-256 | `./perc-bs kit` checks |
|-----------------|---------------------------------------|-----------|
| `sbr/BIGD1STK.sbr` (512 B; FreeDOS `0.fat`) | `529b6262255bd8e7bc788bc9fd7eb1e764ea2135b6a9b4a2d5b047dc90aaf39f` | yes |
| `sbr/BIGD1MOD.sbr` (512 B; FreeDOS `0.fat`) | `c4037bbf902f08d62cd41fbd6c8627255643fb1d90abab26351fb98f95aac128` | yes |
| `sbr/BIGB0STK.sbr` (256 B; FreeDOS `0.fat`) | `147c4664ae486e03e7657fba53bc2680a05aa40b88730fa0d64f922b0e0e3c0c` | yes |
| `sbr/BIGB0MOD.sbr` (256 B; FreeDOS `0.fat`) | `e1669af34d0b5ec49be6464e63c96f076fa714ba2670fa05173dd2847dc33584` | yes |
| `kit/root/H710/9207-8.bin` (D1; Linux ISO) | `f4d63f00cab79042127b1af8aa09225be6d6f53aa925483f2401fd6c752f4970` | yes |
| `kit/root/H710/9205-8e.bin` (B0; Linux ISO) | `626e7bef909901646f0165fdbd2e3a8ea77d5c7421594926bfdb1374635cdac2` | yes |
| `rom/BIG710.rom` (4718592 B; FreeDOS `0.fat`) | `1a07b5c07f57c5bbb005357077121a6c40fc3368780d7556d519e7d7190db705` | hash enforced by `revert` |
| `kit/root/lsiutil/lsiutil` (Linux ISO) | `4ed9ad49bc8fcc85337f9a2fc27189432bb8584a761f9d70bf9ced3e243b51e6` | executable bit only |
| `kit/root/sas2flash` (Linux ISO) | `3197fea4a60a694cf49a7b2eedc25cade7960bb076d519689e2299e68176824a` | executable bit only |

\endgroup

The first six hashes are built into `percbs/sbr.py`; a wrong or missing file stops the tool. The `lsiutil` and `sas2flash` hashes are what was observed in this extraction; the tool does not enforce them. The kit also contains `kit/root/H710/p16-9205-8e.bin` and `p16-9207-8.bin`: **never use the `p16-*` files**; `perc-bs` does not.

`kit/root/lsirec/` and `kit/usr/local/bin/*` (Fohdeesha's `D1-H710`, `B0-H710`, `setsas`, `info` scripts) are extracted for reference. `perc-bs` runs its own `lsirec-bs` built from this repository, not the ISO's `lsirec`.

Expected `./perc-bs kit` output ends with `Kit OK (sha256 verified)`. Anything else prints `ERROR:` lines naming the file and the expected hash.

## 4.5 Optional: `megarec.exe`, for the instruction-pinning tests

```bash
K=~/Documents/Grok_Automation/perc-lsirec
7z e -y -o"$K/dosfat" "$K/freedos-extract/img/0.fat" megarec.exe
sha256sum "$K/dosfat/megarec.exe"
# c31fa6c895fde48a8d68f1b425fe8aad008095c439b441bd54a1cb12bcf0102d  (MegaRAID HWR Controller Recovery 01.02-008)
make test
```

`make test` finds it in `$KIT/dosfat/megarec.exe`. Without it, those tests are skipped.

## 4.6 Using the kit on another machine

Either of these works.

1. **Copy the extracted kit.** Copy the whole kit directory (about 620 MB; `filesystem.squashfs` and `freedos-extract/` are not needed afterwards and can be deleted) to the other machine, for example to `~/perc-kit`, and run `./perc-bs --kit ~/perc-kit kit`. It must print `Kit OK (sha256 verified)`. Keep the layout in section 4.4. Transfer it over your own trusted channel; do not put it in git, in a public bucket, or in a release.
2. **Re-extract.** Copy only the ZIP (or the two ISOs), follow sections 4.1 to 4.3 on the other machine, and run the same two commands.

Under `sudo`, `perc-bs` resolves the default paths from the invoking user's home (`SUDO_USER`), not `/root`. If you pass `--kit`, use an absolute path or `~/...`.

\newpage

# 5. Procedure for a D1 H710 Adapter (summary; `README.md` has the full step list)

Only after reading the notice at the top of this manual.

## 5.1 Preconditions

* Exactly one LSI PCI device in the machine (the tool refuses otherwise). The target is `1000:005b`, subsystem `1028:1f35`, PCI revision 05 on the tested card.
* **No disks cabled to the card. BBU removed. No SAS attached until section 5.6.**
* **IOMMU / VT-d off for this boot** (`hostboot` DMAs from a hugepage). Check: `ls /sys/kernel/iommu_groups | wc -l` must print `0`. The tool refuses otherwise.
* Do not enable Legacy Option ROMs. Do not use the Mini or `p16` firmware.

## 5.2 Look first, change nothing

```bash
./perc-bs                         # status: cards, IOMMU, kit, blockers
sudo ./perc-bs probe              # reads the 512-byte SBR; must match BIGD1STK.sbr exactly
```

The SBR is **512 bytes on D1** (the size follows megarec's rule: PCI revision 3 or higher means 512; this card is revision 05). `probe` writes a backup and `.sha256` into `<kit>/backups/` and changes nothing on the card.

## 5.3 Check the flash chip size (CFI) before any erase

The card must be unbound from its driver first; `flash-id` prints the exact `unbind` command if needed.

```bash
sudo ./lsirec/lsirec-bs 0000:06:00.0 unbind
sudo ./perc-bs flash-id
```

On the D1 card this was developed on, this reported: CFI `QRY` found at stride 2, primary command set `0x0002` (AMD/Fujitsu), device size `2^24` = 16777216 bytes, one erase region of 128 x 131072 bytes (**16 MB**). If `CFI Query failed` appears, the controller is probably not yet prepared: on the tested card, `identify` and `dump` alone did not enter CFI, while running `prepare` first and then `identify` did (CFI `0x98` accepted at the even address `0xAA`, stride 2):

```bash
sudo ./megarec/megarec-bs 0000:06:00.0 prepare     # diag unlock + IOP 0xc20c2200 / 0xc20c2060; no CFI, no erase, no program
sudo ./perc-bs flash-id
```

**Stop if the chip is not AMD command set `0x0002`, or its size is not what the image you intend to write needs.** `megarec-bs` supports only command set 2 and refuses anything else before erasing.

## 5.4 Save the flash before it is erased

`flash --cleanflash` (below) dumps the flash first. You can also take a window-only dump (no CFI commands) yourself. The window must already be enabled by a prior `prepare` or `identify`:

```bash
sudo python3 ./megarec/dump-window.py 0000:06:00.0 ~/perc-flash-window.bin 16777216
sha256sum ~/perc-flash-window.bin
```

The size argument defaults to 33554432 (32 MiB); pass the CFI size (16777216 for this card). Never overwrites an existing file.

## 5.5 Dry run, then flash

The SAS address is not stored in the Dell firmware and is lost by the erase. Use the sticker on the card (16 hex digits). If there is no sticker, any unique address works; the tested card was given Fohdeesha's example `500605b123456777` because it had no readable sticker. This tool never invents one.

```bash
./perc-bs flash --cleanflash --dry-run --sas-address 500605b0XXXXXXXX
sudo ./perc-bs flash --cleanflash --sas-address 500605b0XXXXXXXX
```

The typed confirmation is `FLASH D1 0000:06:00.0` (with your PCI address). The run, in order: unload `megaraid_sas`/`mpt3sas`; unbind; back up the SBR and require an exact `BIGD1STK.sbr` match; dump the flash; two `megarec-bs cleanflash ERASE` passes (sector erases; the tested 16 MB chip takes a couple of minutes per pass); halt; write `BIGD1MOD.sbr` and verify it; reserve hugepages; `hostboot 9207-8.bin`; rescan until `1000:0087` binds `mpt3sas`; `lsiutil` upload, erase, and program `9207-8.bin`; it ends with `DONE`. The first destructive step is the first `megarec-bs cleanflash ERASE`, not the SBR write.

Differences from Fohdeesha's DOS/Linux scripts that you should know:

* The tool does **not** reboot between the `BIGD1MOD.sbr` write and `hostboot`; Fohdeesha's `BIGD1CRS` flow reboots into Linux in between. The tool continues in the same run.
* The `flash --cleanflash` flash dump (step 4) is a CFI dump and does not call `prepare`. If it stops with `CFI Query failed`, nothing has been erased; run the `prepare` command from section 5.3 and start again. Do not force it.
* Without `--cleanflash`, the tool skips the DOS-style clean and relies on `lsiutil`'s own erase.

**Do not power off, reboot, or press Ctrl-C from the first erase until `DONE`.** If a step fails after the SBR has been changed to `MOD` but before `lsiutil` has finished programming, do not power off; keep the log (`<kit>/backups/flash-<time>.log`) and the typescripts.

## 5.6 Cold power cycle, SAS address, verify

When `DONE` is printed: shut down, **remove power completely**, start again.

```bash
sudo ./perc-bs setsas --sas-address 500605b0XXXXXXXX --yes
sudo ./perc-bs verify
```

`verify` passes only on `Firmware Product ID : 0x2214 (IT)`. **Attach SAS/SATA cables only after it does.** Fohdeesha notes that the first boot after the crossflash can kernel-panic; if it does, power-cycle once more.

On the tested card this ended with: `Firmware Product ID : 0x2214 (IT)`, `Firmware Version : 20.00.07.00`, `NVDATA Version : 14.01.00.06`, `NVDATA Product ID : SAS9207-8i`, `SAS Address : 500605b-1-2345-6777`, `BIOS Version : N/A`, `UEFI BSD Version : N/A` (so the card has no option ROM and the machine will not boot from disks on it), device `1000:0087` bound to `mpt3sas`. Tool versions seen: `sas2flash` 20.00.00.00 (2014.09.18), `lsiutil` 1.72 (Sep 09, 2014).

# 6. What has and has not been proven

All times below are America/Indianapolis (EST). This section records only what was observed on the one card named in 6.1, from the `perc-bs` logs under `~/Documents/Grok_Automation/perc-lsirec/backups/`, the kernel log, and the `fio` run saved in `~/Documents/Grok_Automation/sastest-bench/`.

## 6.1 Tested hardware

\begingroup\renewcommand{\tablefs}{\scriptsize}

| | |
|---|---|
| Machine | Dell Precision T5810 (Tower5810), Ubuntu 26.04 LTS |
| Slot / PCI | slot 5, `0000:06:00.0` |
| Card | Dell PERC H710 Adapter, LSI SAS2208 (D1), PCI revision 05, subsystem `1028:1f35` |
| Board label | `CN-0VM02C-75435-3C0-01UE-A03` |
| Before the flash | Dell MegaRAID firmware, IOC fault `0x40000`. The option ROM froze POST, which is why this tool is all-Linux. PCI ID `1000:005b` |
| Flash chip | 16 MB, CFI primary command set `0x0002` (AMD/Fujitsu), one erase region of 128 x 131072 bytes. CFI query failed until `megarec-bs prepare` had been run. **`BIG710.rom` does not fit and must never be programmed onto this chip.** |
| SBR | Full 512-byte read: exact match for Fohdeesha `BIGD1STK.sbr` (I2C `0x54`, EEPROM type 1). There was no readable SAS-address sticker; the SBR SAS field was zero. |

\endgroup

## 6.2 Crossflash performed

On 2026-12-04, `perc-bs flash --cleanflash` was run against this card (log `flash-20261204-121002.log`).

* 09:47:53 — `probe`: exact `BIGD1STK.sbr` match, 512 bytes.
* 12:10:02 — flash started; SAS address recorded as Fohdeesha's example `500605b123456777` (chosen because the card had no readable sticker, so later dumps match the Fohdeesha docs).
* The run included: SBR backup with exact STK match; CFI dump of the 16 MB chip; two `megarec-bs cleanflash ERASE` passes (both completed 16 MB); `halt`; write of `BIGD1MOD.sbr` with read-back verify, then a second `verifysbr` match; `hostboot` of `9207-8.bin` (809436 bytes, `IOC Host Boot successful`); rescan, after which the device returned as `1000:0087` bound to `mpt3sas` (subsystem still `1028:1f35`).
* 12:13:24–12:13:34 — `lsiutil` uploaded the whole 16 MB flash (`Complete (all sections)`) before its own erase.
* 12:13:34–12:15:02 — `lsiutil` erased FLASH and persistent manufacturing pages.
* 12:15:02–12:15:16 — `lsiutil` programmed `9207-8.bin` (`MPTFW-20.00.07.00-IT`); `Download succeeded`, `Verification succeeded`.
* After a cold power cycle, `perc-bs setsas --sas-address 500605b123456777` ran `sas2flash -o -sasadd` at 12:24:38–12:24:48 (exit 0, `SAS Address Successfully Programmed`, adapter reset). `setsas` then runs `verify`. The flash was finished at about 12:25.

`verify` / `sas2flash -c 0 -list` on this card reported:

* `Firmware Product ID : 0x2214 (IT)`
* `Firmware Version : 20.00.07.00`
* `NVDATA Version : 14.01.00.06`
* `NVDATA Product ID : SAS9207-8i`
* `SAS Address : 500605b-1-2345-6777`
* `BIOS Version : N/A`, `UEFI BSD Version : N/A` (no option ROM; the machine will not boot from disks on this card)
* PCI `1000:0087`, driver `mpt3sas`

Tool versions: `sas2flash` 20.00.00.00 (2014.09.18), `lsiutil` 1.72 (Sep 09, 2014).

## 6.3 What is proven, and what is not

Proven on this card: `megarec-bs prepare`; `megarec-bs identify` (CFI as in 5.3); 512-byte SBR read, write, and verify on this EEPROM (I2C `0x54`, 16-bit addressing); `flash --cleanflash` as logged above, including two no-image `megarec-bs cleanflash ERASE` passes, `hostboot`, and the device coming back as `1000:0087` on `mpt3sas` in the same run (no intervening reboot); `lsiutil` program with verification; `setsas` and `verify` showing `0x2214 (IT)`.

Not proven on hardware: `megarec-bs cleanflash ERASE <image>` (image programming) and `perc-bs revert`. They have been tested only against the software flash model in `tests/`. `revert` cannot work on this 16 MB chip (section 7). Revision B0 has never been run on hardware. Other cards were never tested and are refused.

## 6.4 Attached disks (520-byte sectors)

SAS cables were attached only after `0x2214 (IT)` was verified. At 18:00:35–18:00:36 on 2026-12-04 the kernel attached two HITACHI `HUS72303CLAR3000` (rev C442) enterprise SAS disks on this adapter (`scsi 8:0:0:0` = `/dev/sdd`, `scsi 8:0:1:0` = `/dev/sde`). Both reported `Unsupported sector size 520`, `Medium format corrupted`, and a capacity of 0.

At 00:41:49 on 2026-12-05, `/dev/sdd` (serial `YXG6YMXK`) reported `5860533168` 512-byte logical blocks (3.00 TB / 2.73 TiB): a capacity change from 0, i.e. it had been reformatted to 512-byte sectors. An ext4 filesystem was then created on it and mounted at 01:36:45. The tool used for that reformat was not recorded in the shell history that was checked; only the kernel's before-and-after state is. `/dev/sdd` is in smoke testing.

The second HUS72303CLAR3000 (`/dev/sde`) has not been reformatted yet; it still has 520-byte sectors, and a reformat takes about 7–8 hours.

## 6.5 Performance

The screenshots below are from GNOME Resources and GNOME Disks on Tower5810, showing the same `/dev/sdd` HITACHI HUS72303CLAR3000 after the IT flash.

![GNOME Resources: HITACHI HUS72303CLAR3000 at 100% drive activity, writing 94.06 MB/s, highest 113.87 MB/s, total read 9.89 GB](images/resources-hus723030-write.png){width=100%}

![GNOME Disks: /dev/sdd, HITACHI HUS72303CLAR3000 (C442), 3,000,592,982,016 bytes, contents unknown](images/disks-hus723030-sdd.png){width=100%}

### fio benchmarks

A `fio` run was recorded on 2026-12-05 from 01:41:47 to 01:53:33 EST against the 2.7T ext4 filesystem on `/dev/sdd` (mounted at `/run/media/user/SASTEST`, 512-byte logical and physical sectors). Results are in `~/Documents/Grok_Automation/sastest-bench/`. All jobs reported `err=0`; ext4 `errors_count=0`.

Method: fio 3.41, `ioengine=libaio`, `direct=1`, `size=16G`, `numjobs=1`, `group_reporting`. The layout job wrote a full 16 GiB sequentially (not time-based). Timed jobs used `runtime=60s` `time_based`. Test file: `/run/media/user/SASTEST/fio-bench-2026-12-05/fio-testfile` (removed after the run). Host: Tower5810, kernel 7.0.0-44-generic, I/O scheduler `bfq`, `max_sectors_kb=4096`, `nr_requests=256`, queue depth 254. Drive: HITACHI HUS72303CLAR3000 serial YXG6YMXK, rotational.

Caveats (from the run notes): `ext4lazyinit` ran in the background for the whole window (the filesystem had just been created), which clearly depressed layout throughput and may still have inflated later write and random latency; the scheduler was `bfq`, not `mq-deadline` or `none`; random I/O used a 16 GiB file, not the full 2.7T, so seeks are short-stroke; `smartctl` and `dmesg` required root and were skipped.

\begingroup\renewcommand{\tablefs}{\scriptsize}

| Test | IOPS | Bandwidth | Avg completion latency |
|------|------|-----------|------------------------|
| Layout (16 GiB seq. write) | 63 | 63.6 MiB/s (66.7 MB/s) | 487 ms |
| Seq. write 1 MiB QD32 | 150 | 151 MiB/s (158 MB/s) | 210 ms |
| Seq. read 1 MiB QD32 | 153 | 153 MiB/s (161 MB/s) | 206 ms |
| Rand. read 4 KiB QD1 | 149 | 596 KiB/s (610 kB/s) | 6.48 ms |
| Rand. read 4 KiB QD32 | 391 | 1566 KiB/s (1603 kB/s) | 81.6 ms |
| Rand. write 4 KiB QD1 | 141 | 565 KiB/s (579 kB/s) | 6.76 ms |
| Rand. write 4 KiB QD32 | 336 | 1344 KiB/s (1377 kB/s) | 94.3 ms |
| Rand. 70/30 rw 4 KiB QD16 | r 225 / w 95 | r 903 KiB/s (925 kB/s) / w 384 KiB/s (393 kB/s) | r 42.1 ms / w 65.3 ms |

\endgroup

Layout ran for 257737 ms to write 16.0 GiB. The timed jobs ran about 60 s each.

# 7. Reverting to Dell firmware: limits you must understand

* `BIG710.rom` is 4718592 bytes and, per its component headers, writes up to flash offset `0x1ffffff`: it needs a **32 MB** chip. The tested card's chip is **16 MB** by its own CFI data. `megarec-bs` refuses to erase when the image does not fit the CFI size (message `image does not fit this 16777216-byte flash; nothing erased`). **Do not try to program `BIG710.rom` onto a chip that CFI reports as 16 MB, and do not bypass the check.**
* We have not established how Fohdeesha's DOS `BIGD1RVT` behaves on such a chip. Do not assume that `perc-bs revert` or `BIGD1RVT` will work on your card. Run `flash-id` first.
* The pre-flash dumps (`flash-...-megarec-dump.bin`, the `lsiutil` upload `...-before-erase.bin`, and any `dump-window.py` file) are raw copies of the chip and are your only record of the Dell image on that card. Keep them off-card and safe; they contain device-specific data and must not be committed or published. **No tool in this repository has been shown to program such a raw dump back**; treat it as an archive, not a tested restore.
* `sudo ./perc-bs restore-sbr --file <kit>/sbr/BIGD1STK.sbr` restores only the SBR, not the firmware.

# 8. Troubleshooting

| Symptom | Meaning / action |
|---|---|
| `kit` prints `ERROR: ... sha256 ...` | Wrong or damaged file. Re-extract from a ZIP whose MD5 matches section 4.1. |
| `Linux ISO not found: ...` | Put the ISOs at the paths in section 4.2. |
| `run kit --extract as your user, not root` | Run it without `sudo`. |
| `7z` or `unsquashfs` not found | Install the packages in section 2. |
| `BLOCKER` for IOMMU | Turn off VT-d / IOMMU in firmware setup or add `intel_iommu=off iomem=relaxed` for one boot. |
| `driver ... is bound` | Run the `lsirec-bs ... unbind` command it prints. |
| `CFI Query failed` | Nothing was erased. Run `megarec-bs <pci> prepare`, then `flash-id` (section 5.3). |
| `image does not fit ... nothing erased` | The chip is smaller than the image needs. Stop. |
| `not 1000:005b or 1000:0087` / card refused | Not a supported card. Do not defeat the check. |
| Failure after the SBR is `MOD` | Do not power off. Keep the logs; see `README.md`, "When a step fails". |

# 9. Licence and third-party material

This repository: 2-clause BSD, see `LICENSE`. `lsirec/` is a fork of marcan/lsirec (Copyright (c) 2018 Hector Martin, 2-clause BSD; `lsirec/LICENSE`). `megarec-bs` was written from a disassembly of `megarec.exe` without copying its code. The `lsiutil` source on the Fohdeesha ISO is marked LSI confidential and is not included; only the ISO's binary is used, from the kit. All firmware, utilities, images, and ISOs listed in section 1.2 belong to their respective owners and are not licensed to you by this repository.

*End of manual. See also: `README.md`, `megarec/PORTING.md`.*
