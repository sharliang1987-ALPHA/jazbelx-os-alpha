import unittest
from guardian_event_adapter import GuardianEventType, VerifiedGuardianEvent
from guardian_tts_revocation import GuardianTTSRevocationError, GuardianTTSRevocationRegistry


class FakeWorker:
    def __init__(self, fail=False):
        self.calls = 0
        self.fail = fail
    def revoke(self):
        self.calls += 1
        if self.fail:
            raise RuntimeError("termination failed")
        return True


class GuardianTTSRevocationTests(unittest.TestCase):
    def event(self, session_id=None):
        return VerifiedGuardianEvent("guardian-daemon", 1, 1, 1000,
                                     GuardianEventType.CONSENT_REVOKED, session_id)

    def test_session_event_revokes_only_matching_worker(self):
        registry = GuardianTTSRevocationRegistry()
        first, second = FakeWorker(), FakeWorker()
        registry.register("session-1", first)
        registry.register("session-2", second)
        revoked = registry.handle_verified_event(self.event("session-1"))
        self.assertEqual(revoked, ("session-1",))
        self.assertEqual(first.calls, 1)
        self.assertEqual(second.calls, 0)
        self.assertEqual(registry.registered_sessions, ("session-2",))

    def test_global_event_revokes_all_workers(self):
        registry = GuardianTTSRevocationRegistry()
        first, second = FakeWorker(), FakeWorker()
        registry.register("session-1", first)
        registry.register("session-2", second)
        revoked = registry.handle_verified_event(self.event())
        self.assertEqual(set(revoked), {"session-1", "session-2"})
        self.assertEqual(first.calls, 1)
        self.assertEqual(second.calls, 1)
        self.assertEqual(registry.registered_sessions, ())

    def test_multiple_components_can_register_for_one_session(self):
        registry = GuardianTTSRevocationRegistry()
        synthesis, playback = FakeWorker(), FakeWorker()
        registry.register("session-1", synthesis)
        registry.register("session-1", playback)
        self.assertEqual(registry.registered_sessions, ("session-1",))
        revoked = registry.handle_verified_event(self.event("session-1"))
        self.assertEqual(revoked, ("session-1", "session-1"))
        self.assertEqual(synthesis.calls, 1)
        self.assertEqual(playback.calls, 1)
        self.assertEqual(registry.registered_sessions, ())

    def test_unregister_removes_only_matching_component(self):
        registry = GuardianTTSRevocationRegistry()
        synthesis, playback = FakeWorker(), FakeWorker()
        registry.register("session-1", synthesis)
        registry.register("session-1", playback)
        self.assertTrue(registry.unregister("session-1", playback))
        self.assertEqual(registry.registered_sessions, ("session-1",))
        revoked = registry.handle_verified_event(self.event("session-1"))
        self.assertEqual(revoked, ("session-1",))
        self.assertEqual(synthesis.calls, 1)
        self.assertEqual(playback.calls, 0)

    def test_failed_termination_is_reported(self):
        registry = GuardianTTSRevocationRegistry()
        worker = FakeWorker(fail=True)
        registry.register("session-1", worker)
        with self.assertRaises(GuardianTTSRevocationError):
            registry.handle_verified_event(self.event("session-1"))
        self.assertEqual(worker.calls, 1)
        self.assertEqual(registry.registered_sessions, ())


if __name__ == "__main__":
    unittest.main()
