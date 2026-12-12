"""Tests for the bounded read-only ALPHA process inventory."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

MODULE_PATH = Path(__file__).parents[1] / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-process-inventory.py"
SPEC = importlib.util.spec_from_file_location("alpha_process_inventory", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def make_process(root: Path, pid: int, name: str, state: str, resident_pages: int):
    proc = root / str(pid)
    proc.mkdir()
    (proc / "comm").write_text(name + "\n", encoding="utf-8")
    (proc / "stat").write_text(f"{pid} ({name}) {state} 1 0 0 0 0 0\n", encoding="utf-8")
    (proc / "statm").write_text(f"100 {resident_pages} 0 0 0 0 0\n", encoding="utf-8")


class ProcessInventoryTests(unittest.TestCase):
    def test_returns_bounded_process_metadata_and_memory_order(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_process(root, 11, "worker-a", "S", 2)
            make_process(root, 12, "worker-b", "R", 9)
            result = MODULE.inventory(root, limit=10)
            self.assertEqual(result["process_count"], 2)
            self.assertEqual(result["top_memory"][0]["pid"], 12)
            self.assertEqual(result["top_memory"][0]["name"], "worker-b")
            self.assertFalse(result["collection"]["command_lines_read"])
            self.assertFalse(result["collection"]["environment_read"])

    def test_ignores_non_pid_entries_and_incomplete_processes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "self").mkdir()
            (root / "13").mkdir()
            result = MODULE.inventory(root)
            self.assertEqual(result["process_count"], 0)

    def test_rejects_limit_outside_safe_bounds(self):
        with self.assertRaises(ValueError):
            MODULE.inventory(limit=0)
        with self.assertRaises(ValueError):
            MODULE.inventory(limit=MODULE.MAX_PROCESSES + 1)

    def test_sanitizes_control_characters_in_process_name(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            make_process(root, 21, "worker\x01safe", "S", 1)
            result = MODULE.inventory(root)
            self.assertNotIn("\x01", result["top_memory"][0]["name"])


if __name__ == "__main__":
    unittest.main()
