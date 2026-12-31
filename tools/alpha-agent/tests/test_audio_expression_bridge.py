import unittest

from alpha_expression_runtime import AlphaExpressionRuntime, RuntimeState
from audio_expression_bridge import AudioExpressionBridge


class AudioExpressionBridgeTests(unittest.TestCase):
    def setUp(self):
        self.now = 1000
        self.runtime = AlphaExpressionRuntime(
            lambda plan: True, clock_ms=lambda: self.now,
        )
        self.runtime.transition(RuntimeState.INITIALIZING)
        self.runtime.transition(RuntimeState.READY)
        self.bridge = AudioExpressionBridge(self.runtime, clock_ms=lambda: self.now)

    def speech_plan(self, plan_id, session_id):
        return {
            "schema_version": "0.1",
            "plan_id": plan_id,
            "turn_id": "turn-1",
            "created_monotonic_ms": self.now,
            "expires_monotonic_ms": self.now + 5000,
            "mode": "speaking",
            "speech": {"audio_session_id": session_id, "visemes": [
                {"at_ms": 0, "value": "sil"}, {"at_ms": 80, "value": "aa"}
            ]},
        }

    def test_session_stop_cancels_bound_visemes_and_returns_ready(self):
        session = self.bridge.create_session("audio-1")
        session.start()
        self.runtime.accept(self.speech_plan("speech-1", "audio-1"))
        self.assertEqual(self.runtime.state, RuntimeState.SPEAKING)
        self.assertTrue(session.stop())
        self.assertEqual(self.runtime.active_plans, ())
        self.assertEqual(self.runtime.state, RuntimeState.READY)

    def test_guardian_revocation_cancels_and_degrades_runtime(self):
        session = self.bridge.create_session("audio-2")
        session.start()
        self.runtime.accept(self.speech_plan("speech-2", "audio-2"))
        session.interrupt("guardian_revoked")
        self.assertEqual(self.runtime.active_plans, ())
        self.assertEqual(self.runtime.state, RuntimeState.DEGRADED)

    def test_unrelated_session_does_not_cancel_other_speech(self):
        first = self.bridge.create_session("audio-3")
        second = self.bridge.create_session("audio-4")
        first.start()
        second.start()
        self.runtime.accept(self.speech_plan("speech-3", "audio-3"))
        second.stop()
        self.assertEqual([p.plan_id for p in self.runtime.active_plans], ["speech-3"])
        self.assertEqual(self.runtime.state, RuntimeState.SPEAKING)

    def test_duplicate_session_id_is_rejected(self):
        self.bridge.create_session("audio-5")
        with self.assertRaises(ValueError):
            self.bridge.create_session("audio-5")


if __name__ == "__main__":
    unittest.main()
