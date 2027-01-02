"""Pure lifecycle state machine for the future ALPHA Guardian authority service.

This module models service/session/consent lifecycle only. It does not inspect
logind, authenticate IPC peers, grant OS permissions, or enforce PipeWire policy.
Those operations must be supplied by a separately trusted service adapter.
"""
from __future__ import annotations

import threading
from dataclasses import dataclass
from enum import Enum
from typing import Iterable


class GuardianLifecycleError(RuntimeError):
    """Raised when a lifecycle event is invalid for the current state."""


class GuardianLifecycleState(str, Enum):
    STOPPED = "stopped"
    STARTING = "starting"
    READY = "ready"
    SESSION_BOUND = "session_bound"
    AUTHORIZED = "authorized"
    DEGRADED = "degraded"
    STOPPING = "stopping"
    FAILED = "failed"


@dataclass(frozen=True)
class GuardianLifecycleSnapshot:
    state: GuardianLifecycleState
    session_id: str | None
    consent_resources: tuple[str, ...]
    generation: int
    reason: str


class GuardianAuthorityLifecycle:
    """Thread-safe, fail-closed lifecycle model with monotonic generations."""

    RESOURCES = frozenset({"microphone", "speaker", "renderer"})

    def __init__(
        self, initial_generation: int = 0, generation_limit: int = 2**63 - 1
    ) -> None:
        if type(initial_generation) is not int or initial_generation < 0 or initial_generation > (2**63 - 1):
            raise ValueError("initial_generation must be a non-negative int64")
        if (type(generation_limit) is not int or generation_limit < initial_generation
                or generation_limit > (2**63 - 1)):
            raise ValueError("generation_limit must be an int64 at or above initial_generation")
        self._lock = threading.RLock()
        self._state = GuardianLifecycleState.STOPPED
        self._session_id: str | None = None
        self._consent_resources: frozenset[str] = frozenset()
        # A durable epoch floor may be injected by the Guardian daemon at boot.
        # The lifecycle itself never persists authority or session consent.
        self._generation = initial_generation
        self._generation_limit = generation_limit
        self._reason = "not_started"

    @classmethod
    def from_persistent_generation_state(
        cls, state_path: str
    ) -> "GuardianAuthorityLifecycle":
        """Create a clean lifecycle with a durable, disjoint boot generation epoch.

        The caller must provide a pre-provisioned private state directory owned
        by the Guardian service account. A reservation is consumed per process
        start; failed starts may leave gaps, which are safe.
        """
        from guardian_snapshot_sequence_store import FileGuardianSequenceProvider

        epoch = FileGuardianSequenceProvider(state_path)()
        floor = epoch * (2**32)
        if floor > (2**63 - 1) - (2**32):
            raise GuardianLifecycleError("lifecycle generation epoch space exhausted")
        return cls(
            initial_generation=floor,
            generation_limit=floor + (2**32) - 1,
        )

    def snapshot(self) -> GuardianLifecycleSnapshot:
        with self._lock:
            return GuardianLifecycleSnapshot(
                state=self._state,
                session_id=self._session_id,
                consent_resources=tuple(sorted(self._consent_resources)),
                generation=self._generation,
                reason=self._reason,
            )

    def _move(
        self,
        state: GuardianLifecycleState,
        reason: str,
        *,
        session_id: str | None = None,
        consent_resources: Iterable[str] = (),
    ) -> GuardianLifecycleSnapshot:
        if self._generation >= self._generation_limit:
            raise GuardianLifecycleError("lifecycle generation epoch exhausted")
        self._state = state
        self._reason = reason
        self._session_id = session_id
        self._consent_resources = frozenset(consent_resources)
        self._generation += 1
        return self.snapshot()

    def start(self) -> GuardianLifecycleSnapshot:
        with self._lock:
            if self._state not in {GuardianLifecycleState.STOPPED, GuardianLifecycleState.FAILED}:
                raise GuardianLifecycleError("start requires stopped or failed state")
            return self._move(GuardianLifecycleState.STARTING, "service_starting")

    def mark_ready(self) -> GuardianLifecycleSnapshot:
        with self._lock:
            if self._state is not GuardianLifecycleState.STARTING:
                raise GuardianLifecycleError("ready requires starting state")
            return self._move(GuardianLifecycleState.READY, "service_ready")

    def bind_session(self, session_id: str) -> GuardianLifecycleSnapshot:
        with self._lock:
            if self._state is not GuardianLifecycleState.READY:
                raise GuardianLifecycleError("session binding requires ready state")
            if not isinstance(session_id, str) or not session_id.strip() or session_id != session_id.strip():
                raise GuardianLifecycleError("a canonical non-empty session id is required")
            return self._move(
                GuardianLifecycleState.SESSION_BOUND,
                "session_bound",
                session_id=session_id,
            )

    def grant_consent(self, resources: Iterable[str]) -> GuardianLifecycleSnapshot:
        """Explicitly grant or extend resource consent for the bound session.

        Additional consent is additive while already authorized. Revocation
        remains a separate all-resources operation and advances the generation.
        """
        with self._lock:
            if self._state not in {
                GuardianLifecycleState.SESSION_BOUND,
                GuardianLifecycleState.AUTHORIZED,
            }:
                raise GuardianLifecycleError("consent requires a bound session")
            if isinstance(resources, (str, bytes)):
                raise GuardianLifecycleError("resources must be an iterable of resource names")
            try:
                selected = frozenset(resources)
            except TypeError as exc:
                raise GuardianLifecycleError("invalid consent resource collection") from exc
            if not selected or not selected.issubset(self.RESOURCES):
                raise GuardianLifecycleError("consent must name supported resources")
            if any(not isinstance(item, str) for item in selected):
                raise GuardianLifecycleError("consent resource names must be strings")
            combined = self._consent_resources | selected
            if combined == self._consent_resources:
                return self.snapshot()
            return self._move(
                GuardianLifecycleState.AUTHORIZED,
                "explicit_consent_recorded_in_model",
                session_id=self._session_id,
                consent_resources=combined,
            )

    def revoke_consent(
        self, reason: str = "consent_revoked",
        resources: Iterable[str] | None = None,
    ) -> GuardianLifecycleSnapshot:
        """Revoke selected voice resources, or all consent when resources is None.

        Microphone and speaker grants are independently revocable. The shared
        renderer grant is retained while either voice direction remains and
        removed automatically when the final direction is revoked.
        """
        with self._lock:
            if self._state is not GuardianLifecycleState.AUTHORIZED:
                raise GuardianLifecycleError("consent revocation requires authorized state")
            if not isinstance(reason, str) or not reason.strip():
                raise GuardianLifecycleError("revocation reason is required")
            if resources is None:
                remaining = frozenset()
            else:
                if isinstance(resources, (str, bytes)):
                    raise GuardianLifecycleError("resources must be an iterable of voice resource names")
                try:
                    selected = frozenset(resources)
                except TypeError as exc:
                    raise GuardianLifecycleError("invalid revocation resource collection") from exc
                if (not selected or not selected.issubset({"microphone", "speaker"})
                        or any(not isinstance(item, str) for item in selected)):
                    raise GuardianLifecycleError("revocation must name microphone and/or speaker")
                remaining = self._consent_resources - selected
                if remaining.intersection({"microphone", "speaker"}):
                    remaining = remaining | {"renderer"}
                else:
                    remaining = frozenset()
            if remaining == self._consent_resources:
                return self.snapshot()
            state = GuardianLifecycleState.AUTHORIZED if remaining else GuardianLifecycleState.SESSION_BOUND
            return self._move(
                state, reason, session_id=self._session_id,
                consent_resources=remaining,
            )

    def end_session(self) -> GuardianLifecycleSnapshot:
        with self._lock:
            if self._state not in {GuardianLifecycleState.SESSION_BOUND, GuardianLifecycleState.AUTHORIZED}:
                raise GuardianLifecycleError("session end requires a bound session")
            return self._move(GuardianLifecycleState.READY, "session_ended")

    def health_lost(self, reason: str = "service_health_lost") -> GuardianLifecycleSnapshot:
        with self._lock:
            if self._state not in {
                GuardianLifecycleState.STARTING,
                GuardianLifecycleState.READY,
                GuardianLifecycleState.SESSION_BOUND,
                GuardianLifecycleState.AUTHORIZED,
            }:
                raise GuardianLifecycleError("health loss is invalid in the current state")
            if not isinstance(reason, str) or not reason.strip():
                raise GuardianLifecycleError("health loss reason is required")
            return self._move(GuardianLifecycleState.DEGRADED, reason)

    def recover(self) -> GuardianLifecycleSnapshot:
        with self._lock:
            if self._state is not GuardianLifecycleState.DEGRADED:
                raise GuardianLifecycleError("recovery requires degraded state")
            return self._move(GuardianLifecycleState.STARTING, "recovery_starting")

    def stop(self) -> GuardianLifecycleSnapshot:
        with self._lock:
            if self._state in {GuardianLifecycleState.STOPPED, GuardianLifecycleState.STOPPING}:
                raise GuardianLifecycleError("stop requires a running or failed service")
            return self._move(GuardianLifecycleState.STOPPING, "service_stopping")

    def mark_stopped(self) -> GuardianLifecycleSnapshot:
        with self._lock:
            if self._state is not GuardianLifecycleState.STOPPING:
                raise GuardianLifecycleError("stopped requires stopping state")
            return self._move(GuardianLifecycleState.STOPPED, "service_stopped")

    def crashed(self, reason: str = "service_crashed") -> GuardianLifecycleSnapshot:
        with self._lock:
            if self._state in {GuardianLifecycleState.STOPPED, GuardianLifecycleState.FAILED}:
                raise GuardianLifecycleError("crash requires a live service state")
            if not isinstance(reason, str) or not reason.strip():
                raise GuardianLifecycleError("crash reason is required")
            return self._move(GuardianLifecycleState.FAILED, reason)
