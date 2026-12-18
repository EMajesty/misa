# MISA CPLD v1 routing candidate

Status: revision 04 (dual DUART) passes equation-level tests and vendor compile/fit; all application pin assignments are verified. **Electrical timing is not signed off.** CPLD pin allocation is cleared for placement and routing. Revision 03 fitted successfully on the OLD pinout only; do not program its JEDEC on the new schematic. This is a proposed replacement for the legacy `src/cpld/test.v`, not a claim that the current monitor/emu already uses this map.

Schematic baseline: main commit `7834580ea714ae44392c772c5df3c8b66b00172e`, U6 ATF1508AS-10JU84. No schematic or PCB files changed by CPLD revision 04.

## Hardware contract

- Target: F1508ISPPLCC84 (JTAG retained). All 64 remaining signal pins assigned explicitly: 38 inputs and 26 outputs. Four JTAG pins (14, 23, 62, 71) and all VCC/GND pins reserved.
- Pin 83 MPUCLOCK uses GCLK1; pin 1 SYS_INIT is active high (GCLR); pin 84 /RESET is a separate input, also asserted by CPU RESET instruction. Do not enable the power-down functions on pins 12 and 45.
- /AS, /UDS, /LDS, R/W, FC0..2, D0 and A1..7/A12..23 are CPLD inputs. A8..11 are absent; A8 still reaches expansion directly. The CPLD does not drive the data bus. D0 is sampled only for the overlay write.
- ROM/RAM upper and lower byte lane selects, shared SRAM OE/WE and flash OE are active low. Flash WE/PGM is tied high in the schematic; no in-circuit flash programming.
- Both DUART DTACK inputs and their common open-drain IRQ are active-low, CF IRQ and IORDY active-high. EXP_WAIT and both EXP IRQs are active-low. Reset-driven selects and strobes are inactive. No bus mastering or DMA.
- Debug0 = RAM visible, Debug1 = fault latch. Both debug outputs move to pins 80/81; no spare application I/O remains.

## Proposed address map (24-bit byte addresses)

| Range | Device | Access |
|---|---|---|
| 000000–0FFFFF | SRAM / boot ROM overlay | Byte/word. Reads ROM until overlay disabled; writes always go to SRAM. |
| D00000–DFFFFF | Permanent ROM | Byte/word read; writes bus-error. |
| E00000–E00FFF | MC68681 DUART0 (U7) | Odd-address byte only; reg n = E00001 + 2*n, n=0..15. |
| E01000–E01FFF | CF task file (CS0) | 16-bit data at E01000; other regs = E01001 + 2*n, n=1..7, byte only. |
| E02000–E02FFF | CF control (CS1) | E0200D alternate status/device control, E0200F drive address if supported; odd-byte only. |
| E03000–E03FFF | LCD | E03001/E03003 byte accesses, A1 selects the register. |
| E04000–E04FFF | Expansion CS0 | Odd-address byte regs E04001 + 2*n, n=0..255. |
| E05000–E05FFF | Expansion CS1 | Odd-address byte regs E05001 + 2*n, n=0..255. |
| E06000–E06FFF | System control | Supervisor data byte write to E06001, bit 0 = 1 permanently disables overlay until SYS_INIT. Bit 0 = 0 leaves it unchanged. No readback. |
| E07000–E07FFF | MC68681 DUART1 (U14) | Odd-address byte only; reg n = E07001 + 2*n, n=0..15. |
| Other | Unmapped | BERR. |

The full upper address bits are decoded: E10000 etc are not aliases of E00000, unlike the old Verilog. Lower peripheral registers repeat within their 4 KiB pages according to physical address connections. System control matches A1..7=0, so E06101, E06201 ... E06F01 are aliases because A8..11 never reach U6. Firmware must use canonical addresses. ROM/RAM accessed in valid program or data function codes; peripherals only data function codes. User code may access peripheral pages other than the supervisor-only system register.

The MC68000 does not have a relocatable vector base. Link ROM at D00000, lay reset vectors at offset 0 in the physical ROM image, and set initial SSP to 00100000 (top of SRAM, predecrement stack) and PC to the permanent ROM entry point. Copy vector table into shadow SRAM at address zero with no interrupts enabled, then write byte 1 at E06001 from code running in permanent ROM. CPU RESET instruction resets external devices but does not restore the overlay. System supervisor SYS_INIT restores it. Update linker, ROM image, startup, emulator and monitor together after map approval; the current code is deliberately unchanged. CF data word ordering needs appropriate byte conversion in the block driver for ATA sector byte streams.

## Bus protocol

- Qualify all transactions using AS, data strobes, direction, FC and byte lane. Device selects cannot overlap except the two banks of the same memory.
- Use rising MPUCLOCK edges; clear per-beat counter and completion/error/strobe state when both DS deassert or AS ends (for normal cycles), or on reset. This accommodates read-modify-write with AS held across data beats. Memory selects respond directly; slow select and strobe are independently registered sticky enables to avoid binary counter decode glitches.
- Fast memory and control access: ACK after count >=3. UART select after 2 rising clocks, ACK only after count >=5 and the selected DUART's independently synchronized DTACK. An acknowledgement from the other DUART cannot complete the cycle. No UART IACK drive (tied inactive on board).
- CF, LCD and EXP select after 2 rising edges, strobe after 4; ACK when count >=20 and ready. CF IORDY/EXP_WAIT pass through two flip-flops. At 16 MHz initial slow strobe target is at least about 1 us, longer at 8/4 MHz. This is not a fabricated timing guarantee.
- Completion/error remain asserted for the rest of the beat. Invalid cycles BERR after count >=3; unready valid cycles BERR at saturating count 255 (roughly 16/32/64 us at 16/8/4 MHz). Ready takes priority at timeout. CPU-space IACK handled separately; no DTACK or device CS for valid IACK.
- Interrupt requests pass through two flops, then encode active-low IPL levels 4 (shared UART0/UART1 IRQ), 3 (CF), 2 (EXP_IRQ1), 1 (EXP_IRQ0). VPA autovectors levels 1..4; unexpected CPU-space cycles BERR. CPU vector numbers = 24 + level. Device handlers clear their source, not a CPLD register. The level 4 handler must examine both DUART interrupt status/mask state and service all pending sources (including simultaneously asserted sources).

## Run the functional checks

```sh
python3 src/cpld/test_equations.py -v
```

This evaluates the actual source equations with ideal zero-delay logic and simultaneous edge updates. Tests: all 4096 page bases, exact physical pin mapping and directions, both DUARTs (all 16 registers, read/write, independent ACK, timeout, reset and back-to-back cycles), boot shadow and remap, byte/word rules, wait and timeout, sticky termination, RMW, all interrupt priority combinations and IACK, invalid cycles, reset abort. This is **not** a WinCUPL compile, JEDEC generator, fitter, real timing analysis, or electrical validation.

## Compiler decomposition (revision 02)

The initial CUPL compile spent over an hour at full CPU utilization even with M1 minimization. Declare 25 shared combinatorial decode/handshake expressions as physical PINNODE feedback nodes to constrain SOP expansion. This preserves the equation semantics and pin assignments, but consumes buried macrocell/routing resources and may change propagation delays. This is a compilation workaround candidate, not a measured fit result. If M1 still stalls, try M0 (no minimization) to isolate compiler optimization from fitting; preserve the console/log and generated PLA if available.

## Fitter routing constraints (revision 03)

The revision 02 fitter report (`misa.fit`, 2026-12-18) reaches placement with 80/128 macrocells shown in the incomplete allocation. LABs A/B/F reach 40/40 fan-in; the report also creates twelve separate asynchronous reset patch nodes after collapsing the shared `beat` signal. The fitted equations inline the upper address decode rather than retaining `io_base`. Revision 03 sets Microchip fitter PROPERTY options: keep physical pin preassignments, preserve shared `beat`, `io_base`, `inc`, and `mapped` feedback using `soft_buffer`, and enable hardware XOR synthesis for the counter. Verify options and retained feedback in the next report. No logical equations or pin declarations changed. The previous report is evidence of a failed fit, not a valid build.

## Successful fit evidence (revision 03)

WinCUPL II / ATF1508 fitter 1918, 2026-12-18 12:14:16. The committed `misa.pld` and `misa_glue.pld` have identical Git blob IDs. `misa.fit` ends in Design FITS, PLCC84, JTAG ON, Secure OFF. The pin report and I/O report retain all 64 application signal pin numbers (37 inputs, 27 outputs), with JTAG at 14/23/62/71; the fitter confirms MCLK at pin 83, SYS_INIT at pin 1, all 27 registers use global clock, overlay uses global reset, power-down functions off. No repeated per-beat AR patches remain. The JEDEC declares 74,136 fuses, its computed fuse checksum matches C1E49.

| Resource | Used | Capacity |
|---|---:|---:|
| Macrocells | 65 | 128 |
| Flip-flops | 27 | 128 |
| Foldback nodes | 28 | 128 |
| Combined nodes/foldbacks | 93 | 128 |
| Product terms | 153 | 640 |
| Max LAB fan-in | 26 | 40 |
| Application signal pins | 64 | 64 |

LAB C uses 16/16 macrocells, so aggregate spare capacity is not a guarantee of any future fit. No dedicated timing report was supplied. This is placement/routing feasibility evidence for the frozen pinout, not proof of electrical timing or hardware operation; retain the 4/8/16 MHz clock options, all debug and JTAG access. Re-run fit after any CPLD changes.

## Dual DUART changes (revision 04)

The new U6 pinout differs materially from revision 03. All CPU, memory, power, clock and JTAG pins are unchanged. Peripheral pins 55 onward are reorganized:

| Pin | Signal | Direction |
|---:|---|---|
| 55 | UART0_CS_N | Output |
| 56 | UART0_DTACK_N | Input |
| 57 | UART1_CS_N | Output |
| 58 | UART1_DTACK_N | Input |
| 60 | UART_IRQ_N | Input |
| 61 | CF_CS0_N | Output |
| 63 | CF_CS1_N | Output |
| 64 | CF_RD_N | Output |
| 65 | CF_WR_N | Output |
| 67 | CF_IORDY | Input |
| 68 | CF_IRQ | Input |
| 69 | VID_CS_N | Output |
| 70 | IO_RD_N | Output |
| 73 | IO_WR_N | Output |
| 74 | EXP_CS0_N | Output |
| 75 | EXP_CS1_N | Output |
| 76 | EXP_IRQ0_N | Input |
| 77 | EXP_IRQ1_N | Input |
| 79 | EXP_WAIT_N | Input |
| 80 | DEBUG0 | Output |
| 81 | DEBUG1 | Output |

Preserve revision 03 fitter properties. Revision 04 adds a physical decode feedback node and two clocked synchronizer registers for UART1; removes the two spare outputs and retains one shared IRQ synchronizer. The measured fit uses 29 registers; see the evidence below.

Revision 03 reports and JEDEC are historical evidence only (Git commit `cfcb668a86a9a3ce2d49d46f89dd19d97e37decf`). **Do not program the old JEDEC.** The current `misa.pld` is a byte-identical copy of `misa_glue.pld` for the existing WinCUPL project. The current generated files are from the revision 04 fit below. Rebuild and re-audit after source or pinout changes.

## Successful fit evidence (revision 04)

WinCUPL II / ATF1508 fitter 1918, 2026-12-18 13:26:19. The committed `misa.pld` and `misa_glue.pld` share Git blob `62b5085a92a9fc9c16e9d11a57ff194fb4351f00`. Fitter report blob `b31ed0cf248443b4a1a77913f159ffe9c8a51721` ends in Design FITS, PLCC84, JTAG ON, Secure OFF. The pin and IO reports match all 64 application signal assignments and directions (38 inputs, 26 outputs). The four JTAG pins are reserved. MCLK and SYS_INIT use pins 83 and 1, all 29 registers use global clock, overlay uses global reset, power-down functions off. Shared feedback nodes beat, io_base, inc and mapped are retained; the fitted ready equation qualifies each independently synchronized DUART acknowledgment by its own address decode. The JEDEC blob `1faba74c4e977e9f0abbd979115d5d4de0b4fbeb` declares 74,136 fuses, computed fuse checksum matches 2D3F. All 12 equation test groups pass.

| Resource | Rev. 03 | Rev. 04 | Capacity |
|---|---:|---:|---:|
| Macrocells | 65 | 67 | 128 |
| Flip-flops | 27 | 29 | 128 |
| Foldback nodes | 28 | 23 | 128 |
| Combined nodes/foldbacks (fitter reported) | 93 | 89 | 128 |
| Product terms | 153 | 154 | 640 |
| Max LAB fan-in | 26 | 35 | 40 |
| Application signal pins | 64 | 64 | 64 |

LAB C remains full (16/16 macrocells); LAB H uses 35/40 fan-in. One cascade is used. No dedicated timing report was supplied, so this is routing feasibility, not proof of electrical timing or hardware operation. Keep 4/8/16 MHz clock options, JTAG and debug access; review timing and bring up at 4 MHz before increasing frequency.

## Vendor compile / routing gate

Install Microchip WinCUPL II (or legacy WinCUPL with ATF15xx fitter) from https://www.microchip.com/en-us/development-tool/WinCUPL . Open `src/cpld/misa_glue.pld` and perform device-dependent compile for F1508ISPPLCC84. Do not select automatic pin assignment for physical pins. Check actual fitter speed grade and enable ISP; ensure power-down disabled. Retain generated compiler/fitter report, pinout, timing report and JEDEC as build evidence (do not program an unreviewed JEDEC into hardware).

Routing readiness / outstanding verification:
1. **Completed for revision 04:** successful device-dependent compile and fit; check macrocells, product terms, logic block/routing utilization, explicit pin directions/numbers and JTAG retention.
2. **Allocation verified for revision 04 (electrical timing pending):** verify all registers clock from MPUCLOCK GCLK1, SYS_INIT clear behavior, and no global OE or power-down unintentionally uses AS/RESET or A12/IPL2. Check asynchronous clear recovery/removal, output default levels and no unexpectedly reassigned pins.
3. **Pending:** review worst-case paths at 16 MHz: CPU strobe/FC/address to the selects; SRAM/flash read data to CPU sampling; synchronized ready to DTACK/BERR; VPA assertion and release; SRAM write data setup/hold; CF/LCD select/strobe setup, hold, recovery and total cycle; DUART handshake. Review data strobe skew on invalid word I/O accesses and reset transitions. Need post-fit delay information plus peripheral data-sheet timing and CPU board loading estimates; logic simulation alone is insufficient.
4. If fitter cannot use all the existing assignments or a peripheral needs an additional signal, revise schematic before routing. Try reducing/commoning product terms and moving state to buried macrocells before moving physical pins. Repeat the functional tests after any changes.

After routing/fabrication: validate at 4 MHz, then 8/16 MHz, with a scope/logic analyzer and actual cards/peripherals; bring up the board using external reset and a monitor ROM. Timing knobs remain firmware-programmable via reprogramming the CPLD, not through the system register.

## References

- ATF1508AS pinout: https://ww1.microchip.com/downloads/en/DeviceDoc/doc0784.pdf (dedicated pin table).
- WinCUPL and fitter: https://www.microchip.com/en-us/development-tool/WinCUPL
- ISP device selection: https://ww1.microchip.com/downloads/en/DeviceDoc/Atmel-8968-CPLD-ATF-ISP-User%20Guide.pdf
- M68000 manual: https://www.nxp.com/docs/en/reference-manual/MC68000UM.pdf
- MC68681: https://www.bitsavers.org/components/motorola/68000/MC68681_Dual_Asynchronous_Receiver_Transmitter_DUART_Sep85.pdf
