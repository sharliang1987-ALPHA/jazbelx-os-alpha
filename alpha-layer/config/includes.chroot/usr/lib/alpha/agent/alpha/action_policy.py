"""Risk-based authorization policy for extensible ALPHA capabilities.

This module evaluates a proposed action. It never executes tools, creates grants,
or treats capability discovery as permission.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import re


class Risk(str, Enum):
    ROUTINE = "routine"
    SENSITIVE = "sensitive"
    HIGH_IMPACT = "high_impact"
    DENIED = "denied"


class Decision(str, Enum):
    ALLOW_WITHIN_GRANT = "allow_within_grant"
    PERMISSION_REQUIRED = "permission_required"
    EXPLICIT_CONFIRMATION_REQUIRED = "explicit_confirmation_required"
    DENY = "deny"


@dataclass(frozen=True)
class ActionRequest:
    capability_id: str
    operation: str
    resource: str
    reversible: bool = True
    affects_third_parties: bool = False
    exposes_sensitive_data: bool = False
    changes_security_boundary: bool = False


@dataclass(frozen=True)
class Grant:
    principal_id: str
    capability_id: str
    operations: tuple[str, ...]
    resource_prefix: str
    expires_at: int
    revoked: bool = False


@dataclass(frozen=True)
class Evaluation:
    risk: Risk
    decision: Decision
    reason: str


_ID = re.compile(r"^[a-z][a-z0-9_.-]{0,79}$")


def _valid_text(value: str, maximum: int = 512) -> bool:
    return isinstance(value, str) and 0 < len(value) <= maximum and "\x00" not in value


def evaluate_action(
    request: ActionRequest,
    *,
    principal_id: str,
    grant: Grant | None,
    now: int,
    exact_confirmation: bool = False,
) -> Evaluation:
    """Classify and authorize an action against a narrow, current grant.

    Routine actions are allowed only when an unexpired grant covers the exact
    capability, operation, and resource prefix. Sensitive actions always need
    an additional permission. High-impact actions require fresh exact approval.
    """
    if (
        not isinstance(request, ActionRequest)
        or not _valid_text(principal_id, 128)
        or not _valid_text(request.capability_id, 80)
        or not _ID.fullmatch(request.capability_id)
        or not _valid_text(request.operation, 40)
        or not _valid_text(request.resource)
        or isinstance(now, bool)
        or not isinstance(now, int)
        or now < 0
    ):
        return Evaluation(Risk.DENIED, Decision.DENY, "Malformed action request.")

    operation = request.operation.lower()
    resource = request.resource
    if operation in {"shell", "exec", "sudo", "root", "credential_export", "security_bypass"}:
        return Evaluation(Risk.DENIED, Decision.DENY, "This operation is not an ALPHA capability.")

    if request.changes_security_boundary:
        risk = Risk.DENIED
        return Evaluation(risk, Decision.DENY, "Security-boundary changes are outside this capability policy.")

    high_impact = (
        not request.reversible
        or request.affects_third_parties
        or operation in {"delete", "publish", "send_external", "purchase", "payment", "disclose"}
    )
    sensitive = request.exposes_sensitive_data or operation in {
        "install", "system_config", "permission_change", "private_data_read",
        "device_control", "network_access",
    }

    if high_impact:
        if exact_confirmation:
            return Evaluation(
                Risk.HIGH_IMPACT, Decision.PERMISSION_REQUIRED,
                "Exact confirmation is present; a separate scoped permission and execution check are still required.",
            )
        return Evaluation(
            Risk.HIGH_IMPACT, Decision.EXPLICIT_CONFIRMATION_REQUIRED,
            "This action needs fresh confirmation bound to its exact target and content.",
        )

    if sensitive:
        return Evaluation(
            Risk.SENSITIVE, Decision.PERMISSION_REQUIRED,
            "A separate, scoped permission is required for this sensitive operation.",
        )

    valid_grant = (
        grant is not None
        and not grant.revoked
        and grant.principal_id == principal_id
        and grant.capability_id == request.capability_id
        and operation in grant.operations
        and isinstance(grant.expires_at, int)
        and not isinstance(grant.expires_at, bool)
        and grant.expires_at > now
        and _valid_text(grant.resource_prefix)
        and (resource == grant.resource_prefix
             or resource.startswith(grant.resource_prefix.rstrip("/") + "/"))
    )
    if not valid_grant:
        return Evaluation(
            Risk.ROUTINE, Decision.PERMISSION_REQUIRED,
            "No active grant covers this principal, capability, operation, and resource.",
        )
    return Evaluation(
        Risk.ROUTINE, Decision.ALLOW_WITHIN_GRANT,
        "Routine action is within the active, scoped grant.",
    )
