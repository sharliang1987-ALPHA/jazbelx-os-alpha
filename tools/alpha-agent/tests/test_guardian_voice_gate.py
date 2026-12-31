import unittest

from guardian_voice_gate import (
    GuardianVoiceGate, GuardianVoiceSnapshot, VoiceAction, VoiceAuthorizationError,
)


class GuardianVoiceGateTests(unittest.TestCase):
    def setUp(self):
        self.now = 5000
        self.gate = GuardianVoiceGate(clock_ms=lambda: self.now, max_snapshot_age_ms=500)
        self.snapshot = GuardianVoiceSnapshot(
            guardian_healthy=True, user_consent=True,
            microphone_permission=True, microphone_available=True,
            speaker_permission=True, speaker_available=True,
            renderer_permission=True, renderer_available=True,
            captured_monotonic_ms=4900, generation=1,
        )

    def changed(self, **updates):
        values = dict(self.snapshot.__dict__)
        values.update(updates)
        return GuardianVoiceSnapshot(**values)

    def test_listen_and_speak_require_separate_capabilities(self):
        self.assertTrue(self.gate.authorize(VoiceAction.LISTEN, self.snapshot))
        self.assertTrue(self.gate.authorize(VoiceAction.SPEAK, self.snapshot))

    def test_microphone_denial_does_not_disable_speaker(self):
        denied = self.changed(microphone_permission=False)
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize("listen", denied)
        self.assertTrue(self.gate.authorize("speak", denied))

    def test_missing_consent_or_guardian_health_fails_closed(self):
        for field in ("user_consent", "guardian_healthy"):
            with self.subTest(field=field), self.assertRaises(VoiceAuthorizationError):
                self.gate.authorize("speak", self.changed(**{field: False}))

    def test_stale_future_and_rolled_back_snapshots_are_rejected(self):
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize("speak", self.changed(captured_monotonic_ms=4000))
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize("speak", self.changed(captured_monotonic_ms=self.now + 1))
        self.gate.authorize("speak", self.changed(generation=3))
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize("speak", self.changed(generation=2))

    def test_renderer_permission_is_required_for_voice(self):
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize("speak", self.changed(renderer_available=False))

    def test_expression_adapter_maps_modes_to_capabilities(self):
        self.assertTrue(self.gate.authorize_expression_plan({"mode": "listening"}, self.snapshot))
        self.assertTrue(self.gate.authorize_expression_plan({"mode": "speaking"}, self.snapshot))
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize_expression_plan(
                {"mode": "listening"}, self.changed(microphone_available=False)
            )

    def test_boolean_fields_reject_truthy_non_booleans(self):
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize("speak", self.changed(speaker_permission=1))

    def test_same_generation_cannot_mutate_snapshot(self):
        self.gate.authorize("speak", self.snapshot)
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize("speak", self.changed(user_consent=False))

    def test_invalidation_requires_a_new_guardian_generation(self):
        self.gate.authorize("speak", self.snapshot)
        self.gate.invalidate()
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize("speak", self.snapshot)
        newer = self.changed(generation=2, captured_monotonic_ms=4990)
        self.assertTrue(self.gate.authorize("speak", newer))

    def test_stop_is_always_authorized_without_device_snapshot(self):
        self.assertTrue(self.gate.authorize_expression_plan({"mode": "stop"}, None))

    def test_unknown_expression_mode_is_rejected(self):
        with self.assertRaises(VoiceAuthorizationError):
            self.gate.authorize_expression_plan({"mode": "surprise"}, self.snapshot)


if __name__ == "__main__":
    unittest.main()
