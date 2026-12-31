"""End-to-end API tests proving chat and planning use the native ALPHA engine."""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
AGENT_ROOT = ROOT / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent"
sys.path.insert(0, str(AGENT_ROOT))
sys.path.insert(0, str(AGENT_ROOT / "alpha"))

_TMP = tempfile.TemporaryDirectory(prefix="alpha-native-api-test-")
_DATA = Path(_TMP.name)
os.environ.update({
    "ALPHA_API_TOKEN": "native-test-token-" + ("x" * 48),
    "ALPHA_PROVIDER": "native",
    "ALPHA_LOCAL_MODEL": "alpha-symbolic-0.1",
    "ALPHA_LOCAL_BASE_URL": "",
    "ALPHA_CLOUD_ENABLED": "false",
    "ALPHA_CLOUD_API_KEY": "",
    "ALPHA_CLOUD_BASE_URL": "",
    "ALPHA_CLOUD_MODEL": "",
    "ALPHA_DATABASE_PATH": str(_DATA / "conversations.sqlite3"),
    "ALPHA_TASK_DATABASE_PATH": str(_DATA / "tasks.sqlite3"),
    "ALPHA_APPROVAL_DATABASE_PATH": str(_DATA / "approvals.sqlite3"),
    "ALPHA_WORKSPACE_PATH": str(_DATA / "workspace"),
    "ALPHA_CORS_ORIGINS": "",
    "ALPHA_MEMORY_ENABLED": "false",
})

from fastapi.testclient import TestClient
from alpha.main import app


class NativeAgentAPITests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.client.__enter__()
        cls.headers = {"Authorization": "Bearer " + os.environ["ALPHA_API_TOKEN"]}

    @classmethod
    def tearDownClass(cls):
        cls.client.__exit__(None, None, None)
        _TMP.cleanup()

    def test_readiness_reports_native_engine_and_worker_state(self):
        response = self.client.get("/health/ready")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["status"], "ready")
        self.assertEqual(payload["engine"], "alpha-symbolic-0.1")
        self.assertEqual(payload["provider"], "native")
        self.assertIn(payload["components"]["worker"]["state"], {"running", "degraded"})

    def test_chat_uses_native_engine_without_external_provider(self):
        response = self.client.post(
            "/api/v1/chat",
            headers=self.headers,
            json={"message": "Hola", "use_memory": False},
        )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["provider"], "alpha-symbolic-0.1")
        self.assertIn("núcleo simbólico nativo", payload["response"])

    def test_plan_preview_uses_native_symbolic_planner(self):
        response = self.client.post(
            "/api/v1/agent/plan-preview",
            headers=self.headers,
            json={"instruction": "Lista los archivos del espacio de trabajo"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertEqual(payload["plan"]["steps"][0]["task_type"], "workspace_list")
        self.assertTrue(payload["requires_approval_before_execution"])
        self.assertFalse(payload["execution_started"])

    def test_api_rejects_unauthenticated_chat(self):
        response = self.client.post("/api/v1/chat", json={"message": "Hola"})
        self.assertEqual(response.status_code, 401)


if __name__ == "__main__":
    unittest.main(verbosity=2)
