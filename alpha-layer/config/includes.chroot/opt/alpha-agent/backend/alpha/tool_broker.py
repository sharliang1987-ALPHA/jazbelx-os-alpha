"""Fail-closed Tool Broker and in-process runtime contracts for ALPHA AGENT.

This first implementation deliberately supports trusted, built-in adapters only.
It does not load Python plugins, execute client-supplied commands, or replace the
existing TaskQueue/WorkflowStore leases. Authorization, approval and execution
grant verification are mandatory injected gates; absent gates deny invocation.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import json
import re
import threading
from typing import Any, Callable, Mapping, Protocol

from .runtime_lifecycle import RuntimeLifecycle, InvocationLease, LifecycleError, InvocationLifecycle


_CAPABILITY_ID = re.compile(r"^[a-z][a-z0-9_.-]{1,99}$")
_VERSION = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+$")


class BrokerError(RuntimeError):
    """Base class for safe, user-facing broker failures."""


class CapabilityNotFound(BrokerError):
    pass


class CapabilityDisabled(BrokerError):
    pass


class AuthorizationDenied(BrokerError):
    pass


class ApprovalRequired(BrokerError):
    pass


class GrantRejected(BrokerError):
    pass


class AdapterUnavailable(BrokerError):
    pass


class OutputRejected(BrokerError):
    pass


class RuntimeState(str, Enum):
    REGISTERED = "registered"
    READY = "ready"
    DRAINING = "draining"
    STOPPED = "stopped"
    DISABLED = "disabled"
    REVOKED = "revoked"
    CRASHED = "crashed"


class ApprovalPolicy(str, Enum):
    NONE = "none"
    OWNER_CONFIRMATION = "owner_confirmation"
    STEP_CONFIRMATION = "step_confirmation"
    ELEVATED_CONFIRMATION = "elevated_confirmation"


class ReconcileStatus(str, Enum):
    NOT_STARTED = "not_started"
    COMMITTED = "committed"
    NOT_COMMITTED = "not_committed"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class ToolManifest:
    capability_id: str
    version: str
    artifact_sha256: str
    risk: str
    approval_policy: ApprovalPolicy
    input_limit_bytes: int = 65536
    output_limit_bytes: int = 65536
    trusted_builtin: bool = True

    def __post_init__(self) -> None:
        if not _CAPABILITY_ID.fullmatch(self.capability_id):
            raise ValueError("Invalid capability identifier.")
        if not _VERSION.fullmatch(self.version):
            raise ValueError("Capability version must be semantic MAJOR.MINOR.PATCH.")
        if not re.fullmatch(r"[a-f0-9]{64}", self.artifact_sha256):
            raise ValueError("A pinned SHA-256 artifact digest is required.")
        if self.risk not in {"R0", "R1", "R2", "R3", "R4"}:
            raise ValueError("Unknown capability risk class.")
        if not 1 <= self.input_limit_bytes <= 262144:
            raise ValueError("Input limit must be between 1 and 262144 bytes.")
        if not 1 <= self.output_limit_bytes <= 1048576:
            raise ValueError("Output limit must be between 1 and 1048576 bytes.")
        if self.trusted_builtin is not True:
            raise ValueError("External plugins are not enabled in this runtime.")


@dataclass(frozen=True)
class ToolInvocationRequest:
    invocation_id: str
    owner_id: str
    capability_id: str
    capability_version: str
    payload: dict[str, Any]
    idempotency_key: str

    def __post_init__(self) -> None:
        for field_name in ("invocation_id", "owner_id", "idempotency_key"):
            value = getattr(self, field_name)
            if not isinstance(value, str) or not value.strip() or len(value) > 128:
                raise ValueError(f"Invalid {field_name}.")
        if not isinstance(self.payload, dict):
            raise ValueError("Invocation payload must be a JSON object.")


@dataclass(frozen=True)
class AdapterExecution:
    result: dict[str, Any]
    effect_committed: bool = False
    external_operation_id: str | None = None


@dataclass(frozen=True)
class InvocationResult:
    invocation_id: str
    capability_id: str
    status: str
    result: dict[str, Any] | None
    reconciliation: ReconcileStatus
    detail: str


class ToolAdapter(Protocol):
    """Adapter contract. Implementations must not trust caller-provided executables."""

    def validate_input(self, payload: Mapping[str, Any]) -> None: ...
    def execute(self, payload: Mapping[str, Any], context: "AdapterContext") -> AdapterExecution: ...
    def validate_output(self, result: Mapping[str, Any]) -> None: ...
    def cancel(self, invocation_id: str) -> bool: ...
    def reconcile(self, invocation_id: str) -> ReconcileStatus: ...
    def health(self) -> bool: ...


@dataclass(frozen=True)
class AdapterContext:
    invocation_id: str
    owner_id: str
    capability_id: str
    capability_version: str
    idempotency_key: str


@dataclass
class _RuntimeEntry:
    manifest: ToolManifest
    adapter: ToolAdapter
    state: RuntimeState = RuntimeState.REGISTERED


class ToolRuntime:
    """Lifecycle registry for trusted built-in adapters; no dynamic code loading."""

    def __init__(self) -> None:
        self._entries: dict[tuple[str, str], _RuntimeEntry] = {}
        self._lock = threading.RLock()
        self.lifecycle = RuntimeLifecycle()

    def register_builtin(self, manifest: ToolManifest, adapter: ToolAdapter) -> None:
        if not manifest.trusted_builtin:
            raise ValueError("Only trusted built-in adapters may be registered.")
        key = (manifest.capability_id, manifest.version)
        with self._lock:
            if key in self._entries:
                raise ValueError("Capability version is already registered.")
            self._entries[key] = _RuntimeEntry(manifest=manifest, adapter=adapter)
            self.lifecycle.register(manifest.capability_id, manifest.version)

    def start(self, capability_id: str, version: str) -> None:
        with self._lock:
            entry = self._entry(capability_id, version)
            if entry.state in {RuntimeState.DISABLED, RuntimeState.REVOKED, RuntimeState.DRAINING}:
                raise AdapterUnavailable("Adapter cannot be started in its current state.")
            if not entry.adapter.health():
                entry.state = RuntimeState.CRASHED
                raise AdapterUnavailable("Adapter health check failed.")
            entry.state = RuntimeState.READY
            self.lifecycle.mark_ready(capability_id, version)

    def drain(self, capability_id: str, version: str) -> None:
        with self._lock:
            entry = self._entry(capability_id, version)
            if entry.state == RuntimeState.READY:
                entry.state = RuntimeState.DRAINING
                self.lifecycle.drain(capability_id, version)

    def stop(self, capability_id: str, version: str) -> None:
        with self._lock:
            entry = self._entry(capability_id, version)
            if entry.state == RuntimeState.REVOKED:
                return
            entry.state = RuntimeState.STOPPED
            self.lifecycle.drain(capability_id, version)

    def disable(self, capability_id: str, version: str) -> None:
        with self._lock:
            self._entry(capability_id, version).state = RuntimeState.DISABLED
            self.lifecycle.disable(capability_id, version)

    def revoke(self, capability_id: str, version: str) -> None:
        with self._lock:
            self._entry(capability_id, version).state = RuntimeState.REVOKED
            self.lifecycle.revoke(capability_id, version)

    def resolve_for_invoke(self, capability_id: str, version: str) -> tuple[ToolManifest, ToolAdapter]:
        with self._lock:
            entry = self._entry(capability_id, version)
            if entry.state != RuntimeState.READY:
                raise AdapterUnavailable(f"Adapter is not ready for invocation ({entry.state.value}).")
            return entry.manifest, entry.adapter

    def resolve_for_control(self, capability_id: str, version: str) -> tuple[ToolManifest, ToolAdapter]:
        with self._lock:
            entry = self._entry(capability_id, version)
            if entry.state in {RuntimeState.REGISTERED, RuntimeState.CRASHED}:
                raise AdapterUnavailable(f"Adapter cannot service control ({entry.state.value}).")
            return entry.manifest, entry.adapter

    def resolve(self, capability_id: str, version: str) -> tuple[ToolManifest, ToolAdapter]:
        return self.resolve_for_invoke(capability_id, version)

    def acquire_invocation(self, request: ToolInvocationRequest, worker_id: str) -> InvocationLease:
        return self.lifecycle.acquire(request.capability_id, request.capability_version, request.invocation_id, worker_id)

    def _entry(self, capability_id: str, version: str) -> _RuntimeEntry:
        try:
            return self._entries[(capability_id, version)]
        except KeyError as exc:
            raise CapabilityNotFound("Capability version is not registered.") from exc


Gate = Callable[[ToolInvocationRequest, ToolManifest], bool]


class ToolBroker:
    """Single invocation path with mandatory authorization, approval and grant gates."""

    def __init__(
        self,
        runtime: ToolRuntime,
        *,
        authorize: Gate | None = None,
        approve: Gate | None = None,
        verify_grant: Gate | None = None,
        worker_id: str = "tool-broker",
    ) -> None:
        self.runtime = runtime
        self._authorize = authorize
        self._approve = approve
        self._verify_grant = verify_grant
        self.worker_id = worker_id

    @staticmethod
    def _json_size(value: Mapping[str, Any]) -> int:
        try:
            encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
        except (TypeError, ValueError) as exc:
            raise ValueError("Payload must contain finite JSON-compatible values.") from exc
        return len(encoded.encode("utf-8"))

    def invoke(self, request: ToolInvocationRequest) -> InvocationResult:
        manifest, adapter = self.runtime.resolve(
            request.capability_id, request.capability_version
        )
        if self._json_size(request.payload) > manifest.input_limit_bytes:
            raise ValueError("Capability input exceeds its manifest limit.")
        adapter.validate_input(request.payload)

        if self._authorize is None or not self._authorize(request, manifest):
            raise AuthorizationDenied("Invocation was denied by the authorization gate.")
        if manifest.approval_policy != ApprovalPolicy.NONE:
            if self._approve is None or not self._approve(request, manifest):
                raise ApprovalRequired("A matching approval is required.")
        if self._verify_grant is None or not self._verify_grant(request, manifest):
            raise GrantRejected("A valid, invocation-bound execution grant is required.")

        context = AdapterContext(
            invocation_id=request.invocation_id,
            owner_id=request.owner_id,
            capability_id=manifest.capability_id,
            capability_version=manifest.version,
            idempotency_key=request.idempotency_key,
        )
        lease = self.runtime.acquire_invocation(request, self.worker_id)
        try:
            execution = adapter.execute(request.payload, context)
            self.runtime.lifecycle.mark_execution_returned(request.invocation_id)
            adapter.validate_output(execution.result)
            if self._json_size(execution.result) > manifest.output_limit_bytes:
                raise OutputRejected("Adapter output exceeds its manifest limit.")
        except Exception as exc:
            self.runtime.lifecycle.mark_execution_returned(request.invocation_id)
            try:
                state = adapter.reconcile(request.invocation_id)
            except Exception:
                state = ReconcileStatus.UNKNOWN
            try:
                self.runtime.lifecycle.claim_control(request.invocation_id)
            except LifecycleError:
                return InvocationResult(
                    request.invocation_id, manifest.capability_id,
                    "cancellation_pending", None, ReconcileStatus.UNKNOWN,
                    "Cancellation owns reconciliation; execution has returned but control is still claimed.",
                )
            committed = True if state == ReconcileStatus.COMMITTED else (
                False if state in {ReconcileStatus.NOT_STARTED, ReconcileStatus.NOT_COMMITTED} else None
            )
            self.runtime.lifecycle.finish_reconciled(lease, effect_committed=committed)
            if isinstance(exc, OutputRejected):
                return InvocationResult(
                    request.invocation_id, manifest.capability_id,
                    "output_rejected_reconciled", None, state,
                    "Output was rejected; adapter effect was reconciled.",
                )
            if isinstance(exc, ValueError):
                raise
            return InvocationResult(
                request.invocation_id, manifest.capability_id,
                "execution_uncertain", None, state,
                "Adapter failed; effect state was reconciled.",
            )

        try:
            self.runtime.lifecycle.finish(lease)
        except LifecycleError:
            # Cancellation/revocation may have won the race while execute() was running.
            current = self.runtime.lifecycle.invocation_state(request.invocation_id)
            if current == InvocationLifecycle.CANCEL_REQUESTED:
                control_lease = self.runtime.lifecycle.claim_control(request.invocation_id)
                try:
                    state = adapter.reconcile(request.invocation_id)
                except Exception:
                    state = ReconcileStatus.UNKNOWN
                committed = True if state == ReconcileStatus.COMMITTED else (
                    False if state in {ReconcileStatus.NOT_STARTED, ReconcileStatus.NOT_COMMITTED} else None
                )
                self.runtime.lifecycle.finish_reconciled(control_lease, effect_committed=committed)
                status = "effect_committed" if committed is True else (
                    "cancelled" if committed is False else "execution_uncertain"
                )
                return InvocationResult(
                    request.invocation_id, manifest.capability_id, status, None, state,
                    "Execution returned; deferred cancellation reconciliation is complete.",
                )
            if current == InvocationLifecycle.CONTROL_PENDING:
                return InvocationResult(
                    request.invocation_id, manifest.capability_id,
                    "execution_cancel_race", None, ReconcileStatus.UNKNOWN,
                    "Execution returned while cancellation control is still active; reconciliation owns final status.",
                )
            if current == InvocationLifecycle.EFFECT_COMMITTED:
                return InvocationResult(
                    request.invocation_id, manifest.capability_id, "effect_committed",
                    None, ReconcileStatus.COMMITTED, "Cancellation reconciliation confirmed the effect.",
                )
            if current == InvocationLifecycle.NOT_COMMITTED:
                return InvocationResult(
                    request.invocation_id, manifest.capability_id, "cancelled",
                    None, ReconcileStatus.NOT_COMMITTED, "Cancellation reconciliation confirmed no effect.",
                )
            if current == InvocationLifecycle.EFFECT_UNKNOWN:
                return InvocationResult(
                    request.invocation_id, manifest.capability_id, "execution_uncertain",
                    None, ReconcileStatus.UNKNOWN, "The effect remains uncertain after cancellation/revocation.",
                )
            raise
        return InvocationResult(
            request.invocation_id, manifest.capability_id, "succeeded",
            dict(execution.result),
            ReconcileStatus.COMMITTED if execution.effect_committed else ReconcileStatus.NOT_COMMITTED,
            "Invocation completed and output validated.",
        )

    def cancel(self, request: ToolInvocationRequest) -> InvocationResult:
        manifest, adapter = self.runtime.resolve_for_control(
            request.capability_id, request.capability_version
        )
        self.runtime.lifecycle.request_cancel(request.invocation_id)
        lease = self.runtime.lifecycle.claim_control(request.invocation_id)
        try:
            accepted = adapter.cancel(request.invocation_id)
            if not self.runtime.lifecycle.execution_is_returned(request.invocation_id):
                self.runtime.lifecycle.release_control(request.invocation_id)
                return InvocationResult(
                    request.invocation_id, manifest.capability_id,
                    "cancellation_pending" if accepted else "cancel_requested_not_accepted",
                    None, ReconcileStatus.UNKNOWN,
                    "Adapter execution is still active; final reconciliation is deferred until it returns.",
                )
            state = adapter.reconcile(request.invocation_id)
        except Exception:
            self.runtime.lifecycle.release_control(request.invocation_id, effect_unknown=True)
            raise
        committed = True if state == ReconcileStatus.COMMITTED else (
            False if state in {ReconcileStatus.NOT_STARTED, ReconcileStatus.NOT_COMMITTED} else None
        )
        self.runtime.lifecycle.finish_reconciled(lease, effect_committed=committed)
        if state == ReconcileStatus.COMMITTED:
            status = "effect_committed"
        elif state == ReconcileStatus.NOT_COMMITTED:
            status = "cancelled" if accepted else "cancel_not_accepted"
        else:
            status = "cancellation_uncertain"
        return InvocationResult(
            request.invocation_id, manifest.capability_id, status, None, state,
            "Cancellation request processed; reconciliation state is authoritative.",
        )
