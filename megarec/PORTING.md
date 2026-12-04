# megarec.exe → megarec-bs: what was verified

Source: `megarec.exe` "MegaRAID HWR Controller Recovery 01.02-008", 102760 bytes,
sha256 `c31fa6c895fde48a8d68f1b425fe8aad008095c439b441bd54a1cb12bcf0102d`
(Fohdeesha FreeDOS v2.5 image). Watcom LE, code object at 0x10000 (file offset = address − 0xAB84),
data at 0x30000. Disassembled with capstone after applying the 1018 LE fixups.
The .exe is not in this repo.

## Device table (0x1500b, by PCI device ID)

| IDs | type | signature |
|--|--|--|
| 0x60–0x62, 0x7a, 0x7c | 1 | 1078 |
| 0x70–0x73 | 2 | SKIN |
| 0x80–0x8f, **0x5b** | **3** | **2208** |
| 0x90–0x9f, 0x5d, 0x5f | 4 | 3108 |
| other | 2 | 2108 |

Flash access width `[0x3242f]` = 2 (16-bit) for types 1, 3, 4 (0x138b9).

The 0x80–0x8f / 0x5b checks are at 0x15178 (`cmp word [eax+6],0x80`), 0x15183 (`0x8f`), 0x1518e (`0x5b`),
and 0x151a2 sets type 3 (`mov byte [eax+0x16],3`). The supported-device list 0x3215c (48 vendor:device
pairs) has both 1000:005b (entry 13) and 1000:0087 (entry 21). So DOS megarec drives the card in either
SBR personality. megarec-bs accepts exactly those two device IDs, with subsystem 1028:1f35.

## BARs

* 0x16a40: register MMIO = config 0x14 (type 1: 0x18). Linux `resource1`.
* 0x10701: flash = config **0x1C**, sized by writing 0xffffffff and restoring it. Linux `resource3`. Unassigned → 0x1084b
  expansion ROM (config 0x30) → 0x1361a "Using BAR2 mem space" (regs 0x1048 = 0xffffc001, ROM BAR = addr|1). **Not ported.**
* 0x108e9: config COMMAND |= 6.
* 0x1068a (types 2/3/4): `regs[0x1038] |= 1`, read back, else "Enabling PCI resource BAR 2 failed".
  0x105ac (config 0x8c |= 1) and 0x10626 (config 0x70 bit0 clear, "Disabling PCI resource BAR 0") are type 1 only.

## Window (0x1023e, every flash access)

`win = 0xfe000000; while (off >= barsize) { win += barsize; off -= barsize; }`
`regs[0x1034] = 0 (type 4: 0x60); regs[0x1030] = win;` then re-read 0x1030, rewrite, delay 10 ms until it matches.
Initial setup (0x1390c): `regs[0x1034] = 0; regs[0x1030] = 0xfe000000`.

## Accessors

* 0x10469 fl_wr(width, addr, val): translate, one 8/16/32-bit store (16-bit stores at odd 0x55 included).
* 0x104ce fl_rd(width, addr): when `[0x32432]` (initial 1) is set, aligned 32-bit read then shift `(addr&3)*8`;
  0x13501 clears it after CFI when the command set is 2.

## CFI (0x13521 → 0x12e0b)

memset 0x55 bytes; W `FF`,`FF`,`F0`,`F0` @0; W `98` @0x55; QRY at (0x10,0x11,0x12)→1, (0x20,0x22,0x24)→2,
(0x40,0x44,0x48)→4. Fail: W `F0`,`FF` @0, then W `FF`,`FF`,`F0`,`F0`, `98` @0xAA, same QRY test; fail: W `F0`,`FF`, error 9
→ "CFI Query failed" → FlashId 0x12a31 (**not ported**). Copy `buf[i] = rd8(stride*i)` for i < 0x2d, and for
0x2d ≤ i < 0x55 only while `i < 0x2d + 4*buf[0x2c]`. Reset `F0` if cmdset (word 0x13) == 2 else `FF`.
Size 0x10931 = Σ (word[0x2d+4i]+1) × (word[0x2f+4i]×256, 0 → 128).

## identify vs cleanflash

* 0x13af2 = 0x13709(dl=1): BAR checks, enable, window, CFI, return. (dl=0 also reads 0x20000 bytes at
  0x3e0000/0x7e0000 and checks the image signature against "2208"; used by m0flash, not ported.)
* `-cleanflash <n> [image] [-i2o|-fusion]` (0x16293): image = argv[3] unless it is -i2o/-fusion → 0x173c4.
  Type ≠ 1: 0x16573 prepare; 0x13af2 (fail → "Flash is Not Programmable", exit); 0x13b34 erase;
  cleanflash sets `[0x32940] = 2` (0x162d4); if image: "Flashing Image. Please wait..." → 0x1234f (ported, below).

## Image walk 0x1234f(dev, file)

Data object addresses map to file offset = address − 0x19B84.

1. 0x122a8 gets the file size (0 → fail). 0x123a1 `test size,0xffff` → "not multiple of 64KB". 0x12208 loads the file.
2. Loop p = 0 while p < size:
   * 0x10191 looks for a header at p + {0, 0x20, 0x2020, 0xff80} (u16 table 0x32328, read at 0x101c0). The
     header is valid if its first dword is one of the 16 signatures at 0x320dc (`DOB2 P471 P511 P518 P523 VRD1 VRD2
     1078 DOB1 LIN1 PDRB EVRS 2108 SKIN 2208 3108`, compared at 0x101e5). No header → 0x12467 `p += 0x10000`.
   * 0x12476 `hdr+0x30 == 'FEXP'` and 0x12482 `hdr+0x3c != 0` → "Skipping the non-controller component", p += 0x10000.
   * Header: +0 signature, +0x10 name (4 chars), +0x14 IOP address, +0x18 length, +0x2c secondary-iMR field,
     +0x30 "FEXP", +0x38 FEXP checksum, +0x3c non-controller flag.
   * 0x124c6 signature "2208", device type 3 → branch 0x12843: `len & 0x1ffff` must be 0 (128 KB multiple),
     p + len ≤ size, address ≥ 0xfe000000. Other signatures are refused for this device ("Invalid checkword").
   * Checksum 0x100ae. FEXP: CRC over [p, hdr+0x38), then continue over [hdr+0x3c, p+len), compare with
     hdr+0x38. Else CRC over [p, p+len−4) vs the LE dword at p+len−4. CRC 0x10010: table CRC-32 (reflected
     0xEDB88320 table at 0x32433, used at 0x10059; `xor` at 0x10048), init 0, no final xor.
   * Bad → "Invalid Flash Image", return. Else 0x11f05(dev, hdr, p); p += len.

## Component program 0x11f05 → 0x11bda

* off = address − 0xfe000000, flash size = CFI size. `[0x32943]` is the controller name "2208" (0x16cda),
  so the address-mask path is skipped.
* off > size: BTBL/BOOT → off %= size (0x12039 `div`); others → "Invalid Flash Image. flashOffset: %x, flash_part_size: %x".
* regs 0x1034 = 0, 0x1030 = 0xfe000000, 300 ms delay. "Currently flashing component = %s". 0x11bda(base, base+off, len, src).
* After APP: if hdr+0x2c != 0 (0x121d7) → "checking for secondary iMR image" 0x13cb1. **Not ported**:
  megarec-bs refuses such an image before erasing. BIG710's APP has +0x2c = 0.
* 0x11bda: sector pre-erase over the component only if `[0x32940] != 2` (0x11cbb), so not for cleanflash
  (it runs for m0flash, `[0x32940] = 0`, not ported). "Programming Flash....": chunk 0x4000 for cmdset 1
  (0x11dca, not ported), 0x400 otherwise (0x11dd3), calling 0x112a6(cfi, base, dst, src, chunk).
  "Verifying the Flashed Data...": byte loop, flash vs image (0x11ead). Mismatch → error 6, "Verify failed",
  "Address %x, Flash Address %x, Expected data %x, Read data %x".

## AMD word program (0x112a6, cmdset 2 branch 0x11695)

Address mask 0xfffe (0x116b7). For i < 0x400 (0x116e0) step 2: val = LE16 at src+i. 0xffff → skip (no command).
Else `AA@base+0xAAA` (0x11739), `55@base+0x554` (0x117a9: word 0x555), `A0@base+0xAAA` (0x11840), `val@dst`
(16-bit), then toggle wait 0x10b3a(dst, 20000) (0x118cf). On a toggle error: `F0`, read the word back; if it
differs: "flashAddr %x, Written Data %x, Read Data %x", stop with that error. `F0@base` after every word
(0x1191f) and once at the end. Intel branches (cmdset 1 `E8` buffered, cmdset 3 `40`/`10`) are not ported;
megarec-bs stops before erasing on any command set other than 2.

## megarec-bs deviation (safer than DOS)

megarec validates each component (checksum, offset vs flash size) only when it reaches it, **after** the
chip is erased. megarec-bs runs the same walk on the whole image twice before erasing: once from the file
(`imageinfo`, perc-bs plan) and once with the CFI size after identify. Any rejection → rc 2, nothing erased.
It also refuses off + len > flash size (megarec does not check; the window would wrap).

## BIG710.rom (Fohdeesha FreeDOS v2.5; 4718592 bytes, sha256 `1a07b5c0…7190db705`; not in this repo)

| comp | file off | flash off | len | checksum |
|--|--|--|--|--|
| APP  | 0x000000 | 0x0800000 | 0x200000 | last dword |
| BIOS | 0x200000 | 0x0000000 | 0x040000 | last dword |
| HIIM | 0x240000 | 0x0040000 | 0x080000 | last dword |
| PCLI | 0x2c0000 | 0x1340000 | 0x080000 | last dword |
| CTLR | 0x340000 | 0x1200000 | 0x080000 | last dword |
| DBMU | 0x3c0000 | 0x1ec0000 | 0x040000 | last dword |
| NVDT | 0x400000 | 0x0f00000 | 0x040000 | FEXP +0x38 |
| BTBL | 0x440000 | 0x1fc0000 | 0x020000 | FEXP +0x38 |
| BOOT | 0x460000 | 0x1fe0000 | 0x020000 | FEXP +0x38 |

All headers are at +0 and all checksums are good. The highest byte used is 0x1ffffff, so the chip must be
32 MB: on a 16 MB part PCLI fails the offset rule (DOS would fail after erasing; megarec-bs refuses first).
megarec writes and verifies exactly these 9 ranges; the rest of the chip stays erased (0xFF).

## Prepare (0x16573, type 3)

* message unit 0x141c3: unless forced, save regs[0x34], write 0xffffffff, read; top nibble set → fusion(2) else i2o(1); restore.
* diag = 0x08 (fusion) / 0xf8 (i2o). If diag & 0x40: unlock 0x181f6, diag |= 0x400, must clear, sleep 3 s.
* unlock 0x181f6: fusion: done if regs[8]&0x80; keys 4,0xb,2,7,0xd → regs[4]; check bit 0x80; else i2o: regs[0xf8]/[0xfc].
* RW enable 0x14a02: unlock (fail → exit), diag |= 0x10. Indirect 0x14a93/0x14b20: fusion lo 0x14, hi 0x18, data 0x10;
  i2o 0x28/0x2c/0x24.
* `v = rd(0xc20c2200)` (0xffffffff → "Please do a Power Cycle"); `wr(0xc20c2200, v|0x3371011f)`; 300 ms; rd; 300 ms;
  rd(0xc20c2060); `wr(0xc20c2060, 2)`; 300 ms; rd.

## Erase (0x13b34 → 0x10e11)

Loop over CFI regions and blocks from offset 0; "Erasing Flash Chip (%d MB)" is a per-sector loop.
0x10e11, cmdset 2 (AMD), mask 0xfffe for 16-bit, shift 0:
`AA@AAA 55@554 80@AAA AA@AAA 55@554 30@sector`; DQ6 must toggle (else 2); DQ3 within 20 s (else 3);
0x10b3a toggle wait (DQ5 → 4, timeout → 5); DQ7 within 20 s (else 3); reset `F0` @0.
cmdset 1/3 (Intel): 0x10c29, `20`, `D0`, `70`, 0x10baf, 0x10c29: **not ported**. Other: error 0xe.
The only 0x80 store in the program is this one, so megarec has no AMD chip-erase (`10`).

## -readsbr byteCount (0x163c3, 0x1727c)

byteCount = atoi(argv[4]) when it starts with a digit, else 0. 0 → 0x200 if dev+0x10 (config 0x08, revision) ≥ 3,
else 0x100 (0x172d7). lsirec-bs `readsbr` with no size and perc-bs `probe` follow this.

## Not reversed / not ported

m0flash per-component erase path, secondary iMR 0x13cb1, Intel `E8`/`40`/`10` program branches of 0x112a6,
FlashId 0x12a31, SPD I2C, megarec's SBR I2C (0x16efd/0x16fbc; lsirec-bs is used instead), -recover,
BAR reassignment 0x14d92.
