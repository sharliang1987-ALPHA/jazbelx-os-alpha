import os
import unittest

from guardian_authority_lifecycle import GuardianAuthorityLifecycle, GuardianLifecycleState
from guardian_logind_session_resolver import GuardianLogindSession, GuardianSessionResolutionError
from guardian_session_binding_coordinator import GuardianSessionBindingCoordinator
from guardian_session_liveness_monitor import GuardianSessionLivenessMonitor


class FakeResolver:
    def __init__(self):
        self.session = GuardianLogindSession(
            "session-a", os.getuid(), "seat0", "wayland", "user", "active", os.getpid()
        )
        self.error = None

    def resolve(self, pid, uid):
        if self.error is not None:
            raise self.error
        if pid != os.getpid() or uid != os.getuid():
            raise GuardianSessionResolutionError("peer mismatch")
        return self.session


def ready_lifecycle():
    lifecycle = GuardianAuthorityLifecycle()
    lifecycle.start()
    lifecycle.mark_ready()
    return lifecycle


class GuardianSessionLivenessMonitorTests(unittest.TestCase):
    def setUp(self):
        self.lifecycle = ready_lifecycle()
        self.resolver = FakeResolver()
        self.coordinator = GuardianSessionBindingCoordinator(self.lifecycle, self.resolver)
        self.peer = (os.getpid(), os.getuid())
        self.coordinator.bind_peer(*self.peer)
        self.current_peer = self.peer
        self.lost = []
        self.monitor = GuardianSessionLivenessMonitor(
            self.coordinator,
            lambda: self.current_peer,
            interval_seconds=0.1,
            on_session_lost=lambda peer, snapshot: self.lost.append((peer, snapshot)),
        )

    def test_valid_peer_keeps_session_bound(self):
        snapshot = self.monitor.check_once()
        self.assertEqual(snapshot.state, GuardianLifecycleState.SESSION_BOUND)
        self.assertEqual(snapshot.session_id, "session-a")
        self.assertEqual(self.lost, [])

    def test_disappeared_peer_revokes_consent_and_notifies(self):
        self.lifecycle.grant_consent({"microphone"})
        self.resolver.error = GuardianSessionResolutionError("peer disappeared")
        snapshot = self.monitor.check_once()
        self.assertEqual(snapshot.state, GuardianLifecycleState.READY)
        self.assertIsNone(snapshot.session_id)
        self.assertEqual(snapshot.consent_resources, ())
        self.assertEqual(len(self.lost), 1)
        self.assertEqual(self.lost[0][0], self.peer)

    def test_missing_peer_is_noop(self):
        self.current_peer = None
        self.assertIsNone(self.monitor.check_once())
        self.assertEqual(self.lifecycle.snapshot().state, GuardianLifecycleState.SESSION_BOUND)

    def test_invalid_interval_is_rejected(self):
        with self.assertRaises(ValueError):
            GuardianSessionLivenessMonitor(self.coordinator, lambda: self.peer, interval_seconds=0)

    def test_monitor_thread_stops_cleanly(self):
        self.monitor.start()
        self.monitor.stop(timeout=1)
        self.assertFalse(self.monitor._thread is not None and self.monitor._thread.is_alive())


if __name__ == "__main__":
    unittest.main()
