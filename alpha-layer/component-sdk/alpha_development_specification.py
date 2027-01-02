"""Build a deterministic, traceable technical specification from a validated request.

The specification records declared requirements and generation obligations. It
never invents implementation details, maps semantics by guesswork, or executes
code, tools, tests, builds, installation, or activation.
"""
from __future__ import annotations

import hashlib
import json
from typing import Any


class DevelopmentSpecificationError(ValueError):
    """A normalized component request cannot produce a safe specification."""


def _canonical_digest(value: dict[str, Any]) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def create_development_specification(request: dict[str, Any]) -> dict[str, Any]:
    """Create a deterministic technical specification from load_request() output."""
    if not isinstance(request, dict) or request.get("schema_version") != 1:
        raise DevelopmentSpecificationError("A normalized request with schema_version 1 is required.")
    component = request.get("component")
    requirements = request.get("requirements")
    interface = request.get("interface")
    security = request.get("security")
    dependencies = request.get("dependencies")
    types = request.get("types")
    operations = request.get("operations")
    if not all(isinstance(item, dict) for item in (component, requirements, interface, security)):
        raise DevelopmentSpecificationError("Normalized request is missing required objects.")
    if not isinstance(dependencies, list) or not isinstance(types, list) or not isinstance(operations, list):
        raise DevelopmentSpecificationError("Normalized request collections are malformed.")
    features = requirements.get("features")
    criteria = requirements.get("acceptance_criteria")
    functions = interface.get("functions")
    if not isinstance(features, list) or not all(isinstance(x, str) and x.strip() for x in features):
        raise DevelopmentSpecificationError("Feature requirements must be non-empty strings.")
    if not isinstance(criteria, list) or not all(isinstance(x, str) and x.strip() for x in criteria):
        raise DevelopmentSpecificationError("Acceptance criteria must be non-empty strings.")
    if not isinstance(functions, list) or not functions:
        raise DevelopmentSpecificationError("A validated interface with functions is required.")

    feature_records = [
        {"requirement_id": f"FR-{index:03d}", "statement": statement, "source": "request.features"}
        for index, statement in enumerate(features, start=1)
    ]
    criterion_records = [
        {
            "criterion_id": f"AC-{index:03d}",
            "statement": statement,
            "verification_status": "not_verified",
            "verification_obligation": "test_case_required",
        }
        for index, statement in enumerate(criteria, start=1)
    ]

    modules = [
        {
            "module_id": "interface",
            "source_file": "src/alpha_interface.rs",
            "responsibility": "Declaration-only component interface",
            "generation_source": "request.interface",
        }
    ]
    if types:
        modules.append({
            "module_id": "types",
            "source_file": "src/alpha_types.rs",
            "responsibility": "Declaration-only data structures",
            "generation_source": "request.types",
        })
    if operations:
        modules.append({
            "module_id": "implementation",
            "source_file": "src/alpha_implementation.rs",
            "responsibility": "Allowlisted pure deterministic operations",
            "generation_source": "request.operations",
        })

    document: dict[str, Any] = {
        "schema_version": 1,
        "specification": "alpha-component-technical-specification",
        "component": {
            "component_id": component.get("component_id"),
            "name": component.get("name"),
            "purpose": component.get("purpose"),
            "kind": component.get("kind"),
            "language": component.get("language"),
        },
        "source_request_sha256": request.get("request_sha256"),
        "requirements": {
            "functional": feature_records,
            "acceptance": criterion_records,
            "semantic_mapping_performed": False,
        },
        "architecture": {
            "modules": modules,
            "interface": interface,
            "types": types,
            "operations": operations,
            "dependencies": dependencies,
            "architecture_inferred": False,
        },
        "security": {
            "requested_permissions": security.get("requested_permissions", []),
            "declared_effects": security.get("declared_effects", []),
            "permission_grants_performed": False,
            "privileged_execution_permitted": False,
        },
        "validation_plan": {
            "static_request_validation": "completed_before_specification",
            "interface_contract_validation": "required",
            "generated_source_validation": "required_if_source_is_generated",
            "acceptance_criteria_tests": "required",
            "test_execution_performed": False,
            "build_execution_performed": False,
            "code_execution_performed": False,
        },
        "lifecycle": {
            "source_generation_performed": False,
            "build_performed": False,
            "installation_performed": False,
            "activation_performed": False,
        },
    }
    document["specification_sha256"] = _canonical_digest(document)
    return document
