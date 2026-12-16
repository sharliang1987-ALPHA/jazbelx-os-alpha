#!/usr/bin/env python3
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/system_manager.py"
spec = importlib.util.spec_from_file_location("alpha_system_manager", MODULE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

class SystemManagerTests(unittest.TestCase):
    def test_report_is_atomic_json_and_marks_no_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "nested" / "status.json"
            payload = {"status": "ok", "upgrade_count": 1, "packages": ["demo"],
                       "execution": "not_performed", "requires_authorization": True,
                       "reboot_required": None}
            module.write_report(payload, target)
            self.assertEqual(json.loads(target.read_text()), payload)

    def test_cli_rejects_unknown_arguments(self):
        self.assertEqual(module.main(["--install"]), 2)

if __name__ == "__main__":
    unittest.main()
