import importlib.util
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-task-orchestrator.py"
SPEC = importlib.util.spec_from_file_location("alpha_task_orchestrator", MODULE)
orchestrator = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(orchestrator)


class TaskOrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.ledger = str(Path(self.temp.name) / "jobs.jsonl")

    def tearDown(self):
        self.temp.cleanup()

    def test_read_only_task_routes_to_local_observer(self):
        plan = orchestrator.build_plan("process-observation", "Inspect processes")
        self.assertEqual(plan["agent_id"], "process-observer")
        self.assertEqual(plan["scope"], "local")
        self.assertFalse(plan["execution_allowed"])

    def test_cloud_task_is_marked_cloud_but_not_executed(self):
        plan = orchestrator.build_plan("cloud-coordination", "Prepare sync")
        self.assertEqual(plan["scope"], "cloud")
        self.assertFalse(plan["executor_connected"])
        self.assertFalse(plan["execution_allowed"])

    def test_system_change_requires_approval(self):
        plan = orchestrator.build_plan("system-change", "Change system setting")
        self.assertTrue(plan["approval_required"])
        self.assertFalse(plan["execution_allowed"])

    def test_destructive_change_is_never_auto_executed(self):
        plan = orchestrator.build_plan("destructive-change", "Erase approved target")
        self.assertTrue(plan["approval_required"])
        self.assertFalse(plan["execution_allowed"])

    def test_submit_registers_queued_job_without_execution(self):
        result = orchestrator.submit_task(
            "system-observation", "Inspect system", ledger=self.ledger
        )
        self.assertEqual(result["job"]["status"], "queued")
        self.assertFalse(result["execution_started"])
        self.assertEqual(result["job"]["agent_id"], "system-observer")

    def test_unknown_task_type_is_rejected(self):
        with self.assertRaises(ValueError):
            orchestrator.build_plan("run-arbitrary-shell", "Run command")

    def test_correlation_id_is_preserved(self):
        plan = orchestrator.build_plan(
            "resource-observation", "Read resources", "session-42"
        )
        self.assertEqual(plan["correlation_id"], "session-42")


if __name__ == "__main__":
    unittest.main()
