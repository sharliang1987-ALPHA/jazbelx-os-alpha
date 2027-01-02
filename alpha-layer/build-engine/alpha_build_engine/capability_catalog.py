"""Strict parser for ALPHA's declarative development capability catalog.

The catalog describes requirements only. It never probes PATH, executes tools,
installs packages, mutates the toolchain registry, or grants build permission.
"""
from __future__ import annotations

from pathlib import Path
import tomllib


class CapabilityCatalogError(ValueError):
    """Raised when a capability catalog violates schema v1."""


_TOP_KEYS = {"schema_version", "catalog_id", "catalog_revision", "execution_permitted", "capabilities", "policy"}
_ENTRY_KEYS = {"id", "label", "status", "language", "roles", "required_tools", "optional_tools", "targets", "requires", "evidence_required"}
_POLICY_KEYS = {"host_path_discovery", "compiler_execution", "network_access", "automatic_installation", "registry_mutation", "integrity_is_authority", "provenance_required_before_trust"}


def _strings(value: object, field: str, *, allow_empty: bool = False) -> list[str]:
    if not isinstance(value, list) or (not allow_empty and not value):
        raise CapabilityCatalogError(f"{field} must be a non-empty array")
    if any(not isinstance(item, str) or not item.strip() for item in value):
        raise CapabilityCatalogError(f"{field} entries must be non-empty strings")
    if len(set(value)) != len(value):
        raise CapabilityCatalogError(f"{field} contains duplicates")
    return value


def load_capability_catalog(path: str | Path) -> dict:
    try:
        raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise CapabilityCatalogError(f"Cannot read capability catalog: {exc}") from exc

    if set(raw) != _TOP_KEYS:
        raise CapabilityCatalogError("Catalog has missing or unknown top-level fields")
    if raw["schema_version"] != 1 or isinstance(raw["schema_version"], bool):
        raise CapabilityCatalogError("Unsupported catalog schema_version")
    if not isinstance(raw["catalog_id"], str) or not raw["catalog_id"].strip():
        raise CapabilityCatalogError("catalog_id must be a non-empty string")
    revision = raw["catalog_revision"]
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        raise CapabilityCatalogError("catalog_revision must be a positive integer")
    if raw["execution_permitted"] is not False:
        raise CapabilityCatalogError("Catalog cannot grant execution permission")

    entries = raw["capabilities"]
    if not isinstance(entries, list) or not entries:
        raise CapabilityCatalogError("capabilities must be a non-empty array")

    ids: set[str] = set()
    for index, item in enumerate(entries):
        where = f"capabilities[{index}]"
        if not isinstance(item, dict) or set(item) != _ENTRY_KEYS:
            raise CapabilityCatalogError(f"{where} has missing or unknown fields")
        for field in ("id", "label", "language"):
            if not isinstance(item[field], str) or not item[field].strip():
                raise CapabilityCatalogError(f"{where}.{field} must be a non-empty string")
        if item["id"] in ids:
            raise CapabilityCatalogError(f"Duplicate capability id: {item['id']}")
        ids.add(item["id"])
        if item["status"] != "catalog_only":
            raise CapabilityCatalogError(f"{where}.status must remain catalog_only")
        for field in ("roles", "required_tools", "targets", "evidence_required"):
            _strings(item[field], f"{where}.{field}")
        for field in ("optional_tools", "requires"):
            _strings(item[field], f"{where}.{field}", allow_empty=True)

    for index, item in enumerate(entries):
        unknown = set(item["requires"]) - ids
        if unknown:
            raise CapabilityCatalogError(
                f"capabilities[{index}] references unknown capabilities: {', '.join(sorted(unknown))}"
            )

    policy = raw["policy"]
    if not isinstance(policy, dict) or set(policy) != _POLICY_KEYS:
        raise CapabilityCatalogError("policy has missing or unknown fields")
    for field in _POLICY_KEYS - {"provenance_required_before_trust"}:
        if policy[field] is not False:
            raise CapabilityCatalogError(f"policy.{field} must be false")
    if policy["provenance_required_before_trust"] is not True:
        raise CapabilityCatalogError("Trusted provenance must be required")

    return raw
