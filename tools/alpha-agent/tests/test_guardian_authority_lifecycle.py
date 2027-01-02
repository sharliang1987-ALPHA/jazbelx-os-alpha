import unittest

from guardian_authority_lifecycle import (
    GuardianAuthorityLifecycle,
    GuardianLifecycleError,
    GuardianLifecycleState as State,
)


class GuardianAuthorityLifecycleTests(unittest.TestCase):
    def setUp(self):
        self.lifecycle = GuardianAuthorityLifecycle()

    def ready(self):
        self.lifecycle.start()
        return self.lifecycle.mark_ready()

    def bound(self):
        self.ready()
        return self.lifecycle.bind_session("c2")

    def authorized(self):
        self.bound()
        return self.lifecycle.grant_consent({"microphone", "speaker"})

    def test_initial_state_is_stopped_and_unprivileged(self):
        state = self.lifecycle.snapshot()
        self.assertEqual(state.state, State.STOPPED)
        self.assertIsNone(state.session_id)
        self.assertEqual(state.consent_resources, ())
        self.assertEqual(state.generation, 0)

    def test_initial_generation_floor_is_applied_without_authority(self):
        lifecycle = GuardianAuthorityLifecycle(initial_generation=41)
        snapshot = lifecycle.snapshot()
        self.assertEqual(snapshot.generation, 41)
        self.assertEqual(snapshot.state, State.STOPPED)
        self.assertIsNone(snapshot.session_id)
        self.assertEqual(snapshot.consent_resources, ())
        self.assertEqual(lifecycle.start().generation, 42)

    def test_invalid_initial_generation_is_rejected(self):
        for value in (True, -1, 1.5, "4", 2**63):
            with self.subTest(value=value), self.assertRaises(ValueError):
                GuardianAuthorityLifecycle(initial_generation=value)

    def test_generation_limit_fails_closed_without_mutating_state(self):
        lifecycle = GuardianAuthorityLifecycle(initial_generation=9, generation_limit=9)
        before = lifecycle.snapshot()
        with self.assertRaises(GuardianLifecycleError):
            lifecycle.start()
        self.assertEqual(lifecycle.snapshot(), before)

    def test_invalid_generation_limit_is_rejected(self):
        for value in (True, -1, 8, 2**63):
            with self.subTest(value=value), self.assertRaises(ValueError):
                GuardianAuthorityLifecycle(initial_generation=9, generation_limit=value)

    def test_start_ready_and_session_binding(self):
        self.assertEqual(self.lifecycle.start().state, State.STARTING)
        self.assertEqual(self.lifecycle.mark_ready().state, State.READY)
        bound = self.lifecycle.bind_session("c2")
        self.assertEqual(bound.state, State.SESSION_BOUND)
        self.assertEqual(bound.session_id, "c2")
        self.assertEqual(bound.consent_resources, ())

    def test_consent_is_scoped_to_explicit_supported_resources(self):
        self.bound()
        granted = self.lifecycle.grant_consent({"microphone"})
        self.assertEqual(granted.state, State.AUTHORIZED)
        self.assertEqual(granted.consent_resources, ("microphone",))

    def test_authorized_session_can_explicitly_extend_resource_consent(self):
        self.bound()
        first = self.lifecycle.grant_consent({"speaker", "renderer"})
        extended = self.lifecycle.grant_consent({"microphone", "renderer"})
        self.assertEqual(extended.state, State.AUTHORIZED)
        self.assertEqual(extended.consent_resources, ("microphone", "renderer", "speaker"))
        self.assertGreater(extended.generation, first.generation)

    def test_repeated_consent_for_already_granted_resources_is_idempotent(self):
        self.bound()
        first = self.lifecycle.grant_consent({"speaker", "renderer"})
        repeated = self.lifecycle.grant_consent({"speaker"})
        self.assertEqual(repeated, first)

    def test_invalid_or_empty_consent_is_rejected_without_generation_change(self):
        self.bound()
        generation = self.lifecycle.snapshot().generation
        for resources in (set(), {"camera"}, "microphone", {1}):
            with self.subTest(resources=resources), self.assertRaises(GuardianLifecycleError):
                self.lifecycle.grant_consent(resources)
        self.assertEqual(self.lifecycle.snapshot().generation, generation)

    def test_revocation_clears_all_grants_and_advances_generation(self):
        granted = self.authorized()
        revoked = self.lifecycle.revoke_consent()
        self.assertEqual(revoked.state, State.SESSION_BOUND)
        self.assertEqual(revoked.session_id, "c2")
        self.assertEqual(revoked.consent_resources, ())
        self.assertGreater(revoked.generation, granted.generation)

    def test_microphone_revocation_preserves_speaker_and_shared_renderer(self):
        self.bound()
        self.lifecycle.grant_consent({"microphone", "speaker", "renderer"})
        before = self.lifecycle.snapshot()
        after = self.lifecycle.revoke_consent({"microphone"})
        self.assertEqual(after.state, State.AUTHORIZED)
        self.assertEqual(after.session_id, before.session_id)
        self.assertEqual(after.consent_resources, ("renderer", "speaker"))
        self.assertGreater(after.generation, before.generation)

    def test_last_voice_direction_revocation_also_removes_renderer(self):
        self.bound()
        self.lifecycle.grant_consent({"microphone", "renderer"})
        after = self.lifecycle.revoke_consent({"microphone"})
        self.assertEqual(after.state, State.SESSION_BOUND)
        self.assertEqual(after.consent_resources, ())

    def test_partial_revocation_is_validated_and_idempotent(self):
        self.bound()
        self.lifecycle.grant_consent({"speaker", "renderer"})
        before = self.lifecycle.snapshot()
        for resources in (set(), {"renderer"}, {"camera"}, "speaker"):
            with self.subTest(resources=resources), self.assertRaises(GuardianLifecycleError):
                self.lifecycle.revoke_consent(resources)
        self.assertEqual(self.lifecycle.snapshot(), before)

    def test_session_end_clears_binding_and_consent(self):
        self.authorized()
        ended = self.lifecycle.end_session()
        self.assertEqual(ended.state, State.READY)
        self.assertIsNone(ended.session_id)
        self.assertEqual(ended.consent_resources, ())

    def test_health_loss_revokes_session_and_consent(self):
        self.authorized()
        degraded = self.lifecycle.health_lost("pipewire_unavailable")
        self.assertEqual(degraded.state, State.DEGRADED)
        self.assertIsNone(degraded.session_id)
        self.assertEqual(degraded.consent_resources, ())

    def test_recovery_requires_fresh_start_and_rebinding(self):
        self.authorized()
        self.lifecycle.health_lost()
        starting = self.lifecycle.recover()
        self.assertEqual(starting.state, State.STARTING)
        self.lifecycle.mark_ready()
        self.assertIsNone(self.lifecycle.snapshot().session_id)
        self.lifecycle.bind_session("c3")
        self.assertEqual(self.lifecycle.snapshot().state, State.SESSION_BOUND)
        self.assertEqual(self.lifecycle.snapshot().consent_resources, ())

    def test_crash_clears_authority_and_restart_starts_clean(self):
        self.authorized()
        failed = self.lifecycle.crashed()
        self.assertEqual(failed.state, State.FAILED)
        self.assertIsNone(failed.session_id)
        self.assertEqual(failed.consent_resources, ())
        self.lifecycle.start()
        self.lifecycle.mark_ready()
        self.assertEqual(self.lifecycle.snapshot().state, State.READY)

    def test_orderly_stop_and_restart(self):
        self.authorized()
        self.lifecycle.stop()
        stopped = self.lifecycle.mark_stopped()
        self.assertEqual(stopped.state, State.STOPPED)
        self.assertIsNone(stopped.session_id)
        self.assertEqual(stopped.consent_resources, ())
        self.lifecycle.start()
        self.assertEqual(self.lifecycle.snapshot().state, State.STARTING)

    def test_invalid_transitions_do_not_mutate_state(self):
        operations = [
            lambda: self.lifecycle.mark_ready(),
            lambda: self.lifecycle.bind_session("c2"),
            lambda: self.lifecycle.grant_consent({"microphone"}),
            lambda: self.lifecycle.revoke_consent(),
            lambda: self.lifecycle.end_session(),
            lambda: self.lifecycle.recover(),
            lambda: self.lifecycle.mark_stopped(),
            lambda: self.lifecycle.crashed(),
        ]
        for operation in operations:
            before = self.lifecycle.snapshot()
            with self.assertRaises(GuardianLifecycleError):
                operation()
            self.assertEqual(self.lifecycle.snapshot(), before)

    def test_generation_is_monotonic_for_each_authority_transition(self):
        snapshots = [
            self.lifecycle.start(), self.lifecycle.mark_ready(),
            self.lifecycle.bind_session("c2"),
            self.lifecycle.grant_consent({"speaker"}),
            self.lifecycle.revoke_consent(), self.lifecycle.end_session(),
        ]
        generations = [item.generation for item in snapshots]
        self.assertEqual(generations, sorted(generations))
        self.assertEqual(len(set(generations)), len(generations))


if __name__ == "__main__":
    unittest.main()
