"""Extensible, fail-closed registry for ALPHA capability manifests.

Registration is metadata-only. A manifest cannot grant permissions, execute code,
or make a capability available until a separate approval/integration step.
"""
from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import json
import re
from typing import Iterable


class RegistryError(ValueError):
    pass


class CapabilityState(str, Enum):
    PROPOSED = "proposed"
    VALIDATED = "validated"
    APPROVED = "approved"
    AVAILABLE = "available"
    DISABLED = "disabled"


_ID = re.compile(r"^[a-z][a-z0-9_.-]{0,79}$")
_CATEGORIES = {"files", "memory", "documents", "repositories", "automation",
               "multimodal", "development", "system", "network"}
_EFFECTS = {"read", "write", "delete", "execute", "network", "external",
            "sensitive_data", "device_control"}
_MAX_MANIFEST_BYTES = 16 * 1024
_MAX_INPUT_FIELDS = 32
_MAX_TEXT = 256


@dataclass(frozen=True)
class CapabilityManifest:
    capability_id: str
    name: str
    category: str
    version: str
    description: str
    inputs: tuple[tuple[str, str], ...]
    effects: tuple[str, ...]
    state: CapabilityState = CapabilityState.PROPOSED
    source_digest: str | None = None


def _text(value: object, field: str, maximum: int = _MAX_TEXT) -> str:
    if not isinstance(value, str) or not value or len(value) > maximum:
        raise RegistryError(f"Invalid {field}.")
    if any(ord(ch) < 32 for ch in value):
        raise RegistryError(f"Invalid control character in {field}.")
    return value


def validate_manifest(raw: object) -> CapabilityManifest:
    if not isinstance(raw, dict):
        raise RegistryError("Manifest must be an object.")
    allowed = {"id", "name", "category", "version", "description",
               "inputs", "effects", "source_digest"}
    if set(raw) - allowed:
        raise RegistryError("Unknown manifest fields are not permitted.")
    capability_id = _text(raw.get("id"), "id", 80)
    if not _ID.fullmatch(capability_id):
        raise RegistryError("Capability ID is not canonical.")
    name = _text(raw.get("name"), "name", 100)
    category = _text(raw.get("category"), "category", 32)
    if category not in _CATEGORIES:
        raise RegistryError("Unsupported capability category.")
    version = _text(raw.get("version"), "version", 32)
    if not re.fullmatch(r"[0-9]+\\.[0-9]+\\.[0-9]+", version):
        raise RegistryError("Version must use numeric semantic versioning.")
    description = _text(raw.get("description"), "description", 512)

    inputs_raw = raw.get("inputs")
    if not isinstance(inputs_raw, dict) or len(inputs_raw) > _MAX_INPUT_FIELDS:
        raise RegistryError("Inputs must be a bounded object.")
    inputs = []
    for key, value in inputs_raw.items():
        key = _text(key, "input name", 64)
        value = _text(value, "input type", 32)
        if not _ID.fullmatch(key) or value not in {
            "string", "integer", "boolean", "relative_path", "sha256"
        }:
            raise RegistryError("Unsupported input name or type.")
        inputs.append((key, value))

    effects_raw = raw.get("effects")
    if not isinstance(effects_raw, list) or not effects_raw:
        raise RegistryError("At least one declared effect is required.")
    if len(effects_raw) > len(_EFFECTS) or any(
        not isinstance(effect, str) or effect not in _EFFECTS
        for effect in effects_raw
    ):
        raise RegistryError("Unknown or excessive capability effects.")
    if len(set(effects_raw)) != len(effects_raw):
        raise RegistryError("Duplicate capability effects are not permitted.")

    digest = raw.get("source_digest")
    if digest is not None and (
        not isinstance(digest, str)
        or not re.fullmatch(r"[0-9a-f]{64}", digest)
    ):
        raise RegistryError("Source digest must be a lowercase SHA-256.")
    return CapabilityManifest(
        capability_id, name, category, version, description,
        tuple(sorted(inputs)), tuple(sorted(effects_raw)),
        CapabilityState.PROPOSED, digest,
    )


def canonical_digest(manifest: CapabilityManifest) -> str:
    payload = {
        "id": manifest.capability_id,
        "name": manifest.name,
        "category": manifest.category,
        "version": manifest.version,
        "description": manifest.description,
        "inputs": dict(manifest.inputs),
        "effects": list(manifest.effects),
        "source_digest": manifest.source_digest,
    }
    encoded = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


class CapabilityRegistry:
    """In-memory metadata registry; intentionally has no execution or grant API."""

    def __init__(self, builtins: Iterable[CapabilityManifest] = ()):
        self._items: dict[str, CapabilityManifest] = {}
        for item in builtins:
            if item.state not in {CapabilityState.APPROVED, CapabilityState.AVAILABLE}:
                raise RegistryError("Built-in capabilities must be approved.")
            if item.capability_id in self._items:
                raise RegistryError("Duplicate built-in capability ID.")
            self._items[item.capability_id] = item

    def propose(self, raw: object, *, raw_size: int) -> dict:
        if isinstance(raw_size, bool) or not isinstance(raw_size, int):
            raise RegistryError("Invalid manifest size.")
        if raw_size < 1 or raw_size > _MAX_MANIFEST_BYTES:
            raise RegistryError("Manifest exceeds the metadata size limit.")
        manifest = validate_manifest(raw)
        if manifest.capability_id in self._items:
            raise RegistryError("Capability ID already exists.")
        self._items[manifest.capability_id] = manifest
        return {
            "id": manifest.capability_id,
            "state": manifest.state.value,
            "manifest_digest": canonical_digest(manifest),
            "permissions_granted": False,
            "executable": False,
        }

    def get(self, capability_id: str) -> CapabilityManifest | None:
        return self._items.get(capability_id)

    def snapshot(self) -> tuple[CapabilityManifest, ...]:
        return tuple(self._items[key] for key in sorted(self._items))
