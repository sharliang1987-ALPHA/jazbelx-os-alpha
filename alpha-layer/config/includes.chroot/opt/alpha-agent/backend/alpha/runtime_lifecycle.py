"""Atomic lifecycle primitives for ALPHA Tool Runtime.

This module is an incremental foundation. It does not replace ToolRuntime yet.
It prevents new invocations after drain/disable/revoke while preserving a
control path for already-active invocations.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
import threading
from typing import Any


class LifecycleError(RuntimeError):
    pass


class InvocationUnavailable(LifecycleError):
    pass


class InvocationNotFound(LifecycleError):
    pass


class CapabilityLifecycle(str, Enum):
    REGISTERED = "registered"
    READY = "ready"
    DRAINING = "draining"
    STOPPED = "stopped"
    DISABLED = "disabled"
    REVOKED = "revoked"
    CRASHED = "crashed"


class InvocationLifecycle(str, Enum):
    ACTIVE = "active"
    CANCEL_REQUESTED = "cancel_requested"
    CONTROL_PENDING = "control_pending"
    FINISHED = "finished"
    EFFECT_COMMITTED = "effect_committed"
    NOT_COMMITTED = "not_committed"
    EFFECT_UNKNOWN = "effect_unknown"


@dataclass(frozen=True)
class InvocationLease:
    invocation_id: str
    capability_id: str
    capability_version: str
    worker_id: str
    generation: int


@dataclass
class _Capability:
    state: CapabilityLifecycle = CapabilityLifecycle.REGISTERED
    generation: int = 0
    active: dict[str, InvocationLease] = field(default_factory=dict)


@dataclass
class _Invocation:
    lease: InvocationLease
    state: InvocationLifecycle = InvocationLifecycle.ACTIVE
    control_claimed: bool = False
    execution_returned: bool = False


class RuntimeLifecycle:
    """Thread-safe lifecycle/fencing registry for one runtime process.

    Durable persistence and cross-process fencing are intentionally deferred
    to the invocation-ledger stage. This class must not be treated as durable.
    """

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._capabilities: dict[tuple[str, str], _Capability] = {}
        self._invocations: dict[str, _Invocation] = {}

    def register(self, capability_id: str, version: str) -> None:
        key = (capability_id, version)
        with self._lock:
            if key in self._capabilities:
                raise LifecycleError("Capability version already registered.")
            self._capabilities[key] = _Capability()

    def mark_ready(self, capability_id: str, version: str) -> None:
        with self._lock:
            cap = self._capability(capability_id, version)
            if cap.state in {CapabilityLifecycle.DISABLED, CapabilityLifecycle.REVOKED,
                             CapabilityLifecycle.DRAINING}:
                raise InvocationUnavailable("Capability cannot become ready from this state.")
            cap.state = CapabilityLifecycle.READY

    def acquire(self, capability_id: str, version: str, invocation_id: str,
                worker_id: str) -> InvocationLease:
        if not invocation_id or not worker_id:
            raise ValueError("invocation_id and worker_id are required.")
        with self._lock:
            cap = self._capability(capability_id, version)
            if cap.state != CapabilityLifecycle.READY:
                raise InvocationUnavailable("Capability is not accepting new invocations.")
            if invocation_id in self._invocations:
                raise LifecycleError("Invocation ID already exists.")
            lease = InvocationLease(invocation_id, capability_id, version,
                                    worker_id, cap.generation)
            cap.active[invocation_id] = lease
            self._invocations[invocation_id] = _Invocation(lease)
            return lease

    def mark_execution_returned(self, invocation_id: str) -> None:
        """Record that adapter.execute returned or raised; no more adapter work is in flight."""
        with self._lock:
            item = self._invocation(invocation_id)
            item.execution_returned = True

    def execution_is_returned(self, invocation_id: str) -> bool:
        with self._lock:
            return self._invocation(invocation_id).execution_returned

    def request_cancel(self, invocation_id: str) -> InvocationLease:
        with self._lock:
            item = self._invocation(invocation_id)
            if item.state in {InvocationLifecycle.FINISHED, InvocationLifecycle.EFFECT_COMMITTED,
                              InvocationLifecycle.NOT_COMMITTED, InvocationLifecycle.EFFECT_UNKNOWN}:
                return item.lease
            if item.state == InvocationLifecycle.ACTIVE:
                item.state = InvocationLifecycle.CANCEL_REQUESTED
            return item.lease

    def claim_control(self, invocation_id: str) -> InvocationLease:
        """Return the existing lease for cancel/reconcile even after revoke/disable."""
        with self._lock:
            item = self._invocation(invocation_id)
            if item.state in {InvocationLifecycle.FINISHED, InvocationLifecycle.EFFECT_COMMITTED,
                              InvocationLifecycle.NOT_COMMITTED, InvocationLifecycle.EFFECT_UNKNOWN}:
                raise LifecycleError("Invocation is already terminal.")
            if item.control_claimed:
                raise LifecycleError("Invocation control is already claimed.")
            item.control_claimed = True
            item.state = InvocationLifecycle.CONTROL_PENDING
            return item.lease

    def release_control(self, invocation_id: str, *, effect_unknown: bool = False) -> None:
        with self._lock:
            item = self._invocation(invocation_id)
            item.control_claimed = False
            if effect_unknown:
                item.state = InvocationLifecycle.EFFECT_UNKNOWN
            elif item.state == InvocationLifecycle.CONTROL_PENDING:
                item.state = InvocationLifecycle.CANCEL_REQUESTED

    def finish(self, lease: InvocationLease) -> None:
        with self._lock:
            item = self._invocation(lease.invocation_id)
            self._assert_current_lease(item, lease)
            if item.state != InvocationLifecycle.ACTIVE or item.control_claimed:
                raise LifecycleError("Invocation is no longer eligible for normal completion.")
            cap = self._capability(lease.capability_id, lease.capability_version)
            if cap.generation != lease.generation:
                raise LifecycleError("Stale fencing generation cannot complete an invocation.")
            if cap.state in {CapabilityLifecycle.DISABLED, CapabilityLifecycle.REVOKED, CapabilityLifecycle.CRASHED}:
                raise LifecycleError("Capability state prevents late invocation completion.")
            item.state = InvocationLifecycle.FINISHED
            self._remove_active(cap, lease.invocation_id)

    def finish_reconciled(self, lease: InvocationLease, *, effect_committed: bool | None) -> None:
        """Close a revoked/disabled invocation only after control-path reconciliation."""
        with self._lock:
            item = self._invocation(lease.invocation_id)
            self._assert_current_lease(item, lease)
            if not item.control_claimed:
                raise LifecycleError("Reconciliation control must be claimed before closure.")
            if not item.execution_returned:
                raise LifecycleError("Cannot finalize reconciliation while adapter execution is active.")
            cap = self._capability(lease.capability_id, lease.capability_version)
            if effect_committed is True:
                item.state = InvocationLifecycle.EFFECT_COMMITTED
            elif effect_committed is False:
                item.state = InvocationLifecycle.NOT_COMMITTED
            else:
                item.state = InvocationLifecycle.EFFECT_UNKNOWN
            item.control_claimed = False
            self._remove_active(cap, lease.invocation_id)

    @staticmethod
    def _remove_active(cap: _Capability, invocation_id: str) -> None:
        cap.active.pop(invocation_id, None)
        if cap.state == CapabilityLifecycle.DRAINING and not cap.active:
            cap.state = CapabilityLifecycle.STOPPED

    def mark_effect_unknown(self, lease: InvocationLease) -> None:
        with self._lock:
            item = self._invocation(lease.invocation_id)
            self._assert_current_lease(item, lease)
            item.state = InvocationLifecycle.EFFECT_UNKNOWN

    def drain(self, capability_id: str, version: str) -> int:
        with self._lock:
            cap = self._capability(capability_id, version)
            if cap.state in {CapabilityLifecycle.REVOKED, CapabilityLifecycle.DISABLED}:
                return len(cap.active)
            cap.state = CapabilityLifecycle.DRAINING
            if not cap.active:
                cap.state = CapabilityLifecycle.STOPPED
            return len(cap.active)

    def disable(self, capability_id: str, version: str) -> int:
        with self._lock:
            cap = self._capability(capability_id, version)
            cap.state = CapabilityLifecycle.DISABLED
            cap.generation += 1
            return len(cap.active)

    def revoke(self, capability_id: str, version: str) -> int:
        with self._lock:
            cap = self._capability(capability_id, version)
            cap.state = CapabilityLifecycle.REVOKED
            cap.generation += 1
            return len(cap.active)

    def snapshot(self, capability_id: str, version: str) -> dict[str, Any]:
        with self._lock:
            cap = self._capability(capability_id, version)
            return {"state": cap.state, "generation": cap.generation,
                    "active_invocations": tuple(cap.active.keys())}

    def invocation_state(self, invocation_id: str) -> InvocationLifecycle:
        with self._lock:
            return self._invocation(invocation_id).state

    def _capability(self, capability_id: str, version: str) -> _Capability:
        try:
            return self._capabilities[(capability_id, version)]
        except KeyError as exc:
            raise InvocationUnavailable("Capability version is not registered.") from exc

    def _invocation(self, invocation_id: str) -> _Invocation:
        try:
            return self._invocations[invocation_id]
        except KeyError as exc:
            raise InvocationNotFound("Invocation is not registered.") from exc

    @staticmethod
    def _assert_current_lease(item: _Invocation, lease: InvocationLease) -> None:
        if item.lease != lease:
            raise LifecycleError("Invocation lease or fencing generation is stale.")
