import json
import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path

from alpha_expression_runtime import AlphaExpressionRuntime
from audio_expression_bridge import AudioExpressionBridge
from audio_output_pump import AudioOutputPump
from guardian_event_adapter import GuardianEventAdapter
from guardian_tts_revocation import GuardianTTSRevocationRegistry
from guardian_voice_gate import GuardianVoiceGate, GuardianVoiceSnapshot
from guardian_voice_snapshot_provider import GuardianVoiceSnapshotStore, GuardianSnapshotProviderError
from tts_contract import AudioChunk, SynthesisRequest
from voice_session_coordinator import VoiceSessionCoordinator, VoiceSessionState
from alpha_voice_service_host import (
    AlphaVoiceHostError, AlphaVoiceHostState, AlphaVoiceServiceHost,
)


class FakeWorker:
    def __init__(self):
        self.revoked = False
        self.cancelled = False
    def synthesize(self, request, _provider_id):
        return iter([
            AudioChunk(request.request_id, 0, b"\x00\x00", False),
            AudioChunk(request.request_id, 1, b"\x00\x00", True),
        ])
    def cancel_current(self):
        self.cancelled = True
        return True
    def revoke(self):
        self.revoked = True
        self.cancelled = True
        return True


class FakeSink:
    def __init__(self, block=False):
        self.aborted = False
        self.entered = threading.Event()
        self.release = threading.Event()
        if not block:
            self.release.set()
    def write(self, payload):
        self.entered.set()
        self.release.wait(2)
        if self.aborted:
            raise RuntimeError("sink aborted")
    def drain(self):
        if self.aborted:
            raise RuntimeError("sink aborted")
    def abort(self):
        self.aborted = True
        self.release.set()


class AlphaVoiceServiceHostTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.now = 5000
        self.gate = GuardianVoiceGate(clock_ms=lambda: self.now, max_snapshot_age_ms=1000)
        self.expression_runtime = AlphaExpressionRuntime(lambda _plan: True, clock_ms=lambda: self.now)
        self.expression_runtime.transition("initializing")
        self.expression_runtime.transition("ready")
        self.expression_bridge = AudioExpressionBridge(self.expression_runtime, clock_ms=lambda: self.now)
        self.registry = GuardianTTSRevocationRegistry()
        self.adapter = GuardianEventAdapter(
            self.gate, self.expression_bridge, clock_ms=lambda: self.now,
            expected_source="guardian-daemon",
        )
        self.host = AlphaVoiceServiceHost(
            socket_path=Path(self.temp.name) / "guardian.sock",
            event_adapter=self.adapter,
            revocation_registry=self.registry,
            expected_uid=os.getuid(),
        )

    def tearDown(self):
        self.host.close()
        self.temp.cleanup()

    def _session(self, request_id="session-1"):
        snapshot = GuardianVoiceSnapshot(True, True, True, True, True, True,
                                         True, True, 4900, 1)
        workers = []
        def factory():
            worker = FakeWorker()
            workers.append(worker)
            return worker
        coordinator = VoiceSessionCoordinator(
            self.gate, self.registry, factory, lambda: snapshot,
            clock_ms=lambda: self.now,
        )
        session = coordinator.start(SynthesisRequest(request_id, "Hola, Shar."), "piper-tts", snapshot)
        return session, workers[0]

    def _send_event(self, session_id):
        event = {
            "source": "guardian-daemon",
            "sequence": 1,
            "generation": 2,
            "captured_monotonic_ms": self.now,
            "event_type": "consent_revoked",
            "session_id": session_id,
        }
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(2)
        client.connect(str(self.host._socket_path))
        client.sendall(json.dumps(event).encode() + b"\n")
        result = json.loads(client.recv(1024))
        client.close()
        return result

    def test_start_and_close_owns_private_ipc_socket(self):
        self.host.start()
        self.assertEqual(self.host.state, AlphaVoiceHostState.RUNNING)
        self.assertTrue(self.host._socket_path.exists())
        self.assertEqual(self.host._socket_path.stat().st_mode & 0o777, 0o600)
        with self.assertRaises(AlphaVoiceHostError):
            self.host.start()
        self.host.close()
        self.assertEqual(self.host.state, AlphaVoiceHostState.STOPPED)
        self.assertFalse(self.host._socket_path.exists())

    def test_start_playback_requires_running_guardian_host(self):
        session, _worker = self._session()
        with self.assertRaises(AlphaVoiceHostError):
            self.host.start_playback(session, AudioOutputPump(FakeSink(), lambda _sid: True))
        session.close()

    def test_authenticated_guardian_event_revokes_synthesis_and_playback(self):
        self.host.start()
        session, worker = self._session()
        sink = FakeSink(block=True)
        controller = self.host.start_playback(
            session, AudioOutputPump(sink, lambda _sid: True)
        )
        self.assertTrue(sink.entered.wait(1))
        self.assertEqual(self.host.active_playbacks, ("session-1",))
        result = self._send_event("session-1")
        controller._thread.join(1)
        self.assertTrue(result["ok"])
        self.assertTrue(worker.revoked)
        self.assertTrue(sink.aborted)
        self.assertEqual(session.state, VoiceSessionState.REVOKED)
        self.assertEqual(controller.state.value, "stopped")
        self.assertEqual(self.host.active_playbacks, ())
        self.assertEqual(self.registry.registered_sessions, ())

    def test_unknown_event_does_not_revoke_registered_worker(self):
        self.host.start()
        session, worker = self._session()
        event = {
            "source": "guardian-daemon", "sequence": 1, "generation": 2,
            "captured_monotonic_ms": self.now, "event_type": "unknown",
            "session_id": "session-1",
        }
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(2)
        client.connect(str(self.host._socket_path))
        client.sendall(json.dumps(event).encode() + b"\n")
        result = json.loads(client.recv(1024))
        client.close()
        self.assertFalse(result["ok"])
        self.assertFalse(worker.revoked)
        self.assertEqual(session.state, VoiceSessionState.ACTIVE)
        session.close()

    def test_close_stops_active_playback(self):
        self.host.start()
        session, _worker = self._session()
        sink = FakeSink(block=True)
        controller = self.host.start_playback(session, AudioOutputPump(sink, lambda _sid: True))
        self.assertTrue(sink.entered.wait(1))
        self.host.close()
        controller._thread.join(1)
        self.assertTrue(sink.aborted)
        self.assertEqual(self.host.state, AlphaVoiceHostState.STOPPED)
        self.assertEqual(self.host.active_playbacks, ())

    def test_host_starts_snapshot_ipc_and_exposes_fail_closed_provider(self):
        snapshot_path = Path(self.temp.name) / "guardian-snapshot.sock"
        store = GuardianVoiceSnapshotStore(
            expected_uid=os.getuid(), expected_pid=os.getpid(),
            clock_ms=lambda: self.now, max_age_ms=1000,
        )
        host = AlphaVoiceServiceHost(
            socket_path=Path(self.temp.name) / "guardian-events.sock",
            snapshot_socket_path=snapshot_path,
            snapshot_store=store,
            event_adapter=self.adapter,
            revocation_registry=self.registry,
            expected_uid=os.getuid(),
        )
        try:
            host.start()
            self.assertTrue(host._socket_path.exists())
            self.assertTrue(snapshot_path.exists())
            with self.assertRaises(GuardianSnapshotProviderError):
                host.snapshot_provider()

            payload = {
                "protocol": "alpha.guardian.voice-snapshot.v1",
                "sequence": 1,
                "snapshot": {
                    "guardian_healthy": True, "user_consent": True,
                    "microphone_permission": True, "microphone_available": True,
                    "speaker_permission": True, "speaker_available": True,
                    "renderer_permission": True, "renderer_available": True,
                    "captured_monotonic_ms": self.now, "generation": 1,
                },
            }
            client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            client.settimeout(2)
            client.connect(str(snapshot_path))
            client.sendall(json.dumps(payload).encode() + b"\n")
            response = json.loads(client.recv(1024))
            client.close()
            self.assertTrue(response["ok"])
            self.assertTrue(host.snapshot_provider().user_consent)
            self.assertEqual(host.snapshot_provider().generation, 1)

            worker = FakeWorker()
            self.registry.register("snapshot-revocation-test", worker)
            revoked_payload = {
                "protocol": "alpha.guardian.voice-snapshot.v1",
                "sequence": 2,
                "snapshot": {
                    "guardian_healthy": True, "user_consent": False,
                    "microphone_permission": False, "microphone_available": False,
                    "speaker_permission": False, "speaker_available": False,
                    "renderer_permission": False, "renderer_available": False,
                    "captured_monotonic_ms": self.now, "generation": 2,
                },
            }
            client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            client.settimeout(2)
            client.connect(str(snapshot_path))
            client.sendall(json.dumps(revoked_payload).encode() + b"\n")
            revoked_response = json.loads(client.recv(1024))
            client.close()
            self.assertTrue(revoked_response["ok"])
            self.assertTrue(worker.revoked)
            self.assertEqual(self.registry.registered_sessions, ())
        finally:
            host.close()
        self.assertFalse(snapshot_path.exists())
        self.assertEqual(host.state, AlphaVoiceHostState.STOPPED)

    def test_snapshot_socket_and_store_must_be_configured_together(self):
        with self.assertRaises(ValueError):
            AlphaVoiceServiceHost(
                socket_path=Path(self.temp.name) / "events.sock",
                snapshot_socket_path=Path(self.temp.name) / "snapshots.sock",
                event_adapter=self.adapter,
                revocation_registry=self.registry,
                expected_uid=os.getuid(),
            )


    def test_host_exposes_read_only_snapshot_query_to_alpha_voice_identity(self):
        from unittest.mock import patch
        from guardian_snapshot_query_ipc import GuardianSnapshotUnixQueryClient

        base = Path(self.temp.name) / "worker-runtime"
        base.mkdir(mode=0o700)
        worker_dir = base / str(os.getuid())
        worker_dir.mkdir(mode=0o710)
        os.chown(worker_dir, os.getuid(), os.getgid())
        os.chmod(worker_dir, 0o710)
        query_path = worker_dir / "guardian-snapshot.sock"
        store = GuardianVoiceSnapshotStore(
            expected_uid=os.getuid(), clock_ms=lambda: self.now, max_age_ms=1000)
        host = AlphaVoiceServiceHost(
            socket_path=Path(self.temp.name) / "query-events.sock",
            snapshot_socket_path=Path(self.temp.name) / "query-ingress.sock",
            snapshot_store=store,
            event_adapter=self.adapter,
            revocation_registry=self.registry,
            expected_uid=os.getuid(),
            worker_snapshot_socket_path=query_path,
            worker_snapshot_expected_uid=os.getuid(),
            worker_snapshot_allowed_gid=os.getgid(),
        )
        try:
            with patch("alpha_voice_service_host.provision_snapshot_socket_directory",
                       return_value=worker_dir):
                host.start()
            self.assertTrue(query_path.exists())
            ingress = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            ingress.settimeout(2)
            ingress.connect(str(host._snapshot_socket_path))
            payload = {
                "protocol": "alpha.guardian.voice-snapshot.v1", "sequence": 1,
                "snapshot": {
                    "guardian_healthy": True, "user_consent": True,
                    "microphone_permission": True, "microphone_available": True,
                    "speaker_permission": True, "speaker_available": True,
                    "renderer_permission": True, "renderer_available": True,
                    "captured_monotonic_ms": self.now, "generation": 7,
                },
            }
            ingress.sendall(json.dumps(payload).encode() + b"\n")
            ingress_response = json.loads(ingress.recv(1024))
            ingress.close()
            self.assertEqual(ingress_response, {"ok": True, "code": "accepted", "sequence": 1})
            query = GuardianSnapshotUnixQueryClient(
                query_path, expected_peer_uid=os.getuid(),
                clock_ms=lambda: self.now, max_age_ms=1000)
            snapshot = query()
            self.assertEqual(snapshot.generation, 7)
            self.assertTrue(snapshot.microphone_permission)
            self.assertEqual(query(), snapshot)
        finally:
            host.close()
        self.assertFalse(query_path.exists())


if __name__ == "__main__":
    unittest.main()
