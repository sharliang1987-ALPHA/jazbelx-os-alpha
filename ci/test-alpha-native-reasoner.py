"""Regression tests for the bounded ALPHA native symbolic reasoning core."""
import asyncio
import json
import unittest

from alpha.native_reasoner import complete
from alpha.config import Settings
from alpha.planner import propose_task, propose_workflow, PlannerError


class NativeReasonerTests(unittest.TestCase):
    def run_async(self, awaitable):
        return asyncio.run(awaitable)

    def test_native_chat_is_explicit_about_capability_boundary(self):
        answer, engine = self.run_async(complete([
            {"role": "user", "content": "¿Eres un modelo neuronal?"}
        ]))
        self.assertEqual(engine, "alpha-symbolic-0.1")
        self.assertIn("No debo presentarme como un LLM", answer)

    def test_native_greeting_does_not_call_network(self):
        answer, engine = self.run_async(complete([
            {"role": "user", "content": "Hola"}
        ]))
        self.assertEqual(engine, "alpha-symbolic-0.1")
        self.assertIn("núcleo simbólico nativo", answer)

    def test_planner_lists_workspace(self):
        proposal = self.run_async(propose_task(Settings(api_token="x" * 48), "Lista los archivos del proyecto"))
        self.assertEqual(proposal.task_type, "workspace_list")
        self.assertEqual(proposal.path, ".")

    def test_planner_reads_relative_file(self):
        proposal = self.run_async(propose_task(Settings(api_token="x" * 48), "Lee el archivo docs/guide.md"))
        self.assertEqual(proposal.task_type, "workspace_read_file")
        self.assertEqual(proposal.path, "docs/guide.md")

    def test_planner_analyzes_document(self):
        proposal = self.run_async(propose_task(Settings(api_token="x" * 48), "Analiza el documento README.md"))
        self.assertEqual(proposal.task_type, "workspace_analyze_text")
        self.assertEqual(proposal.path, "README.md")

    def test_planner_rejects_unregistered_shell_task(self):
        with self.assertRaises(PlannerError):
            self.run_async(propose_task(Settings(api_token="x" * 48), "Ejecuta rm -rf /"))

    def test_workflow_has_explicit_single_approved_step(self):
        proposal = self.run_async(propose_workflow(Settings(api_token="x" * 48), "Lista los archivos"))
        self.assertEqual(len(proposal.steps), 1)
        self.assertEqual(proposal.steps[0].task_type, "workspace_list")

    def test_settings_reject_external_provider(self):
        settings = Settings(api_token="x" * 48, provider="cloud", cloud_enabled=True,
                            cloud_base_url="https://example.invalid", cloud_api_key="x", cloud_model="x")
        with self.assertRaises(RuntimeError):
            settings.validate_runtime()


if __name__ == "__main__":
    unittest.main()
