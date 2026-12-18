#!/usr/bin/env python3
"""Evaluate the equations in misa_glue.pld, not a duplicate HDL model.

Only the CUPL expression subset used here is supported. This is a
zero-delay, ideal-clock functional test; it is NOT a CUPL compiler,
fitter, electrical timing simulation, or metastability analysis.
"""
import re
import unittest
from pathlib import Path

SOURCE = Path(__file__).with_name("misa_glue.pld")


class Scope(dict):
    def __init__(self, model):
        super().__init__(model.inputs | model.state)
        self.model = model

    def __missing__(self, key):
        value = bool(eval(self.model.eq[key], {"__builtins__": {}}, self))
        self[key] = value
        return value


class Logic:
    def __init__(self):
        src = re.sub(r"/\*.*?\*/", "", SOURCE.read_text(), flags=re.S)
        self.eq = {}
        self.pinmap = {}
        self.state = {}
        self.nodes = set()
        for statement in src.split(";"):
            statement = statement.strip()
            if m := re.fullmatch(r"PIN\s+(\d+)\s*=\s*(\w+)", statement):
                self.pinmap[int(m[1])] = m[2]
            elif m := re.fullmatch(r"PINNODE\s*=\s*(\w+)", statement):
                self.nodes.add(m[1])
            elif m := re.fullmatch(r"([\w.]+)\s*=\s*(.*)", statement, re.S):
                key, expr = m.groups()
                for old, new in (("!", " not "), ("&", " and "),
                                 ("#", " or "), ("$", " != ")):
                    expr = expr.replace(old, new)
                self.eq[key] = compile(" ".join(expr.split()), key, "eval")
        # Combinatorial PINNODEs are physical feedback nodes, not state.
        self.state = {node: False for node in self.nodes
                      if f"{node}.D" in self.eq}
        assert self.nodes == set(self.state) | (self.nodes & self.eq.keys())
        self.inputs = {name: False for name in self.pinmap.values()
                       if name not in self.eq}
        self.inputs.update(AS_N=True, LDS_N=True, UDS_N=True, RESET_N=True,
                           UART0_DTACK_N=True, UART1_DTACK_N=True,
                           UART_IRQ_N=True, CF_IORDY=True,
                           EXP_WAIT_N=True, EXP_IRQ0_N=True, EXP_IRQ1_N=True)
        for reg in self.state:
            assert f"{reg}.D" in self.eq and f"{reg}.AR" in self.eq
            assert eval(self.eq[f"{reg}.CK"], {}, {"MCLK": True})
        self.set(SYS_INIT=True, RESET_N=False)
        self.set(SYS_INIT=False, RESET_N=True)
        self.tick(3)

    def scope(self):
        return Scope(self)

    def get(self, name):
        return self.scope()[name]

    def settle(self):
        scope = self.scope()
        for reg in self.state:
            if scope[f"{reg}.AR"]:
                self.state[reg] = False

    def set(self, **signals):
        assert signals.keys() <= self.inputs.keys(), signals
        self.inputs.update(signals)
        self.settle()

    def tick(self, n=1):
        for _ in range(n):
            scope = self.scope()
            self.state = {
                reg: False if scope[f"{reg}.AR"] else scope[f"{reg}.D"]
                for reg in self.state
            }
            self.settle()

    def cycle(self, addr, *, read=True, lane="word", fc=5, d0=0):
        self.set(AS_N=False, RW_RD=read, LDS_N=lane == "upper",
                 UDS_N=lane == "lower", D0=bool(d0),
                 **{f"A{i}": bool(addr & (1 << i))
                    for i in [*range(1, 8), *range(12, 24)]},
                 **{f"FC{i}": bool(fc & (1 << i)) for i in range(3)})

    def end(self, hold_as=False):
        self.set(AS_N=not hold_as, LDS_N=True, UDS_N=True)

    def assert_only(self, case, selects):
        active = {x for x in SELECTS if not self.get(x)}
        case.assertEqual(active, set(selects))

    def terminate(self, limit=270):
        for i in range(limit):
            active = [x for x in ("DTACK_N", "BERR_N", "VPA_N")
                      if not self.get(x)]
            assert len(active) <= 1, active
            if active:
                return active[0], i
            self.tick()
        raise AssertionError("cycle did not terminate")


SELECTS = ("ROML_CS_N", "ROMH_CS_N", "RAML_CS_N", "RAMH_CS_N",
           "UART0_CS_N", "UART1_CS_N", "CF_CS0_N", "CF_CS1_N", "VID_CS_N",
           "EXP_CS0_N", "EXP_CS1_N")


class Tests(unittest.TestCase):
    def setUp(self):
        self.m = Logic()

    def test_pins(self):
        reserved = {3, 7, 13, 14, 19, 23, 26, 32, 38, 42,
                    43, 47, 53, 59, 62, 66, 71, 72, 78, 82}
        self.assertEqual(set(self.m.pinmap), set(range(1, 85)) - reserved)
        self.assertEqual(len(set(self.m.pinmap.values())), 64)
        # Exact physical U6 map, schematic main 7834580, not merely pin counts.
        expected = {
            1: "SYS_INIT", 2: "AS_N", 4: "A1", 5: "A2", 6: "A3",
            8: "A4", 9: "A5", 10: "A6", 11: "A7", 12: "A12",
            15: "A13", 16: "A14", 17: "A15", 18: "A16",
            20: "A17", 21: "A18", 22: "A19", 24: "A20", 25: "A21",
            27: "A22", 28: "A23", 29: "FC0", 30: "FC1", 31: "FC2",
            33: "UDS_N", 34: "LDS_N", 35: "RW_RD", 36: "D0",
            37: "DTACK_N", 39: "BERR_N", 40: "VPA_N",
            41: "IPL0_N", 44: "IPL1_N", 45: "IPL2_N",
            46: "ROML_CS_N", 48: "ROMH_CS_N", 49: "ROM_OE_N",
            50: "RAML_CS_N", 51: "RAMH_CS_N", 52: "RAM_OE_N",
            54: "RAM_WE_N", 55: "UART0_CS_N", 56: "UART0_DTACK_N",
            57: "UART1_CS_N", 58: "UART1_DTACK_N", 60: "UART_IRQ_N",
            61: "CF_CS0_N", 63: "CF_CS1_N", 64: "CF_RD_N", 65: "CF_WR_N",
            67: "CF_IORDY", 68: "CF_IRQ", 69: "VID_CS_N",
            70: "IO_RD_N", 73: "IO_WR_N", 74: "EXP_CS0_N", 75: "EXP_CS1_N",
            76: "EXP_IRQ0_N", 77: "EXP_IRQ1_N", 79: "EXP_WAIT_N",
            80: "DEBUG0", 81: "DEBUG1", 83: "MCLK", 84: "RESET_N",
        }
        self.assertEqual(self.m.pinmap, expected)
        expected_inputs = set(expected[p] for p in (
            1, 2, 4, 5, 6, 8, 9, 10, 11, 12, 15, 16, 17, 18, 20, 21,
            22, 24, 25, 27, 28, 29, 30, 31, 33, 34, 35, 36, 56, 58, 60,
            67, 68, 76, 77, 79, 83, 84))
        self.assertEqual(set(self.m.inputs), expected_inputs)

    def test_boot_and_shadow(self):
        m = self.m
        m.cycle(0)
        m.assert_only(self, ["ROML_CS_N", "ROMH_CS_N"])
        self.assertEqual(m.terminate()[0], "DTACK_N")
        m.end()
        m.cycle(0, read=False, lane="lower")
        m.assert_only(self, ["RAML_CS_N"])
        self.assertFalse(m.get("RAM_WE_N"))
        self.assertTrue(m.get("ROM_OE_N"))
        m.end()
        for data in (0, 1):
            m.cycle(0xE06001, read=False, lane="lower", d0=data)
            self.assertEqual(m.terminate()[0], "DTACK_N")
            m.end()
            self.assertEqual(m.get("ram_visible"), bool(data))
        m.cycle(0)
        m.assert_only(self, ["RAML_CS_N", "RAMH_CS_N"])
        m.end()
        m.cycle(0xD00000, fc=6)
        m.assert_only(self, ["ROML_CS_N", "ROMH_CS_N"])
        m.end()
        m.set(RESET_N=False)
        m.set(RESET_N=True)
        self.assertTrue(m.get("ram_visible"))
        m.set(SYS_INIT=True)
        m.set(SYS_INIT=False)
        self.assertFalse(m.get("ram_visible"))

    def test_all_pages(self):
        m = self.m
        special = {0xE00: "uart0_sel", 0xE01: "cf0_sel",
                   0xE02: "cf1_sel", 0xE03: "vid_sel",
                   0xE04: "exp0_sel", 0xE05: "exp1_sel",
                   0xE07: "uart1_sel"}
        # CPU address low nibble = 0xD: CF register six, lower lane.
        for page in range(4096):
            m.cycle((page << 12) | 0xD, lane="lower")
            scope = m.scope()
            actual = {name for name in ("rom_sel", "ram_sel", "uart0_sel", "uart1_sel",
                      "cf0_sel", "cf1_sel", "vid_sel", "exp0_sel",
                      "exp1_sel", "sys_sel") if scope[name]}
            expected = ({"rom_sel"} if page >> 8 in (0, 13) else
                        {special[page]} if page in special else set())
            self.assertEqual(actual, expected, hex(page))
            m.end()

    def test_cf_lanes_and_strobes(self):
        m = self.m
        for addr, lane, expected in (
            (0xE01000, "word", "CF_CS0_N"),
            (0xE01001, "lower", None),
            (0xE01003, "lower", "CF_CS0_N"),
            (0xE01002, "word", None),
            (0xE0200D, "lower", "CF_CS1_N"),
            (0xE02001, "lower", None),
        ):
            m.cycle(addr, lane=lane)
            self.assertTrue(m.get("CF_RD_N"))
            m.tick(2)
            m.assert_only(self, [expected] if expected else [])
            self.assertTrue(m.get("CF_RD_N"))
            m.tick(2)
            self.assertEqual(m.get("CF_RD_N"), expected is None)
            self.assertEqual(m.terminate()[0],
                             "DTACK_N" if expected else "BERR_N")
            m.end()
            self.assertTrue(m.get("CF_RD_N"))

    def test_wait_and_timeout(self):
        m = self.m
        for addr, lane, wait_signal in (
            (0xE00001, "lower", "UART0_DTACK_N"),
            (0xE07001, "lower", "UART1_DTACK_N"),
            (0xE01000, "word", "CF_IORDY"),
            (0xE04001, "lower", "EXP_WAIT_N"),
        ):
            idle = wait_signal.startswith("UART")
            m.set(**{wait_signal: idle})
            m.cycle(addr, lane=lane)
            m.tick(30)
            self.assertTrue(m.get("DTACK_N"))
            m.set(**{wait_signal: not idle})
            self.assertEqual(m.terminate()[0], "DTACK_N")
            m.set(**{wait_signal: idle})
            m.tick(4)
            self.assertFalse(m.get("DTACK_N"))  # sticky
            m.end()
            m.cycle(addr, lane=lane)
            self.assertEqual(m.terminate()[0], "BERR_N")
            m.end()
            m.set(**{wait_signal: not idle})

    def test_duart_registers_and_lanes(self):
        for index, base in enumerate((0xE00000, 0xE07000)):
            for reg in range(16):
                for read in (False, True):
                    m = Logic()
                    m.cycle(base + 2 * reg + 1, lane="lower", read=read)
                    m.assert_only(self, [])
                    m.tick(2)
                    m.assert_only(self, [f"UART{index}_CS_N"])
                    m.set(**{f"UART{index}_DTACK_N": False})
                    m.tick(3)
                    self.assertTrue(m.get("DTACK_N"))
                    self.assertEqual(m.terminate(), ("DTACK_N", 1))
                    m.assert_only(self, [f"UART{index}_CS_N"])
                    m.end()
                    m.assert_only(self, [])
                    self.assertTrue(m.get("DTACK_N"))

    def test_duart_wrong_ack_and_back_to_back(self):
        m = self.m
        for index, base in enumerate((0xE00000, 0xE07000)):
            other = 1 - index
            own_ack = f"UART{index}_DTACK_N"
            other_ack = f"UART{other}_DTACK_N"
            m.set(**{own_ack: True, other_ack: False})
            m.tick(2)
            m.cycle(base + 1, lane="lower")
            m.tick(30)
            m.assert_only(self, [f"UART{index}_CS_N"])
            self.assertTrue(m.get("DTACK_N"))
            self.assertEqual(m.terminate()[0], "BERR_N")
            m.assert_only(self, [])
            m.end()
            m.cycle(base + 1, lane="lower")
            m.tick(10)
            m.set(**{own_ack: False})
            self.assertEqual(m.terminate()[0], "DTACK_N")
            m.end(hold_as=True)
            m.assert_only(self, [])
            self.assertTrue(m.get("DTACK_N"))
            # Prior device remains asserted, new device is not ready.
            m.set(**{other_ack: True})
            m.cycle((0xE07000 if index == 0 else 0xE00000) + 1,
                    lane="lower")
            m.tick(10)
            m.assert_only(self, [f"UART{other}_CS_N"])
            self.assertTrue(m.get("DTACK_N"))
            m.set(**{other_ack: False})
            self.assertEqual(m.terminate()[0], "DTACK_N")
            m.end()
            m.set(UART0_DTACK_N=True, UART1_DTACK_N=True)
            m.tick(2)

    def test_duart_reset_and_iack(self):
        for index, base in enumerate((0xE00000, 0xE07000)):
            m = Logic()
            m.cycle(base + 1, lane="lower")
            m.tick(2)
            m.assert_only(self, [f"UART{index}_CS_N"])
            m.set(RESET_N=False)
            m.assert_only(self, [])
            self.assertTrue(m.get("DTACK_N"))
            self.assertTrue(m.get("BERR_N"))
            m.end()
            m.set(RESET_N=True, UART_IRQ_N=False,
                  UART0_DTACK_N=False, UART1_DTACK_N=False)
            m.tick(2)
            m.cycle(0xFFFFF8, lane="lower", fc=7)
            m.assert_only(self, [])
            self.assertEqual(m.terminate()[0], "VPA_N")
            self.assertTrue(m.get("DTACK_N"))

    def test_io_write_and_rmw(self):
        m = self.m
        m.cycle(0xE03001, lane="lower")
        m.tick(4)
        self.assertFalse(m.get("IO_RD_N"))
        self.assertTrue(m.get("IO_WR_N"))
        self.assertEqual(m.terminate()[0], "DTACK_N")
        m.end(hold_as=True)
        self.assertTrue(m.get("DTACK_N"))
        self.assertTrue(m.get("IO_RD_N"))
        m.cycle(0xE03001, lane="lower", read=False)
        self.assertTrue(m.get("IO_WR_N"))
        m.tick(4)
        self.assertFalse(m.get("IO_WR_N"))
        self.assertTrue(m.get("IO_RD_N"))
        self.assertEqual(m.terminate()[0], "DTACK_N")
        m.end()
        self.assertTrue(m.get("IO_WR_N"))

    def test_interrupts_and_cpu_space(self):
        m = self.m
        for bits in range(16):
            m.set(UART_IRQ_N=not bool(bits & 8), CF_IRQ=bool(bits & 4),
                  EXP_IRQ1_N=not bool(bits & 2), EXP_IRQ0_N=not bool(bits & 1))
            m.tick(2)
            level = sum((not m.get(f"IPL{i}_N")) << i for i in range(3))
            self.assertEqual(level, bits.bit_length())
        for level in range(1, 8):
            m.cycle(0xFFFFF0 | level << 1, lane="lower", fc=7)
            m.assert_only(self, [])
            self.assertEqual(m.terminate()[0],
                             "VPA_N" if level <= 4 else "BERR_N")
            m.end()

    def test_invalid_cycles(self):
        m = self.m
        for addr, read, lane, fc in (
            (0xD00000, False, "word", 5),
            (0x100000, True, "word", 5),
            (0xE00000, True, "word", 5),
            (0xE03000, True, "upper", 5),
            (0xE03001, True, "lower", 6),
            (0xE06001, True, "lower", 5),
            (0xE06001, False, "lower", 1),
            (0xE06003, False, "lower", 5),
            (0xE08001, False, "lower", 5),
            (0xE07000, True, "word", 5),
            (0xE07000, True, "upper", 5),
            (0xE07001, True, "lower", 6),
        ):
            m.cycle(addr, read=read, lane=lane, fc=fc, d0=1)
            self.assertEqual(m.terminate()[0], "BERR_N")
            m.assert_only(self, [])
            self.assertFalse(m.get("ram_visible"))
            m.end()

    def test_reset_aborts(self):
        m = self.m
        m.cycle(0xE03001, lane="lower", read=False)
        m.tick(4)
        self.assertFalse(m.get("IO_WR_N"))
        m.set(RESET_N=False)
        m.assert_only(self, [])
        self.assertTrue(m.get("IO_WR_N"))
        self.assertTrue(m.get("DTACK_N"))
        self.assertTrue(m.get("BERR_N"))
        self.assertTrue(m.get("VPA_N"))


if __name__ == "__main__":
    unittest.main()
