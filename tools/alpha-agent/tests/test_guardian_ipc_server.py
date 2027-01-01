import json, os, socket, tempfile, threading, unittest
from pathlib import Path
from alpha_expression_runtime import AlphaExpressionRuntime
from audio_expression_bridge import AudioExpressionBridge
from guardian_event_adapter import GuardianEventAdapter
from guardian_ipc_server import GuardianIPCError, GuardianUnixIPCServer
from guardian_voice_gate import GuardianVoiceGate

class GuardianUnixIPCServerTests(unittest.TestCase):
    def setUp(self):
        self.now = 5000
        clock = lambda: self.now
        runtime = AlphaExpressionRuntime(lambda plan: True, clock_ms=clock)
        runtime.transition("initializing"); runtime.transition("ready")
        bridge = AudioExpressionBridge(runtime, clock_ms=clock)
        self.session = bridge.create_session("session-1"); self.session.start()
        adapter = GuardianEventAdapter(GuardianVoiceGate(clock_ms=clock), bridge,
                                       clock_ms=clock, expected_source="guardian-daemon")
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "guardian.sock"
        self.verified_events = []
        self.server = GuardianUnixIPCServer(
            self.path, adapter, expected_uid=os.getuid(),
            on_verified_event=lambda event, affected: self.verified_events.append((event, affected)),
        )
        self.server.bind()
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.close(); self.thread.join(timeout=1); self.tmp.cleanup()

    def payload(self, **changes):
        event = {"source":"guardian-daemon","sequence":1,"generation":1,
                 "captured_monotonic_ms":self.now,"event_type":"device_lost","session_id":"session-1"}
        event.update(changes)
        return event

    def send_raw(self, raw):
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM); client.settimeout(2)
        client.connect(str(self.path)); client.sendall(raw)
        result = json.loads(client.recv(1024)); client.close()
        return result

    def send(self, payload):
        return self.send_raw(json.dumps(payload).encode() + b"\n")

    def test_authenticated_event_interrupts_session(self):
        result = self.send(self.payload())
        self.assertTrue(result["ok"]); self.assertEqual(result["affected_sessions"], ["session-1"])
        self.assertEqual(self.session.state.value, "failed")
        self.assertEqual(len(self.verified_events), 1)
        self.assertEqual(self.verified_events[0][0].session_id, "session-1")

    def test_revocation_callback_failure_is_reported_without_stopping_server(self):
        self.server.on_verified_event = lambda event, affected: (_ for _ in ()).throw(RuntimeError("worker revoke failed"))
        result = self.send(self.payload())
        self.assertFalse(result["ok"])
        self.assertEqual(result["code"], "revocation_failed")
        self.assertTrue(self.thread.is_alive())
        self.assertEqual(self.session.state.value, "failed")

    def test_wrong_uid_rejected(self):
        self.server.expected_uid = os.getuid() + 1
        result = self.send(self.payload())
        self.assertFalse(result["ok"]); self.assertEqual(result["code"], "peer_uid_denied")
        self.assertEqual(self.session.state.value, "active")
        self.assertEqual(self.verified_events, [])

    def test_unknown_event_and_extra_field_rejected(self):
        for payload in (self.payload(event_type="run_command"), {**self.payload(), "command":"capture"}):
            self.assertFalse(self.send(payload)["ok"])
        self.assertEqual(self.session.state.value, "active")

    def test_boolean_sequence_rejected(self):
        self.assertFalse(self.send(self.payload(sequence=True))["ok"])
        self.assertEqual(self.session.state.value, "active")

    def test_duplicate_json_keys_rejected(self):
        raw = b'{"source":"guardian-daemon","source":"spoof","sequence":1,"generation":1,"captured_monotonic_ms":5000,"event_type":"device_lost"}\n'
        self.assertFalse(self.send_raw(raw)["ok"])
        self.assertEqual(self.session.state.value, "active")

    def test_oversized_frame_rejected(self):
        result = self.send_raw(b"x" * (self.server.MAX_MESSAGE_BYTES + 1) + b"\n")
        self.assertFalse(result["ok"])

    def test_socket_private_and_removed(self):
        self.assertEqual(self.path.stat().st_mode & 0o777, 0o600)
        self.server.close(); self.assertFalse(self.path.exists())

    def test_configured_guardian_group_can_access_event_socket(self):
        path = Path(self.tmp.name) / "guardian-group.sock"
        server = GuardianUnixIPCServer(
            path, self.server.adapter, expected_uid=os.getuid(),
            allowed_gid=os.getegid(),
        )
        try:
            server.bind()
            info = path.stat()
            self.assertEqual(info.st_gid, os.getegid())
            self.assertEqual(info.st_mode & 0o777, 0o660)
        finally:
            server.close()

    def test_existing_path_never_replaced(self):
        self.server.close(); self.path.write_text("keep")
        with self.assertRaises(GuardianIPCError): self.server.bind()
        self.assertEqual(self.path.read_text(), "keep")

if __name__ == "__main__":
    unittest.main()
