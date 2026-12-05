# perc-bs: PERC H710 Adapter to LSI IT mode, from Linux

Version 1.1. See [CHANGELOG.md](CHANGELOG.md).

> **WARNING: NO WARRANTY. THIS CAN DESTROY THE CARD AND YOUR DATA.** Provided "AS IS" (see `LICENSE`). Use at your own risk; the authors and contributors are not liable for damage, data loss, or cost. The procedure erases the controller firmware, can permanently brick the card, leave the machine unbootable, destroy RAID metadata, and destroy data on attached disks: disconnect all drives from the card first, and never power off during an erase or program. Unofficial; may void warranty; not affiliated with or endorsed by Dell, LSI, Broadcom, or Fohdeesha. Firmware and tools are **not** in this repository. H710 Adapter D1 only; never the Mini, H710P, H810, or `p16-*`. `BIG710.rom` does not fit a 16 MB chip. Read [`docs/MANUAL.md`](docs/MANUAL.md) (PDF: [`docs/perc-bs-manual.pdf`](docs/perc-bs-manual.pdf)) first. It has the full notice, the firmware download and extract steps, and the build.

Crossflash a **Dell PERC H710 Adapter** (full size, LSI SAS2208, PCI `1000:005b`, subsystem `1028:1f35`) to LSI IT firmware from **Ubuntu 26.04**. No FreeDOS, no Legacy Option ROMs, no PERC OROM utility.

It is the Fohdeesha full-size H710 procedure (`BIGD1CRS` + `D1-H710` + `setsas`) done with a patched `lsirec` and the kit's `lsiutil` and `sas2flash`. `megarec/megarec-bs` is a Linux port of the parts of DOS `megarec.exe` that were verified from its disassembly: `prepare`, the flash identify (CFI), `-cleanflash` with and without an image, and `imageinfo`. On the D1 card it was developed on, `prepare`, `identify` (CFI: AMD, 16 MB, 128 x 128 KiB) and the no-image `cleanflash` ran as part of the flash that ended in `0x2214 (IT)`. Image programming (`cleanflash <image>`, `revert`) has run only against a software model. `flash --cleanflash` puts it into the Fohdeesha order. See [megarec port](#megarec-port) and [Gaps vs DOS](#gaps-vs-dos).

**Tower5810's card is D1.** A full 512-byte `probe` on 2026-12-04 was an exact match for `BIGD1STK.sbr` and did not match `BIGB0STK.sbr`. Use the D1 path (the default). B0 runs only when the full SBR exactly equals `BIGB0STK.sbr`.

Refused: H710 Mini (`1f37`/`1f38`), H710P (`1f31`/`1f33`/`1f34`), H710 Embedded, H810, any `p16-*` firmware, and any machine with more than one LSI PCI device.

## Build

```bash
cd ~/Documents/Grok_Automation/perc-bs
~/Documents/IndianaDell/bin/run-build -- make        # builds lsirec/lsirec-bs, megarec/megarec-bs (+ -sim)
~/Documents/IndianaDell/bin/run-build -- make test   # non-root unit tests, no hardware
make clean
```

You need `gcc`, `make`, `python3`, `lspci` (pciutils), `script` (util-linux), and for `kit --extract` also `7z` and `unsquashfs`.

**Manual.** [`docs/MANUAL.md`](docs/MANUAL.md) (and [`docs/perc-bs-manual.pdf`](docs/perc-bs-manual.pdf), rebuilt with `make pdf`) covers the notice, build, where to download the Fohdeesha ZIP, extracting the kit step by step, using the kit on another machine, and section 6 (what was tested, the 2026-12-04 flash, and performance).

## Kit (not in this repo)

Firmware, DOS tools, SBR templates, and live SBR dumps are **not committed**. `--kit` points at an extracted Fohdeesha kit. The default is `~/Documents/Grok_Automation/perc-lsirec`:

| File | From |
|------|------|
| `kit/root/lsiutil/lsiutil` | `deesh-Linux-v2.3.iso` `/root/lsiutil` |
| `kit/root/sas2flash` | Linux ISO `/root/sas2flash` |
| `kit/root/H710/9207-8.bin` (D1), `9205-8e.bin` (B0) | Linux ISO `/root/H710` |
| `sbr/BIGD1STK.sbr` `BIGD1MOD.sbr` (512 B), `BIGB0STK.sbr` `BIGB0MOD.sbr` (256 B) | `deesh-FreeDOS-v2.5.iso` `isolinux/good.img` |

Every file is checked against a SHA-256 hash built into `percbs/sbr.py`. A wrong or missing file stops the tool. To rebuild the kit from the ISOs in `~/Documents/IndianaDell/.cache/perc-crossflash/extract/PERC Mini Crossflashing/`, run as your user:

```bash
./perc-bs kit --extract
./perc-bs kit
```

## Subcommands

| Command | Root | Touches card | What it does |
|---------|------|--------------|--------------|
| `./perc-bs` / `status` | no | no | Lists LSI devices (`lspci -D -n -d 1000:`), the selected card, IOMMU, lockdown, hugepages, kit, and blockers |
| `kit [--extract]` | no | no | Verifies kit hashes. `--extract` pulls the files from the ISOs |
| `identify FILE` | no | no | Classifies an SBR dump against the templates: exact, partial (prefix), or none |
| `probe` (alias `backup`) [`--size 256\|512`] | yes | reads | `lsirec-bs info` + `readsbr` + SHA-256 + identify. No halt, no write. Default size is megarec's rule: 512 if PCI revision >= 3 (this card: 05), else 256 |
| `flash-id` | yes | window regs + CFI commands, no flash change | `megarec-bs identify`: CFI query, prints command set, size and erase regions |
| `flash-dump` | yes | same as `flash-id`, then reads | Reads the whole flash chip to `backups/flash-...-megarec-dump.bin` (not a megarec operation) |
| `cleanflash [--rev D1] [--passes 2]` | yes | **ERASES flash** | unbind, SBR backup + exact STK/MOD match for `--rev`, `flash-dump`, then `megarec-bs cleanflash ERASE` per pass. `--yes` or the typed phrase `CLEANFLASH D1 0000:06:00.0`. `--image PATH`: one pass of `megarec-bs cleanflash ERASE PATH` (erase, program, verify; image parsed first) |
| `revert [--rev D1] [--rom PATH]` | yes | **ERASES + PROGRAMS flash, writes SBR** | Fohdeesha `BIGD1RVT`: unbind, SBR backup + exact STK/MOD match, `flash-dump`, `cleanflash ERASE BIG710.rom`, halt, `writesbr BIGD1STK.sbr`, `verifysbr`. Then cold boot. `--yes` or `REVERT D1 0000:06:00.0`. `--dry-run` executes nothing |
| `writesbr --rev D1 --file F` | yes | **writes SBR** | F must exactly equal a kit template of that rev; the card's current SBR must exactly match STK or MOD of that rev. halt + writesbr + verifysbr. `--yes` or `WRITESBR D1 0000:06:00.0` |
| `m0flash`, `readspd`, `writespd`, `recover` | no | no | Print why they are not ported; exit 3 |
| `flash --dry-run` | no | no | Prints every step and command, plus blockers |
| `flash --sas-address X` | yes | **writes** | Full crossflash. Needs `--yes` or the typed phrase `FLASH D1 0000:06:00.0` |
| `flash --cleanflash --sas-address X` | yes | **writes** | Fohdeesha `BIGD1CRS` order: SBR backup, flash dump, `cleanflash` twice, then halt + `writesbr` + the rest. Not combinable with `--resume` |
| `flash --resume ...` | yes | **writes** | SBR already `MOD`: halt + hostboot + erase + program only (same as `D1-H710`) |
| `setsas --sas-address X` | yes | writes SAS addr | After the post-flash reboot: `sas2flash -o -sasadd X`, then `verify` |
| `verify` | yes | reads | `sas2flash -c 0 -list`. Passes only on `Firmware Product ID : 0x2214 (IT)` |
| `restore-sbr --file F` | yes | **writes SBR** | Writes a file that exactly equals `BIGD1STK.sbr` / `BIGB0STK.sbr` back. SBR only; `revert` also puts BIG710.rom back |

Global options: `--pci 0000:06:00.0` (the default is the only LSI device), `--kit DIR`, `--out DIR` (default `~/Documents/Grok_Automation/perc-lsirec/backups`). Under sudo, files go to the invoking user's home and are chowned back to that user.

`lsirec/lsirec-bs` is `lsirec` with three changes: `readsbr <file> [256|512]` (with no size it follows megarec `-readsbr`: 512 when the PCI revision is >= 3, else 256), `writesbr` sized by the file (256 or 512) with read-back verify, and a new read-only `verifysbr <file>`. Arguments are checked before the device is opened, and `readsbr` never overwrites a file.

## Step 1: 512-byte SBR backup (read-only)

```bash
cd ~/Documents/Grok_Automation/perc-bs
~/Documents/IndianaDell/bin/run-build -- make
sudo ./perc-bs probe
```

Expected result: `EXACT match: BIGD1STK.sbr (D1 STK)` and `RESULT: stock Dell D1 SBR, full 512 bytes verified`. The dump and its `.sha256` file go to `~/Documents/Grok_Automation/perc-lsirec/backups/`. If the result is `PARTIAL`, `NO template match`, or `EEPROM wrap`, stop.

## Step 2: SAS address

The Dell MegaRAID SBR has **no SAS address**. Bytes `0xD8..0xDE`, which `sbrtool.py` reads as the address on IT SBRs, are zero on D1. The address lives in controller flash, and the crossflash erases it. `megacli -adpallinfo` cannot read it while the firmware is in `FAULT 0x40000`.

Get it from the **sticker on the card** (16 hex digits, usually starting `5`). `flash` will not start without `--sas-address`. It saves the address to `backups/sas-address-<time>.txt` before writing anything. If there is no sticker, Fohdeesha says any unique address works. Pick one yourself. This tool never generates one.

## Step 3: IOMMU off for this boot

`lsirec hostboot` DMAs from a hugepage and does not work through an IOMMU. `flash` refuses while `/sys/kernel/iommu_groups` has entries. Either:

- BIOS F2 → Virtualization Support → **Enable VT for Direct I/O** = off, or
- one-time GRUB edit: at the menu press `e`, add ` intel_iommu=off iomem=relaxed` to the end of the `linux` line, then press Ctrl-X.

Check it:

```bash
ls /sys/kernel/iommu_groups | wc -l     # must print 0
./perc-bs                               # no BLOCKER lines
```

Do **not** enable Legacy Option ROMs or Boot List Option Legacy. That path froze this machine in the PERC OROM utility. SAS cables and the BBU stay unplugged.

## Step 4: dry run, then flash

The proven path is `flash --cleanflash` (Fohdeesha `BIGD1CRS` order). That is the path that was used on the tested card.

```bash
./perc-bs flash --cleanflash --dry-run --sas-address 500605b0XXXXXXXX
sudo ./perc-bs flash --cleanflash --sas-address 500605b0XXXXXXXX
```

The typed confirmation is `FLASH D1 0000:06:00.0` (with your PCI address). The steps, in order. The first point where the card is changed is step 5 (the first `megarec-bs cleanflash ERASE`):

1. `modprobe -r megaraid_sas` and `modprobe -r mpt3sas` (only when loaded and bound to nothing else)
2. `lsirec-bs <pci> unbind`
3. `lsirec-bs <pci> readsbr backups/sbr-...-preflash-512.bin 512`. Must **exactly** equal `BIGD1STK.sbr`, or the tool stops
4. `megarec-bs <pci> dump backups/flash-...-megarec-dump.bin` (CFI read of the whole chip). If this stops with `CFI Query failed`, nothing has been erased; run `prepare` then `flash-id` (manual section 5.3) and start again
5. **`megarec-bs <pci> cleanflash ERASE`**, pass 1 of 2 (sector-erases the chip)
6. **`megarec-bs <pci> cleanflash ERASE`**, pass 2 of 2
7. `lsirec-bs <pci> halt`. Must print `IOC is RESET`
8. **`lsirec-bs <pci> writesbr BIGD1MOD.sbr`** (512 bytes, read-back verified)
9. `lsirec-bs <pci> verifysbr BIGD1MOD.sbr` (second compare)
10. `echo 16 > /proc/sys/vm/nr_hugepages`
11. Re-check that IOMMU groups are empty
12. `lsirec-bs <pci> hostboot 9207-8.bin`. Must print `IOC Host Boot successful`
13. `modprobe mpt3sas`
14. `lsirec-bs <pci> rescan`
15. Wait up to 90 s for `1000:0087` bound to `mpt3sas`
16. `lsiutil -p1 -a 5 -f backups/flash-...-before-erase.bin 46` uploads the whole flash. This is a read, and a failure here does not stop the run
17. **`lsiutil -p1 -a 3,8, 33`** erases FLASH and the persistent manufacturing pages. If it asks for a board identity filename, press Enter
18. **`lsiutil -p1 -f 9207-8.bin -y 2`** programs IT firmware. Must print `Verification succeeded`

Steps 16–18 are the same `lsiutil` calls `D1-H710` makes. lsiutil runs under `script`, so you can answer prompts. A typescript and a log go to `backups/`.

Without `--cleanflash`, the tool skips the megarec dump and the two `cleanflash ERASE` passes, so the first change is the SBR write, and it relies on `lsiutil`'s own erase. That shorter path was not the one used on the tested card.

## Step 5: reboot, SAS address, verify

Power off completely, then boot Ubuntu:

```bash
sudo ./perc-bs setsas --sas-address 500605b0XXXXXXXX --yes
sudo ./perc-bs verify
```

**Do not attach SAS cables until `verify` prints `VERIFIED IT` (`sas2flash -c 0 -list` → `Firmware Product ID : 0x2214 (IT)`).** Then check `dmesg | grep -i mpt3sas`.

## When a step fails

These numbers are the `--cleanflash` steps above.

| Where | Card state | Do this |
|-------|-----------|---------|
| Steps 1–3 (unload, unbind, SBR backup) | Unchanged (stock SBR, Dell flash) | Fix the cause; rerun |
| Step 4 (CFI dump) | Unchanged if it stops with `CFI Query failed` | Nothing was erased. Run `megarec-bs <pci> prepare`, then `flash-id` (manual section 5.3), and start again. Do not force it |
| Steps 5–6 (`cleanflash ERASE`) | Flash already erased; SBR still STK | **Do not power off.** The Dell image is gone; keep the pre-erase dump. `restore-sbr` is not a full undo. Finish the remaining steps, or stop and keep the logs |
| Steps 7–9 (halt, `writesbr`, `verifysbr`) | Flash erased; SBR may already be MOD | **Do not power off.** `restore-sbr` would restore only the Dell SBR, not the Dell firmware. Continue toward hostboot and the `lsiutil` program step, or keep the logs |
| Steps 10–15 (hugepages, hostboot, rescan) | IT SBR, flash already erased | **Do not power off.** If hostboot or the wait for `1000:0087` fails, the tool stops before the `lsiutil` erase/program; a cold boot and `sudo ./perc-bs flash --resume --sas-address X` may still be usable. `restore-sbr` is not a full undo |
| Steps 16–18 (`lsiutil` upload, erase, program) | Flash erased or partly programmed | **Do not power off.** Rerun the printed `lsiutil` command by hand |

Without `--cleanflash`, the megarec erases are skipped, so a failure before the SBR write still leaves the Dell flash intact. That shorter path was not the one used on the tested card.

## Revert to Dell

Fohdeesha `BIGD1RVT.bat` is `megarec -cleanflash 0 BIG710.rom` then `megarec -writesbr 0 BIGD1STK.sbr`. `perc-bs revert` does the same from Linux:

```
./perc-bs kit --extract                     # copies BIG710.rom to ~/Documents/Grok_Automation/perc-lsirec/rom/ (not into git)
./perc-bs revert --rev D1 --dry-run         # prints the steps, runs nothing
sudo ./perc-bs revert --rev D1              # type: REVERT D1 0000:06:00.0
```

Then power off completely and boot; the card should come back as 1000:005b. `--rom PATH` picks another copy; it must have the BIG710.rom sha256 (`1a07b5c0…7190db705`). Works from either SBR personality (1000:005b or 1000:0087 IT), like DOS megarec. `--rev B0` = `BIGB0RVT` (same ROM, `BIGB0STK.sbr`).

**Needs a 32 MB flash chip** (BIG710 writes up to 0x1ffffff). The D1 card this was developed on reports a **16 MB** chip (CFI: 128 x 128 KiB), so `megarec-bs` refuses before erasing and `revert` cannot work on it. Run `sudo ./perc-bs flash-id` first. Do not try to bypass the check. How DOS `BIGD1RVT` copes with such a chip is not established.

If programming fails part way, the flash is partly programmed: **do not power off**; rerun the printed `megarec-bs ... cleanflash ERASE .../BIG710.rom` command, or boot the FreeDOS image and run `BIGD1RVT`.

## megarec port

`megarec/megarec-bs.c` follows `megarec.exe` 01.02-008 (sha256 `c31fa6c8…0102d`) instruction by instruction for the SAS2208 (megarec "type 3"). Every address and constant is in [`megarec/PORTING.md`](megarec/PORTING.md), and `tests/test_megarec.py` checks those instruction bytes in the .exe when it can find it (`PERC_BS_MEGAREC=/path/megarec.exe`).

**BAR numbering.** megarec's "BAR 2" is its name for the flash window. It is **not** PCI BAR index 2:

| megarec | PCI config | Linux sysfs | On this card |
|--|--|--|--|
| I/O base | `0x10` (BAR0) | `resource0` | I/O 256 @ `c000` |
| register MMIO (`dev+0x18`) | `0x14`/`0x18` (BAR1, 64-bit) | `resource1` | 16K @ `f7c60000`. Same BAR lsirec uses |
| flash window ("BAR 2") | `0x1C`/`0x20` (BAR3, 64-bit) | `resource3` | 256K @ `f7c00000` |
| fallback when `0x1C` is unassigned | `0x30` (expansion ROM) | `rom` | not ported |

"Enabling PCI resource BAR 2" on the 2208 is BAR1 register `0x1038 |= 1` (read back). "Disabling PCI resource BAR 0" (config `0x70`) and config `0x8c` are used only for the SAS1078 (type 1). The 2208 has no BAR0 disable. The flash is paged through the 256K window by writing BAR1 `0x1034 = 0` and `0x1030 = 0xfe000000 + page`.

**What runs.** Identify: 16-bit commands `FF FF F0 F0` to offset 0, `98` to offset `0x55`, then look for `QRY` at stride 1/2/4. If none, reset and retry with `98` at `0xAA`. Then read 0x55 CFI bytes and reset (`F0` for AMD). Cleanflash: clear a flash-bad-signature (diag `0x40`, then `|= 0x400`), write IOP registers `0xc20c2200 |= 0x3371011f` and `0xc20c2060 = 2` through the diag RW window, identify, then **sector-erase every CFI block**: `AA@AAA 55@554 80@AAA AA@AAA 55@554 30@sector`. Status is polled with DQ6 toggle, DQ3, DQ5 and DQ7, with a 20 s timeout, and the chip is reset with `F0`. There is no chip-erase (`10`) command in megarec. Only AMD command set `0x0002` is ported. Other command sets, and a failed CFI query (megarec then tries a FlashId table), stop before any erase.

**Linux differences.** Memory decode comes from sysfs `enable` (megarec sets COMMAND bits 1 and 2; bus master is not needed for CPU MMIO). The window-latch loop gives up after 1000 tries (megarec loops forever). `dump` is extra: it reads through the same window.

**Image program (ported).** `cleanflash ERASE <image>` walks the image like `0x1234f` (64 KB steps, headers at +0/+0x20/+0x2020/+0xff80, "2208" components, CRC-32 checks), then for each component programs 16-bit words with `AA@AAA 55@554 A0@AAA word@addr` (skipping 0xFFFF), toggle-polls, resets with `F0`, and byte-verifies. `megarec-bs imageinfo FILE` prints the walk without a device.

**Not ported:** `-m0flash` (per-component erase), secondary iMR images, Intel command-set erase/program, FlashId fallback `0x12a31`, `-readspd`/`-writespd`, `-readsbr`/`-writesbr` (use lsirec-bs), and `-recover`.

Unit tests run only against `megarec-bs-sim` (a register and x16 AMD NOR model). On the D1 card, `prepare`, `identify` (CFI) and the no-image `cleanflash` have run on hardware. Image programming has not. On that card `identify` and `dump` alone did not enter CFI; `prepare` first, then `identify`, did.

`megarec/dump-window.py` reads the flash window only (no CFI, erase, or program command): `sudo python3 ./megarec/dump-window.py 0000:06:00.0 OUT.bin [bytes]`. The window must already be enabled by `prepare` or `identify`.

## Gaps vs DOS

- `flash --cleanflash` reproduces the `BIGD1CRS` clean. `lsiutil 33` (MPI `TOOLBOX CLEAN`, run by the host-booted IT firmware) is a **different mechanism** from megarec's direct sector erase. Neither is claimed to equal the other. Without `--cleanflash`, the Linux path does what `D1-H710` does after DOS, but without the DOS clean before it.
- The tool does not reboot between the `BIGD1MOD.sbr` write and `hostboot`; Fohdeesha's `BIGD1CRS` flow reboots into Linux in between. On the tested card, `hostboot` succeeded in the same run, and after rescan the device came back as `1000:0087` bound to `mpt3sas`. If that does not happen, the tool stops before the `lsiutil` erase and tells you to cold boot and use `--resume`.
- 512-byte SBR read, write, and verify on this EEPROM (I2C `0x54`, 16-bit addressing, `DCR_SBR_SELECT 0xb500001b`) ran on the tested card: exact `BIGD1STK.sbr` match, then `BIGD1MOD.sbr` write with read-back verify.
- The SAS address is not in the Dell MegaRAID SBR and cannot be read while the firmware is in FAULT. It comes from the sticker, or from an address you choose if there is no sticker. This tool never generates one. The tested card had no readable sticker and was given Fohdeesha's example `500605b123456777`.
- `revert` has run only against the software model (BIG710 programmed on a 32 MB model and compared byte for byte). It has not run on hardware. The tested card's chip is 16 MB, so `megarec-bs` refuses `BIG710.rom` before erasing. Programming ~2.1 million words through the 256K window takes far longer than an erase; the speed is untested.
- The lsirec README calls MegaRAID→IT host boot **UNTESTED**: "not sure if it might balk at whatever MegaRAID stuff was left there". Fohdeesha never needed it, because DOS cleans first. `--cleanflash` exists for that reason, and it is the path that was used.

## Tested hardware

Proven on one card, a Dell PERC H710 Adapter D1 in a Dell Precision T5810. The `flash --cleanflash` run on 2026-12-04 finished about 12:25 EST (America/Indianapolis) with `Firmware Product ID : 0x2214 (IT)`. The full record — hardware identifiers, the flash log, what has and has not been proven, the 520-byte disk reformat, and the performance measurements — is in [`docs/MANUAL.md`](docs/MANUAL.md) section 6 (PDF: [`docs/perc-bs-manual.pdf`](docs/perc-bs-manual.pdf)).

## SBR layout (from the Fohdeesha images)

| | D1 (`BIGD1*`) | B0 (`BIGB0*`) |
|--|--|--|
| size | 512 | 256 |
| block | `0x00–0xDF`, copy at `0xE0–0x1BF`, zeros to `0x1FF` | `0x00–0x7F`, copy at `0x80–0xFF` |
| checksum | each block's bytes sum to `0x5B` | same |
| STK → MOD | PCI device `0x005b`→`0x0087`, class `010400`→`010700`, plus a few bytes | same, and MOD zeroes `0x35–0x5B` |

Offsets in a block: `0x12` vendor, `0x14` device, `0x16` class (3 bytes LE), `0x19` subsystem vendor, `0x1B` subsystem device.

## License

perc-bs (including `megarec/`, written from a disassembly, with no LSI code copied) is 2-clause BSD (see `LICENSE`, which carries the warranty disclaimer; the notice at the top of `docs/MANUAL.md` restates it in plain terms and does not change it). `lsirec/` is a fork of [marcan/lsirec](https://github.com/marcan/lsirec), 2-clause BSD (see `lsirec/LICENSE`, `lsirec/README.upstream.md`). The `lsiutil` source on the Fohdeesha ISO is marked LSI confidential, so it is **not** included. Use the kit binary.
