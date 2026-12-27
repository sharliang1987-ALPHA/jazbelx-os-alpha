#!/usr/bin/env python3
"""Offline contract and security tests for the Alpha local model client."""
import importlib.util
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/assistant_client.py"
spec = importlib.util.spec_from_file_location("alpha_assistant_client", SOURCE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class AssistantClientTests(unittest.TestCase):
    def test_default_endpoint_matches_local_agent_service(self):
        client = module.JanClient()
        self.assertEqual(client.base_url, "http://127.0.0.1:8766/v1")

    def test_accepts_loopback_variants(self):
        self.assertEqual(module.validate_base_url("http://localhost:8766/v1"), "http://localhost:8766/v1")
        self.assertEqual(module.validate_base_url("http://[::1]:8766/v1"), "http://[::1]:8766/v1")

    def test_rejects_remote_hosts(self):
        for endpoint in ("http://192.168.1.5:8766/v1", "https://api.example.com/v1", "http://evil.example"):
            with self.subTest(endpoint=endpoint), self.assertRaises(module.AssistantError):
                module.JanClient(endpoint)

    def test_rejects_embedded_credentials_and_query(self):
        for endpoint in ("http://user:pass@127.0.0.1:8766/v1", "http://127.0.0.1:8766/v1?token=x"):
            with self.subTest(endpoint=endpoint), self.assertRaises(module.AssistantError):
                module.JanClient(endpoint)

    def test_chat_requires_selected_model(self):
        client = module.JanClient()
        with self.assertRaises(module.AssistantError):
            client.chat([{"role": "user", "content": "hola"}], "")


if __name__ == "__main__":
    unittest.main(verbosity=2)
