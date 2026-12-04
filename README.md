# perc-bs: PERC H710 Adapter to LSI IT mode, from Linux

Crossflash a **Dell PERC H710 Adapter** (full size, LSI SAS2208, PCI `1000:005b`, subsystem `1028:1f35`) to LSI IT firmware from **Ubuntu 26.04**. No FreeDOS, no Legacy Option ROMs, no PERC OROM utility.

It is the Fohdeesha full-size H710 procedure (`BIGD1CRS` + `D1-H710` + `setsas`) done with a patched `lsirec` and the kit's `lsiutil` and `sas2flash`. One difference matters: **DOS `megarec -cleanflash` is not reproduced.** See [Gaps vs DOS](#gaps-vs-dos).

**Tower5810's card is D1.** Tonight's 256-byte read is byte-identical to the first 256 bytes of `BIGD1STK.sbr` and does not match `BIGB0STK.sbr`. Use the D1 path (the default). B0 runs only when the full SBR exactly equals `BIGB0STK.sbr`.

Refused: H710 Mini (`1f37`/`1f38`), H710P (`1f31`/`1f33`/`1f34`), H710 Embedded, H810, any `p16-*` firmware, and any machine with more than one LSI PCI device.

## Build

```bash
cd ~/Documents/Grok_Automation/perc-bs
~/Documents/IndianaDell/bin/run-build -- make        # builds lsirec/lsirec-bs
~/Documents/IndianaDell/bin/run-build -- make test   # non-root unit tests, no hardware
make clean
```

You need `gcc`, `make`, `python3`, `lspci` (pciutils), `script` (util-linux), and for `kit --extract` also `7z` and `unsquashfs`.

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
| `probe` (alias `backup`) | yes | reads | `lsirec-bs info` + `readsbr` (512 bytes) + SHA-256 + identify. No halt, no write |
| `flash --dry-run` | no | no | Prints every step and command, plus blockers |
| `flash --sas-address X` | yes | **writes** | Full crossflash. Needs `--yes` or the typed phrase `FLASH D1 0000:06:00.0` |
| `flash --resume ...` | yes | **writes** | SBR already `MOD`: halt + hostboot + erase + program only (same as `D1-H710`) |
| `setsas --sas-address X` | yes | writes SAS addr | After the post-flash reboot: `sas2flash -o -sasadd X`, then `verify` |
| `verify` | yes | reads | `sas2flash -c 0 -list`. Passes only on `Firmware Product ID : 0x2214 (IT)` |
| `restore-sbr --file F` | yes | **writes SBR** | Writes a file that exactly equals `BIGD1STK.sbr` / `BIGB0STK.sbr` back. Part of a revert |

Global options: `--pci 0000:06:00.0` (the default is the only LSI device), `--kit DIR`, `--out DIR` (default `~/Documents/Grok_Automation/perc-lsirec/backups`). Under sudo, files go to the invoking user's home and are chowned back to that user.

`lsirec/lsirec-bs` is `lsirec` with three changes: `readsbr <file> [256|512]`, `writesbr` sized by the file (256 or 512) with read-back verify, and a new read-only `verifysbr <file>`. Arguments are checked before the device is opened, and `readsbr` never overwrites a file.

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

```bash
./perc-bs flash --dry-run --sas-address 500605b0XXXXXXXX
sudo ./perc-bs flash --sas-address 500605b0XXXXXXXX
```

The steps, in order. The first point where the card is changed is step 5:

1. `modprobe -r megaraid_sas` and `modprobe -r mpt3sas` (only when loaded and bound to nothing else)
2. `lsirec-bs <pci> unbind`
3. `lsirec-bs <pci> readsbr backups/sbr-...-preflash-512.bin 512`. Must **exactly** equal `BIGD1STK.sbr`, or the tool stops
4. `lsirec-bs <pci> halt`. Must print `IOC is RESET`
5. **`lsirec-bs <pci> writesbr BIGD1MOD.sbr`** (512 bytes, read-back verified), then `verifysbr`
6. `echo 16 > /proc/sys/vm/nr_hugepages`, then re-check that IOMMU groups are empty
7. `lsirec-bs <pci> hostboot 9207-8.bin`. Must print `IOC Host Boot successful`
8. `modprobe mpt3sas` and `lsirec-bs <pci> rescan`. Waits up to 90 s for `1000:0087` bound to `mpt3sas`
9. `lsiutil -p1 -a 5 -f backups/flash-...-before-erase.bin 46` uploads the whole flash. This is a read, and a failure here does not stop the run
10. **`lsiutil -p1 -a 3,8, 33`** erases FLASH and the persistent manufacturing pages. If it asks for a board identity filename, press Enter
11. **`lsiutil -p1 -f 9207-8.bin -y 2`** programs IT firmware. Must print `Verification succeeded`

Steps 9–11 are the same `lsiutil` calls `D1-H710` makes. lsiutil runs under `script`, so you can answer prompts. A typescript and a log go to `backups/`.

## Step 5: reboot, SAS address, verify

Power off completely, then boot Ubuntu:

```bash
sudo ./perc-bs setsas --sas-address 500605b0XXXXXXXX --yes
sudo ./perc-bs verify
```

**Do not attach SAS cables until `verify` prints `VERIFIED IT` (`sas2flash -c 0 -list` → `Firmware Product ID : 0x2214 (IT)`).** Then check `dmesg | grep -i mpt3sas`.

## When a step fails

| Where | Card state | Do this |
|-------|-----------|---------|
| Steps 1–4 | Unchanged (stock SBR, Dell flash) | Fix the cause; rerun |
| Step 5 verify fails | SBR partly written | Do not reboot. `sudo ./perc-bs restore-sbr --file ~/Documents/Grok_Automation/perc-lsirec/backups/sbr-...-preflash-512.bin`, then `probe` again before retrying |
| Steps 6–8 (hostboot/rescan) | IT SBR, Dell flash untouched | Either `restore-sbr` with the preflash backup (full undo), or cold power-cycle and `sudo ./perc-bs flash --resume --sas-address X`. If hostboot keeps failing, the IT firmware is balking at the MegaRAID flash. That is the gap below |
| Step 10 or 11 | Flash erased or partly programmed | **Do not power off.** Rerun the printed `lsiutil` command by hand |

## Revert to Dell

Fohdeesha `BIGD1RVT.bat` is `megarec -cleanflash 0 BIG710.rom` then `megarec -writesbr 0 BIGD1STK.sbr`. On Linux only the second half exists: `restore-sbr --file .../BIGD1STK.sbr`. **There is no Linux way to put the Dell MegaRAID image `BIG710.rom` back.** Reverting the firmware still needs the FreeDOS image and `BIGD1RVT`.

## Gaps vs DOS

- **`megarec -cleanflash` has no Linux equivalent here.** From `strings megarec.exe`: `Erasing Flash Chip (%d MB)....` and `Enabling PCI resource BAR 2 failed! Flash access failed`. megarec erases the whole flash chip directly over a PCI BAR, without running controller firmware. `lsiutil 33` options 3 and 8 send an MPI `TOOLBOX CLEAN` request that the host-booted IT firmware carries out. They are different mechanisms. Nothing here shows they leave the same flash contents. The Linux path does what `D1-H710` already does after DOS (the lsiutil erase), but **without** the DOS clean before it.
- The lsirec README calls MegaRAID→IT host boot **UNTESTED**: "not sure if it might balk at whatever MegaRAID stuff was left there". Fohdeesha never needed it, because DOS cleans first.
- Step 8 depends on the adapter reset in `halt`/`hostboot` reloading the new SBR, so the device comes back as `1000:0087`. lsirec's README describes it that way. It has not been observed on this card. If it doesn't happen, the tool stops before any erase and tells you to cold boot and use `--resume`.
- 512-byte SBR read/write on this EEPROM (I2C `0x54`, 16-bit addressing, `DCR_SBR_SELECT 0xb500001b`) is new code. Only the 256-byte read has run on this card.
- The SAS address can't be read from the card while it is in FAULT. It comes from you (the sticker).
- Reverting the firmware needs DOS (see above).

## SBR layout (from the Fohdeesha images)

| | D1 (`BIGD1*`) | B0 (`BIGB0*`) |
|--|--|--|
| size | 512 | 256 |
| block | `0x00–0xDF`, copy at `0xE0–0x1BF`, zeros to `0x1FF` | `0x00–0x7F`, copy at `0x80–0xFF` |
| checksum | each block's bytes sum to `0x5B` | same |
| STK → MOD | PCI device `0x005b`→`0x0087`, class `010400`→`010700`, plus a few bytes | same, and MOD zeroes `0x35–0x5B` |

Offsets in a block: `0x12` vendor, `0x14` device, `0x16` class (3 bytes LE), `0x19` subsystem vendor, `0x1B` subsystem device.

## License

perc-bs is 2-clause BSD (see `LICENSE`). `lsirec/` is a fork of [marcan/lsirec](https://github.com/marcan/lsirec), 2-clause BSD (see `lsirec/LICENSE`, `lsirec/README.upstream.md`). The `lsiutil` source on the Fohdeesha ISO is marked LSI confidential, so it is **not** included. Use the kit binary.
