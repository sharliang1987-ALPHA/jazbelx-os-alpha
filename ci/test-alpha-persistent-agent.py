"""Offline contract tests for persistent ALPHA Agent client integration."""
from __future__ import annotations

import importlib.util
import sys
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha"

def load_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module

client = load_module("assistant_client")
runtime = load_module("agent_runtime")

class ModelEndpointTests(unittest.TestCase):
    def test_default_is_loopback_and_generic(self):
        self.assertEqual(client.DEFAULT_BASE_URL, "http://127.0.0.1:8766/v1")

    def test_rejects_non_loopback(self):
        with self.assertRaises(client.AssistantError):
            client.validate_base_url("http://example.com/v1")

    def test_rejects_credentials_and_query(self):
        for value in ("http://user@127.0.0.1:8766/v1",
                      "http://127.0.0.1:8766/v1?token=x"):
            with self.subTest(value=value), self.assertRaises(client.AssistantError):
                client.validate_base_url(value)

class PersistentAgentClientTests(unittest.TestCase):
    def test_close_does_not_stop_service(self):
        agent = runtime.AgentRuntime(data_dir="/tmp/alpha-agent-test-unused")
        with patch("subprocess.run") as run:
            agent.close()
            run.assert_not_called()

    def test_chat_forwards_selected_model_id(self):
        with tempfile.TemporaryDirectory() as temp:
            agent = runtime.AgentRuntime(data_dir=temp)
            conversation = "12345678-1234-4234-8234-123456789abc"
            with patch.object(agent, "start") as start:
                with patch.object(agent, "_request", return_value={
                    "conversation_id": conversation, "response": "ready"
                }) as request:
                    answer = agent.chat("hello", "alpha-native-7b")
            self.assertEqual(answer, "ready")
            self.assertEqual(request.call_args.args[1]["model_id"], "alpha-native-7b")
            start.assert_called_once_with("alpha-native-7b")

    def test_start_uses_fixed_user_service_command(self):
        with tempfile.TemporaryDirectory() as temp:
            data = Path(temp)
            data.mkdir(mode=0o700, exist_ok=True)
            token = data / "api.token"
            token.write_text("x" * 64, encoding="ascii")
            token.chmod(0o600)
            agent = runtime.AgentRuntime(data_dir=data)
            with patch.object(runtime.subprocess, "run",
                              return_value=subprocess.CompletedProcess([], 0, "", "")) as run, \
                 patch.object(runtime.urllib.request, "urlopen") as urlopen:
                response = type("Response", (), {
                    "__enter__": lambda self: self,
                    "__exit__": lambda self, *args: None,
                    "read": lambda self, n: b'{"status":"ready"}',
                })()
                urlopen.return_value = response
                agent.start()
                self.assertEqual(run.call_args.args[0],
                    ["/usr/bin/systemctl", "--user", "start", "alpha-agent.service"])

    def test_chat_sends_project_id_and_keeps_conversations_separate(self):
        with tempfile.TemporaryDirectory() as temp:
            agent = runtime.AgentRuntime(data_dir=temp)
            first = "12345678-1234-4234-8234-123456789abc"
            second = "22345678-1234-4234-8234-123456789abc"
            with patch.object(agent, "start"):
                with patch.object(agent, "_request", side_effect=[
                    {"conversation_id": first, "response": "one"},
                    {"conversation_id": second, "response": "two"},
                ]) as request:
                    self.assertEqual(agent.chat("hello", "model", project_id="alpha-os"), "one")
                    self.assertEqual(agent.chat("hello", "model", project_id="shar-rabbit"), "two")
            first_payload = request.call_args_list[0].args[1]
            second_payload = request.call_args_list[1].args[1]
            self.assertEqual(first_payload["project_id"], "alpha-os")
            self.assertEqual(second_payload["project_id"], "shar-rabbit")
            self.assertNotEqual(agent._conversation_path("alpha-os"), agent._conversation_path("shar-rabbit"))
            self.assertEqual(agent._load_conversation_id("alpha-os"), first)
            self.assertEqual(agent._load_conversation_id("shar-rabbit"), second)

    def test_invalid_project_id_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            agent = runtime.AgentRuntime(data_dir=temp)
            with self.assertRaises(runtime.AgentRuntimeError):
                agent.chat("hello", "model", project_id="../other")

if __name__ == "__main__":
    unittest.main()
