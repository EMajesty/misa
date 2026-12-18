# MISA CPLD v1 routing candidate

Status: revision 03 compiled and fitted successfully; application pin allocation reviewed. **Electrical timing is not signed off.** The CPLD connectivity may be frozen for placement/routing with conservative clock bring-up and timing validation still required before full-speed operation. This design is a proposed replacement for the legacy `src/cpld/test.v`, not a claim that the current monitor/emu already uses this map.

Schematic baseline: main commit `c8d520d97cf852ef52422910cdf2d1c93803818e`, U6 ATF1508AS-10JU84. No schematic or PCB files changed.

## Hardware contract

- Target: F1508ISPPLCC84 (JTAG retained). All 64 remaining signal pins assigned explicitly: 37 inputs and 27 outputs. Four JTAG pins (14, 23, 62, 71) and all VCC/GND pins reserved.
- Pin 83 MPUCLOCK uses GCLK1; pin 1 SYS_INIT is active high (GCLR); pin 84 /RESET is a separate input, also asserted by CPU RESET instruction. Do not enable the power-down functions on pins 12 and 45.
- /AS, /UDS, /LDS, R/W, FC0..2, D0 and A1..7/A12..23 are CPLD inputs. A8..11 are absent; A8 still reaches expansion directly. The CPLD does not drive the data bus. D0 is sampled only for the overlay write.
- ROM/RAM upper and lower byte lane selects, shared SRAM OE/WE and flash OE are active low. Flash WE/PGM is tied high in the schematic; no in-circuit flash programming.
- DUART DTACK and IRQ are active-low, CF IRQ and IORDY active-high. EXP_WAIT and both EXP IRQs are active-low. Reset-driven selects and strobes are inactive. No bus mastering or DMA.
- Debug0 = RAM visible, Debug1 = fault latch, SPARE0 = completion latch, SPARE1 = active slow access awaiting completion.

## Proposed address map (24-bit byte addresses)

| Range | Device | Access |
|---|---|---|
| 000000–0FFFFF | SRAM / boot ROM overlay | Byte/word. Reads ROM until overlay disabled; writes always go to SRAM. |
| D00000–DFFFFF | Permanent ROM | Byte/word read; writes bus-error. |
| E00000–E00FFF | MC68681 DUART | Odd-address byte only; reg n = E00001 + 2*n, n=0..15. |
| E01000–E01FFF | CF task file (CS0) | 16-bit data at E01000; other regs = E01001 + 2*n, n=1..7, byte only. |
| E02000–E02FFF | CF control (CS1) | E0200D alternate status/device control, E0200F drive address if supported; odd-byte only. |
| E03000–E03FFF | LCD | E03001/E03003 byte accesses, A1 selects the register. |
| E04000–E04FFF | Expansion CS0 | Odd-address byte regs E04001 + 2*n, n=0..255. |
| E05000–E05FFF | Expansion CS1 | Odd-address byte regs E05001 + 2*n, n=0..255. |
| E06000–E06FFF | System control | Supervisor data byte write to E06001, bit 0 = 1 permanently disables overlay until SYS_INIT. Bit 0 = 0 leaves it unchanged. No readback. |
| Other | Unmapped | BERR. |

The full upper address bits are decoded: E10000 etc are not aliases of E00000, unlike the old Verilog. Lower peripheral registers repeat within their 4 KiB pages according to physical address connections. System control matches A1..7=0, so E06101, E06201 ... E06F01 are aliases because A8..11 never reach U6. Firmware must use canonical addresses. ROM/RAM accessed in valid program or data function codes; peripherals only data function codes. User code may access peripheral pages other than the supervisor-only system register.

The MC68000 does not have a relocatable vector base. Link ROM at D00000, lay reset vectors at offset 0 in the physical ROM image, and set initial SSP to 00100000 (top of SRAM, predecrement stack) and PC to the permanent ROM entry point. Copy vector table into shadow SRAM at address zero with no interrupts enabled, then write byte 1 at E06001 from code running in permanent ROM. CPU RESET instruction resets external devices but does not restore the overlay. System supervisor SYS_INIT restores it. Update linker, ROM image, startup, emulator and monitor together after map approval; the current code is deliberately unchanged. CF data word ordering needs appropriate byte conversion in the block driver for ATA sector byte streams.

## Bus protocol

- Qualify all transactions using AS, data strobes, direction, FC and byte lane. Device selects cannot overlap except the two banks of the same memory.
- Use rising MPUCLOCK edges; clear per-beat counter and completion/error/strobe state when both DS deassert or AS ends (for normal cycles), or on reset. This accommodates read-modify-write with AS held across data beats. Memory selects respond directly; slow select and strobe are independently registered sticky enables to avoid binary counter decode glitches.
- Fast memory and control access: ACK after count >=3. UART select after 2 rising clocks, ACK only after count >=5 and synchronized DUART DTACK. No UART IACK drive (tied inactive on board).
- CF, LCD and EXP select after 2 rising edges, strobe after 4; ACK when count >=20 and ready. CF IORDY/EXP_WAIT pass through two flip-flops. At 16 MHz initial slow strobe target is at least about 1 us, longer at 8/4 MHz. This is not a fabricated timing guarantee.
- Completion/error remain asserted for the rest of the beat. Invalid cycles BERR after count >=3; unready valid cycles BERR at saturating count 255 (roughly 16/32/64 us at 16/8/4 MHz). Ready takes priority at timeout. CPU-space IACK handled separately; no DTACK or device CS for valid IACK.
- Interrupt requests pass through two flops, then encode active-low IPL levels 4 (UART), 3 (CF), 2 (EXP_IRQ1), 1 (EXP_IRQ0). VPA autovectors levels 1..4; unexpected CPU-space cycles BERR. CPU vector numbers = 24 + level. Device handlers clear their source, not a CPLD register.

## Run the functional checks

```sh
python3 src/cpld/test_equations.py -v
```

This evaluates the actual source equations with ideal zero-delay logic and simultaneous edge updates. Tests: all 4096 page bases, assigned pins, boot shadow and remap, byte/word rules, wait and timeout, sticky termination, RMW, all interrupt priority combinations and IACK, invalid cycles, reset abort. This is **not** a WinCUPL compile, JEDEC generator, fitter, real timing analysis, or electrical validation.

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

## Vendor compile / routing gate

Install Microchip WinCUPL II (or legacy WinCUPL with ATF15xx fitter) from https://www.microchip.com/en-us/development-tool/WinCUPL . Open `src/cpld/misa_glue.pld` and perform device-dependent compile for F1508ISPPLCC84. Do not select automatic pin assignment for physical pins. Check actual fitter speed grade and enable ISP; ensure power-down disabled. Retain generated compiler/fitter report, pinout, timing report and JEDEC as build evidence (do not program an unreviewed JEDEC into hardware).

Routing readiness / outstanding verification:
1. **Completed for revision 03:** successful device-dependent compile and fit; check macrocells, product terms, logic block/routing utilization, explicit pin directions/numbers and JTAG retention.
2. **Allocation verified for revision 03:** verify all registers clock from MPUCLOCK GCLK1, SYS_INIT clear behavior, and no global OE or power-down unintentionally uses AS/RESET or A12/IPL2. Check asynchronous clear recovery/removal, output default levels and no unexpectedly reassigned pins.
3. **Pending:** review worst-case paths at 16 MHz: CPU strobe/FC/address to the selects; SRAM/flash read data to CPU sampling; synchronized ready to DTACK/BERR; VPA assertion and release; SRAM write data setup/hold; CF/LCD select/strobe setup, hold, recovery and total cycle; DUART handshake. Review data strobe skew on invalid word I/O accesses and reset transitions. Need post-fit delay information plus peripheral data-sheet timing and CPU board loading estimates; logic simulation alone is insufficient.
4. If fitter cannot use all the existing assignments or a peripheral needs an additional signal, revise schematic before routing. Try reducing/commoning product terms and moving state to buried macrocells before moving physical pins. Repeat the functional tests after any changes.

After routing/fabrication: validate at 4 MHz, then 8/16 MHz, with a scope/logic analyzer and actual cards/peripherals; bring up the board using external reset and a monitor ROM. Timing knobs remain firmware-programmable via reprogramming the CPLD, not through the system register.

## References

- ATF1508AS pinout: https://ww1.microchip.com/downloads/en/DeviceDoc/doc0784.pdf (dedicated pin table).
- WinCUPL and fitter: https://www.microchip.com/en-us/development-tool/WinCUPL
- ISP device selection: https://ww1.microchip.com/downloads/en/DeviceDoc/Atmel-8968-CPLD-ATF-ISP-User%20Guide.pdf
- M68000 manual: https://www.nxp.com/docs/en/reference-manual/MC68000UM.pdf
- MC68681: https://www.bitsavers.org/components/motorola/68000/MC68681_Dual_Asynchronous_Receiver_Transmitter_DUART_Sep85.pdf
