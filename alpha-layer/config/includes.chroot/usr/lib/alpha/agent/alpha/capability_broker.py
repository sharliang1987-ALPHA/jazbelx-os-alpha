"""Narrow bridge from approved file capabilities to the workspace Permission Broker.

This adapter supports only read/write/delete in the broker's configured workspace.
It does not execute tools or authorize other effect categories.
"""
from __future__ import annotations

from dataclasses import dataclass

from .capability_registry import CapabilityManifest, CapabilityState
from .permissions import Action, Authorization, Operation, PermissionBroker


class CapabilityAuthorizationError(PermissionError):
    pass


@dataclass(frozen=True)
class CapabilityAuthorization:
    capability_id: str
    operation: str
    action: Action
    authorization: Authorization


def authorize_registered_capability(
    broker: PermissionBroker,
    manifest: object,
    *,
    owner_id: str,
    operation: str,
    path: str,
    content_sha256: str | None = None,
) -> CapabilityAuthorization:
    """Authorize one workspace file operation using an AVAILABLE manifest.

    The manifest is metadata, not a grant. The Permission Broker still checks
    the exact owner, path, operation, content digest, approval and ticket state.
    """
    if not isinstance(manifest, CapabilityManifest):
        raise CapabilityAuthorizationError("A validated capability manifest is required.")
    capability_id = manifest.capability_id
    if manifest.state is not CapabilityState.AVAILABLE:
        raise CapabilityAuthorizationError("Capability is not registered as available.")
    effects = manifest.effects
    if operation not in {"read", "write", "delete"}:
        raise CapabilityAuthorizationError("This broker adapter supports file read/write/delete only.")
    required_effect = operation
    if not isinstance(effects, (tuple, list, set)) or required_effect not in effects:
        raise CapabilityAuthorizationError("Capability manifest does not declare this effect.")

    try:
        broker.resolve_workspace_path(path)
    except (ValueError, PermissionError) as exc:
        raise CapabilityAuthorizationError("Requested resource is outside the broker workspace.") from exc

    if operation == "read":
        broker_operation = Operation.READ
    elif operation == "write":
        broker_operation = Operation.WRITE
    else:
        broker_operation = Operation.DELETE

    action = Action(
        owner_id=owner_id,
        operation=broker_operation,
        path=path,
        content_sha256=content_sha256,
        capability_id=capability_id,
    )
    authorization = broker.authorize(action)
    return CapabilityAuthorization(
        capability_id=capability_id,
        operation=operation,
        action=action,
        authorization=authorization,
    )
