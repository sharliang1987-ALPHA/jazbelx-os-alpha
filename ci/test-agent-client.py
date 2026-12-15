#!/usr/bin/env python3
"""Offline security tests for the ALPHA AGENT desktop client."""
import importlib.util
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent_client.py"
spec = importlib.util.spec_from_file_location("alpha_agent_client", SOURCE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class AgentClientTests(unittest.TestCase):
    def test_loopback_http_is_allowed(self):
        self.assertEqual(module.validate_agent_url("http://127.0.0.1:8000"), "http://127.0.0.1:8000")

    def test_remote_http_is_rejected(self):
        for value in ("http://192.168.1.10:8000", "http://example.com"):
            with self.subTest(value=value), self.assertRaises(module.AgentError):
                module.validate_agent_url(value)

    def test_remote_https_is_allowed(self):
        self.assertEqual(module.validate_agent_url("https://alpha.example.com"), "https://alpha.example.com")

    def test_credentials_and_paths_are_rejected(self):
        for value in ("https://user:pass@example.com", "https://example.com/api", "https://example.com/?token=x"):
            with self.subTest(value=value), self.assertRaises(module.AgentError):
                module.validate_agent_url(value)

    def test_token_minimum_length(self):
        with self.assertRaises(module.AgentError):
            module.AlphaAgentClient("http://127.0.0.1:8000", token="short")


if __name__ == "__main__":
    unittest.main(verbosity=2)
