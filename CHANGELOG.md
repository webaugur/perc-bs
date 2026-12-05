# Changelog

## 1.1 — 2026-12-05

Documentation release. The procedure and the tested-hardware notes now match the Tower5810 flash (PR #1).

- The README documents the proven `flash --cleanflash` path (18 steps) and a failure table that matches it. Stale wording from before the flash is gone (a 256-byte-only SBR read, hostboot coming back as `1000:0087` unobserved, and leftover “tonight” notes).
- Manual section 6 records the tested Dell PERC H710 Adapter D1 (16 MB AMD flash, `Firmware Product ID : 0x2214 (IT)`, firmware 20.00.07.00). Section 6.5 has the GNOME screenshots and the 2026-12-05 `fio` results. `/dev/sdd` was reformatted from 520-byte to 512-byte sectors and is in smoke testing; `/dev/sde` has not been reformatted yet (still 520-byte; a reformat takes about 7–8 hours).
- `perc-bs --version` reports 1.1.

## 1.0 — 2026-12-04

First release: all-Linux MegaRAID-to-IT flash tool for the full-size Dell PERC H710 Adapter D1, with `docs/MANUAL.md` and `docs/perc-bs-manual.pdf`.
