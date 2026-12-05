#!/usr/bin/env python3
"""AEAD protection for replayable ALPHA session responses.

Server-side dependency only. Keys are injected from external protected
configuration and must never be stored in this repository or the database.
"""
from __future__ import annotations

import os
from typing import Protocol, runtime_checkable

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM


class ResponseProtectionError(RuntimeError):
    """Response protection is unavailable or failed."""


@runtime_checkable
class ResponseProtector(Protocol):
    def seal(self, plaintext: bytes, associated_data: bytes) -> bytes: ...
    def open(self, ciphertext: bytes, associated_data: bytes) -> bytes: ...

    @property
    def key_id(self) -> str: ...


class AESGCMResponseProtector:
    """AES-256-GCM with a versioned envelope and decrypt-only previous keys.

    Envelope: magic(4) | version(1) | key-id-length(1) | key-id | nonce(12) | ciphertext+tag.
    A fresh 96-bit nonce is generated per encryption. AAD binds ciphertext to
    its operation/session/device. Never reuse a nonce with the same key.
    """

    MAGIC = b"ALPH"
    VERSION = 1
    NONCE_SIZE = 12
    TAG_SIZE = 16

    def __init__(self, keys: dict[str, bytes], active_kid: str):
        if not isinstance(keys, dict) or not keys:
            raise ResponseProtectionError("At least one AEAD key is required")
        normalized: dict[str, bytes] = {}
        for kid, key in keys.items():
            if (not isinstance(kid, str) or not kid or len(kid) > 64
                    or not kid.replace("-", "").replace("_", "").isalnum()):
                raise ResponseProtectionError("Invalid AEAD key identifier")
            if not isinstance(key, bytes) or len(key) != 32:
                raise ResponseProtectionError("AES-256-GCM keys must be exactly 32 bytes")
            normalized[kid] = bytes(key)
        if active_kid not in normalized:
            raise ResponseProtectionError("Active AEAD key is not present")
        self._keys = normalized
        self._active_kid = active_kid

    @property
    def key_id(self) -> str:
        return self._active_kid

    def seal(self, plaintext: bytes, associated_data: bytes) -> bytes:
        if not isinstance(plaintext, bytes) or not isinstance(associated_data, bytes):
            raise ResponseProtectionError("Plaintext and associated data must be bytes")
        kid = self._active_kid.encode("ascii")
        nonce = os.urandom(self.NONCE_SIZE)
        header = self.MAGIC + bytes((self.VERSION, len(kid))) + kid + nonce
        try:
            encrypted = AESGCM(self._keys[self._active_kid]).encrypt(
                nonce, plaintext, header + associated_data
            )
        except Exception as exc:
            raise ResponseProtectionError("Response encryption failed") from exc
        return header + encrypted

    def open(self, ciphertext: bytes, associated_data: bytes) -> bytes:
        if not isinstance(ciphertext, bytes) or not isinstance(associated_data, bytes):
            raise ResponseProtectionError("Ciphertext and associated data must be bytes")
        if len(ciphertext) < 6 + 1 + self.NONCE_SIZE + self.TAG_SIZE:
            raise ResponseProtectionError("Truncated protected-response envelope")
        if ciphertext[:4] != self.MAGIC:
            raise ResponseProtectionError("Invalid protected-response envelope")
        version, kid_len = ciphertext[4], ciphertext[5]
        if version != self.VERSION or not 1 <= kid_len <= 64:
            raise ResponseProtectionError("Unsupported protected-response envelope")
        header_len = 6 + kid_len + self.NONCE_SIZE
        if len(ciphertext) < header_len + self.TAG_SIZE:
            raise ResponseProtectionError("Truncated protected-response envelope")
        try:
            kid = ciphertext[6:6 + kid_len].decode("ascii")
        except UnicodeDecodeError as exc:
            raise ResponseProtectionError("Invalid key identifier") from exc
        key = self._keys.get(kid)
        if key is None:
            raise ResponseProtectionError("Unknown or retired response-protection key")
        header = ciphertext[:header_len]
        nonce = ciphertext[6 + kid_len:header_len]
        try:
            return AESGCM(key).decrypt(nonce, ciphertext[header_len:], header + associated_data)
        except InvalidTag as exc:
            raise ResponseProtectionError("Protected response authentication failed") from exc
        except Exception as exc:
            raise ResponseProtectionError("Protected response decryption failed") from exc


class UnavailableResponseProtector:
    """Default fail-closed implementation when server key custody is not configured."""

    @property
    def key_id(self) -> str:
        raise ResponseProtectionError("No authenticated-encryption key is configured")

    def seal(self, plaintext: bytes, associated_data: bytes) -> bytes:
        raise ResponseProtectionError("Secure response encryption is unavailable")

    def open(self, ciphertext: bytes, associated_data: bytes) -> bytes:
        raise ResponseProtectionError("Secure response decryption is unavailable")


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
