#!/usr/bin/env python3
"""Refresh orchestration for the isolated ALPHA session prototype.

This is an in-process service boundary, not an HTTP endpoint. It must only be
called after transport-level abuse controls are implemented.
"""
from __future__ import annotations

import time

from session_store import SessionStore
from token_issuer import HS256TokenIssuer


class SessionRefreshService:
    def __init__(self, sessions: SessionStore, token_issuer: HS256TokenIssuer):
        self.sessions = sessions
        self.token_issuer = token_issuer

    def _issue_access(self, user_id, session_id, device_id, now):
        return self.token_issuer.issue_access_token(
            self.sessions, user_id, session_id, device_id, now=now,
        )

    def refresh(self, refresh_token: str, now: int | None = None) -> dict:
        """Legacy strict single-use rotation; retained for pre-idempotency tests."""
        now = int(time.time()) if now is None else int(now)
        rotated = self.sessions.rotate_refresh_token(
            refresh_token,
            now=now,
            result_factory=lambda identity: self._issue_access(
                identity["user_id"], identity["session_id"],
                identity["device_id"], now,
            ),
        )
        return {
            **rotated["issued_result"],
            "refresh_token": rotated["refresh_token"],
            "refresh_expires_at": rotated["refresh_expires_at"],
        }

    def refresh_idempotent(self, refresh_token: str, idempotency_key: str,
                           now: int | None = None) -> dict:
        """Refresh with encrypted same-request replay; fails closed if unsupported."""
        now = int(time.time()) if now is None else int(now)
        rotate = getattr(self.sessions, "rotate_refresh_token_idempotent", None)
        if not callable(rotate):
            raise RuntimeError("Encrypted idempotent refresh storage is not configured")
        return rotate(
            refresh_token, idempotency_key,
            issue_access_token=lambda user, session, device, issued_at: self._issue_access(
                user, session, device, issued_at,
            ),
            now=now,
        )
