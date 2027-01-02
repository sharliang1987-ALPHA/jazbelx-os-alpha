"""Bind authenticated desktop peer credentials to one active logind session.

This coordinator belongs at the Guardian daemon's desktop-client ingress. It
must receive PID/UID values obtained directly from SO_PEERCRED on that socket;
it must never accept caller-supplied session IDs or credentials.
"""
from __future__ import annotations

import threading
from typing import Callable, Protocol

from guardian_authority_lifecycle import (
    GuardianAuthorityLifecycle,
    GuardianLifecycleError,
    GuardianLifecycleSnapshot,
    GuardianLifecycleState,
)
from guardian_logind_session_resolver import (
    GuardianLogindSession,
    GuardianSessionResolutionError,
    LogindPeerSessionResolver,
)


class _SessionResolver(Protocol):
    def resolve(self, peer_pid: int, peer_uid: int) -> GuardianLogindSession: ...


class GuardianSessionBindingCoordinator:
    """Resolve peer credentials, bind lifecycle, and fail closed on session loss."""

    def __init__(
        self,
        lifecycle: GuardianAuthorityLifecycle,
        resolver: _SessionResolver,
        on_snapshot: Callable[[GuardianLifecycleSnapshot], None] | None = None,
    ) -> None:
        if not isinstance(lifecycle, GuardianAuthorityLifecycle):
            raise TypeError("lifecycle must be a GuardianAuthorityLifecycle")
        if not callable(getattr(resolver, "resolve", None)):
            raise TypeError("resolver must provide resolve(peer_pid, peer_uid)")
        self._lifecycle = lifecycle
        if on_snapshot is not None and not callable(on_snapshot):
            raise TypeError("on_snapshot must be callable")
        self._resolver = resolver
        self._on_snapshot = on_snapshot
        self._lock = threading.RLock()

    def bind_peer(self, peer_pid: int, peer_uid: int) -> GuardianLifecycleSnapshot:
        """Bind only a session derived from kernel-authenticated peer credentials."""
        with self._lock:
            session = self._resolver.resolve(peer_pid, peer_uid)
            if not isinstance(session, GuardianLogindSession) or session.uid != peer_uid:
                raise GuardianSessionResolutionError("resolver returned an invalid peer session")
            current = self._lifecycle.snapshot()
            if current.session_id == session.session_id and current.state in {
                GuardianLifecycleState.SESSION_BOUND,
                GuardianLifecycleState.AUTHORIZED,
            }:
                return current
            if current.state in {
                GuardianLifecycleState.SESSION_BOUND,
                GuardianLifecycleState.AUTHORIZED,
            }:
                self._end_bound_session()
                current = self._lifecycle.snapshot()
            if current.state is not GuardianLifecycleState.READY:
                raise GuardianLifecycleError("session binding requires a ready Guardian lifecycle")
            return self._notify(self._lifecycle.bind_session(session.session_id))

    def revalidate_peer(self, peer_pid: int, peer_uid: int) -> GuardianLifecycleSnapshot:
        """Re-resolve the same peer; revoke and unbind if its session is no longer valid."""
        with self._lock:
            try:
                session = self._resolver.resolve(peer_pid, peer_uid)
                if not isinstance(session, GuardianLogindSession) or session.uid != peer_uid:
                    raise GuardianSessionResolutionError("resolver returned an invalid peer session")
            except GuardianSessionResolutionError:
                self._end_bound_session()
                return self._notify(self._lifecycle.snapshot())

            current = self._lifecycle.snapshot()
            if current.session_id != session.session_id:
                if current.state in {
                    GuardianLifecycleState.SESSION_BOUND,
                    GuardianLifecycleState.AUTHORIZED,
                }:
                    self._end_bound_session()
                    current = self._lifecycle.snapshot()
                if current.state is GuardianLifecycleState.READY:
                    return self._lifecycle.bind_session(session.session_id)
                raise GuardianLifecycleError("cannot rebind session in current lifecycle state")
            return current

    def grant_consent(self, resources) -> GuardianLifecycleSnapshot:
        """Record or extend explicit resource consent for the bound peer session."""
        with self._lock:
            current = self._lifecycle.snapshot()
            if current.state not in {
                GuardianLifecycleState.SESSION_BOUND,
                GuardianLifecycleState.AUTHORIZED,
            }:
                raise GuardianLifecycleError("consent requires the bound peer session")
            updated = self._lifecycle.grant_consent(resources)
            if updated.generation == current.generation:
                return updated
            return self._notify(updated)

    def revoke_consent(self, resources=None, reason: str = "consent_revoked") -> GuardianLifecycleSnapshot:
        """Revoke selected voice resources or all consent for the bound peer."""
        with self._lock:
            current = self._lifecycle.snapshot()
            if current.state is not GuardianLifecycleState.AUTHORIZED:
                raise GuardianLifecycleError("consent revocation requires an authorized peer session")
            updated = self._lifecycle.revoke_consent(resources, reason)
            if updated.generation == current.generation:
                return updated
            return self._notify(updated)

    def session_lost(self, reason: str = "logind_session_lost") -> GuardianLifecycleSnapshot:
        """Explicitly revoke authority and clear the current session binding."""
        with self._lock:
            if not isinstance(reason, str) or not reason.strip():
                raise ValueError("reason must be a non-empty string")
            self._end_bound_session(reason)
            return self._notify(self._lifecycle.snapshot())

    def _notify(self, snapshot: GuardianLifecycleSnapshot) -> GuardianLifecycleSnapshot:
        if self._on_snapshot is not None:
            try:
                self._on_snapshot(snapshot)
            except Exception:
                # Authority transitions remain committed; the snapshot publisher
                # must fail closed and retry without rolling back lifecycle state.
                pass
        return snapshot

    def _end_bound_session(self, reason: str = "logind_session_lost") -> None:
        current = self._lifecycle.snapshot()
        if current.state is GuardianLifecycleState.AUTHORIZED:
            self._lifecycle.revoke_consent(reason)
            current = self._lifecycle.snapshot()
        if current.state is GuardianLifecycleState.SESSION_BOUND:
            self._lifecycle.end_session()
