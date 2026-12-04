#!/usr/bin/env python3
"""Fail-closed identity and authorization boundary for ALPHA Session Gateway.

Cryptographic JWT verification is intentionally delegated to a production
IdentityVerifier implementation. No unverified client claims are trusted.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol, Mapping, Any
import time


class AuthenticationError(Exception):
    pass


class AuthorizationError(Exception):
    pass


@dataclass(frozen=True)
class VerifiedIdentity:
    """Claims returned only by a trusted cryptographic verifier."""
    subject: str
    issuer: str
    audience: str
    expires_at: int
    not_before: int
    session_id: str
    device_id: str
    scopes: frozenset[str]


class IdentityVerifier(Protocol):
    def verify_access_token(self, token: str) -> VerifiedIdentity:
        """Verify signature, algorithm allow-list, issuer, audience and time claims."""
        ...


class SessionState(Protocol):
    def is_session_active(self, user_id: str, session_id: str,
                          device_id: str, now: int | None = None) -> bool:
        ...

    def get_session_scopes(self, user_id: str, session_id: str,
                           device_id: str) -> frozenset[str]:
        ...


class GatewayAuthenticator:
    def __init__(self, verifier: IdentityVerifier | None, sessions: SessionState,
                 expected_issuer: str, expected_audience: str):
        self.verifier = verifier
        self.sessions = sessions
        self.expected_issuer = expected_issuer
        self.expected_audience = expected_audience

    def authenticate(self, authorization_header: str | None,
                     now: int | None = None) -> VerifiedIdentity:
        if self.verifier is None:
            raise AuthenticationError("Identity verifier is not configured")
        if not authorization_header or not authorization_header.startswith("Bearer "):
            raise AuthenticationError("Bearer token required")
        token = authorization_header[7:].strip()
        if not token or len(token) > 8192:
            raise AuthenticationError("Invalid bearer token")
        try:
            identity = self.verifier.verify_access_token(token)
        except Exception as exc:
            raise AuthenticationError("Access token verification failed") from exc
        now = int(time.time()) if now is None else int(now)
        if not identity.subject or not identity.session_id or not identity.device_id:
            raise AuthenticationError("Required identity claims are missing")
        if identity.issuer != self.expected_issuer:
            raise AuthenticationError("Unexpected token issuer")
        if identity.audience != self.expected_audience:
            raise AuthenticationError("Unexpected token audience")
        if identity.expires_at <= now or identity.not_before > now:
            raise AuthenticationError("Access token is expired or not yet valid")
        if not self.sessions.is_session_active(
            identity.subject, identity.session_id, identity.device_id, now=now
        ):
            raise AuthenticationError("Session or device is revoked or inactive")
        persisted_scopes = self.sessions.get_session_scopes(
            identity.subject, identity.session_id, identity.device_id
        )
        if not identity.scopes.issubset(persisted_scopes):
            raise AuthenticationError("Token scopes exceed persisted session permissions")
        return identity


def require_scope(identity: VerifiedIdentity, required_scope: str) -> None:
    if required_scope not in identity.scopes:
        raise AuthorizationError("Required scope is missing")


def require_project_access(identity: VerifiedIdentity, project_owner_id: str,
                           required_scope: str) -> None:
    """Scopes never bypass ownership checks for project-scoped operations."""
    require_scope(identity, required_scope)
    if identity.subject != project_owner_id:
        raise AuthorizationError("Project access denied")
