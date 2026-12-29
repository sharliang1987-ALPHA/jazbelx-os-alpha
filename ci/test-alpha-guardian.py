#!/usr/bin/env python3
import importlib.util
import json
import os
import socket
import threading
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

MODULE = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/guardian/guardian.py"
sys.path.insert(0, str(MODULE.parent))
import guardian_bridge
CLIENT_MODULE = MODULE.parent.parent / "agent/alpha/guardian_client.py"
CLIENT_SPEC = importlib.util.spec_from_file_location("alpha_guardian_client", CLIENT_MODULE)
guardian_client = importlib.util.module_from_spec(CLIENT_SPEC)
CLIENT_SPEC.loader.exec_module(guardian_client)

SPEC = importlib.util.spec_from_file_location("alpha_guardian", MODULE)
guardian = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(guardian)


class GuardianPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.previous_state_dir = guardian.STATE_DIR
        self.previous_bridge_state = guardian_bridge.STATE
        self.previous_bridge_db = guardian_bridge.DB
        guardian.STATE_DIR = Path(self.temp.name)
        guardian_bridge.STATE = Path(self.temp.name)
        guardian_bridge.DB = Path(self.temp.name) / "events.sqlite3"

    def tearDown(self):
        guardian.STATE_DIR = self.previous_state_dir
        guardian_bridge.STATE = self.previous_bridge_state
        guardian_bridge.DB = self.previous_bridge_db
        self.temp.cleanup()

    def test_incident_report_is_structured_and_durable(self):
        guardian.report("desktop_incomplete", component="desktop", missing=["openbox"])
        record = json.loads((guardian.STATE_DIR / "guardian-report.jsonl").read_text().splitlines()[-1])
        self.assertEqual(record["schema"], "alpha.guardian.event.v1")
        self.assertRegex(record["event_id"], r"^[0-9a-f]{32}$")
        self.assertEqual(record["severity"], "critical")
        self.assertEqual(record["source"], "guardian")
        self.assertEqual(record["component"], "desktop")
        with sqlite3.connect(guardian_bridge.DB) as db:
            queued = db.execute(
                "SELECT event_id, payload FROM pending_events"
            ).fetchall()
        self.assertEqual(len(queued), 1)
        self.assertEqual(queued[0][0], record["event_id"])
        self.assertEqual(json.loads(queued[0][1]), record)

    def test_recovery_event_severity_is_not_critical(self):
        self.assertEqual(guardian._event_severity("repair_requested"), "recovery")
        self.assertEqual(guardian._event_severity("desktop_component_degraded"), "warning")
        self.assertEqual(guardian._event_severity("diagnostic_error"), "critical")

    def test_bridge_fetch_ack_round_trip_uses_durable_queue(self):
        record = {"event_id": "a" * 32, "event": "desktop_incomplete"}
        guardian_bridge.enqueue(record)
        with sqlite3.connect(guardian_bridge.DB) as db:
            rows = db.execute("SELECT payload FROM pending_events").fetchall()
        self.assertEqual(json.loads(rows[0][0]), record)
        with sqlite3.connect(guardian_bridge.DB) as db:
            db.execute("DELETE FROM pending_events WHERE event_id=?", (record["event_id"],))
        with sqlite3.connect(guardian_bridge.DB) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM pending_events").fetchone()[0], 0)

    def test_bridge_socket_fetch_and_ack_protocol(self):
        record = {"event_id": "c" * 32, "event": "guardian_started"}
        guardian_bridge.enqueue(record)

        def request(payload):
            client, server = socket.socketpair()
            with patch.object(guardian_bridge, "active_local_uids", return_value={os.getuid()}):
                worker = threading.Thread(target=guardian_bridge.handle, args=(server,))
                worker.start()
                client.sendall((json.dumps(payload) + "\n").encode())
                response = client.makefile("rb").readline()
                worker.join(timeout=2)
            client.close()
            self.assertFalse(worker.is_alive())
            return json.loads(response)

        fetched = request({"op": "FETCH", "limit": 10})
        self.assertEqual(fetched["events"], [record])
        acknowledged = request({"op": "ACK", "event_id": record["event_id"]})
        self.assertTrue(acknowledged["acknowledged"])
        with sqlite3.connect(guardian_bridge.DB) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM pending_events").fetchone()[0], 0)

    def test_alpha_receiver_persists_before_acknowledging(self):
        event = {"event_id": "d" * 32, "event": "desktop_incomplete"}
        calls = []
        class Archive:
            def record_event(self, owner, event_type, payload, **kwargs):
                calls.append(("persist", owner, event_type, kwargs["event_id"]))
        with patch.object(guardian_client, "_request", side_effect=[
            {"events": [event]}, {"acknowledged": True}
        ]) as request:
            delivered = guardian_client._sync_once(Archive(), "owner-hash")
        self.assertEqual(delivered, 1)
        self.assertEqual(calls, [("persist", "owner-hash", "guardian.desktop.incomplete", "d" * 32)])
        self.assertEqual(request.call_count, 2)
        self.assertEqual(request.call_args_list[1].args[0], {"op": "ACK", "event_id": "d" * 32})

    def test_alpha_receiver_never_acks_when_memory_persistence_fails(self):
        event = {"event_id": "e" * 32, "event": "desktop_incomplete"}
        class BrokenArchive:
            def record_event(self, *args, **kwargs):
                raise OSError("database unavailable")
        with patch.object(guardian_client, "_request", return_value={"events": [event]}) as request:
            with self.assertRaises(OSError):
                guardian_client._sync_once(BrokenArchive(), "owner-hash")
        self.assertEqual(request.call_count, 1)
        self.assertEqual(request.call_args.args[0], {"op": "FETCH", "limit": 20})

    def test_bridge_enqueue_is_idempotent(self):
        record = {"event_id": "b" * 32, "event": "guardian_started"}
        guardian_bridge.enqueue(record)
        guardian_bridge.enqueue(record)
        with sqlite3.connect(guardian_bridge.DB) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM pending_events").fetchone()[0], 1)

    def test_policy_accepts_only_service_units(self):
        policy = Path(self.temp.name) / "policy.json"
        policy.write_text(json.dumps({"units": ["lightdm.service"], "max_restarts_per_hour": 2}))
        loaded = guardian.load_policy(policy)
        self.assertEqual(loaded["units"], ["lightdm.service"])
        self.assertEqual(loaded["desktop_boot_grace_seconds"], 180)
        self.assertEqual(loaded["x11_probe_stale_seconds"], 60)

    def test_policy_rejects_non_service_and_shell_metacharacters(self):
        policy = Path(self.temp.name) / "policy.json"
        for unit in ["bash", "bad.service;touch /tmp/pwned", "../x.service"]:
            policy.write_text(json.dumps({"units": [unit], "max_restarts_per_hour": 2}))
            with self.assertRaises(ValueError):
                guardian.load_policy(policy)

    def test_policy_bounds_restart_limit_and_boot_grace(self):
        policy = Path(self.temp.name) / "policy.json"
        for values in [
            {"units": ["lightdm.service"], "max_restarts_per_hour": 99},
            {"units": ["lightdm.service"], "desktop_boot_grace_seconds": 1},
            {"units": ["lightdm.service"], "x11_probe_stale_seconds": 5},
        ]:
            policy.write_text(json.dumps(values))
            with self.assertRaises(ValueError):
                guardian.load_policy(policy)

    def test_systemd_unknown_state_is_not_treated_as_healthy(self):
        failed_query = type("Result", (), {"returncode": 1, "stdout": "", "stderr": ""})()
        show_error = type("Result", (), {"returncode": 1, "stdout": "", "stderr": "systemd unavailable"})()
        with patch.object(guardian, "_run_systemctl", side_effect=[failed_query, show_error]):
            self.assertEqual(guardian.unit_state("lightdm.service"), "unknown")

    def test_unknown_systemd_state_does_not_trigger_restart(self):
        with patch.object(guardian, "unit_state", return_value="unknown"), \
             patch.object(guardian, "restart_unit") as restart, \
             patch.object(guardian, "report") as report:
            result = guardian.repair_failed_unit("lightdm.service", 2, now=1000)
        self.assertEqual(result, "diagnostic-error")
        restart.assert_not_called()
        report.assert_called_once_with("diagnostic_error", component="lightdm.service", error="systemd-state-unknown")

    def test_healthy_service_is_not_restarted(self):
        with patch.object(guardian, "unit_state", return_value="not-failed"), \
             patch.object(guardian, "_run_systemctl") as command:
            self.assertEqual(guardian.repair_failed_unit("lightdm.service", 2, now=1000), "healthy-or-not-failed")
            command.assert_not_called()

    def test_restart_budget_blocks_third_attempt(self):
        guardian._write_attempts("lightdm.service", [100.0, 200.0])
        with patch.object(guardian, "unit_state", return_value="failed"), \
             patch.object(guardian, "_run_systemctl") as command:
            result = guardian.repair_failed_unit("lightdm.service", 2, now=300.0)
            self.assertEqual(result, "restart-limit-reached")
            command.assert_not_called()

    def test_systemctl_uses_argument_vector_not_shell(self):
        with patch.object(guardian.subprocess, "run") as run:
            guardian._run_systemctl("is-failed", "lightdm.service")
            args, kwargs = run.call_args
            self.assertEqual(args[0], ["/usr/bin/systemctl", "is-failed", "lightdm.service"])
            self.assertFalse(kwargs.get("shell", False))

    def test_failed_service_restart_is_recorded(self):
        ok = type("Result", (), {"returncode": 0, "stderr": ""})()
        with patch.object(guardian, "unit_state", return_value="failed"), \
             patch.object(guardian, "_run_systemctl", side_effect=[ok, ok]) as command, \
             patch.object(guardian.time, "sleep"):
            result = guardian.repair_failed_unit("lightdm.service", 2, now=1000.0)
        self.assertEqual(result, "restart-requested")
        self.assertEqual(command.call_args_list[0].args[0], "restart")
        self.assertEqual(command.call_args_list[1].args[0], "is-active")
        self.assertEqual(guardian._read_attempts("lightdm.service", 1001.0), [1000.0])

    def test_restart_failure_is_not_reported_as_recovered(self):
        failed = type("Result", (), {"returncode": 1, "stderr": "unit failed"})()
        with patch.object(guardian, "unit_state", return_value="failed"), \
             patch.object(guardian, "_run_systemctl", return_value=failed):
            result = guardian.repair_failed_unit("lightdm.service", 2, now=2000.0)
        self.assertEqual(result, "restart-failed")
        self.assertEqual(guardian._read_attempts("lightdm.service", 2001.0), [2000.0])

    def test_process_inspection_error_is_unknown_not_missing(self):
        error = type("Result", (), {"returncode": 2, "stdout": "", "stderr": "pgrep: error"})()
        missing = type("Result", (), {"returncode": 1, "stdout": "", "stderr": ""})()
        present = type("Result", (), {"returncode": 0, "stdout": "123", "stderr": ""})()
        with patch.object(guardian, "_run", side_effect=[error, missing, present]):
            self.assertEqual(guardian.process_present("openbox"), "unknown")
            self.assertIs(guardian.process_present("openbox"), False)
            self.assertIs(guardian.process_present("openbox"), True)

    def test_process_inspection_unknown_prevents_desktop_restart(self):
        policy = {"desktop_boot_grace_seconds": 180, "max_restarts_per_hour": 2, "x11_probe_stale_seconds": 60}
        snapshot = {"xorg": "unknown", "openbox": True, "openbox_autostart": "ready",
                    "openbox_wm": "ready", "x11_probe": "responsive", "tint2": True}
        with patch.object(guardian, "desktop_snapshot", return_value=snapshot) as snapshot_mock:
            with patch.object(guardian, "restart_unit") as restart:
                result = guardian.check_desktop(policy, elapsed=240)
        self.assertEqual(result["status"], "diagnostic-uncertain")
        restart.assert_not_called()

    def test_desktop_process_snapshot_requires_openbox_autostart_marker(self):
        with patch.object(guardian, "process_present", side_effect=[True, True, False]), \
             patch.object(guardian, "openbox_session_status", return_value="ready"), \
             patch.object(guardian, "openbox_wm_status", return_value="ready"), \
             patch.object(guardian, "display_output_status", return_value="ready"), \
             patch.object(guardian, "openbox_config_status", return_value="valid"), \
             patch.object(guardian, "x11_probe_status", return_value="responsive"), \
             patch.object(guardian, "tint2_window_status", return_value="visible"), \
             patch.object(guardian, "pcmanfm_desktop_status", return_value="visible"):
            self.assertEqual(guardian.desktop_snapshot(), {
                "xorg": True, "openbox": True, "openbox_autostart": "ready", "openbox_wm": "ready",
                "openbox_config": "valid", "display_output": "ready", "x11_probe": "responsive", "tint2": False, "tint2_window": "visible", "pcmanfm_desktop": "visible"
            })

    def test_desktop_incomplete_event_is_not_repeated_every_poll(self):
        policy = {"desktop_boot_grace_seconds": 180, "max_restarts_per_hour": 2, "x11_probe_stale_seconds": 60}
        snapshot = {"xorg": True, "openbox": False, "openbox_autostart": False, "openbox_wm": "missing", "tint2": False}
        with patch.object(guardian, "desktop_snapshot", return_value=snapshot), \
             patch.object(guardian, "collect_graphics_diagnostics", return_value={"lightdm": "log"}), \
             patch.object(guardian, "restart_unit", return_value="restart-requested"), \
             patch.object(guardian, "report") as report:
            guardian.check_desktop(policy, elapsed=240)
            guardian.check_desktop(policy, elapsed=255)
        events = [call.args[0] for call in report.call_args_list]
        self.assertEqual(events.count("desktop_incomplete"), 1)

    def test_openbox_journal_status_distinguishes_missing_from_unavailable(self):
        unavailable = type("Result", (), {"returncode": 1, "stdout": "", "stderr": "journal unavailable"})()
        missing = type("Result", (), {"returncode": 1, "stdout": "", "stderr": ""})()
        ready = type("Result", (), {"returncode": 0, "stdout": "ALPHA_OS_OPENBOX_SESSION_READY", "stderr": ""})()
        with patch.object(guardian, "_run", side_effect=[unavailable, missing, ready]):
            self.assertEqual(guardian.openbox_session_status(), "unknown")
            self.assertEqual(guardian.openbox_session_status(), "missing")
            self.assertEqual(guardian.openbox_session_status(), "ready")

    def test_uncertain_desktop_diagnostic_is_reported_only_once(self):
        policy = {"desktop_boot_grace_seconds": 180, "max_restarts_per_hour": 2, "x11_probe_stale_seconds": 60}
        snapshot = {"xorg": True, "openbox": True, "openbox_autostart": "unknown", "openbox_wm": "unknown", "tint2": True}
        with patch.object(guardian, "desktop_snapshot", return_value=snapshot), \
             patch.object(guardian, "report") as report:
            guardian.check_desktop(policy, elapsed=240)
            guardian.check_desktop(policy, elapsed=255)
        self.assertEqual(
            [call.args[0] for call in report.call_args_list].count("desktop_diagnostic_uncertain"), 1
        )

    def test_unknown_openbox_journal_does_not_restart_lightdm(self):
        policy = {"desktop_boot_grace_seconds": 180, "max_restarts_per_hour": 2, "x11_probe_stale_seconds": 60}
        snapshot = {"xorg": True, "openbox": True, "openbox_autostart": "unknown", "openbox_wm": "ready", "x11_probe": "responsive", "tint2": True}
        with patch.object(guardian, "desktop_snapshot", return_value=snapshot), \
             patch.object(guardian, "restart_unit") as restart, \
             patch.object(guardian, "report") as report:
            result = guardian.check_desktop(policy, elapsed=240)
        self.assertEqual(result["status"], "diagnostic-uncertain")
        restart.assert_not_called()
        report.assert_called_once_with(
            "desktop_diagnostic_uncertain", components=snapshot,
            unknown=["openbox_autostart"], action="no-automatic-restart"
        )

    def test_invalid_openbox_config_triggers_bounded_desktop_recovery(self):
        policy = {"desktop_boot_grace_seconds": 180, "max_restarts_per_hour": 2, "x11_probe_stale_seconds": 60}
        snapshot = {"xorg": True, "openbox": True, "openbox_autostart": "ready",
                    "openbox_wm": "ready", "openbox_config": "invalid",
                    "x11_probe": "responsive", "tint2": True, "tint2_window": "visible"}
        with patch.object(guardian, "desktop_snapshot", return_value=snapshot), \
             patch.object(guardian, "collect_graphics_diagnostics", return_value={"lightdm": "log"}), \
             patch.object(guardian, "restart_unit", return_value="restart-requested") as restart:
            result = guardian.check_desktop(policy, elapsed=240)
        self.assertEqual(result["status"], "recovery-attempted")
        restart.assert_called_once_with("lightdm.service", 2, "desktop-components-missing:openbox_config")
    def test_missing_tint2_window_is_degraded_not_full_desktop_failure(self):
        policy = {"desktop_boot_grace_seconds": 180, "max_restarts_per_hour": 2, "x11_probe_stale_seconds": 60}
        snapshot = {"xorg": True, "openbox": True, "openbox_autostart": "ready",
                    "openbox_wm": "ready", "x11_probe": "responsive",
                    "tint2": True, "tint2_window": "missing"}
        with patch.object(guardian, "desktop_snapshot", return_value=snapshot):
            with patch.object(guardian, "restart_unit") as restart:
                result = guardian.check_desktop(policy, elapsed=240)
        self.assertEqual(result["status"], "component-recovery-pending")
        self.assertEqual(result["missing"], ["tint2_window"])
        restart.assert_not_called()

    def test_tint2_only_failure_does_not_restart_lightdm(self):
        policy = {"desktop_boot_grace_seconds": 180, "max_restarts_per_hour": 2, "x11_probe_stale_seconds": 60}
        snapshot = {"xorg": True, "openbox": True, "openbox_autostart": "ready", "openbox_wm": "ready", "x11_probe": "responsive", "tint2": False}
        with patch.object(guardian, "desktop_snapshot", return_value=snapshot), \
             patch.object(guardian, "restart_unit") as restart, \
             patch.object(guardian, "report") as report:
            result = guardian.check_desktop(policy, elapsed=240)
        self.assertEqual(result["status"], "component-recovery-pending")
        restart.assert_not_called()
        report.assert_called_once_with(
            "desktop_component_degraded", components=snapshot, missing=["tint2"],
            recovery_owner="openbox-session-supervisor"
        )

    def test_desktop_boot_grace_prevents_premature_recovery(self):
        policy = {"desktop_boot_grace_seconds": 180, "max_restarts_per_hour": 2, "x11_probe_stale_seconds": 60}
        with patch.object(guardian, "desktop_snapshot", return_value={"xorg": False, "openbox": False, "tint2": False}), \
             patch.object(guardian, "restart_unit") as restart:
            result = guardian.check_desktop(policy, elapsed=60)
        self.assertEqual(result["status"], "booting")
        restart.assert_not_called()

    def test_missing_desktop_triggers_bounded_lightdm_recovery_after_grace(self):
        policy = {"desktop_boot_grace_seconds": 180, "max_restarts_per_hour": 2, "x11_probe_stale_seconds": 60}
        with patch.object(guardian, "desktop_snapshot", return_value={"xorg": True, "openbox": False, "tint2": False}), \
             patch.object(guardian, "restart_unit", return_value="restart-requested") as restart:
            result = guardian.check_desktop(policy, elapsed=240)
        self.assertEqual(result["status"], "recovery-attempted")
        restart.assert_called_once_with(
            "lightdm.service", 2, "desktop-components-missing:openbox"
        )

    def test_desktop_recovery_cooldown_prevents_restart_loop(self):
        policy = {"desktop_boot_grace_seconds": 180, "max_restarts_per_hour": 2, "x11_probe_stale_seconds": 60}
        (guardian.STATE_DIR / "desktop-recovery.json").write_text(json.dumps({"last_attempt": 9999999999}))
        with patch.object(guardian, "desktop_snapshot", return_value={"xorg": True, "openbox": False, "tint2": False}), \
             patch.object(guardian, "restart_unit") as restart:
            result = guardian.check_desktop(policy, elapsed=240)
        self.assertEqual(result["status"], "recovery-cooldown")
        restart.assert_not_called()

    def test_display_output_status_requires_two_consecutive_failures(self):
        failed = {"MESSAGE": "DISPLAY_OUTPUT_FAILED", "__REALTIME_TIMESTAMP": "100000000"}
        unavailable = {"MESSAGE": "DISPLAY_OUTPUT_PROBE_UNAVAILABLE", "__REALTIME_TIMESTAMP": "100000000"}
        one = type("Result", (), {"returncode": 0, "stdout": json.dumps(failed), "stderr": ""})()
        two = type("Result", (), {"returncode": 0, "stdout": json.dumps(failed) + "\n" + json.dumps(failed), "stderr": ""})()
        unknown = type("Result", (), {"returncode": 0, "stdout": json.dumps(unavailable), "stderr": ""})()
        with patch.object(guardian, "_run", side_effect=[one, two, unknown]):
            self.assertEqual(guardian.display_output_status(stale_after=60, now=105), "unknown")
            self.assertEqual(guardian.display_output_status(stale_after=60, now=105), "missing")
            self.assertEqual(guardian.display_output_status(stale_after=60, now=105), "unknown")

    def test_missing_active_display_output_triggers_bounded_recovery(self):
        policy = {"desktop_boot_grace_seconds": 180, "max_restarts_per_hour": 2, "x11_probe_stale_seconds": 60}
        snapshot = {"xorg": True, "openbox": True, "openbox_autostart": "ready",
                    "openbox_wm": "ready", "display_output": "missing",
                    "openbox_config": "valid", "x11_probe": "responsive",
                    "tint2": True, "tint2_window": "visible"}
        with patch.object(guardian, "desktop_snapshot", return_value=snapshot), \
             patch.object(guardian, "collect_graphics_diagnostics", return_value={"xorg": "no active output"}), \
             patch.object(guardian, "restart_unit", return_value="restart-requested") as restart:
            result = guardian.check_desktop(policy, elapsed=240)
        self.assertEqual(result["status"], "recovery-attempted")
        restart.assert_called_once_with("lightdm.service", 2, "desktop-components-missing:display_output")

    def test_openbox_config_status_accepts_recent_reconfigure(self):
        entry = {"MESSAGE": "OPENBOX_CONFIG_OK", "__REALTIME_TIMESTAMP": "100000000"}
        result = type("Result", (), {"returncode": 0, "stdout": json.dumps(entry), "stderr": ""})()
        with patch.object(guardian, "_run", return_value=result):
            self.assertEqual(guardian.openbox_config_status(stale_after=120, now=105), "valid")

    def test_openbox_config_failure_requires_two_consecutive_observations(self):
        failed = {"MESSAGE": "OPENBOX_CONFIG_FAILED", "__REALTIME_TIMESTAMP": "100000000"}
        one = type("Result", (), {"returncode": 0, "stdout": json.dumps(failed), "stderr": ""})()
        two = type("Result", (), {"returncode": 0, "stdout": json.dumps(failed) + "\n" + json.dumps(failed), "stderr": ""})()
        with patch.object(guardian, "_run", side_effect=[one, two]):
            self.assertEqual(guardian.openbox_config_status(stale_after=120, now=105), "unknown")
            self.assertEqual(guardian.openbox_config_status(stale_after=120, now=105), "invalid")

    def test_openbox_wm_status_requires_recent_ewmh_success(self):
        entry = {"MESSAGE": "OPENBOX_WM_OK", "__REALTIME_TIMESTAMP": "100000000"}
        result = type("Result", (), {"returncode": 0, "stdout": json.dumps(entry), "stderr": ""})()
        with patch.object(guardian, "_run", return_value=result):
            self.assertEqual(guardian.openbox_wm_status(stale_after=60, now=105), "ready")

    def test_openbox_wm_probe_unavailable_is_unknown(self):
        entry = {"MESSAGE": "OPENBOX_WM_PROBE_UNAVAILABLE", "__REALTIME_TIMESTAMP": "100000000"}
        result = type("Result", (), {"returncode": 0, "stdout": json.dumps(entry), "stderr": ""})()
        with patch.object(guardian, "_run", return_value=result):
            self.assertEqual(guardian.openbox_wm_status(stale_after=60, now=105), "unknown")

    def test_openbox_wm_failure_requires_two_consecutive_failures(self):
        first = {"MESSAGE": "OPENBOX_WM_FAILED", "__REALTIME_TIMESTAMP": "100000000"}
        result = type("Result", (), {"returncode": 0, "stdout": json.dumps(first) + "\n" + json.dumps(first), "stderr": ""})()
        with patch.object(guardian, "_run", return_value=result):
            self.assertEqual(guardian.openbox_wm_status(stale_after=60, now=105), "missing")

    def test_tint2_window_status_requires_recent_viewable_window(self):
        entry = {"MESSAGE": "TINT2_WINDOW_VISIBLE", "__REALTIME_TIMESTAMP": "100000000"}
        result = type("Result", (), {"returncode": 0, "stdout": json.dumps(entry), "stderr": ""})()
        with patch.object(guardian, "_run", return_value=result):
            self.assertEqual(guardian.tint2_window_status(stale_after=60, now=105), "visible")

    def test_tint2_window_missing_requires_two_consecutive_observations(self):
        missing = {"MESSAGE": "TINT2_WINDOW_MISSING", "__REALTIME_TIMESTAMP": "100000000"}
        visible = {"MESSAGE": "TINT2_WINDOW_VISIBLE", "__REALTIME_TIMESTAMP": "100000000"}
        one_missing = type("Result", (), {"returncode": 0, "stdout": json.dumps(missing), "stderr": ""})()
        two_missing = type("Result", (), {"returncode": 0, "stdout": json.dumps(missing) + "\n" + json.dumps(missing), "stderr": ""})()
        unavailable = type("Result", (), {"returncode": 0, "stdout": json.dumps({"MESSAGE": "TINT2_WINDOW_PROBE_UNAVAILABLE", "__REALTIME_TIMESTAMP": "100000000"}), "stderr": ""})()
        with patch.object(guardian, "_run", side_effect=[one_missing, two_missing, unavailable]):
            self.assertEqual(guardian.tint2_window_status(stale_after=60, now=105), "unknown")
            self.assertEqual(guardian.tint2_window_status(stale_after=60, now=105), "missing")
            self.assertEqual(guardian.tint2_window_status(stale_after=60, now=105), "unknown")

    def test_x11_probe_status_parses_recent_success(self):
        entry = {"MESSAGE": "X11_PROBE_OK", "__REALTIME_TIMESTAMP": "100000000"}
        result = type("Result", (), {"returncode": 0, "stdout": json.dumps(entry), "stderr": ""})()
        with patch.object(guardian, "_run", return_value=result):
            self.assertEqual(guardian.x11_probe_status(stale_after=60, now=105), "responsive")

    def test_x11_probe_status_detects_failure_and_stale_heartbeat(self):
        failed = {"MESSAGE": "X11_PROBE_FAILED", "__REALTIME_TIMESTAMP": "100000000"}
        stale = {"MESSAGE": "X11_PROBE_OK", "__REALTIME_TIMESTAMP": "100000000"}
        failed_result = type("Result", (), {"returncode": 0, "stdout": json.dumps(failed) + "\n" + json.dumps(failed), "stderr": ""})()
        stale_result = type("Result", (), {"returncode": 0, "stdout": json.dumps(stale), "stderr": ""})()
        with patch.object(guardian, "_run", side_effect=[failed_result, stale_result]):
            self.assertEqual(guardian.x11_probe_status(stale_after=60, now=105), "unresponsive")
            self.assertEqual(guardian.x11_probe_status(stale_after=60, now=200), "stale")

    def test_x11_probe_tool_unavailable_is_unknown(self):
        unavailable = {"MESSAGE": "X11_PROBE_UNAVAILABLE", "__REALTIME_TIMESTAMP": "100000000"}
        result = type("Result", (), {"returncode": 0, "stdout": json.dumps(unavailable), "stderr": ""})()
        with patch.object(guardian, "_run", return_value=result):
            self.assertEqual(guardian.x11_probe_status(stale_after=60, now=105), "unknown")

    def test_x11_probe_journal_error_is_unknown_not_failure(self):
        error = type("Result", (), {"returncode": 1, "stdout": "", "stderr": "journal unavailable"})()
        with patch.object(guardian, "_run", return_value=error):
            self.assertEqual(guardian.x11_probe_status(), "unknown")

    def test_unresponsive_x11_triggers_bounded_graphical_recovery(self):
        policy = {"desktop_boot_grace_seconds": 180, "max_restarts_per_hour": 2, "x11_probe_stale_seconds": 60}
        snapshot = {"xorg": True, "openbox": True, "openbox_autostart": "ready", "openbox_wm": "ready", "x11_probe": "unresponsive", "tint2": True}
        with patch.object(guardian, "desktop_snapshot", return_value=snapshot), \
             patch.object(guardian, "collect_graphics_diagnostics", return_value={"xorg": "probe failed"}), \
             patch.object(guardian, "restart_unit", return_value="restart-requested") as restart:
            result = guardian.check_desktop(policy, elapsed=240)
        self.assertEqual(result["status"], "recovery-attempted")
        restart.assert_called_once_with("lightdm.service", 2, "desktop-components-missing:x11_probe")

    def test_pcmanfm_desktop_status_requires_recent_mapped_desktop_evidence(self):
        visible = {"MESSAGE": "PCMANFM_DESKTOP_VISIBLE", "__REALTIME_TIMESTAMP": "100000000"}
        missing = {"MESSAGE": "PCMANFM_DESKTOP_MISSING", "__REALTIME_TIMESTAMP": "100000000"}
        unavailable = {"MESSAGE": "PCMANFM_DESKTOP_PROBE_UNAVAILABLE", "__REALTIME_TIMESTAMP": "100000000"}
        one_missing = type("Result", (), {"returncode": 0, "stdout": json.dumps(missing), "stderr": ""})()
        two_missing = type("Result", (), {"returncode": 0, "stdout": json.dumps(missing) + "\n" + json.dumps(missing), "stderr": ""})()
        ok = type("Result", (), {"returncode": 0, "stdout": json.dumps(visible), "stderr": ""})()
        unknown = type("Result", (), {"returncode": 0, "stdout": json.dumps(unavailable), "stderr": ""})()
        with patch.object(guardian, "_run", side_effect=[one_missing, two_missing, ok, unknown]):
            self.assertEqual(guardian.pcmanfm_desktop_status(now=105), "unknown")
            self.assertEqual(guardian.pcmanfm_desktop_status(now=105), "missing")
            self.assertEqual(guardian.pcmanfm_desktop_status(now=105), "visible")
            self.assertEqual(guardian.pcmanfm_desktop_status(now=105), "unknown")

    def test_missing_pcmanfm_desktop_triggers_bounded_recovery(self):
        policy = {"desktop_boot_grace_seconds": 180, "max_restarts_per_hour": 2, "x11_probe_stale_seconds": 60}
        snapshot = {"xorg": True, "openbox": True, "openbox_autostart": "ready",
                    "openbox_wm": "ready", "display_output": "ready", "openbox_config": "valid",
                    "x11_probe": "responsive", "tint2": True, "tint2_window": "visible",
                    "pcmanfm_desktop": "missing"}
        with patch.object(guardian, "desktop_snapshot", return_value=snapshot), \
             patch.object(guardian, "collect_graphics_diagnostics", return_value={"xorg": "ok"}), \
             patch.object(guardian, "restart_unit", return_value="restart-requested") as restart:
            result = guardian.check_desktop(policy, elapsed=240)
        self.assertEqual(result["status"], "recovery-attempted")
        restart.assert_called_once_with("lightdm.service", 2, "desktop-components-missing:pcmanfm_desktop")

    def test_invalid_json_policy_is_rejected(self):
        policy = Path(self.temp.name) / "policy.json"
        policy.write_text("{invalid")
        with self.assertRaises(json.JSONDecodeError):
            guardian.load_policy(policy)


if __name__ == "__main__":
    unittest.main(verbosity=2)
