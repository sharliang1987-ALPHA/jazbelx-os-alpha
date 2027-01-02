import json
import os
import socket
import tempfile
import unittest
from pathlib import Path
from alpha_voice_runtime import AlphaVoiceRuntime, AlphaVoiceRuntimeError
from alpha_voice_service_host import AlphaVoiceServiceHost
from alpha_voice_playback_controller import VoicePlaybackState
from alpha_expression_runtime import AlphaExpressionRuntime
from audio_expression_bridge import AudioExpressionBridge
from audio_output_pump import AudioOutputPump
from guardian_event_adapter import GuardianEventAdapter
from guardian_tts_revocation import GuardianTTSRevocationRegistry
from guardian_voice_gate import GuardianVoiceGate
from guardian_voice_snapshot_provider import GuardianVoiceSnapshotStore
from tts_contract import AudioChunk
from voice_session_coordinator import VoiceSessionCoordinator

class FakeWorker:
    def __init__(self):
        self.revoked = False
        self.cancelled = False
    def synthesize(self, request, _provider_id):
        return iter([AudioChunk(request.request_id, 0, b"\x00\x00"),
                     AudioChunk(request.request_id, 1, b"\x00\x00", True)])
    def cancel_current(self):
        self.cancelled = True
        return True
    def revoke(self):
        self.revoked = True
        self.cancelled = True
        return True

class FakeSink:
    def __init__(self):
        self.payloads = []
        self.aborted = False
    def write(self, payload):
        if self.aborted:
            raise RuntimeError("sink aborted")
        self.payloads.append(payload)
    def drain(self):
        if self.aborted:
            raise RuntimeError("sink aborted")
    def abort(self):
        self.aborted = True

class AlphaVoiceRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.now = 5000
        self.store = GuardianVoiceSnapshotStore(
            expected_uid=os.getuid(), expected_pid=os.getpid(),
            clock_ms=lambda: self.now, max_age_ms=1000)
        self.gate = GuardianVoiceGate(clock_ms=lambda: self.now, max_snapshot_age_ms=1000)
        self.registry = GuardianTTSRevocationRegistry()
        self.expression = AlphaExpressionRuntime(lambda _plan: True, clock_ms=lambda: self.now)
        self.expression.transition("initializing")
        self.expression.transition("ready")
        self.expression_bridge = AudioExpressionBridge(self.expression, clock_ms=lambda: self.now)
        self.adapter = GuardianEventAdapter(
            self.gate, self.expression_bridge, clock_ms=lambda: self.now,
            expected_source="guardian-daemon")
        self.host = AlphaVoiceServiceHost(
            socket_path=Path(self.temp.name) / "events.sock",
            snapshot_socket_path=Path(self.temp.name) / "snapshots.sock",
            snapshot_store=self.store, event_adapter=self.adapter,
            revocation_registry=self.registry, expected_uid=os.getuid())
        self.workers = []
        def worker_factory():
            worker = FakeWorker()
            self.workers.append(worker)
            return worker
        self.coordinator = VoiceSessionCoordinator(
            self.gate, self.registry, worker_factory, self.store,
            clock_ms=lambda: self.now)
        self.sinks = []
        def pump_factory():
            sink = FakeSink()
            self.sinks.append(sink)
            return AudioOutputPump(sink, lambda _sid: self.store.available)
        self.runtime = AlphaVoiceRuntime(
            host=self.host, coordinator=self.coordinator,
            output_pump_factory=pump_factory, provider_id="piper-tts")

    def tearDown(self):
        self.runtime.close()
        self.temp.cleanup()

    def publish_snapshot(self, sequence=1, generation=1, **changes):
        fields = {
            "guardian_healthy": True, "user_consent": True,
            "microphone_permission": True, "microphone_available": True,
            "speaker_permission": True, "speaker_available": True,
            "renderer_permission": True, "renderer_available": True,
            "captured_monotonic_ms": self.now, "generation": generation}
        fields.update(changes)
        payload = {"protocol": "alpha.guardian.voice-snapshot.v1",
                   "sequence": sequence, "snapshot": fields}
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        client.settimeout(2)
        client.connect(str(self.host._snapshot_socket_path))
        client.sendall(json.dumps(payload).encode() + b"\n")
        result = json.loads(client.recv(1024))
        client.close()
        return result

    def test_runtime_requires_exact_shared_snapshot_provider(self):
        other = GuardianVoiceSnapshotStore(expected_uid=os.getuid(), clock_ms=lambda: self.now)
        coordinator = VoiceSessionCoordinator(
            self.gate, self.registry, FakeWorker, other, clock_ms=lambda: self.now)
        with self.assertRaises(AlphaVoiceRuntimeError):
            AlphaVoiceRuntime(host=self.host, coordinator=coordinator,
                output_pump_factory=lambda: AudioOutputPump(FakeSink(), lambda _sid: True),
                provider_id="piper-tts")


    def test_runtime_binds_one_guardian_session_and_shares_it_with_input_host(self):
        authority = Mock()
        authority.bind.return_value = type("Binding", (), {
            "session_id": "shared-session", "generation": 9
        })()
        input_host = Mock()
        input_host._authority = authority
        input_host.bind_session = Mock()
        runtime = AlphaVoiceRuntime(
            host=self.host, coordinator=self.coordinator,
            output_pump_factory=lambda: AudioOutputPump(FakeSink(), lambda _sid: True),
            provider_id="piper-tts", session_authority=authority, input_host=input_host)
        runtime.start()
        authority.bind.assert_called_once_with()
        input_host.bind_session.assert_called_once_with("shared-session", 9)
        runtime.close()
        input_host.close.assert_called_once_with()

    def test_runtime_rejects_input_host_with_different_guardian_authority(self):
        authority = Mock()
        input_host = Mock()
        input_host._authority = Mock()
        with self.assertRaisesRegex(AlphaVoiceRuntimeError, "exact Guardian"):
            AlphaVoiceRuntime(
                host=self.host, coordinator=self.coordinator,
                output_pump_factory=lambda: AudioOutputPump(FakeSink(), lambda _sid: True),
                provider_id="piper-tts", session_authority=authority, input_host=input_host)

    def test_runtime_connects_input_transcripts_and_activates_conversation_session(self):
        authority = Mock()
        authority.bind.return_value = type("Binding", (), {
            "session_id": "conversation-session", "generation": 15
        })()
        input_host = Mock()
        input_host._authority = authority
        input_host.bind_session = Mock()
        conversation = Mock()
        runtime = AlphaVoiceRuntime(
            host=self.host, coordinator=self.coordinator,
            output_pump_factory=lambda: AudioOutputPump(FakeSink(), lambda _sid: True),
            provider_id="piper-tts", session_authority=authority,
            input_host=input_host, conversation_coordinator=conversation)
        input_host.set_transcript_handler.assert_called_once_with(conversation.on_transcript)
        runtime.start()
        conversation.activate.assert_called_once_with("conversation-session", 15)
        runtime.close()
        conversation.deactivate.assert_called_once_with("conversation-session", 15)

    def test_conversation_coordinator_requires_input_host(self):
        conversation = Mock()
        with self.assertRaisesRegex(AlphaVoiceRuntimeError, "input host"):
            AlphaVoiceRuntime(
                host=self.host, coordinator=self.coordinator,
                output_pump_factory=lambda: AudioOutputPump(FakeSink(), lambda _sid: True),
                provider_id="piper-tts", conversation_coordinator=conversation)

    def test_runtime_exposes_explicit_microphone_controls_without_auto_start(self):
        authority = Mock()
        authority.bind.return_value = type("Binding", (), {
            "session_id": "microphone-session", "generation": 22
        })()
        input_host = Mock()
        input_host._authority = authority
        input_host.bind_session = Mock()
        input_host.state = type("State", (), {"value": "bound"})()
        runtime = AlphaVoiceRuntime(
            host=self.host, coordinator=self.coordinator,
            output_pump_factory=lambda: AudioOutputPump(FakeSink(), lambda _sid: True),
            provider_id="piper-tts", session_authority=authority, input_host=input_host)
        runtime.start()
        input_host.grant_listen_consent.assert_not_called()
        input_host.start_listening.assert_not_called()
        self.assertFalse(runtime.input_listening)
        runtime.grant_listen_consent()
        runtime.start_listening()
        input_host.grant_listen_consent.assert_called_once_with()
        input_host.start_listening.assert_called_once_with()
        runtime.stop_listening()
        input_host.revoke_listen_consent.assert_called_once_with()
        runtime.close()

    def test_startup_and_explicit_speech_end_to_end(self):
        self.runtime.start()
        self.assertTrue(self.runtime.started)
        self.assertTrue(self.publish_snapshot()["ok"])
        session_id = self.runtime.speak("Hola, Shar.", speak_requested=True)
        self.assertIsInstance(session_id, str)
        controller = self.host._controllers[session_id]
        self.assertTrue(controller.wait(2))
        self.assertEqual(controller.state, VoicePlaybackState.COMPLETED)
        self.assertEqual(self.runtime.active_sessions, ())
        self.assertEqual(self.sinks[0].payloads, [b"\x00\x00", b"\x00\x00"])

    def test_text_only_response_does_not_create_session(self):
        self.runtime.start()
        self.assertIsNone(self.runtime.speak("Respuesta de texto.", speak_requested=False))
        self.assertEqual(self.workers, [])
        self.assertEqual(self.runtime.active_sessions, ())

    def test_missing_guardian_snapshot_fails_closed(self):
        self.runtime.start()
        with self.assertRaises(AlphaVoiceRuntimeError):
            self.runtime.speak("Hola.", speak_requested=True)
        self.assertEqual(self.workers, [])

    def test_explicit_stop_and_close_are_idempotent(self):
        self.runtime.start()
        self.publish_snapshot()
        session_id = self.runtime.speak("Hola.", speak_requested=True)
        self.assertTrue(self.runtime.stop(session_id))
        self.assertFalse(self.runtime.stop(session_id))
        self.runtime.close()
        self.assertFalse(self.runtime.started)
        self.assertFalse(self.host._socket_path.exists())
        self.assertFalse(self.host._snapshot_socket_path.exists())

    def test_invalid_output_factory_fails_closed_and_closes_session(self):
        self.runtime.close()
        self.host = AlphaVoiceServiceHost(
            socket_path=Path(self.temp.name) / "events-invalid.sock",
            snapshot_socket_path=Path(self.temp.name) / "snapshots-invalid.sock",
            snapshot_store=self.store, event_adapter=self.adapter,
            revocation_registry=self.registry, expected_uid=os.getuid())
        self.runtime = AlphaVoiceRuntime(
            host=self.host, coordinator=self.coordinator,
            output_pump_factory=lambda: object(), provider_id="piper-tts")
        self.runtime.start()
        self.publish_snapshot()
        with self.assertRaises(AlphaVoiceRuntimeError):
            self.runtime.speak("Hola.", speak_requested=True)
        self.assertEqual(self.coordinator.active_sessions, ())

if __name__ == "__main__":
    unittest.main()
