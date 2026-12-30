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
    def test_default_endpoint_is_jan_loopback(self):
        client = module.JanClient()
        self.assertEqual(client.base_url, "http://127.0.0.1:1337/v1")

    def test_accepts_loopback_variants(self):
        self.assertEqual(module.validate_base_url("http://localhost:1337/v1"), "http://localhost:1337/v1")
        self.assertEqual(module.validate_base_url("http://[::1]:1337/v1"), "http://[::1]:1337/v1")

    def test_rejects_remote_hosts(self):
        for endpoint in ("http://192.168.1.5:1337/v1", "https://api.example.com/v1", "http://evil.example"):
            with self.subTest(endpoint=endpoint), self.assertRaises(module.AssistantError):
                module.JanClient(endpoint)

    def test_rejects_embedded_credentials_and_query(self):
        for endpoint in ("http://user:pass@127.0.0.1:1337/v1", "http://127.0.0.1:1337/v1?token=x"):
            with self.subTest(endpoint=endpoint), self.assertRaises(module.AssistantError):
                module.JanClient(endpoint)

    def test_chat_requires_selected_model(self):
        client = module.JanClient()
        with self.assertRaises(module.AssistantError):
            client.chat([{"role": "user", "content": "hola"}], "")

    def test_system_action_parser_accepts_allowlisted_action(self):
        result = module.parse_system_action_response('{"action":"guardian_wake","reason":"El usuario pidió despertar Guardian."}')
        self.assertEqual(result["action"], "guardian_wake")

    def test_system_action_parser_accepts_system_manager_tool(self):
        result = module.parse_system_action_response('{"action":"open_system_manager","reason":"Abrir el administrador de actualizaciones."}')
        self.assertEqual(result["action"], "open_system_manager")

    def test_system_action_parser_accepts_network_recovery(self):
        result = module.parse_system_action_response('{"action":"restart_network_manager","reason":"Reiniciar la red con autorización."}')
        self.assertEqual(result["action"], "restart_network_manager")

    def test_system_action_parser_accepts_read_only_system_overview(self):
        result = module.parse_system_action_response('{"action":"system_overview","reason":"Consultar recursos y servicios."}')
        self.assertEqual(result["action"], "system_overview")

    def test_system_action_parser_rejects_unregistered_command(self):
        with self.assertRaises(module.AssistantError):
            module.parse_system_action_response('{"action":"shell","reason":"ejecutar comando"}')

    def test_system_action_parser_rejects_non_string_action(self):
        with self.assertRaises(module.AssistantError):
            module.parse_system_action_response('{"action":[],"reason":"malformed"}')

    def test_system_action_parser_rejects_extra_fields(self):
        with self.assertRaises(module.AssistantError):
            module.parse_system_action_response('{"action":"guardian_wake","reason":"ok","command":"rm -rf /"}')

    def test_model_planner_uses_fixed_action_contract(self):
        client = module.JanClient()
        calls = []
        client._request = lambda path, payload: (
            calls.append((path, payload)) or
            {"choices": [{"message": {"content": '{"action":"system_diagnostics","reason":"El usuario pidió revisar el sistema."}'}}]}
        )
        result = client.plan_system_action("Revisa mi equipo", "local-model")
        self.assertEqual(result["action"], "system_diagnostics")
        self.assertEqual(calls[0][0], "/chat/completions")
        self.assertEqual(calls[0][1]["temperature"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
