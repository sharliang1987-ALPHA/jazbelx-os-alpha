#!/usr/bin/env python3
"""Server-side HS256 token issuer with optional immutable key-ring rotation."""
from __future__ import annotations
import base64
import hashlib
import hmac
import json
import time
from session_store import SessionStore
from key_ring import HS256KeyRing


class TokenIssuanceError(Exception):
    pass


class HS256TokenIssuer:
    def __init__(self, signing_key: str | bytes | None, issuer: str, audience: str,
                 lifetime_seconds: int = 600, key_ring: HS256KeyRing | None = None,
                 key_id: str = "legacy-1"):
        key = signing_key.encode("utf-8") if isinstance(signing_key, str) else signing_key
        if key_ring is None and (not isinstance(key, bytes) or len(key) < 32):
            raise ValueError("HS256 signing key must contain at least 32 bytes")
        if key_ring is not None and not isinstance(key_ring, HS256KeyRing):
            raise ValueError("A valid HS256KeyRing is required")
        if not isinstance(key_id, str) or not key_id:
            raise ValueError("Key identifier is required")
        if not isinstance(issuer, str) or not issuer.strip():
            raise ValueError("Issuer is required")
        if not isinstance(audience, str) or not audience.strip():
            raise ValueError("Audience is required")
        if isinstance(lifetime_seconds, bool) or not isinstance(lifetime_seconds, int):
            raise ValueError("Access-token lifetime must be an integer")
        if not 1 <= lifetime_seconds <= 600:
            raise ValueError("Access-token lifetime must be between 1 and 600 seconds")
        self._key = key
        self.key_ring = key_ring
        self.key_id = key_id
        self.issuer = issuer
        self.audience = audience
        self.lifetime_seconds = lifetime_seconds

    @staticmethod
    def _segment(value: dict) -> str:
        raw = json.dumps(value, separators=(",", ":"), sort_keys=True).encode("utf-8")
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    def issue_access_token(self, sessions: SessionStore, user_id: str,
                           session_id: str, device_id: str,
                           now: int | None = None) -> dict:
        now = int(time.time()) if now is None else int(now)
        if not sessions.is_session_active(user_id, session_id, device_id, now=now):
            raise TokenIssuanceError("Session or device is inactive")
        scopes = sessions.get_session_scopes(user_id, session_id, device_id)
        if not scopes:
            raise TokenIssuanceError("Active session has no valid persisted scopes")
        claims = {"iss": self.issuer, "aud": self.audience, "sub": user_id,
                  "sid": session_id, "did": device_id, "iat": now, "nbf": now,
                  "exp": now + self.lifetime_seconds, "scope": sorted(scopes)}
        if self.key_ring is None:
            signing_key, kid = self._key, self.key_id
        else:
            kid, signing_key = self.key_ring.signing_material()
        header = {"alg": "HS256", "typ": "JWT"}\n        if self.key_ring is not None:\n            header["kid"] = kid
        signing_input = self._segment(header) + "." + self._segment(claims)
        signature = hmac.new(signing_key, signing_input.encode("ascii"), hashlib.sha256).digest()
        encoded_signature = base64.urlsafe_b64encode(signature).rstrip(b"=").decode("ascii")
        return {"access_token": signing_input + "." + encoded_signature,
                "token_type": "Bearer", "expires_in": self.lifetime_seconds,
                "expires_at": claims["exp"]}
