#!/usr/bin/env python3
"""Authenticated-encryption boundary for replayable session responses.

No cryptographic implementation is bundled here. The refresh service must be
injected with a reviewed AEAD implementation and a server-managed key provider.
This module deliberately fails closed rather than storing bearer credentials
in plaintext or substituting HMAC/XOR/custom cryptography.
"""
from __future__ import annotations

from typing import Protocol, runtime_checkable


class ResponseProtectionError(RuntimeError):
    """Response protection is unavailable or failed."""


@runtime_checkable
class ResponseProtector(Protocol):
    """AEAD contract for sensitive idempotent responses.

    Implementations must use an authenticated-encryption construction such as
    AES-256-GCM or ChaCha20-Poly1305, generate a fresh nonce per seal operation,
    authenticate the supplied associated data, and bind ciphertext to a key ID.
    Keys must be held outside the database and source repository.
    """

    def seal(self, plaintext: bytes, associated_data: bytes) -> bytes:
        """Return nonce + authenticated ciphertext + tag; never plaintext."""
        ...

    def open(self, ciphertext: bytes, associated_data: bytes) -> bytes:
        """Authenticate before returning plaintext; raise on any failure."""
        ...

    @property
    def key_id(self) -> str:
        """Stable non-secret identifier for the key protecting this ciphertext."""
        ...


class UnavailableResponseProtector:
    """Default fail-closed implementation used until AEAD/key custody is selected."""

    @property
    def key_id(self) -> str:
        raise ResponseProtectionError("No authenticated-encryption key is configured")

    def seal(self, plaintext: bytes, associated_data: bytes) -> bytes:
        raise ResponseProtectionError(
            "Secure response encryption is unavailable; replay storage is disabled"
        )

    def open(self, ciphertext: bytes, associated_data: bytes) -> bytes:
        raise ResponseProtectionError(
            "Secure response decryption is unavailable; replay is disabled"
        )


def require_protected_response(protector: ResponseProtector | None,
                               plaintext: bytes,
                               associated_data: bytes) -> tuple[str, bytes]:
    """Encrypt a response or fail closed; reject malformed protector output."""
    if protector is None:
        raise ResponseProtectionError("A reviewed AEAD response protector is required")
    key_id = protector.key_id
    if not isinstance(key_id, str) or not key_id or len(key_id) > 64:
        raise ResponseProtectionError("Invalid response-protection key identifier")
    ciphertext = protector.seal(plaintext, associated_data)
    if not isinstance(ciphertext, bytes) or not ciphertext or ciphertext == plaintext:
        raise ResponseProtectionError("Protector did not return valid ciphertext")
    return key_id, ciphertext
