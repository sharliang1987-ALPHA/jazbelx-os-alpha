#!/usr/bin/env python3
"""Tests for the persistent per-user ALPHA AGENT service boundary."""
from __future__ import annotations

import importlib.util
import json
import os
import stat
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
RUNTIME_SOURCE = ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent_runtime.py"
SERVICE_SOURCE = ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent_service.py"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec is not None and spec.loader is not None
    spec.loader.exec_module(module)
    return module


MODULE = load_module("alpha_agent_runtime", RUNTIME_SOURCE)
SERVICE = load_module("alpha_agent_service", SERVICE_SOURCE)


class FakeResponse:
    def __init__(self, payload: bytes):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def read(self, _limit=-1):
        return self.payload


class AgentRuntimeTests(unittest.TestCase):
    def test_model_endpoint_is_loopback_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "assistant.conf"
            with patch.object(SERVICE, "CONFIG", config):
                config.write_text(
                    "[assistant]\nbase_url = http://127.0.0.1:1337/v1\n",
                    encoding="utf-8",
                )
                self.assertEqual(
                    SERVICE.load_local_model_url(),
                    "http://127.0.0.1:1337/v1",
                )
                for value in (
                    "https://example.com/v1",
                    "http://0.0.0.0:1337/v1",
                    "http://192.168.1.20:1337/v1",
                    "http://127.0.0.1:1337/v1?x=1",
                    "http://user:pass@127.0.0.1:1337/v1",
                ):
                    config.write_text(
                        f"[assistant]\nbase_url = {value}\n",
                        encoding="utf-8",
                    )
                    with self.subTest(value=value), self.assertRaises(RuntimeError):
                        SERVICE.load_local_model_url()

    def test_local_token_is_stable_private_and_owner_bound(self):
        with tempfile.TemporaryDirectory() as tmp:
            data_dir = Path(tmp) / "agent"
            with patch.object(SERVICE, "DATA_DIR", data_dir):
                first = SERVICE.load_or_create_token()
                second = SERVICE.load_or_create_token()
            runtime = MODULE.AgentRuntime(data_dir=data_dir)
            self.assertEqual(runtime._load_token(), first)
            self.assertEqual(runtime._load_token(), second)
            info = (data_dir / "api.token").stat()
            self.assertTrue(stat.S_ISREG(info.st_mode))
            self.assertEqual(stat.S_IMODE(info.st_mode), 0o600)
            self.assertEqual(info.st_uid, os.getuid())
            self.assertGreaterEqual(len(first), 32)

            os.chmod(data_dir / "api.token", 0o644)
            with self.assertRaises(MODULE.AgentRuntimeError):
                runtime._load_token()

    def test_github_import_uses_authenticated_loopback_api(self):
        token = "t" * 64
        runtime = MODULE.AgentRuntime(data_dir="/tmp/alpha-agent-test")
        runtime._token = token
        started = []
        captured = []
        runtime.start = lambda model_id: started.append(model_id)

        def fake_urlopen(request, timeout):
            captured.append((request, timeout))
            return FakeResponse(
                b'{"imported":true,"repository":"owner/repo","file_count":1}'
            )

        with patch.object(MODULE.urllib.request, "urlopen", fake_urlopen):
            result = runtime.import_github_repository(
                "https://github.com/owner/repo", "local-model", "main"
            )

        self.assertTrue(result["imported"])
        self.assertEqual(started, ["local-model"])
        request, timeout = captured[0]
        self.assertEqual(
            request.full_url,
            MODULE.API_URL + "/api/v1/repositories/import",
        )
        self.assertEqual(request.get_header("Authorization"), f"Bearer {token}")
        self.assertEqual(timeout, 220)
        self.assertEqual(
            json.loads(request.data),
            {
                "repository_url": "https://github.com/owner/repo",
                "ref": "main",
            },
        )

    def test_agent_service_is_bound_to_loopback_and_disables_cloud(self):
        source = SERVICE_SOURCE.read_text(encoding="utf-8")
        self.assertEqual(SERVICE.API_HOST, "127.0.0.1")
        self.assertEqual(SERVICE.API_PORT, 8765)
        self.assertEqual(MODULE.API_URL, "http://127.0.0.1:8765")
        self.assertIn('"--host", API_HOST', source)
        self.assertIn('"--port", str(API_PORT)', source)
        self.assertIn('"--workers", "1"', source)
        self.assertIn('"ALPHA_CLOUD_ENABLED": "false"', source)
        self.assertIn('os.execve("/usr/bin/python3"', source)
        self.assertNotIn("shell=True", source)


if __name__ == "__main__":
    unittest.main(verbosity=2)
