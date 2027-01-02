"""Deterministic, non-executing development plan from a validated request.

This planner selects declared capability records only. It does not infer host
availability, search PATH, resolve packages, run tools, or authorize builds.
"""
from __future__ import annotations

from typing import Any

from .capability_catalog import CapabilityCatalogError


_LANGUAGE_CAPABILITIES = {
    "rust": "rust",
    "python": "python",
    "c": "c",
    "cpp": "cpp",
    "assembly": "assembly",
}


class DevelopmentPlanError(ValueError):
    """A request cannot be mapped safely to the declared capability catalog."""


def create_development_plan(
    request: dict[str, Any],
    catalog: dict[str, Any],
    toolchain_inventory: dict[str, Any] | None = None,
) -> dict[str, Any]:
    component = request.get("component")
    if not isinstance(component, dict):
        raise DevelopmentPlanError("Validated request must contain a component object.")
    language = component.get("language")
    if not isinstance(language, str) or language not in _LANGUAGE_CAPABILITIES:
        raise DevelopmentPlanError("Requested language has no explicit capability mapping.")

    entries = catalog.get("capabilities")
    if not isinstance(entries, list):
        raise CapabilityCatalogError("Capability catalog is not loaded or malformed.")
    by_id = {item["id"]: item for item in entries}
    root_id = _LANGUAGE_CAPABILITIES[language]
    if root_id not in by_id:
        raise DevelopmentPlanError(f"Required capability is not declared: {root_id}")

    ordered: list[str] = []
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(capability_id: str) -> None:
        if capability_id in visiting:
            raise DevelopmentPlanError(f"Capability dependency cycle at {capability_id}")
        if capability_id in visited:
            return
        item = by_id.get(capability_id)
        if item is None:
            raise DevelopmentPlanError(f"Unknown capability dependency: {capability_id}")
        visiting.add(capability_id)
        for dependency in sorted(item["requires"]):
            visit(dependency)
        visiting.remove(capability_id)
        visited.add(capability_id)
        ordered.append(capability_id)

    visit(root_id)

    inventory = toolchain_inventory or {}
    inventory_count = inventory.get("toolchain_count", 0)
    if not isinstance(inventory_count, int) or isinstance(inventory_count, bool) or inventory_count < 0:
        raise DevelopmentPlanError("Toolchain inventory count is invalid.")

    planned = []
    for capability_id in ordered:
        item = by_id[capability_id]
        planned.append({
            "capability_id": capability_id,
            "language": item["language"],
            "roles": list(item["roles"]),
            "required_tools": list(item["required_tools"]),
            "optional_tools": list(item["optional_tools"]),
            "target_candidates": list(item["targets"]),
            "status": "catalog_only",
            "toolchain_resolution": "not_resolved",
        })

    return {
        "schema_version": 1,
        "planner": "alpha-declarative-development-planner",
        "request_sha256": request.get("request_sha256"),
        "catalog_id": catalog["catalog_id"],
        "catalog_revision": catalog["catalog_revision"],
        "capability_order": ordered,
        "capabilities": planned,
        "inventory": {
            "registry_toolchain_count": inventory_count,
            "availability_inferred": False,
        },
        "decisions": {
            "toolchain_selected": False,
            "dependencies_installed": False,
            "compiler_invoked": False,
            "tests_executed": False,
            "build_requested": False,
            "build_execution_permitted": False,
        },
        "next_required_stage": "TOOLCHAIN_PROVENANCE_AND_TARGET_RESOLUTION",
    }
