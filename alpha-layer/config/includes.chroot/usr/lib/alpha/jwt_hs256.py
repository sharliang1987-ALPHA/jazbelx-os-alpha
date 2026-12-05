#!/usr/bin/env python3
"""Strict HS256 JWT verifier with optional server-side key-ring rotation."""
from __future__ import annotations
import base64
import hashlib
import hmac
import json
import time
from typing import Any
from gateway_identity import AuthenticationError, VerifiedIdentity
from key_ring import HS256KeyRing


def _b64url_decode(value: str) -> bytes:
    if not value or any(ch not in "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_" for ch in value):
        raise AuthenticationError("Malformed JWT base64url segment")
    try:
        return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    except Exception as exc:
        raise AuthenticationError("Malformed JWT base64url segment") from exc


class HS256IdentityVerifier:
    def __init__(self, signing_key: str | bytes | None, expected_issuer: str,
                 expected_audience: str, clock_skew_seconds: int = 0,
                 key_ring: HS256KeyRing | None = None):
        key = signing_key.encode("utf-8") if isinstance(signing_key, str) else signing_key
        if key_ring is None and (not isinstance(key, bytes) or len(key) < 32):
            raise ValueError("HS256 signing key must contain at least 32 bytes")
        if key_ring is not None and not isinstance(key_ring, HS256KeyRing):
            raise ValueError("A valid HS256KeyRing is required")
        if not expected_issuer or not expected_audience:
            raise ValueError("Expected issuer and audience are required")
        if not 0 <= clock_skew_seconds <= 60:
            raise ValueError("Clock skew must be between 0 and 60 seconds")
        self._key = key
        self.key_ring = key_ring
        self.expected_issuer = expected_issuer
        self.expected_audience = expected_audience
        self.clock_skew_seconds = clock_skew_seconds

    def verify_access_token(self, token: str) -> VerifiedIdentity:
        if not isinstance(token, str) or len(token) > 8192:
            raise AuthenticationError("Invalid JWT")
        parts = token.split(".")
        if len(parts) != 3:
            raise AuthenticationError("Malformed JWT")
        header_raw, payload_raw, signature_raw = parts
        header = self._decode_json(header_raw)
        claims = self._decode_json(payload_raw)
        if header.get("alg") != "HS256" or header.get("typ") not in (None, "JWT"):
            raise AuthenticationError("JWT algorithm or type is not allowed")
        if self.key_ring is None:
            if set(header) - {"alg", "typ"}:
                raise AuthenticationError("Unsupported JWT header parameters")
            verification_key = self._key
        else:
            if set(header) - {"alg", "typ", "kid"} or not isinstance(header.get("kid"), str):
                raise AuthenticationError("JWT key identifier is required")
            verification_key = self.key_ring.verification_key(header["kid"])
            if verification_key is None:
                raise AuthenticationError("Unknown or retired JWT key identifier")
        signature = _b64url_decode(signature_raw)
        signing_input = (header_raw + "." + payload_raw).encode("ascii")
        expected = hmac.new(verification_key, signing_input, hashlib.sha256).digest()
        if not hmac.compare_digest(signature, expected):
            raise AuthenticationError("JWT signature verification failed")

        now = int(time.time())
        exp, nbf = claims.get("exp"), claims.get("nbf", 0)
        if isinstance(exp, bool) or not isinstance(exp, int):
            raise AuthenticationError("JWT exp claim must be an integer")
        if isinstance(nbf, bool) or not isinstance(nbf, int):
            raise AuthenticationError("JWT nbf claim must be an integer")
        skew = self.clock_skew_seconds
        if exp <= now - skew or nbf > now + skew:
            raise AuthenticationError("JWT is expired or not yet valid")
        issuer, audience = claims.get("iss"), claims.get("aud")
        if issuer != self.expected_issuer:
            raise AuthenticationError("Unexpected JWT issuer")
        audience_values = [audience] if isinstance(audience, str) else audience
        if not isinstance(audience_values, list) or self.expected_audience not in audience_values:
            raise AuthenticationError("Unexpected JWT audience")
        subject, session_id, device_id = claims.get("sub"), claims.get("sid"), claims.get("did")
        scopes = claims.get("scope", [])
        if isinstance(scopes, str):
            scopes = scopes.split()
        if (not all(isinstance(value, str) and value for value in (subject, session_id, device_id))
                or not isinstance(scopes, list)
                or any(not isinstance(scope, str) or not scope for scope in scopes)
                or len(set(scopes)) != len(scopes)):
            raise AuthenticationError("JWT identity or scope claims are invalid")
        return VerifiedIdentity(subject=subject, issuer=issuer,
            audience=self.expected_audience, expires_at=exp, not_before=nbf,
            session_id=session_id, device_id=device_id, scopes=frozenset(scopes))

    @staticmethod
    def _decode_json(segment: str) -> dict[str, Any]:
        try:
            value = json.loads(_b64url_decode(segment).decode("utf-8"))
        except AuthenticationError:
            raise
        except Exception as exc:
            raise AuthenticationError("Malformed JWT JSON") from exc
        if not isinstance(value, dict):
            raise AuthenticationError("JWT segment must be a JSON object")
        return value
