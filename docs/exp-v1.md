# MISA EXP v1

Status: schematic-level draft, 2026-12-17. Electrical timing, loading and PCB implementation are not yet validated.

## Overview

J3 is a keyed 2×20, 2.54 mm expansion connector for short-cable or directly mounted 5 V peripherals. It exposes the MC68HC000 lower byte lane, eight address lines, two CPLD-generated selects, two interrupt requests and a wait request. No DMA, bus mastering or hot plugging is supported.

## Pinout

Pin numbers are physical connector contact numbers, not a cable-side drawing. Verify pin 1, key orientation and mating footprint before assembly. Directions are relative to the motherboard. A slash denotes active-low; schematic net names omit the slash.

| Odd pin | Signal | Direction | Even pin | Signal | Direction |
|---:|---|---|---:|---|---|
| 1 | GND | Power | 2 | +5V | Power out |
| 3 | D0 | Bidirectional | 4 | D1 | Bidirectional |
| 5 | D2 | Bidirectional | 6 | D3 | Bidirectional |
| 7 | D4 | Bidirectional | 8 | D5 | Bidirectional |
| 9 | D6 | Bidirectional | 10 | D7 | Bidirectional |
| 11 | GND | Power | 12 | GND | Power |
| 13 | A1 | Out | 14 | A2 | Out |
| 15 | A3 | Out | 16 | A4 | Out |
| 17 | A5 | Out | 18 | A6 | Out |
| 19 | A7 | Out | 20 | A8 | Out |
| 21 | GND | Power | 22 | GND | Power |
| 23 | /IO_RD | Out | 24 | /IO_WR | Out |
| 25 | /EXP_CS0 | Out | 26 | /EXP_CS1 | Out |
| 27 | /EXP_IRQ0 | In | 28 | /EXP_IRQ1 | In |
| 29 | /RESET | Out | 30 | /EXP_WAIT | In |
| 31 | MPUCLOCK | Out | 32 | /LDS | Out |
| 33 | /DTACK | Out (monitor) | 34 | /AS | Out (monitor) |
| 35 | GND | Power | 36 | R/W | Out (monitor) |
| 37 | GND | Power | 38 | +5V | Power out |
| 39 | GND | Power | 40 | +5V | Power out |

Total: 8 data, 8 address, 13 control/status, 8 ground and 3 supply contacts.

## Addressing and transactions

- A1 is the peripheral register address bit 0; A8 is bit 7. Each select can expose up to 256 byte registers (512 bytes of CPU address space).
- Register n is accessed at an even-aligned peripheral base + 2*n + 1, using an 8-bit CPU access on D0–D7. The absolute bases and aliasing policy are TBD.
- /IO_RD and /IO_WR are shared with the LCD. A daughterboard must qualify its accesses with its assigned /EXP_CS signal; the strobes alone are not sufficient.
- A read drives D0–D7 only during a selected read; a write samples D0–D7 during a selected write, meeting the eventual setup and hold requirements. Otherwise data outputs must be high impedance.
- /EXP_WAIT is an active-low open-drain request to extend a selected transaction. Assert it early enough for the motherboard to sample it; release it when ready. Exact sampling and timeout rules are TBD.
- /EXP_IRQ0 and /EXP_IRQ1 are active-low open-drain requests. Interrupt levels and acknowledgement policy are TBD.
- /AS, /LDS, R/W (high = read) and /DTACK are CPU observation signals only. Daughterboards must never drive them or any other motherboard output.
- /RESET is a peripheral reset input, including CPU-issued RESET instructions.
- MPUCLOCK is the selected CPU clock; nominal 8 or 16 MHz, with experimental 4 MHz and external clock options. Do not assume a fixed frequency.

## Electrical requirements

The bus is unbuffered. Use 5 V-compatible logic, including compatible input thresholds for legacy TTL-level outputs and safe output levels for every bus receiver. Never connect non-5-V-tolerant inputs directly. Use short connections, avoid excessive capacitive loading and provide local decoupling. Power down before connecting or removing a board; avoid back-powering through signal pins.

Motherboard J3 has 4.7 kΩ pull-ups to +5 V on /EXP_CS0, /EXP_CS1, /EXP_IRQ0, /EXP_IRQ1 and /EXP_WAIT (R71–R75). /IO_RD and /IO_WR have pull-ups elsewhere on the motherboard. C45 (47 µF) and C46 (100 nF) decouple the connector supply. IRQ and WAIT must be released when inactive, not actively driven high.

The connector supply current budget is TBD; do not assume the three +5 V contacts permit an arbitrary load. Daughterboards should filter sensitive analog supplies locally.

## Example: YM2151 audio daughterboard

Connect D0–D7 to the chip data bus, A1 to A0, /EXP_CS0 to /CS, /IO_RD to /RD, /IO_WR to /WR, /RESET to /IC, and /IRQ to /EXP_IRQ0 (verify open-drain compatibility). Use a local audio oscillator and retain the YM3012 DAC and analog circuitry on the daughterboard. Observe the YM2151 busy flag and device-specific timing in firmware.

## Validation before freezing v1

- Fit CPLD logic and verify select exclusivity, byte-lane gating, reset behavior and asynchronous WAIT/IRQ handling.
- Define minimum read/write pulse widths, setup/hold, recovery, wait sampling and timeout behavior. A conservative approximately 1 µs access is an initial design target, not a guaranteed timing contract.
- Verify bus contention avoidance and signal integrity at supported clock rates with the LCD, CF and daughterboard attached.
- Verify connector orientation, power budget and physical clearances.
- Finalize address map and interrupt assignments separately.

The Wi-Fi daughterboard uses the DUART serial connector rather than this parallel bus.
