import unittest

from guardian_voice_capability_aggregator import (
    GuardianVoiceAuthorityState,
    GuardianVoiceCapabilityAggregator,
    GuardianVoiceAggregationError,
)
from pipewire_capability_probe import PipeWireCapabilityState, PipeWireDeviceState


class GuardianVoiceCapabilityAggregatorTests(unittest.TestCase):
    def setUp(self):
        self.aggregator = GuardianVoiceCapabilityAggregator()
        self.authority = GuardianVoiceAuthorityState(
            guardian_healthy=True,
            user_consent=True,
            microphone_permission=True,
            speaker_permission=True,
            renderer_permission=True,
            renderer_available=True,
        )
        self.devices = PipeWireCapabilityState(
            microphone=PipeWireDeviceState(True, 1),
            speaker=PipeWireDeviceState(True, 2),
        )

    def test_composes_existing_snapshot_contract(self):
        snapshot = self.aggregator.aggregate(
            self.authority, self.devices,
            captured_monotonic_ms=1234, generation=7,
        )
        self.assertTrue(snapshot.guardian_healthy)
        self.assertTrue(snapshot.user_consent)
        self.assertTrue(snapshot.microphone_permission)
        self.assertTrue(snapshot.microphone_available)
        self.assertTrue(snapshot.speaker_permission)
        self.assertTrue(snapshot.speaker_available)
        self.assertTrue(snapshot.renderer_permission)
        self.assertTrue(snapshot.renderer_available)
        self.assertEqual(snapshot.captured_monotonic_ms, 1234)
        self.assertEqual(snapshot.generation, 7)

    def test_device_absence_changes_availability_not_permission(self):
        devices = PipeWireCapabilityState(
            microphone=PipeWireDeviceState(False, 0),
            speaker=PipeWireDeviceState(True, 1),
        )
        snapshot = self.aggregator.aggregate(
            self.authority, devices, captured_monotonic_ms=1, generation=1,
        )
        self.assertTrue(snapshot.microphone_permission)
        self.assertFalse(snapshot.microphone_available)
        self.assertTrue(snapshot.speaker_permission)
        self.assertTrue(snapshot.speaker_available)

    def test_denied_consent_and_permissions_are_preserved(self):
        authority = GuardianVoiceAuthorityState(
            guardian_healthy=True, user_consent=False,
            microphone_permission=False, speaker_permission=True,
            renderer_permission=False, renderer_available=True,
        )
        snapshot = self.aggregator.aggregate(
            authority, self.devices, captured_monotonic_ms=1, generation=2,
        )
        self.assertFalse(snapshot.user_consent)
        self.assertFalse(snapshot.microphone_permission)
        self.assertFalse(snapshot.renderer_permission)

    def test_missing_or_untrusted_authority_fails_closed(self):
        for authority in (None, object(), {"user_consent": True}):
            with self.subTest(authority=authority), self.assertRaises(GuardianVoiceAggregationError):
                self.aggregator.aggregate(
                    authority, self.devices, captured_monotonic_ms=1, generation=1,
                )

    def test_non_boolean_authority_is_rejected(self):
        invalid = GuardianVoiceAuthorityState(
            guardian_healthy=True, user_consent=1,
            microphone_permission=True, speaker_permission=True,
            renderer_permission=True, renderer_available=True,
        )
        with self.assertRaises(GuardianVoiceAggregationError):
            self.aggregator.aggregate(
                invalid, self.devices, captured_monotonic_ms=1, generation=1,
            )

    def test_inconsistent_device_state_is_rejected(self):
        invalid = PipeWireCapabilityState(
            microphone=PipeWireDeviceState(True, 0),
            speaker=PipeWireDeviceState(False, 0),
        )
        with self.assertRaises(GuardianVoiceAggregationError):
            self.aggregator.aggregate(
                self.authority, invalid, captured_monotonic_ms=1, generation=1,
            )

    def test_invalid_generation_or_timestamp_is_rejected(self):
        for stamp, generation in ((-1, 1), (1, -1), (True, 1), (1, True)):
            with self.subTest(stamp=stamp, generation=generation):
                with self.assertRaises(GuardianVoiceAggregationError):
                    self.aggregator.aggregate(
                        self.authority, self.devices,
                        captured_monotonic_ms=stamp, generation=generation,
                    )


if __name__ == "__main__":
    unittest.main()
