import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from alpha_3d_build_orchestrator import Alpha3DBuildOrchestrator, BuildError


class FakeProcess:
    def __init__(self, command, **kwargs):
        self.command, self.kwargs = command, kwargs
    def wait(self, timeout=None):
        return 0


class OrchestratorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.blender = root / "blender"
        self.blender.write_text("#!/bin/sh\nexit 0\n")
        self.blender.chmod(0o755)
        self.scripts = root / "scripts"
        self.scripts.mkdir()
        (self.scripts / "build_alpha_body_blockout.py").write_text("# fixture\n")
        self.workspace = root / "workspace"
        self.runner = Alpha3DBuildOrchestrator(
            blender_executable=self.blender, scripts_dir=self.scripts,
            workspace_dir=self.workspace, timeout_seconds=20)

    def tearDown(self):
        self.tmp.cleanup()

    def test_lists_only_present_allowlisted_operations(self):
        self.assertEqual(self.runner.available_operations(), ("body_blockout",))

    def test_rejects_unlisted_operation_and_parameters(self):
        with self.assertRaises(BuildError):
            self.runner.run("arbitrary_python")
        with self.assertRaises(BuildError):
            self.runner.run("body_blockout", parameters={"script": "/tmp/x.py"})

    @patch("alpha_3d_build_orchestrator.subprocess.Popen")
    def test_runs_fixed_script_without_shell_and_writes_report(self, popen):
        def launch(command, **kwargs):
            (Path(kwargs["cwd"]) / "scene.blend").write_bytes(b"fixture")
            return FakeProcess(command, **kwargs)
        popen.side_effect = launch
        result = self.runner.run("body_blockout")
        self.assertEqual(result.status, "completed")
        args, kwargs = popen.call_args
        self.assertFalse(kwargs["shell"])
        self.assertEqual(args[0][-2:], [
            "--python", str(self.scripts / "build_alpha_body_blockout.py")])
        self.assertEqual(self.runner.inspect_job(result.job_id)["status"], "completed")
        self.assertTrue(Path(result.report_path).is_file())

    def test_rejects_bad_job_id_and_missing_report(self):
        with self.assertRaises(BuildError):
            self.runner.inspect_job("../etc/passwd")
        with self.assertRaises(BuildError):
            self.runner.inspect_job("a" * 32)

    def test_requires_executable_blender(self):
        with self.assertRaises(BuildError):
            Alpha3DBuildOrchestrator(
                blender_executable=Path(self.tmp.name) / "missing",
                scripts_dir=self.scripts, workspace_dir=self.workspace)


if __name__ == "__main__":
    unittest.main()
