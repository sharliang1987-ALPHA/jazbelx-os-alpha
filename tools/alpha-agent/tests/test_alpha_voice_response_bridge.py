import unittest
from guardian_voice_gate import GuardianVoiceGate, GuardianVoiceSnapshot
from guardian_tts_revocation import GuardianTTSRevocationRegistry
from tts_contract import AudioChunk, SynthesisRequest
from voice_session_coordinator import VoiceSessionCoordinator, VoiceSessionState
from alpha_voice_response_bridge import AlphaVoiceResponseBridge, VoiceResponseBridgeError


class FakeWorker:
    def __init__(self):
        self.cancelled = False
        self.revoked = False
    def synthesize(self, request, provider_id):
        return iter([AudioChunk(request.request_id, 0, b"pcm", True)])
    def cancel_current(self):
        self.cancelled = True
        return True
    def revoke(self):
        self.revoked = True
        self.cancelled = True
        return True


class AlphaVoiceResponseBridgeTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.snapshot = GuardianVoiceSnapshot(True, True, True, True, True, True,
                                              True, True, 900, 1)
        self.gate = GuardianVoiceGate(clock_ms=lambda: self.now, max_snapshot_age_ms=500)
        self.registry = GuardianTTSRevocationRegistry()
        self.workers = []
        def factory():
            worker = FakeWorker()
            self.workers.append(worker)
            return worker
        self.coordinator = VoiceSessionCoordinator(
            self.gate, self.registry, factory, lambda: self.snapshot, clock_ms=lambda: self.now)
        self.snapshot_calls = []
        def snapshot_provider():
            self.snapshot_calls.append(True)
            return self.snapshot
        self.bridge = AlphaVoiceResponseBridge(
            self.coordinator, snapshot_provider, provider_id="piper-tts",
            request_id_factory=lambda: "turn-1")

    def test_text_response_does_not_start_audio_or_read_guardian(self):
        self.assertIsNone(self.bridge.on_agent_response("Hola, Shar.", speak_requested=False))
        self.assertEqual(self.workers, [])
        self.assertEqual(self.snapshot_calls, [])

    def test_explicit_speech_request_creates_guardian_gated_session(self):
        session = self.bridge.on_agent_response("Hola, Shar.", speak_requested=True)
        self.assertEqual(session.session_id, "turn-1")
        self.assertEqual(len(self.workers), 1)
        self.assertEqual(len(self.snapshot_calls), 1)
        self.assertEqual([chunk.sequence for chunk in session], [0])
        self.assertEqual(session.state, VoiceSessionState.COMPLETED)

    def test_invalid_response_rejected_before_worker_creation(self):
        for value in ("", "   ", None, 42):
            with self.subTest(value=value):
                with self.assertRaises(VoiceResponseBridgeError):
                    self.bridge.on_agent_response(value, speak_requested=True)
        self.assertEqual(self.workers, [])

    def test_response_budget_enforced(self):
        with self.assertRaises(VoiceResponseBridgeError):
            self.bridge.on_agent_response("x" * 4001, speak_requested=True)
        self.assertEqual(self.workers, [])

    def test_explicit_stop_closes_active_session(self):
        session = self.bridge.on_agent_response("Hola, Shar.", speak_requested=True)
        self.assertTrue(self.bridge.stop(session))
        self.assertEqual(session.state, VoiceSessionState.STOPPED)
        self.assertTrue(self.workers[0].cancelled)

    def test_closed_bridge_rejects_new_responses(self):
        self.bridge.close()
        with self.assertRaises(VoiceResponseBridgeError):
            self.bridge.on_agent_response("Hola, Shar.", speak_requested=True)

    def test_speech_flag_must_be_explicit_boolean(self):
        with self.assertRaises(VoiceResponseBridgeError):
            self.bridge.on_agent_response("Hola", speak_requested=1)
        self.assertEqual(self.workers, [])

    def test_bridge_close_stops_only_sessions_it_owns(self):
        other_worker = FakeWorker()
        other_coordinator = VoiceSessionCoordinator(
            self.gate, self.registry, lambda: other_worker,
            lambda: self.snapshot, clock_ms=lambda: self.now)
        foreign = other_coordinator.start(
            SynthesisRequest("foreign", "Otra sesión"), "piper-tts", self.snapshot)
        owned = self.bridge.on_agent_response("Hola, Shar.", speak_requested=True)
        self.bridge.close()
        self.assertEqual(owned.state, VoiceSessionState.STOPPED)
        self.assertEqual(foreign.state, VoiceSessionState.ACTIVE)
        foreign.close()

    def test_bridge_rejects_stopping_foreign_session(self):
        foreign = self.coordinator.start(
            SynthesisRequest("foreign", "Otra sesión"), "piper-tts", self.snapshot)
        with self.assertRaises(VoiceResponseBridgeError):
            self.bridge.stop(foreign)
        self.assertEqual(foreign.state, VoiceSessionState.ACTIVE)
        foreign.close()


if __name__ == "__main__":
    unittest.main()
