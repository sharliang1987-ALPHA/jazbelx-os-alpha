"""Regression tests for ALPHA OS local system control and Guardian wake."""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

SOURCE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/system_control.py"
spec = importlib.util.spec_from_file_location("alpha_system_control", SOURCE)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class LocalCommandRoutingTests(unittest.TestCase):
    def test_routes_guardian_wake_without_model(self):
        self.assertEqual(module.classify_system_command("Despierta a Guardian"), "guardian_wake")

    def test_routes_guardian_status(self):
        self.assertEqual(module.classify_system_command("Comprueba si Guardian funciona"), "guardian_check")

    def test_routes_system_diagnostics(self):
        self.assertEqual(module.classify_system_command("Haz un diagnóstico del sistema"), "system_diagnostics")

    def test_routes_only_explicit_desktop_repairs(self):
        self.assertEqual(module.classify_system_command("Reinicia la barra"), "restart_tint2")
        self.assertEqual(module.classify_system_command("Recupera el escritorio"), "restart_pcmanfm")

    def test_unknown_requests_are_not_executed_as_system_commands(self):
        self.assertIsNone(module.classify_system_command("Explícame cómo funciona Linux"))


    def test_routes_existing_alpha_management_tools(self):
        self.assertEqual(module.classify_system_command("Abre el administrador del sistema"), "open_system_manager")
        self.assertEqual(module.classify_system_command("Abre Command Center"), "open_command_center")
        self.assertEqual(module.classify_system_command("Abre el monitor del sistema"), "open_system_monitor")


    def test_routes_network_status_and_recovery(self):
        self.assertEqual(module.classify_system_command("Revisa la red"), "network_status")
        self.assertEqual(module.classify_system_command("Reinicia NetworkManager"), "restart_network_manager")


    def test_routes_system_overview_without_model(self):
        self.assertEqual(module.classify_system_command("Dame un resumen del sistema"), "system_overview")
        self.assertEqual(module.classify_system_command("Revisa el estado general del equipo"), "system_overview")


class AlphaToolLauncherTests(unittest.TestCase):
    def test_only_registered_tools_can_be_opened(self):
        controller = module.DesktopController(tool_paths={})
        with self.assertRaises(module.SystemControlError):
            controller.open_alpha_tool("arbitrary_script")

    def test_missing_tool_is_reported(self):
        controller = module.DesktopController(tool_paths={"system_manager": ("/missing/tool.py", "system manager")})
        result = controller.open_alpha_tool("system_manager")
        self.assertEqual(result["state"], "missing")

    def test_system_overview_uses_fixed_read_only_commands(self):
        calls = []
        def runner(command, **kwargs):
            calls.append(command)
            output = "header\\n" + "\\n".join(f"process-{i}" for i in range(12))
            return type("Result", (), {"returncode": 0, "stdout": output, "stderr": ""})()
        result = module.DesktopController(runner=runner).system_overview()
        self.assertEqual(result["state"], "read")
        self.assertEqual(len(calls), 5)
        self.assertIn(["/usr/bin/systemctl", "--no-pager", "--plain", "--failed"], calls)
        self.assertEqual(len(result["details"]["top_processes"]["output"].splitlines()), 9)
        self.assertTrue(all(item["available"] for item in result["details"].values()))

    def test_system_overview_reports_missing_tools_without_crashing(self):
        def runner(command, **kwargs):
            raise FileNotFoundError(command[0])
        result = module.DesktopController(runner=runner).system_overview()
        self.assertEqual(result["state"], "read")
        self.assertTrue(all(not item["available"] for item in result["details"].values()))

    def test_network_status_uses_only_fixed_read_commands(self):
        calls = []
        def runner(command, **kwargs):
            calls.append(command)
            return type("Result", (), {"returncode": 0, "stdout": "connected:full", "stderr": ""})()
        controller = module.DesktopController(runner=runner)
        result = controller.network_status()
        self.assertEqual(result["state"], "read")
        self.assertEqual(calls[0], ["nmcli", "-t", "-f", "STATE,CONNECTIVITY", "general"])
        self.assertEqual(calls[1], ["ip", "-brief", "address"])

    def test_network_restart_requires_successful_polkit_and_verifies_service(self):
        calls = []
        def runner(command, **kwargs):
            calls.append(command)
            if command[0] == "pkexec":
                return type("Result", (), {"returncode": 0, "stdout": "", "stderr": ""})()
            if command[0] == "/usr/bin/systemctl":
                return type("Result", (), {"returncode": 0, "stdout": "active", "stderr": ""})()
            return type("Result", (), {"returncode": 0, "stdout": "full", "stderr": ""})()
        controller = module.DesktopController(runner=runner)
        result = controller.restart_network_manager()
        self.assertEqual(result["state"], "verified")
        self.assertEqual(calls[0], ["pkexec", "/usr/bin/systemctl", "restart", "NetworkManager.service"])

    def test_network_restart_reports_polkit_denial(self):
        def runner(command, **kwargs):
            return type("Result", (), {"returncode": 126, "stdout": "", "stderr": "authorization cancelled"})()
        result = module.DesktopController(runner=runner).restart_network_manager()
        self.assertEqual(result["state"], "failed")
        self.assertIn("authorization cancelled", result["message"])

    def test_tool_launch_is_verified_by_visible_x11_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            script = Path(tmp) / "manager.py"
            script.write_text("pass\\n", encoding="utf-8")
            class RunningProcess:
                returncode = None
                def poll(self):
                    return None
            calls = []
            def runner(*args, **kwargs):
                calls.append(args[0])
                return type("Result", (), {"returncode": 0, "stdout": "ALPHA SYSTEM MANAGER"})()
            controller = module.DesktopController(
                runner=runner, popen=lambda *args, **kwargs: RunningProcess(),
                sleep=lambda _seconds: None,
                tool_paths={"system_manager": (str(script), "system manager")},
            )
            result = controller.open_alpha_tool("system_manager")
            self.assertEqual(result["state"], "verified")
            self.assertEqual(calls[0], ["xwininfo", "-root", "-tree"])


class GuardianControllerTests(unittest.TestCase):
    def make_proc(self, root, pid, argv):
        entry = Path(root) / str(pid)
        entry.mkdir()
        (entry / "cmdline").write_bytes(bytes([0]).join(os.fsencode(item) for item in argv) + bytes([0]))
        return entry

    def test_detects_exact_guardian_process_for_current_user(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = "/tmp/alpha-desktop-guardian"
            self.make_proc(tmp, 4242, ["/bin/sh", path])
            controller = module.GuardianController(path, proc_root=tmp)
            self.assertEqual(controller.status()["pids"], [4242])

    def test_does_not_match_similarly_named_process(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.make_proc(tmp, 4242, ["/bin/sh", "/tmp/alpha-desktop-guardian-copy"])
            controller = module.GuardianController("/tmp/alpha-desktop-guardian", proc_root=tmp)
            self.assertFalse(controller.status()["running"])

    def test_missing_guardian_is_reported_without_spawn(self):
        with tempfile.TemporaryDirectory() as tmp:
            calls = []
            controller = module.GuardianController(
                Path(tmp) / "missing", proc_root=Path(tmp) / "proc",
                lock_path=Path(tmp) / "lock", log_path=Path(tmp) / "wake.log",
                popen=lambda *args, **kwargs: calls.append(args),
            )
            result = controller.ensure_running()
            self.assertEqual(result["state"], "missing")
            self.assertEqual(calls, [])

    def test_existing_guardian_is_not_duplicated(self):
        with tempfile.TemporaryDirectory() as tmp:
            guardian = Path(tmp) / "guardian"
            guardian.write_text("#!/bin/sh\\nsleep 10\\n", encoding="utf-8")
            proc = Path(tmp) / "proc"
            proc.mkdir()
            self.make_proc(proc, 4242, ["/bin/sh", str(guardian)])
            calls = []
            controller = module.GuardianController(
                guardian, proc_root=proc, lock_path=Path(tmp) / "lock",
                log_path=Path(tmp) / "wake.log",
                popen=lambda *args, **kwargs: calls.append(args),
            )
            result = controller.ensure_running()
            self.assertEqual(result["state"], "already_running")
            self.assertEqual(calls, [])

    def test_successful_start_is_verified_against_proc(self):
        with tempfile.TemporaryDirectory() as tmp:
            guardian = Path(tmp) / "guardian"
            guardian.write_text("#!/bin/sh\\nsleep 10\\n", encoding="utf-8")
            proc = Path(tmp) / "proc"
            proc.mkdir()
            def start(command, **kwargs):
                self.make_proc(proc, 5151, command)
                return object()
            controller = module.GuardianController(
                guardian, proc_root=proc, lock_path=Path(tmp) / "lock",
                log_path=Path(tmp) / "wake.log", popen=start, sleep=lambda _seconds: None,
            )
            result = controller.ensure_running()
            self.assertEqual(result["state"], "started")
            self.assertTrue(result["running"])

    def test_start_failure_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            guardian = Path(tmp) / "guardian"
            guardian.write_text("#!/bin/sh\\nexit 0\\n", encoding="utf-8")
            proc = Path(tmp) / "proc"
            proc.mkdir()
            def fail(*args, **kwargs):
                raise OSError("simulated spawn failure")
            controller = module.GuardianController(
                guardian, proc_root=proc, lock_path=Path(tmp) / "lock",
                log_path=Path(tmp) / "wake.log", popen=fail,
            )
            result = controller.ensure_running()
            self.assertEqual(result["state"], "start_failed")
            self.assertFalse(result["running"])


if __name__ == "__main__":
    unittest.main(verbosity=2)
