"""Trusted identity context boundary for the Alpha Memory Gateway lab.

This module defines an in-process contract. It does not validate bearer tokens,
JWT signatures, sessions, or network credentials. Only an authentication
middleware that has already completed those checks may construct
AuthenticatedPrincipal objects.
"""
from dataclasses import dataclass
import re
import time
import uuid


_ID_RE = re.compile(r"^[A-Za-z0-9._:@/-]{1,200}$")
_AUTHN_METHODS = frozenset({"bearer", "session", "local-peer"})
_SHA256_RE = re.compile(r"^[a-f0-9]{64}$")


class IdentityError(ValueError):
    pass


@dataclass(frozen=True)
class AuthenticatedPrincipal:
    """Server-side identity produced after credential verification."""
    subject: str
    issuer: str
    authn_method: str
    authenticated_at: int
    expires_at: int | None = None
    session_id: str | None = None
    session_epoch: int | None = None
    audience: str | None = None


@dataclass(frozen=True)
class TrustedAuthenticationContext:
    """Immutable request context; never deserialize from tool/model arguments."""
    principal_id: str
    issuer: str
    authn_method: str
    request_id: str
    authenticated_at: int
    expires_at: int | None
    session_id: str | None
    session_epoch: int | None
    audience: str | None


@dataclass(frozen=True)
class MemorySearchRequest:
    project_ref: str
    query: str
    limit: int


def _valid_id(value):
    return isinstance(value, str) and bool(_ID_RE.fullmatch(value))


def principal_from_verified_single_owner(owner_fingerprint, *, authenticated_at, expires_at=None):
    """Adapt the existing require_owner() SHA-256 fingerprint in single-owner mode.

    The caller must pass only the return value of the already-verified API
    dependency. A shared bearer token still represents one shared owner, not
    distinct human identities.
    """
    if not isinstance(owner_fingerprint, str) or not _SHA256_RE.fullmatch(owner_fingerprint):
        raise IdentityError("AUTHENTICATION_REQUIRED")
    return AuthenticatedPrincipal(
        subject=owner_fingerprint,
        issuer="alpha-agent-single-owner",
        authn_method="bearer",
        authenticated_at=authenticated_at,
        expires_at=expires_at,
    )


def create_trusted_context(principal, *, now=None, request_id=None):
    """Convert a middleware-created principal into a request-scoped context."""
    if not isinstance(principal, AuthenticatedPrincipal):
        raise IdentityError("AUTHENTICATION_REQUIRED")
    if not _valid_id(principal.subject) or not _valid_id(principal.issuer):
        raise IdentityError("AUTHENTICATION_REQUIRED")
    if not isinstance(principal.authn_method, str) or principal.authn_method not in _AUTHN_METHODS:
        raise IdentityError("AUTHENTICATION_REQUIRED")
    if type(principal.authenticated_at) is not int:
        raise IdentityError("AUTHENTICATION_REQUIRED")
    current = int(time.time()) if now is None else now
    if type(current) is not int or principal.authenticated_at > current + 60:
        raise IdentityError("AUTHENTICATION_REQUIRED")
    if principal.expires_at is not None:
        if type(principal.expires_at) is not int or principal.expires_at <= current:
            raise IdentityError("AUTHENTICATION_REQUIRED")
        if principal.expires_at <= principal.authenticated_at:
            raise IdentityError("AUTHENTICATION_REQUIRED")
    rid = str(uuid.uuid4()) if request_id is None else request_id
    if not _valid_id(rid):
        raise IdentityError("INVALID_REQUEST")
    if principal.authn_method == "session":
        if (not _valid_id(principal.session_id)
                or type(principal.session_epoch) is not int or principal.session_epoch < 1
                or not isinstance(principal.audience, str) or not _valid_id(principal.audience)
                or principal.expires_at is None):
            raise IdentityError("AUTHENTICATION_REQUIRED")
    elif any(value is not None for value in (principal.session_id, principal.session_epoch, principal.audience)):
        raise IdentityError("AUTHENTICATION_REQUIRED")
    return TrustedAuthenticationContext(
        principal_id=principal.subject,
        issuer=principal.issuer,
        authn_method=principal.authn_method,
        request_id=rid,
        authenticated_at=principal.authenticated_at,
        expires_at=principal.expires_at,
        session_id=principal.session_id,
        session_epoch=principal.session_epoch,
        audience=principal.audience,
    )


def validate_search_request(payload):
    """Validate the untrusted tool/request payload; identity fields are forbidden."""
    if not isinstance(payload, dict):
        raise IdentityError("INVALID_REQUEST")
    forbidden = {"principal_id", "owner_id", "user_id", "role", "membership",
                 "authn_method", "issuer", "auth_context"}
    if forbidden.intersection(payload):
        raise IdentityError("INVALID_REQUEST")
    if set(payload) != {"project_ref", "query", "limit"}:
        raise IdentityError("INVALID_REQUEST")
    project_ref, query, limit = (payload["project_ref"], payload["query"], payload["limit"])
    if not isinstance(project_ref, str) or not project_ref.strip() or len(project_ref) > 200:
        raise IdentityError("INVALID_REQUEST")
    if not isinstance(query, str) or not query.strip() or len(query) > 4096:
        raise IdentityError("INVALID_REQUEST")
    if type(limit) is not int or not 1 <= limit <= 8:
        raise IdentityError("INVALID_REQUEST")
    return MemorySearchRequest(project_ref=project_ref, query=query, limit=limit)


def bind_search(context, request):
    """Produce the only permitted internal call shape for the Gateway."""
    if not isinstance(context, TrustedAuthenticationContext):
        raise IdentityError("AUTHENTICATION_REQUIRED")
    if not isinstance(request, MemorySearchRequest):
        raise IdentityError("INVALID_REQUEST")
    return {
        "principal_id": context.principal_id,
        "project_ref": request.project_ref,
        "query": request.query,
        "limit": request.limit,
        "request_id": context.request_id,
        "authn_method": context.authn_method,
        "issuer": context.issuer,
    }
