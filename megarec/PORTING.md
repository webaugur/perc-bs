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
  if image: "Flashing Image" → 0x1234f (**not ported**).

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

## Not reversed

m0flash image parser/program/verify (0x1234f, 0x11f05, AMD `A0` 0x117xx, Intel `E8`/`40`/`10` 0x112xx–0x116xx),
FlashId 0x12a31, SPD I2C, megarec's SBR I2C (0x16efd/0x16fbc), -recover, BAR reassignment 0x14d92.
