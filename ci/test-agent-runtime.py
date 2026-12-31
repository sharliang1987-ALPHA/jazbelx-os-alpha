#!/usr/bin/env python3
"""Boundary tests for the native ALPHA runtime; no external model is contacted."""
from __future__ import annotations
import importlib.util, os, stat, tempfile, unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent_runtime.py"
SPEC = importlib.util.spec_from_file_location("alpha_agent_runtime", SOURCE)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


class AgentRuntimeTests(unittest.TestCase):
    def test_native_engine_is_the_only_selectable_runtime(self):
        self.assertEqual(MODULE.NATIVE_ENGINE_ID, "alpha-symbolic-0.1")
        with tempfile.TemporaryDirectory() as tmp:
            runtime = MODULE.AgentRuntime(agent_root=tmp, data_dir=Path(tmp) / "data")
            with self.assertRaises(MODULE.AgentRuntimeError):
                runtime.start("third-party-model")
            self.assertEqual(runtime._process, None)

    def test_token_is_stable_private_and_owner_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            runtime = MODULE.AgentRuntime(agent_root=tmp, data_dir=Path(tmp) / "data")
            first, second = runtime._load_token(), runtime._load_token()
            info = (Path(tmp) / "data" / "api.token").stat()
            self.assertEqual(first, second)
            self.assertGreaterEqual(len(first), 32)
            self.assertTrue(stat.S_ISREG(info.st_mode))
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
            self.assertEqual(info.st_uid, os.getuid())

    def test_github_import_uses_native_authenticated_api(self):
        runtime = MODULE.AgentRuntime(agent_root="/tmp")
        calls = []
        runtime.start = lambda model_id=MODULE.NATIVE_ENGINE_ID: calls.append(("start", model_id))
        runtime._request = lambda path, payload, timeout=100: calls.append((path, payload, timeout)) or {
            "imported": True, "repository": "owner/repo", "file_count": 1
        }
        result = runtime.import_github_repository("https://github.com/owner/repo")
        self.assertTrue(result["imported"])
        self.assertEqual(calls[0], ("start", MODULE.NATIVE_ENGINE_ID))
        self.assertEqual(calls[1][0], "/api/v1/repositories/import")
        self.assertEqual(calls[1][2], 220)

    def test_server_is_loopback_only_and_external_providers_disabled(self):
        source = SOURCE.read_text(encoding="utf-8")
        self.assertIn('"--host", "127.0.0.1"', source)
        self.assertIn('"--workers", "1"', source)
        self.assertIn("shell=False", source)
        self.assertIn('"ALPHA_PROVIDER": "native"', source)
        self.assertIn('"ALPHA_CLOUD_ENABLED": "false"', source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
