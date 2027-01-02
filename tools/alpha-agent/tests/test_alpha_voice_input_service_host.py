import json
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from alpha_voice_input_service_host import (
    AlphaVoiceInputHostError, AlphaVoiceInputHostState, AlphaVoiceInputServiceHost,
)
from guardian_voice_gate import GuardianVoiceGate, GuardianVoiceSnapshot


class FakeListener:
    def __init__(self):
        self.bound = False
    def bind(self):
        self.bound = True
    def close(self):
        self.bound = False


class FakeBroker:
    def __init__(self, listener, *args, **kwargs):
        self.listener = listener
        self.stopped = threading.Event()
    def serve_once(self, **kwargs):
        self.stopped.wait(0.01)
        return 0
    def stop(self):
        self.stopped.set()
    def close(self):
        self.stop()
        self.listener.close()


class FakeWorker:
    def __init__(self):
        self.code = None
        self.terminated = False
    def poll(self):
        return self.code
    def terminate(self):
        self.terminated = True
        self.code = -15
    def wait(self, timeout=None):
        return self.code
    def kill(self):
        self.code = -9


class FailingBroker(FakeBroker):
    def serve_once(self, **kwargs):
        time.sleep(0.02)
        raise RuntimeError("simulated PCM broker failure")


class AlphaVoiceInputServiceHostTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.snapshot = GuardianVoiceSnapshot(
            guardian_healthy=True, user_consent=False,
            microphone_permission=True, microphone_available=True,
            speaker_permission=True, speaker_available=True,
            renderer_permission=True, renderer_available=True,
            captured_monotonic_ms=self.now, generation=4,
        )
        self.authority = Mock()
        self.authority.bind.return_value = SimpleNamespace(session_id="session-1", generation=4)
        self.authority.revalidate.return_value = SimpleNamespace(session_id="session-1", generation=4)
        self.authority.grant_consent.return_value = SimpleNamespace(state="authorized")
        self.authority.revoke_consent.return_value = SimpleNamespace(state="session_bound")
        self.delivered = []
        self.worker = FakeWorker()
        self.argv = None
        def launcher(argv, callback):
            self.argv = argv
            self.callback = callback
            return self.worker
        self.host = AlphaVoiceInputServiceHost(
            authority=self.authority,
            snapshot_provider=lambda: self.snapshot,
            gate=GuardianVoiceGate(clock_ms=lambda: self.now, max_snapshot_age_ms=500),
            listener=FakeListener(), capture_factory=Mock(), expected_worker_uid=1200,
            pcm_socket="/run/alpha-pcm/1000/worker.sock",
            snapshot_socket="/run/alpha-voice-worker/1000/guardian-snapshot.sock",
            desktop_uid=1000, worker_uid=1200, transport_gid=1300,
            model_dir="/var/lib/alpha/asr/es-mx",
            worker_launcher=launcher, on_transcript=self.delivered.append,
            broker_service_factory=FakeBroker,
        )

    def test_transcript_handler_can_only_be_replaced_before_binding(self):
        handler = Mock()
        self.host.set_transcript_handler(handler)
        self.host._on_transcript({"type": "alpha.transcript"})
        handler.assert_called_once()
        self.host.bind()
        with self.assertRaises(AlphaVoiceInputHostError):
            self.host.set_transcript_handler(Mock())

    def test_bind_does_not_launch_worker_or_capture(self):
        self.host.bind()
        self.assertEqual(self.host.state, AlphaVoiceInputHostState.BOUND)
        self.assertIsNone(self.argv)
        self.authority.grant_consent.assert_not_called()


    def test_bind_session_adopts_existing_guardian_binding_without_rebinding(self):
        self.host.bind_session("runtime-session", 12)
        self.assertEqual(self.host.session, ("runtime-session", 12))
        self.assertEqual(self.host.state, AlphaVoiceInputHostState.BOUND)
        self.authority.bind.assert_not_called()

    def test_bind_session_rejects_invalid_or_duplicate_binding(self):
        with self.assertRaises(AlphaVoiceInputHostError):
            self.host.bind_session("", 4)
        with self.assertRaises(AlphaVoiceInputHostError):
            self.host.bind_session("valid", True)
        self.host.bind_session("valid", 4)
        with self.assertRaises(AlphaVoiceInputHostError):
            self.host.bind_session("second", 5)

    def test_listening_requires_explicit_consent(self):
        self.host.bind()
        with self.assertRaisesRegex(AlphaVoiceInputHostError, "consent"):
            self.host.start_listening()
        self.assertIsNone(self.argv)

    def test_worker_launch_is_bound_to_guardian_session(self):
        self.host.bind()
        self.snapshot = GuardianVoiceSnapshot(
            guardian_healthy=True, user_consent=True,
            microphone_permission=True, microphone_available=True,
            speaker_permission=True, speaker_available=True,
            renderer_permission=True, renderer_available=True,
            captured_monotonic_ms=self.now, generation=4,
        )
        self.host.grant_listen_consent()
        self.host.start_listening()
        self.assertEqual(self.host.state, AlphaVoiceInputHostState.LISTENING)
        self.assertTrue(self.host._listener.bound)
        self.assertIn("--session-id", self.argv)
        self.assertEqual(self.argv[self.argv.index("--session-id") + 1], "session-1")
        self.assertEqual(self.argv[self.argv.index("--generation") + 1], "4")
        self.host.close()
        self.assertTrue(self.worker.terminated)

    def test_transcript_must_match_bound_session_and_generation(self):
        self.host.bind()
        self.host._consent = True
        self.host._state = AlphaVoiceInputHostState.LISTENING
        good = {
            "type": "alpha.transcript", "session_id": "session-1",
            "generation": 4, "text": "Hola", "final": True,
            "audio_duration_ms": 1200,
        }
        self.assertTrue(self.host._accept_transcript_line(json.dumps(good)))
        self.assertEqual(self.delivered, [good])
        bad = dict(good, generation=3)
        with self.assertRaisesRegex(AlphaVoiceInputHostError, "bound Guardian session"):
            self.host._accept_transcript_line(json.dumps(bad))

    def test_late_transcript_is_dropped_after_listen_authority_is_withdrawn(self):
        self.host.bind()
        self.host._consent = True
        self.host._state = AlphaVoiceInputHostState.LISTENING
        event = {
            "type": "alpha.transcript", "session_id": "session-1",
            "generation": 4, "text": "No debe entregarse", "final": True,
            "audio_duration_ms": 900,
        }
        self.host._consent = False
        self.assertFalse(self.host._accept_transcript_line(json.dumps(event)))
        self.assertEqual(self.delivered, [])

    def test_duplicate_transcript_json_keys_are_rejected(self):
        self.host.bind()
        self.host._consent = True
        self.host._state = AlphaVoiceInputHostState.LISTENING
        raw = '{"type":"alpha.transcript","type":"alpha.transcript","session_id":"session-1","generation":4,"text":"Hola","final":true,"audio_duration_ms":900}'
        with self.assertRaisesRegex(AlphaVoiceInputHostError, "invalid JSON"):
            self.host._accept_transcript_line(raw)

    def test_transcript_text_is_bounded_and_rejects_nul(self):
        self.host.bind()
        self.host._consent = True
        self.host._state = AlphaVoiceInputHostState.LISTENING
        event = {
            "type": "alpha.transcript", "session_id": "session-1",
            "generation": 4, "text": "x" * 4001, "final": True,
            "audio_duration_ms": 900,
        }
        with self.assertRaisesRegex(AlphaVoiceInputHostError, "bound Guardian session"):
            self.host._accept_transcript_line(json.dumps(event))
        event["text"] = "Hola\x00"
        with self.assertRaisesRegex(AlphaVoiceInputHostError, "bound Guardian session"):
            self.host._accept_transcript_line(json.dumps(event))

    def test_broker_failure_closes_listener_and_revokes_consent(self):
        self.host._broker_factory = FailingBroker
        self.host.bind()
        self.snapshot = GuardianVoiceSnapshot(
            guardian_healthy=True, user_consent=True,
            microphone_permission=True, microphone_available=True,
            speaker_permission=True, speaker_available=True,
            renderer_permission=True, renderer_available=True,
            captured_monotonic_ms=self.now, generation=4,
        )
        self.host.grant_listen_consent()
        self.host.start_listening()
        deadline = time.monotonic() + 1.0
        while self.host.state is AlphaVoiceInputHostState.LISTENING and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertEqual(self.host.state, AlphaVoiceInputHostState.FAILED)
        self.assertFalse(self.host._listener.bound)
        self.authority.revoke_consent.assert_called()
        self.assertTrue(self.worker.terminated)

    def test_launcher_failure_rolls_back_broker_and_revokes_consent(self):
        def failing_launcher(_argv, _callback):
            raise RuntimeError("simulated systemd launcher failure")
        self.host._worker_launcher = failing_launcher
        self.host.bind()
        self.snapshot = GuardianVoiceSnapshot(
            guardian_healthy=True, user_consent=True,
            microphone_permission=True, microphone_available=True,
            speaker_permission=True, speaker_available=True,
            renderer_permission=True, renderer_available=True,
            captured_monotonic_ms=self.now, generation=4,
        )
        self.host.grant_listen_consent()
        with self.assertRaisesRegex(AlphaVoiceInputHostError, "could not start"):
            self.host.start_listening()
        self.assertEqual(self.host.state, AlphaVoiceInputHostState.FAILED)
        self.assertFalse(self.host._listener.bound)
        self.assertIsNone(self.host._broker)
        self.assertIsNone(self.host._broker_thread)
        self.authority.revoke_consent.assert_called()

    def test_close_revokes_guardian_consent(self):
        self.host.bind()
        self.snapshot = GuardianVoiceSnapshot(
            guardian_healthy=True, user_consent=True,
            microphone_permission=True, microphone_available=True,
            speaker_permission=True, speaker_available=True,
            renderer_permission=True, renderer_available=True,
            captured_monotonic_ms=self.now, generation=4,
        )
        self.host.grant_listen_consent()
        self.host.close()
        self.authority.revoke_consent.assert_called_once_with(["microphone"])
        self.assertEqual(self.host.state, AlphaVoiceInputHostState.STOPPED)


if __name__ == "__main__":
    unittest.main()
