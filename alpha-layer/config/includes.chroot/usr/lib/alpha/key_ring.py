#!/usr/bin/env python3
"""Immutable in-memory HS256 key ring for ALPHA server processes.

Keys are injected by trusted server configuration. This class does not persist,
fetch, generate, or expose secrets. Rotation creates a new ring snapshot.
"""
from __future__ import annotations


class KeyRingConfigurationError(ValueError):
    pass


class HS256KeyRing:
    def __init__(self, keys: dict[str, bytes], active_kid: str):
        if not isinstance(keys, dict) or not keys:
            raise KeyRingConfigurationError("At least one verification key is required")
        normalized = {}
        for kid, key in keys.items():
            if (not isinstance(kid, str) or not kid or len(kid) > 64
                    or not kid.replace("-", "").replace("_", "").isalnum()):
                raise KeyRingConfigurationError("Invalid key identifier")
            if not isinstance(key, bytes) or len(key) < 32:
                raise KeyRingConfigurationError("Every HS256 key must contain at least 32 bytes")
            normalized[kid] = bytes(key)
        if active_kid not in normalized:
            raise KeyRingConfigurationError("Active key identifier is not present")
        self._keys = normalized
        self.active_kid = active_kid

    def signing_material(self) -> tuple[str, bytes]:
        return self.active_kid, self._keys[self.active_kid]

    def verification_key(self, kid: str) -> bytes | None:
        return self._keys.get(kid)

    def rotate(self, new_kid: str, new_key: bytes) -> "HS256KeyRing":
        """Return a new ring retaining old keys for verification."""
        if new_kid in self._keys:
            raise KeyRingConfigurationError("New key identifier must be unique")
        return HS256KeyRing({**self._keys, new_kid: new_key}, new_kid)

    def retire(self, kid: str) -> "HS256KeyRing":
        """Return a ring without a retired key; the active key cannot be retired."""
        if kid == self.active_kid:
            raise KeyRingConfigurationError("Rotate to another active key before retirement")
        if kid not in self._keys:
            raise KeyRingConfigurationError("Unknown key identifier")
        return HS256KeyRing(
            {name: key for name, key in self._keys.items() if name != kid},
            self.active_kid,
        )
