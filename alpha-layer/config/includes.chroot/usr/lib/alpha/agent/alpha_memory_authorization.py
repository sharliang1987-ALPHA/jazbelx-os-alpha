"""Pure fail-closed authorization policy for the Alpha Memory Gateway lab."""
from dataclasses import dataclass
from typing import Optional

ALLOWED_SEARCH_ROLES = frozenset({"owner", "editor", "reader"})

@dataclass(frozen=True)
class AuthorizationDecision:
    allowed: bool
    reason: str
    canonical_project_id: Optional[str] = None


def authorize_search(*, principal_id, project_ref, project, membership, registry_available=True):
    """Authorize a search using trusted principal context and registry records.

    project and membership are server-loaded records, never caller/model payloads.
    This function deliberately authorizes search only; all mutations are denied.
    """
    if not registry_available:
        return AuthorizationDecision(False, "AUTHORIZATION_UNAVAILABLE")
    if not isinstance(principal_id, str) or not principal_id.strip():
        return AuthorizationDecision(False, "AUTHENTICATION_REQUIRED")
    if not isinstance(project_ref, str) or not project_ref.strip():
        return AuthorizationDecision(False, "ACCESS_DENIED")
    if not isinstance(project, dict) or not isinstance(membership, dict):
        return AuthorizationDecision(False, "ACCESS_DENIED")
    project_id = project.get("project_id")
    if not isinstance(project_id, str) or not project_id:
        return AuthorizationDecision(False, "ACCESS_DENIED")
    if project.get("project_ref") != project_ref or project.get("status") != "active":
        return AuthorizationDecision(False, "ACCESS_DENIED")
    if membership.get("project_id") != project_id:
        return AuthorizationDecision(False, "ACCESS_DENIED")
    if membership.get("principal_id") != principal_id:
        return AuthorizationDecision(False, "ACCESS_DENIED")
    if membership.get("status") != "active":
        return AuthorizationDecision(False, "ACCESS_DENIED")
    if membership.get("role") not in ALLOWED_SEARCH_ROLES:
        return AuthorizationDecision(False, "ACCESS_DENIED")
    return AuthorizationDecision(True, "ALLOW", project_id)


def authorize_action(*, action, principal_id=None, project_ref=None, project=None,
                     membership=None, registry_available=True):
    """Only search is exposed by this first policy slice."""
    if action != "search":
        return AuthorizationDecision(False, "ACCESS_DENIED")
    return authorize_search(principal_id=principal_id, project_ref=project_ref,
                            project=project, membership=membership,
                            registry_available=registry_available)
