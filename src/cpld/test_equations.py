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
                           UART_DTACK_N=True, UART_IRQ_N=True, CF_IORDY=True,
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
           "UART_CS_N", "CF_CS0_N", "CF_CS1_N", "VID_CS_N",
           "EXP_CS0_N", "EXP_CS1_N")


class Tests(unittest.TestCase):
    def setUp(self):
        self.m = Logic()

    def test_pins(self):
        reserved = {3, 7, 13, 14, 19, 23, 26, 32, 38, 42,
                    43, 47, 53, 59, 62, 66, 71, 72, 78, 82}
        self.assertEqual(set(self.m.pinmap), set(range(1, 85)) - reserved)
        self.assertEqual(len(set(self.m.pinmap.values())), 64)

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
        special = {0xE00: "uart_sel", 0xE01: "cf0_sel",
                   0xE02: "cf1_sel", 0xE03: "vid_sel",
                   0xE04: "exp0_sel", 0xE05: "exp1_sel"}
        # CPU address low nibble = 0xD: CF register six, lower lane.
        for page in range(4096):
            m.cycle((page << 12) | 0xD, lane="lower")
            scope = m.scope()
            actual = {name for name in ("rom_sel", "ram_sel", "uart_sel",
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
            (0xE00001, "lower", "UART_DTACK_N"),
            (0xE01000, "word", "CF_IORDY"),
            (0xE04001, "lower", "EXP_WAIT_N"),
        ):
            idle = wait_signal == "UART_DTACK_N"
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
            (0xE07001, False, "lower", 5),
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
