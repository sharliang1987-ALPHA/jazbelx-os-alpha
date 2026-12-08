#!/usr/bin/env python3
"""Offline safety tests for the Alpha ↔ Cloud adapter scaffold."""
import importlib.util
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/cloud_adapter.py"
spec = importlib.util.spec_from_file_location("alpha_cloud_adapter", MODULE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class CloudAdapterTests(unittest.TestCase):
    def write_config(self, text):
        handle = tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False)
        handle.write(text)
        handle.close()
        self.addCleanup(Path(handle.name).unlink, missing_ok=True)
        return Path(handle.name)

    def test_disabled_by_default_and_never_reports_connected(self):
        path = self.write_config("[cloud]\nenabled = false\nbase_url =\n")
        adapter = module.CloudAdapter(path)
        self.assertFalse(adapter.status()["enabled"])
        self.assertFalse(adapter.status()["connected"])
        with self.assertRaises(module.CloudDisabled):
            adapter.get("/api/v1/projects")

    def test_rejects_plain_http_when_enabled(self):
        path = self.write_config("[cloud]\nenabled = true\nbase_url = http://cloud.example\n")
        with self.assertRaises(module.CloudConfigurationError):
            module.CloudAdapter(path)

    def test_rejects_embedded_credentials(self):
        path = self.write_config("[cloud]\nenabled = true\nbase_url = https://user:pass@cloud.example\n")
        with self.assertRaises(module.CloudConfigurationError):
            module.CloudAdapter(path)

    def test_rejects_arbitrary_routes(self):
        path = self.write_config("[cloud]\nenabled = true\nbase_url = https://cloud.example\n")
        adapter = module.CloudAdapter(path)
        with self.assertRaises(module.CloudRequestError):
            adapter.get("/api/v1/admin/delete-all")

    def test_accepts_only_approved_read_routes(self):
        self.assertIn("/api/v1/projects", module.ALLOWED_GET_ROUTES)
        self.assertNotIn("/api/v1/provision", module.ALLOWED_GET_ROUTES)


if __name__ == "__main__":
    unittest.main(verbosity=2)
