import unittest

from alpha_expression_runtime import AlphaExpressionRuntime
from audio_expression_bridge import AudioExpressionBridge
from guardian_event_adapter import (
    GuardianEventAdapter,
    GuardianEventError,
    GuardianEventType,
    VerifiedGuardianEvent,
)
from guardian_voice_gate import GuardianVoiceGate, GuardianVoiceSnapshot


class GuardianEventAdapterTests(unittest.TestCase):
    def setUp(self):
        self.now = 10_000
        self.clock = lambda: self.now
        self.gate = GuardianVoiceGate(clock_ms=self.clock)
        self.runtime = AlphaExpressionRuntime(lambda plan: True, clock_ms=self.clock)
        self.runtime.transition("initializing")
        self.runtime.transition("ready")
        self.bridge = AudioExpressionBridge(self.runtime, clock_ms=self.clock)
        self.session_a = self.bridge.create_session("audio-a")
        self.session_b = self.bridge.create_session("audio-b")
        self.session_a.start()
        self.session_b.start()
        self.adapter = GuardianEventAdapter(
            self.gate, self.bridge, clock_ms=self.clock, expected_source="guardian-daemon"
        )
        snapshot = GuardianVoiceSnapshot(
            True, True, True, True, True, True, True, True, self.now, 1
        )
        self.gate.authorize("speak", snapshot)

    def event(self, sequence=1, generation=2, kind=GuardianEventType.DEVICE_LOST, session_id=None):
        return VerifiedGuardianEvent(
            "guardian-daemon", sequence, generation, self.now, kind, session_id
        )

    def test_device_loss_interrupts_all_sessions_and_invalidates_gate(self):
        affected = self.adapter.handle_verified_event(self.event())
        self.assertEqual(set(affected), {"audio-a", "audio-b"})
        self.assertEqual(self.session_a.state.value, "failed")
        self.assertEqual(self.session_b.state.value, "failed")
        self.assertEqual(self.gate.last_generation, 1)

    def test_session_scoped_event_only_interrupts_named_session(self):
        affected = self.adapter.handle_verified_event(self.event(session_id="audio-a"))
        self.assertEqual(affected, ("audio-a",))
        self.assertEqual(self.session_a.state.value, "failed")
        self.assertEqual(self.session_b.state.value, "active")

    def test_replayed_sequence_is_rejected(self):
        self.adapter.handle_verified_event(self.event(sequence=3, generation=2))
        with self.assertRaises(GuardianEventError):
            self.adapter.handle_verified_event(self.event(sequence=3, generation=3))

    def test_generation_rollback_is_rejected(self):
        self.adapter.handle_verified_event(self.event(sequence=1, generation=2))
        with self.assertRaises(GuardianEventError):
            self.adapter.handle_verified_event(self.event(sequence=2, generation=2))

    def test_wrong_source_is_rejected_without_mutation(self):
        event = VerifiedGuardianEvent(
            "untrusted-client", 1, 2, self.now, GuardianEventType.DEVICE_LOST
        )
        with self.assertRaises(GuardianEventError):
            self.adapter.handle_verified_event(event)
        self.assertEqual(self.session_a.state.value, "active")

    def test_stale_and_future_events_are_rejected(self):
        stale = VerifiedGuardianEvent(
            "guardian-daemon", 1, 2, self.now - 1001, GuardianEventType.DEVICE_LOST
        )
        future = VerifiedGuardianEvent(
            "guardian-daemon", 1, 2, self.now + 1, GuardianEventType.DEVICE_LOST
        )
        for event in (stale, future):
            with self.assertRaises(GuardianEventError):
                self.adapter.handle_verified_event(event)
        self.assertEqual(self.session_a.state.value, "active")

    def test_malformed_boolean_sequence_is_rejected(self):
        with self.assertRaises(GuardianEventError):
            self.adapter.handle_verified_event(self.event(sequence=True))


if __name__ == "__main__":
    unittest.main()
