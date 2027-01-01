import unittest

from guardian_authority_lifecycle import (
    GuardianAuthorityLifecycle,
    GuardianLifecycleState,
)
from guardian_logind_session_resolver import (
    GuardianLogindSession,
    GuardianSessionResolutionError,
)
from guardian_session_binding_coordinator import GuardianSessionBindingCoordinator


class FakeResolver:
    def __init__(self):
        self.session = GuardianLogindSession("c2", 1000, "seat0", "wayland", "user", "active", 41)
        self.error = None

    def resolve(self, pid, uid):
        if self.error:
            raise self.error
        if pid != 55 or uid != 1000:
            raise GuardianSessionResolutionError("peer mismatch")
        return self.session


def ready_lifecycle():
    lifecycle = GuardianAuthorityLifecycle()
    lifecycle.start()
    lifecycle.mark_ready()
    return lifecycle


class GuardianSessionBindingCoordinatorTests(unittest.TestCase):
    def test_lifecycle_callback_observes_bind_consent_revoke_and_session_loss(self):
        lifecycle = ready_lifecycle()
        observed = []
        coordinator = GuardianSessionBindingCoordinator(
            lifecycle, FakeResolver(), on_snapshot=observed.append
        )
        coordinator.bind_peer(55, 1000)
        coordinator.grant_consent({"microphone"})
        coordinator.revoke_consent()
        coordinator.session_lost()
        self.assertEqual(
            [item.state for item in observed],
            [GuardianLifecycleState.SESSION_BOUND, GuardianLifecycleState.AUTHORIZED,
             GuardianLifecycleState.SESSION_BOUND, GuardianLifecycleState.READY],
        )
        self.assertEqual(
            [item.generation for item in observed],
            sorted(item.generation for item in observed),
        )

    def test_authorized_peer_can_extend_consent_without_rebinding(self):
        lifecycle = ready_lifecycle()
        coordinator = GuardianSessionBindingCoordinator(lifecycle, FakeResolver())
        coordinator.bind_peer(55, 1000)
        first = coordinator.grant_consent({"speaker", "renderer"})
        extended = coordinator.grant_consent({"microphone"})
        self.assertEqual(first.state, GuardianLifecycleState.AUTHORIZED)
        self.assertEqual(extended.state, GuardianLifecycleState.AUTHORIZED)
        self.assertEqual(extended.consent_resources, ("microphone", "renderer", "speaker"))
        self.assertGreater(extended.generation, first.generation)

    def test_binds_only_resolved_session(self):
        lifecycle = ready_lifecycle()
        coordinator = GuardianSessionBindingCoordinator(lifecycle, FakeResolver())
        snapshot = coordinator.bind_peer(55, 1000)
        self.assertEqual(snapshot.state, GuardianLifecycleState.SESSION_BOUND)
        self.assertEqual(snapshot.session_id, "c2")

    def test_revalidation_keeps_same_session_without_generation_change(self):
        lifecycle = ready_lifecycle()
        coordinator = GuardianSessionBindingCoordinator(lifecycle, FakeResolver())
        before = coordinator.bind_peer(55, 1000)
        after = coordinator.revalidate_peer(55, 1000)
        self.assertEqual(after.session_id, "c2")
        self.assertEqual(after.generation, before.generation)

    def test_session_loss_revokes_consent_and_unbinds(self):
        lifecycle = ready_lifecycle()
        coordinator = GuardianSessionBindingCoordinator(lifecycle, FakeResolver())
        coordinator.bind_peer(55, 1000)
        lifecycle.grant_consent({"microphone", "speaker"})
        coordinator.session_lost()
        snapshot = lifecycle.snapshot()
        self.assertEqual(snapshot.state, GuardianLifecycleState.READY)
        self.assertIsNone(snapshot.session_id)
        self.assertEqual(snapshot.consent_resources, ())

    def test_resolver_failure_revokes_and_unbinds(self):
        lifecycle = ready_lifecycle()
        resolver = FakeResolver()
        coordinator = GuardianSessionBindingCoordinator(lifecycle, resolver)
        coordinator.bind_peer(55, 1000)
        lifecycle.grant_consent({"microphone"})
        resolver.error = GuardianSessionResolutionError("session disappeared")
        snapshot = coordinator.revalidate_peer(55, 1000)
        self.assertEqual(snapshot.state, GuardianLifecycleState.READY)
        self.assertIsNone(snapshot.session_id)
        self.assertEqual(snapshot.consent_resources, ())

    def test_session_switch_ends_old_binding_before_new_binding(self):
        lifecycle = ready_lifecycle()
        resolver = FakeResolver()
        coordinator = GuardianSessionBindingCoordinator(lifecycle, resolver)
        coordinator.bind_peer(55, 1000)
        lifecycle.grant_consent({"speaker"})
        resolver.session = GuardianLogindSession("c3", 1000, "seat0", "wayland", "user", "active", 42)
        snapshot = coordinator.revalidate_peer(55, 1000)
        self.assertEqual(snapshot.state, GuardianLifecycleState.SESSION_BOUND)
        self.assertEqual(snapshot.session_id, "c3")
        self.assertEqual(snapshot.consent_resources, ())

    def test_rejects_resolver_uid_mismatch(self):
        lifecycle = ready_lifecycle()
        resolver = FakeResolver()
        resolver.session = GuardianLogindSession("c2", 1001, "seat0", "wayland", "user", "active", 41)
        coordinator = GuardianSessionBindingCoordinator(lifecycle, resolver)
        with self.assertRaises(GuardianSessionResolutionError):
            coordinator.bind_peer(55, 1000)
        self.assertEqual(lifecycle.snapshot().state, GuardianLifecycleState.READY)


if __name__ == "__main__":
    unittest.main()
