#!/usr/bin/env python3
"""Refresh orchestration for the isolated ALPHA session prototype.

This is an in-process service boundary, not an HTTP endpoint. It must only be
called after transport-level abuse controls are implemented.
"""
from __future__ import annotations

import time

from session_store import InvalidRefreshToken, SessionStore
from token_issuer import HS256TokenIssuer


class SessionRefreshService:
    def __init__(self, sessions: SessionStore, token_issuer: HS256TokenIssuer):
        self.sessions = sessions
        self.token_issuer = token_issuer

    def refresh(self, refresh_token: str, now: int | None = None) -> dict:
        """Rotate a refresh token once and return a fresh access/refresh pair."""
        now = int(time.time()) if now is None else int(now)
        rotated = self.sessions.rotate_refresh_token(
            refresh_token,
            now=now,
            result_factory=lambda identity: self.token_issuer.issue_access_token(
                self.sessions, identity["user_id"], identity["session_id"],
                identity["device_id"], now=now,
            ),
        )
        return {
            **rotated["issued_result"],
            "refresh_token": rotated["refresh_token"],
            "refresh_expires_at": rotated["refresh_expires_at"],
        }
