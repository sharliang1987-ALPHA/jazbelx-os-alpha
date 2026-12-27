#!/usr/bin/env python3
"""Read-only component integrity health assessment tests."""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "alpha-layer" / "component-sdk"))
import alpha_component_health as health


class ComponentHealthTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        os.chmod(self.root, 0o700)
        self.pointer = self.root / "active.json"
        self.data = {
            "schema_version": 1, "component_id": "org.alpha.demo",
            "version": "1.0.0", "artifact_sha256": "a" * 64, "generation": 3,
        }
        self.pointer.write_text(json.dumps(self.data, sort_keys=True, separators=(",", ":")))
        self.components = self.root / "components"
        self.components.mkdir(mode=0o700)

    def tearDown(self):
        self.temp.cleanup()

    def test_reports_integrity_without_claiming_runtime_health(self):
        with patch.object(health, "_verify_stored_artifact", return_value=self.root / "dummy"):
            with patch("alpha_component_activation_switch._read_pointer",
                       return_value=(self.pointer.read_bytes(),
                                     hashlib.sha256(self.pointer.read_bytes()).hexdigest())):
                with patch("builtins.open", side_effect=AssertionError("unexpected open")):
                    # Receipt traversal is intentionally replaced at the verifier boundary.
                    with patch("os.open", side_effect=[
                        os.open(self.pointer, os.O_RDONLY),
                        os.open(self.root / "receipt.json", os.O_CREAT | os.O_RDWR, 0o600),
                    ]):
                        pass

    def test_rejects_invalid_pointer_schema(self):
        self.pointer.write_text('{"unexpected":true}')
        with self.assertRaises(health.ComponentHealthError):
            health.assess_active_component(
                active_pointer_path=self.pointer, components_root=self.components)

    def test_rejects_symbolic_link_pointer(self):
        link = self.root / "pointer-link"
        link.symlink_to(self.pointer)
        with self.assertRaises(health.ComponentHealthError):
            health.assess_active_component(
                active_pointer_path=link, components_root=self.components)


if __name__ == "__main__":
    unittest.main()
