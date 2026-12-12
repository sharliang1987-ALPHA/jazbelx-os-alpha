import importlib.util
import tempfile
import unittest
from pathlib import Path

MODULE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/local/lib/alpha-os/alpha-job-registry.py"
SPEC = importlib.util.spec_from_file_location("alpha_job_registry", MODULE)
jobs = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(jobs)


class JobRegistryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.ledger = str(Path(self.temp.name) / "jobs.jsonl")

    def tearDown(self):
        self.temp.cleanup()

    def test_create_and_list_job(self):
        created = jobs.create_job("Inspección local", path=self.ledger)
        found = jobs.list_jobs(path=self.ledger)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["job_id"], created["job_id"])
        self.assertEqual(found[0]["status"], "queued")
        self.assertEqual(found[0]["progress"], 0)

    def test_valid_lifecycle_and_terminal_timestamp(self):
        created = jobs.create_job("Informe", path=self.ledger)
        job_id = created["job_id"]
        jobs.update_job(job_id, "accepted", path=self.ledger)
        jobs.update_job(job_id, "running", progress=30, path=self.ledger)
        finished = jobs.update_job(job_id, "succeeded", progress=100, path=self.ledger)
        self.assertEqual(finished["status"], "succeeded")
        self.assertIsNotNone(finished["finished_at"])

    def test_rejects_invalid_transition_and_terminal_mutation(self):
        created = jobs.create_job("Informe", path=self.ledger)
        with self.assertRaises(ValueError):
            jobs.update_job(created["job_id"], "succeeded", progress=100, path=self.ledger)
        jobs.update_job(created["job_id"], "cancelled", path=self.ledger)
        with self.assertRaises(ValueError):
            jobs.update_job(created["job_id"], "accepted", path=self.ledger)

    def test_progress_cannot_move_backwards_or_exceed_range(self):
        created = jobs.create_job("Informe", path=self.ledger)
        jobs.update_job(created["job_id"], "accepted", path=self.ledger)
        jobs.update_job(created["job_id"], "running", progress=60, path=self.ledger)
        with self.assertRaises(ValueError):
            jobs.update_job(created["job_id"], "waiting-for-device", progress=40, path=self.ledger)
        with self.assertRaises(ValueError):
            jobs.update_job(created["job_id"], "waiting-for-device", progress=101, path=self.ledger)

    def test_approval_state_requires_reference(self):
        created = jobs.create_job("Informe", path=self.ledger)
        jobs.update_job(created["job_id"], "accepted", path=self.ledger)
        with self.assertRaises(ValueError):
            jobs.update_job(created["job_id"], "needs-approval", path=self.ledger)
        result = jobs.update_job(created["job_id"], "needs-approval",
                                 approval_id="approval-123", path=self.ledger)
        self.assertEqual(result["approval_id"], "approval-123")

    def test_sensitive_labels_are_rejected(self):
        with self.assertRaises(ValueError):
            jobs.create_job("rotate api_token", path=self.ledger)

    def test_unknown_job_is_rejected(self):
        with self.assertRaises(ValueError):
            jobs.update_job("missing-job", "accepted", path=self.ledger)

    def test_ledger_permissions_are_restrictive(self):
        jobs.create_job("Informe", path=self.ledger)
        self.assertEqual(Path(self.ledger).stat().st_mode & 0o777, 0o600)
        self.assertEqual(Path(self.ledger).parent.stat().st_mode & 0o777, 0o700)


if __name__ == "__main__":
    unittest.main()
