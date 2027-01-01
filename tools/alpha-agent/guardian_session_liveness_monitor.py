"""Independent liveness monitor for a bound Guardian desktop session.

The monitor periodically re-resolves the kernel-authenticated peer through the
existing coordinator. It fails closed when the peer disappears, changes session,
or the resolver becomes unavailable. A daemon must start and supervise it.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from typing import TypeAlias

from guardian_authority_lifecycle import (
    GuardianLifecycleSnapshot,
    GuardianLifecycleState,
    GuardianLifecycleError,
)
from guardian_session_binding_coordinator import GuardianSessionBindingCoordinator

Peer: TypeAlias = tuple[int, int]
PeerProvider: TypeAlias = Callable[[], Peer | None]
LostCallback: TypeAlias = Callable[[Peer, GuardianLifecycleSnapshot], None]


class GuardianSessionLivenessMonitor:
    """Periodically revalidate the active peer and revoke on monitor failure."""

    def __init__(
        self,
        coordinator: GuardianSessionBindingCoordinator,
        peer_provider: PeerProvider,
        *,
        interval_seconds: float = 2.0,
        on_session_lost: LostCallback | None = None,
    ) -> None:
        if not isinstance(coordinator, GuardianSessionBindingCoordinator):
            raise TypeError("coordinator must be a GuardianSessionBindingCoordinator")
        if not callable(peer_provider):
            raise TypeError("peer_provider must be callable")
        if (isinstance(interval_seconds, bool)
                or not isinstance(interval_seconds, (int, float))
                or not 0.1 <= interval_seconds <= 60):
            raise ValueError("interval_seconds must be between 0.1 and 60")
        if on_session_lost is not None and not callable(on_session_lost):
            raise TypeError("on_session_lost must be callable")
        self._coordinator = coordinator
        self._peer_provider = peer_provider
        self._interval = float(interval_seconds)
        self._on_session_lost = on_session_lost
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    def check_once(self) -> GuardianLifecycleSnapshot | None:
        """Perform one deterministic liveness check; useful for integration tests."""
        peer = self._peer_provider()
        if peer is None:
            return None
        if (not isinstance(peer, tuple) or len(peer) != 2
                or any(type(value) is not int or value < 0 for value in peer)
                or peer[0] <= 0):
            snapshot = self._coordinator.session_lost("invalid_monitor_peer")
            self._notify_lost(peer if isinstance(peer, tuple) and len(peer) == 2 else (0, 0), snapshot)
            return snapshot
        try:
            snapshot = self._coordinator.revalidate_peer(*peer)
        except Exception:
            # Unexpected monitor failures must never preserve an existing grant.
            snapshot = self._coordinator.session_lost("session_monitor_error")
            self._notify_lost(peer, snapshot)
            return snapshot
        if snapshot.session_id is None or snapshot.state is GuardianLifecycleState.READY:
            self._notify_lost(peer, snapshot)
        return snapshot

    def start(self) -> None:
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                raise GuardianLifecycleError("session liveness monitor is already running")
            self._stop.clear()
            self._thread = threading.Thread(
                target=self._run,
                name="alpha-guardian-session-monitor",
                daemon=True,
            )
            self._thread.start()

    def stop(self, timeout: float | None = 5.0) -> None:
        with self._lock:
            thread = self._thread
            self._stop.set()
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout)
            if thread.is_alive():
                raise GuardianLifecycleError("session liveness monitor did not stop")
        with self._lock:
            if self._thread is thread:
                self._thread = None

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            self.check_once()

    def _notify_lost(self, peer: Peer, snapshot: GuardianLifecycleSnapshot) -> None:
        if self._on_session_lost is not None:
            try:
                self._on_session_lost(peer, snapshot)
            except Exception:
                # Cleanup observers must not terminate the security monitor.
                pass

    def __enter__(self):
        self.start()
        return self

    def __exit__(self, *_args):
        self.stop()
