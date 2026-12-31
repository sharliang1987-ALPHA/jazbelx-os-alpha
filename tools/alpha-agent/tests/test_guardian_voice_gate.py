import unittest

from guardian_voice_gate import (
    GuardianVoiceGate, GuardianVoiceSnapshot, VoiceAction, VoiceAuthorizationError,
)


class GuardianVoiceGateTests(unittest.TestCase):
    def setUp(self):
        self.now = 5000
        self.gate = GuardianVoiceGate(clock_ms=lambda: self.now, max_snapshot_age_ms=500)
        self.snapshot = GuardianVoiceSnapshot(
            guardian_healthy=True,
            user_consent=True,
            microphone_permission=True,
            microphone_available=True,
            speaker_permission=True,
            speaker_available=True,
            renderer_permission=True,
            renderer_available=True,
            captured_monotonic_ms=4900,
            generation=1,
        )

    def test_listen_and_speak_require_separate_capabilities(self):
        self.assertTrue(self.gate.authorize(VoiceAction.LISTEN, self.snapshot))
        self.assertTrue(self.gate.authorize(VoiceAction.SPEAK, self.snapshot))

    def test_microphone_denial_does_not_disable_speaker(self):
        denied = GuardianVoiceSnapshot(
            **{**self.snapshot.__dict__, "microphone_permission": False}
        )
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize("listen", denied)
        self.assertTrue(self.gate.authorize("speak", denied))

    def test_missing_consent_or_guardian_health_fails_closed(self):
        for field in ("user_consent", "guardian_healthy"):
            denied = GuardianVoiceSnapshot(
                **{**self.snapshot.__dict__, field: False}
            )
            with self.assertRaises(VoiceAuthorizationError):
                self.gate.authorize("speak", denied)

    def test_stale_future_and_rolled_back_snapshots_are_rejected(self):
        stale = GuardianVoiceSnapshot(
            **{**self.snapshot.__dict__, "captured_monotonic_ms": 4000}
        )
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize("speak", stale)
        future = GuardianVoiceSnapshot(
            **{**self.snapshot.__dict__, "captured_monotonic_ms": self.now + 1}
        )
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize("speak", future)
        newer = GuardianVoiceSnapshot(
            **{**self.snapshot.__dict__, "generation": 3}
        )
        self.gate.authorize("speak", newer)
        older = GuardianVoiceSnapshot(
            **{**self.snapshot.__dict__, "generation": 2}
        )
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize("speak", older)

    def test_renderer_permission_is_required_for_voice(self):
        denied = GuardianVoiceSnapshot(
            **{**self.snapshot.__dict__, "renderer_available": False}
        )
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize("speak", denied)

    def test_expression_adapter_maps_modes_to_capabilities(self):
        self.assertTrue(self.gate.authorize_expression_plan(
            {"mode": "listening"}, self.snapshot
        ))
        self.assertTrue(self.gate.authorize_expression_plan(
            {"mode": "speaking"}, self.snapshot
        ))
        no_mic = GuardianVoiceSnapshot(
            **{**self.snapshot.__dict__, "microphone_available": False}
        )
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize_expression_plan({"mode": "listening"}, no_mic)


if __name__ == "__main__":
    unittest.main()
