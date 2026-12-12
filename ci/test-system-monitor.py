#!/usr/bin/env python3
"""Unit tests for the read-only Alpha system monitor."""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/system_monitor.py"

# The monitor's pure telemetry helpers must be testable on CI runners without Tk.
tk_stub = types.ModuleType("tkinter")
tk_stub.Tk = object
ttk_stub = types.ModuleType("tkinter.ttk")
tk_stub.ttk = ttk_stub
sys.modules.setdefault("tkinter", tk_stub)
sys.modules.setdefault("tkinter.ttk", ttk_stub)

spec = importlib.util.spec_from_file_location("alpha_system_monitor", MODULE_PATH)
monitor = importlib.util.module_from_spec(spec)
assert spec and spec.loader
spec.loader.exec_module(monitor)


class MonitorTests(unittest.TestCase):
    def test_cpu_percent(self):
        self.assertAlmostEqual(monitor.cpu_percent((100, 40), (200, 90)), 50.0)
        self.assertIsNone(monitor.cpu_percent(None, (200, 90)))
        self.assertIsNone(monitor.cpu_percent((100, 40), (100, 40)))

    def test_cpu_percent_is_bounded(self):
        self.assertEqual(monitor.cpu_percent((10, 10), (20, 5)), 100.0)

    def test_format_bytes(self):
        self.assertEqual(monitor.format_bytes(0), "0.0 B")
        self.assertEqual(monitor.format_bytes(1024), "1.0 KB")
        self.assertEqual(monitor.format_bytes(1024 ** 2), "1.0 MB")

    def test_format_uptime(self):
        self.assertEqual(monitor.format_uptime(None), "No disponible")
        self.assertEqual(monitor.format_uptime(90061), "1 d  01:01")

    def test_memory_info_uses_memavailable(self):
        with tempfile.TemporaryDirectory() as temp:
            proc = Path(temp)
            (proc / "meminfo").write_text(
                "MemTotal:       1024 kB\nMemAvailable:    256 kB\n",
                encoding="ascii",
            )
            original = monitor.PROC
            monitor.PROC = proc
            try:
                self.assertEqual(monitor.memory_info(), (768 * 1024, 1024 * 1024))
            finally:
                monitor.PROC = original


if __name__ == "__main__":
    unittest.main(verbosity=2)
