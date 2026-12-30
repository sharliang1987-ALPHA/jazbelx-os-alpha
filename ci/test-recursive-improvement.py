import importlib.util
import tempfile
import unittest
import sys
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/recursive_improvement.py"
spec = importlib.util.spec_from_file_location("recursive_improvement", MODULE)
module = importlib.util.module_from_spec(spec)
sys.modules[spec.name] = module
spec.loader.exec_module(module)


class RecursiveImprovementTests(unittest.TestCase):
    def test_detects_multiple_health_findings(self):
        proposals = module.RecursiveImprovement.observe({
            "memory_available_percent": 7,
            "root_free_percent": 4,
            "failed_services": ["dbus.service"],
            "guardian_running": False,
        })
        self.assertEqual(
            {p.proposal_id for p in proposals},
            {"memory-pressure", "disk-pressure", "failed-services", "guardian-stopped"},
        )

    def test_validator_is_allowlisted_and_result_is_persisted(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = module.RecursiveImprovement(
                Path(tmp) / "history.json",
                validators={"guardian-stopped": lambda snapshot: (True, "Guardian PID verificado")},
            )
            results = engine.run_cycle({"guardian_running": False})
            self.assertEqual(results[0].status, "validated")
            self.assertEqual(engine.history()[0]["evidence"], "Guardian PID verificado")

    def test_unknown_validator_never_executes_anything(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = module.RecursiveImprovement(Path(tmp) / "history.json")
            result = engine.run_cycle({"guardian_running": False})[0]
            self.assertEqual(result.status, "proposal_only")
            self.assertTrue(result.proposal.requires_approval)

    def test_validator_error_is_contained(self):
        def broken(_snapshot):
            raise RuntimeError("test failure")
        with tempfile.TemporaryDirectory() as tmp:
            engine = module.RecursiveImprovement(
                Path(tmp) / "history.json", validators={"guardian-stopped": broken}
            )
            result = engine.run_cycle({"guardian_running": False})[0]
            self.assertEqual(result.status, "validator_error")


if __name__ == "__main__":
    unittest.main()
