#!/usr/bin/env python3
"""Local ALPHA AGENT runtime boundary tests; no server or model is started."""
from __future__ import annotations
import importlib.util, os, stat, tempfile, unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent_runtime.py"
SPEC = importlib.util.spec_from_file_location("alpha_agent_runtime", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)

class AgentRuntimeTests(unittest.TestCase):
    def test_only_loopback_model_endpoint_is_accepted(self):
        self.assertEqual(MODULE.validate_model_base_url("http://127.0.0.1:1337/v1"),
                         "http://127.0.0.1:1337/v1")
        for value in ("https://example.com/v1", "http://0.0.0.0:1337/v1",
                      "http://192.168.1.20:1337/v1", "http://127.0.0.1:1337/v1?x=1"):
            with self.subTest(value=value), self.assertRaises(MODULE.AgentRuntimeError):
                MODULE.validate_model_base_url(value)

    def test_local_token_is_stable_private_and_owner_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = MODULE.AgentRuntime("http://127.0.0.1:1337/v1",
                                          agent_root=tmp, data_dir=Path(tmp) / "data")
            first, second = runtime._load_token(), runtime._load_token()
            info = (Path(tmp) / "data" / "api.token").stat()
            self.assertEqual(first, second)
            self.assertGreaterEqual(len(first), 32)
            self.assertTrue(stat.S_ISREG(info.st_mode))
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
            self.assertEqual(info.st_uid, os.getuid())

    def test_github_import_uses_authenticated_local_api(self):
        runtime = MODULE.AgentRuntime("http://127.0.0.1:1337/v1", agent_root="/tmp")
        calls = []
        runtime.start = lambda model_id: calls.append(("start", model_id))
        runtime._request = lambda path, payload, timeout=100: calls.append((path, payload, timeout)) or {
            "imported": True, "repository": "owner/repo", "file_count": 1
        }
        result = runtime.import_github_repository("https://github.com/owner/repo", "local-model", "main")
        self.assertTrue(result["imported"])
        self.assertEqual(calls[0], ("start", "local-model"))
        self.assertEqual(calls[1][0], "/api/v1/repositories/import")
        self.assertEqual(calls[1][2], 220)

    def test_agent_server_is_bound_to_loopback(self):
        source = SOURCE.read_text(encoding="utf-8")
        self.assertIn('"--host", "127.0.0.1"', source)
        self.assertIn('"--workers", "1"', source)
        self.assertIn("shell=False", source)
        self.assertIn('"ALPHA_PROVIDER": "local"', source)
        self.assertNotIn('"ALPHA_CLOUD_', source)

if __name__ == "__main__":
    unittest.main()
