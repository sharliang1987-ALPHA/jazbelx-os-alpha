"""Bind authenticated Guardian revocation events to active TTS workers."""
from __future__ import annotations
import threading
from typing import Protocol
from guardian_event_adapter import VerifiedGuardianEvent


class RevocableWorker(Protocol):
    def revoke(self) -> bool: ...


class GuardianTTSRevocationError(RuntimeError):
    pass


class GuardianTTSRevocationRegistry:
    """Session-scoped registry called only after Guardian IPC authentication.

    A session-specific event revokes only that session's worker. A global
    Guardian event revokes every registered worker. Registrations are removed
    before process termination so a concurrent new registration cannot be
    accidentally deleted by the old revocation.
    """
    def __init__(self):
        self._lock = threading.RLock()
        self._workers: dict[str, dict[int, RevocableWorker]] = {}

    def register(self, session_id: str, worker: RevocableWorker) -> None:
        if not isinstance(session_id, str) or not session_id or len(session_id) > 96:
            raise ValueError("session_id must be a non-empty bounded identifier")
        if not callable(getattr(worker, "revoke", None)):
            raise TypeError("worker must expose revoke()")
        with self._lock:
            workers = self._workers.setdefault(session_id, {})
            workers[id(worker)] = worker

    def unregister(self, session_id: str, worker: RevocableWorker | None = None) -> bool:
        with self._lock:
            existing = self._workers.get(session_id)
            if not existing:
                return False
            if worker is None:
                del self._workers[session_id]
                return True
            removed = existing.pop(id(worker), None) is worker
            if not existing:
                self._workers.pop(session_id, None)
            return removed

    @property
    def registered_sessions(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(sorted(self._workers))

    def revoke_all(self) -> tuple[str, ...]:
        """Revoke every active TTS worker after a trusted global capability loss."""
        with self._lock:
            selected = [
                (session_id, worker)
                for session_id, workers in self._workers.items()
                for worker in workers.values()
            ]
            self._workers.clear()
        failures = []
        revoked = []
        for session_id, worker in selected:
            try:
                worker.revoke()
                revoked.append(session_id)
            except Exception as exc:
                failures.append((session_id, exc))
        if failures:
            detail = ", ".join(session_id for session_id, _ in failures)
            raise GuardianTTSRevocationError("failed to revoke TTS worker(s): " + detail)
        return tuple(sorted(set(revoked)))

    def handle_verified_event(
        self, event: VerifiedGuardianEvent, affected_sessions: tuple[str, ...] = ()
    ) -> tuple[str, ...]:
        if not isinstance(event, VerifiedGuardianEvent):
            raise TypeError("event must be a verified Guardian event")
        with self._lock:
            if event.session_id is not None:
                targets = (event.session_id,)
            else:
                targets = tuple(self._workers)
            selected = [
                (sid, worker)
                for sid in targets
                for worker in self._workers.pop(sid, {}).values()
            ]
        failures = []
        revoked = []
        for session_id, worker in selected:
            try:
                worker.revoke()
                revoked.append(session_id)
            except Exception as exc:
                failures.append((session_id, exc))
        if failures:
            detail = ", ".join(session_id for session_id, _ in failures)
            raise GuardianTTSRevocationError("failed to revoke TTS worker(s): " + detail)
        return tuple(revoked)

    def __call__(self, event: VerifiedGuardianEvent, affected_sessions: tuple[str, ...]) -> None:
        self.handle_verified_event(event, affected_sessions)
