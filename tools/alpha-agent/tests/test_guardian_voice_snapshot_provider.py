import unittest

from guardian_voice_gate import GuardianVoiceSnapshot
from guardian_voice_snapshot_provider import (
    GuardianSnapshotProviderError, GuardianVoiceSnapshotStore,
)


class GuardianVoiceSnapshotStoreTests(unittest.TestCase):
    def setUp(self):
        self.now = 10000
        self.store = GuardianVoiceSnapshotStore(
            expected_uid=1001, expected_pid=4321,
            clock_ms=lambda: self.now, max_age_ms=500,
        )

    def snapshot(self, **changes):
        values = dict(
            guardian_healthy=True, user_consent=True,
            microphone_permission=True, microphone_available=True,
            speaker_permission=True, speaker_available=True,
            renderer_permission=True, renderer_available=True,
            captured_monotonic_ms=9950, generation=1,
        )
        values.update(changes)
        return GuardianVoiceSnapshot(**values)

    def publish(self, snapshot=None, sequence=1, uid=1001, pid=4321):
        self.store.publish_authenticated(
            snapshot or self.snapshot(), peer_uid=uid, peer_pid=pid, sequence=sequence,
        )

    def test_snapshot_available_only_after_authenticated_publish(self):
        with self.assertRaises(GuardianSnapshotProviderError):
            self.store.get_snapshot()
        snapshot = self.snapshot()
        self.publish(snapshot)
        self.assertIs(self.store(), snapshot)
        self.assertTrue(self.store.available)

    def test_wrong_peer_uid_or_pid_is_denied(self):
        for uid, pid in ((1002, 4321), (1001, 4322)):
            with self.subTest(uid=uid, pid=pid):
                with self.assertRaises(GuardianSnapshotProviderError):
                    self.publish(uid=uid, pid=pid)

    def test_replayed_sequence_and_generation_rollback_are_denied(self):
        self.publish(sequence=2)
        with self.assertRaises(GuardianSnapshotProviderError):
            self.publish(sequence=2, snapshot=self.snapshot(generation=2))
        with self.assertRaises(GuardianSnapshotProviderError):
            self.publish(sequence=3, snapshot=self.snapshot(generation=0))

    def test_same_generation_cannot_change_capability_state(self):
        self.publish()
        with self.assertRaises(GuardianSnapshotProviderError):
            self.publish(sequence=2, snapshot=self.snapshot(user_consent=False))

    def test_new_generation_can_update_capabilities(self):
        self.publish()
        updated = self.snapshot(generation=2, user_consent=False)
        self.publish(updated, sequence=2)
        self.assertIs(self.store(), updated)

    def test_stale_or_future_snapshot_is_denied(self):
        for stamp in (9000, self.now + 1):
            with self.subTest(stamp=stamp):
                with self.assertRaises(GuardianSnapshotProviderError):
                    self.publish(snapshot=self.snapshot(captured_monotonic_ms=stamp))

    def test_cached_snapshot_expires_and_is_not_returned(self):
        self.publish()
        self.now += 501
        with self.assertRaises(GuardianSnapshotProviderError):
            self.store.get_snapshot()
        self.assertFalse(self.store.available)

    def test_clear_drops_snapshot_but_preserves_replay_protection(self):
        self.publish()
        self.store.clear()
        with self.assertRaises(GuardianSnapshotProviderError):
            self.store.get_snapshot()
        with self.assertRaises(GuardianSnapshotProviderError):
            self.publish(sequence=1, snapshot=self.snapshot(generation=2))

    def test_boolean_fields_are_left_for_final_gate_to_validate(self):
        # Provider transports typed data; GuardianVoiceGate remains the policy authority.
        self.publish(snapshot=self.snapshot(speaker_permission=1))
        self.assertEqual(self.store().speaker_permission, 1)


if __name__ == "__main__":
    unittest.main()
