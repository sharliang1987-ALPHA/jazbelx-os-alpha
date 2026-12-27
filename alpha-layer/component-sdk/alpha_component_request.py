"""Validate a declarative request for a native ALPHA component.

This module converts a bounded JSON request into a normalized specification.
It does not generate source code, select arbitrary tools, grant permissions,
resolve external packages, build, test, install, activate, or execute anything.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
from pathlib import Path
from typing import Any


class ComponentRequestError(ValueError):
    pass


MAX_REQUEST_BYTES = 64 * 1024
MAX_FEATURES = 32
MAX_TEXT = 4000
MAX_DEPENDENCIES = 64
MAX_INTERFACE_FUNCTIONS = 64
MAX_PARAMETERS = 16
MAX_TYPES = 32
MAX_TYPE_FIELDS = 32
TYPE_NAME_RE = re.compile(r"[A-Z][A-Za-z0-9]{0,63}\Z")
IDENTIFIER_RE = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
INTERFACE_NAME_RE = re.compile(r"[A-Z][A-Za-z0-9]{0,63}\Z")
INTERFACE_TYPES = {"u32", "u64", "i32", "i64", "bool"}
COMPONENT_ID_RE = re.compile(r"[a-z][a-z0-9]*(?:[.-][a-z0-9]+)*\Z")
PERMISSION_ALLOWLIST = {
    "filesystem.read",
    "filesystem.write",
    "network.connect",
    "process.spawn",
    "system.service",
}
EFFECT_ALLOWLIST = {
    "read",
    "write",
    "network",
    "process",
    "system",
}


def _text(value: Any, field: str, *, minimum: int = 1, maximum: int = MAX_TEXT) -> str:
    if not isinstance(value, str):
        raise ComponentRequestError(f"{field} must be a string.")
    normalized = value.strip()
    if not minimum <= len(normalized) <= maximum:
        raise ComponentRequestError(f"{field} length must be between {minimum} and {maximum}.")
    if "\x00" in normalized:
        raise ComponentRequestError(f"{field} contains a NUL character.")
    return normalized


def _string_list(value: Any, field: str, *, maximum: int) -> list[str]:
    if not isinstance(value, list) or len(value) > maximum:
        raise ComponentRequestError(f"{field} must be a list with at most {maximum} entries.")
    result = []
    seen = set()
    for item in value:
        normalized = _text(item, field, maximum=160)
        if normalized in seen:
            raise ComponentRequestError(f"{field} contains a duplicate entry.")
        seen.add(normalized)
        result.append(normalized)
    return sorted(result)


def normalize_request(payload: dict[str, Any]) -> dict:
    if not isinstance(payload, dict):
        raise ComponentRequestError("Request root must be a JSON object.")
    allowed = {
        "schema_version", "component_id", "name", "purpose", "kind",
        "language", "features", "dependencies", "requested_permissions",
        "declared_effects", "acceptance_criteria", "interface", "types", "operations",
    }
    unknown = set(payload) - allowed
    missing = {"schema_version", "component_id", "name", "purpose", "features"} - set(payload)
    if unknown:
        raise ComponentRequestError(f"Unknown request fields: {', '.join(sorted(unknown))}")
    if missing:
        raise ComponentRequestError(f"Missing required fields: {', '.join(sorted(missing))}")
    if payload["schema_version"] != 1 or isinstance(payload["schema_version"], bool):
        raise ComponentRequestError("Only request schema_version 1 is supported.")

    component_id = _text(payload["component_id"], "component_id", maximum=128)
    if not COMPONENT_ID_RE.fullmatch(component_id):
        raise ComponentRequestError("component_id has an invalid format.")
    name = _text(payload["name"], "name", maximum=120)
    purpose = _text(payload["purpose"], "purpose", maximum=MAX_TEXT)
    kind = payload.get("kind", "rust-library")
    if kind != "rust-library":
        raise ComponentRequestError("Only rust-library components are supported by this SDK version.")
    language = payload.get("language", "rust")
    if language != "rust":
        raise ComponentRequestError("Only Rust source generation is in scope.")
    features = _string_list(payload["features"], "features", maximum=MAX_FEATURES)
    if not features:
        raise ComponentRequestError("At least one feature requirement is necessary.")

    dependencies = payload.get("dependencies", [])
    if not isinstance(dependencies, list) or len(dependencies) > MAX_DEPENDENCIES:
        raise ComponentRequestError("dependencies must be a bounded list.")
    normalized_dependencies = []
    seen_dependencies = set()
    for entry in dependencies:
        if not isinstance(entry, dict) or set(entry) != {"component_id", "version", "api_version"}:
            raise ComponentRequestError("Each dependency must contain exactly component_id, version and api_version.")
        dep_id = _text(entry["component_id"], "dependency.component_id", maximum=128)
        dep_version = _text(entry["version"], "dependency.version", maximum=64)
        api_version = _text(entry["api_version"], "dependency.api_version", maximum=32)
        if not re.fullmatch(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?", dep_version):
            raise ComponentRequestError("Dependency version must use exact semantic version syntax.")
        if api_version != "1":
            raise ComponentRequestError("Only dependency API version 1 is supported.")
        if not COMPONENT_ID_RE.fullmatch(dep_id):
            raise ComponentRequestError("Dependency component_id has an invalid format.")
        key = (dep_id, dep_version, api_version)
        if key in seen_dependencies:
            raise ComponentRequestError("Duplicate dependency declaration.")
        seen_dependencies.add(key)
        normalized_dependencies.append({
            "component_id": dep_id,
            "version": dep_version,
            "api_version": api_version,
        })

    permissions = _string_list(payload.get("requested_permissions", []),
                               "requested_permissions", maximum=32)
    effects = _string_list(payload.get("declared_effects", []),
                           "declared_effects", maximum=32)
    forbidden_permissions = set(permissions) - PERMISSION_ALLOWLIST
    forbidden_effects = set(effects) - EFFECT_ALLOWLIST
    if forbidden_permissions:
        raise ComponentRequestError(
            "Unknown permission identifiers: " + ", ".join(sorted(forbidden_permissions))
        )
    if forbidden_effects:
        raise ComponentRequestError(
            "Unknown declared effects: " + ", ".join(sorted(forbidden_effects))
        )
    criteria = _string_list(payload.get("acceptance_criteria", []),
                            "acceptance_criteria", maximum=MAX_FEATURES)

    interface_input = payload.get("interface")
    if interface_input is None:
        interface = {
            "name": "ComponentService",
            "version": "1",
            "functions": [{"name": "get_status", "params": [], "result": "u32"}],
        }
    else:
        if not isinstance(interface_input, dict) or set(interface_input) != {"name", "functions"}:
            raise ComponentRequestError("interface must contain exactly name and functions.")
        interface_name = _text(interface_input["name"], "interface.name", maximum=64)
        if not INTERFACE_NAME_RE.fullmatch(interface_name):
            raise ComponentRequestError("interface.name must be PascalCase.")
        functions_input = interface_input["functions"]
        if not isinstance(functions_input, list) or not functions_input or len(functions_input) > MAX_INTERFACE_FUNCTIONS:
            raise ComponentRequestError("interface.functions must contain 1–64 functions.")
        functions = []
        seen_function_names = set()
        for fn in functions_input:
            if not isinstance(fn, dict) or set(fn) != {"name", "params", "result"}:
                raise ComponentRequestError("Each interface function requires exactly name, params and result.")
            fn_name = _text(fn["name"], "interface.function.name", maximum=64)
            if not IDENTIFIER_RE.fullmatch(fn_name) or fn_name in seen_function_names:
                raise ComponentRequestError("Interface function names must be unique lower_snake_case identifiers.")
            seen_function_names.add(fn_name)
            params_input = fn["params"]
            if not isinstance(params_input, list) or len(params_input) > MAX_PARAMETERS:
                raise ComponentRequestError("Interface function params must be a list of at most 16 entries.")
            params = []
            seen_param_names = set()
            for param in params_input:
                if not isinstance(param, dict) or set(param) != {"name", "type"}:
                    raise ComponentRequestError("Each interface parameter requires exactly name and type.")
                param_name = _text(param["name"], "interface.parameter.name", maximum=64)
                param_type = param["type"]
                if not IDENTIFIER_RE.fullmatch(param_name) or param_name in seen_param_names:
                    raise ComponentRequestError("Interface parameter names must be unique lower_snake_case identifiers.")
                if not isinstance(param_type, str) or param_type not in INTERFACE_TYPES:
                    raise ComponentRequestError("Unsupported interface parameter type.")
                seen_param_names.add(param_name)
                params.append({"name": param_name, "type": param_type})
            result_type = fn["result"]
            if not isinstance(result_type, str) or result_type not in INTERFACE_TYPES | {"unit"}:
                raise ComponentRequestError("Unsupported interface result type.")
            functions.append({"name": fn_name, "params": params, "result": result_type})
        interface = {"name": interface_name, "version": "1", "functions": functions}

    types_input = payload.get("types", [])
    if not isinstance(types_input, list) or len(types_input) > MAX_TYPES:
        raise ComponentRequestError("types must be a list of at most 32 structures.")
    types = []
    seen_type_names = set()
    for item in types_input:
        if not isinstance(item, dict) or set(item) != {"name", "fields"}:
            raise ComponentRequestError("Each type requires exactly name and fields.")
        type_name = _text(item["name"], "type.name", maximum=64)
        if not TYPE_NAME_RE.fullmatch(type_name) or type_name in seen_type_names:
            raise ComponentRequestError("Type names must be unique PascalCase identifiers.")
        seen_type_names.add(type_name)
        fields_input = item["fields"]
        if not isinstance(fields_input, list) or not fields_input or len(fields_input) > MAX_TYPE_FIELDS:
            raise ComponentRequestError("Each structure must define 1–32 fields.")
        fields = []
        seen_field_names = set()
        for field in fields_input:
            if not isinstance(field, dict) or set(field) != {"name", "type"}:
                raise ComponentRequestError("Each type field requires exactly name and type.")
            field_name = _text(field["name"], "type.field.name", maximum=64)
            field_type = field["type"]
            if not IDENTIFIER_RE.fullmatch(field_name) or field_name in seen_field_names:
                raise ComponentRequestError("Field names must be unique lower_snake_case identifiers.")
            if not isinstance(field_type, str) or field_type not in INTERFACE_TYPES:
                raise ComponentRequestError("Unsupported native structure field type.")
            seen_field_names.add(field_name)
            fields.append({"name": field_name, "type": field_type})
        types.append({"name": type_name, "fields": fields})

    operations_input = payload.get("operations", [])
    if not isinstance(operations_input, list) or len(operations_input) > MAX_INTERFACE_FUNCTIONS:
        raise ComponentRequestError("operations must be a list of at most 64 pure operations.")
    interface_by_name = {fn["name"]: fn for fn in interface["functions"]}
    operations = []
    seen_operations = set()
    for operation in operations_input:
        if not isinstance(operation, dict) or set(operation) != {"function", "kind", "params"}:
            raise ComponentRequestError("Each operation requires exactly function, kind and params.")
        function_name = operation["function"]
        operation_kind = operation["kind"]
        if not isinstance(function_name, str) or function_name not in interface_by_name or function_name in seen_operations:
            raise ComponentRequestError("Operation must target one unique declared interface function.")
        if not isinstance(operation_kind, str) or operation_kind not in {"identity", "is_nonzero", "equals", "return_zero"}:
            raise ComponentRequestError("Unsupported pure operation kind.")
        params_map = operation["params"]
        if not isinstance(params_map, list) or any(not isinstance(x, str) for x in params_map):
            raise ComponentRequestError("Operation params must be a list of parameter names.")
        fn = interface_by_name[function_name]
        fn_params = fn["params"]
        param_names = [p["name"] for p in fn_params]
        param_types = [p["type"] for p in fn_params]
        result_type = fn["result"]
        if operation_kind == "identity":
            valid = len(fn_params) == 1 and param_types[0] == result_type and params_map == param_names
        elif operation_kind == "is_nonzero":
            valid = len(fn_params) == 1 and param_types[0] in {"u32", "u64", "i32", "i64"} and result_type == "bool" and params_map == param_names
        elif operation_kind == "equals":
            valid = len(fn_params) == 2 and param_types[0] == param_types[1] and result_type == "bool" and params_map == param_names
        else:
            valid = len(fn_params) == 0 and result_type in {"u32", "u64", "i32", "i64"} and params_map == []
        if not valid:
            raise ComponentRequestError("Operation kind does not match its function signature.")
        seen_operations.add(function_name)
        operations.append({"function": function_name, "kind": operation_kind, "params": params_map})

    if operations and seen_operations != set(interface_by_name):
        raise ComponentRequestError("When operations are supplied, every interface function must have one implementation.")

    spec = {
        "schema_version": 1,
        "component": {
            "component_id": component_id,
            "name": name,
            "purpose": purpose,
            "kind": kind,
            "language": language,
        },
        "requirements": {
            "features": features,
            "acceptance_criteria": criteria,
        },
        "interface": interface,
        "types": types,
        "operations": operations,
        "dependencies": sorted(
            normalized_dependencies,
            key=lambda d: (d["component_id"], d["version"], d["api_version"]),
        ),
        "security": {
            "requested_permissions": permissions,
            "declared_effects": effects,
            "permission_grants_performed": False,
        },
        "generation": {
            "source_generation_performed": False,
            "build_performed": False,
            "tests_executed": False,
            "installation_performed": False,
            "activation_performed": False,
            "code_executed": False,
        },
    }
    canonical = json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    spec["request_sha256"] = hashlib.sha256(canonical).hexdigest()
    return spec


def load_request(path: str | Path) -> dict:
    source = Path(path).expanduser()
    if source.is_symlink() or not source.is_file():
        raise ComponentRequestError("Request path must be a regular non-symlink file.")
    if source.stat().st_size > MAX_REQUEST_BYTES:
        raise ComponentRequestError("Request exceeds the maximum size.")
    try:
        raw = source.read_text(encoding="utf-8")
        payload = json.loads(raw)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        raise ComponentRequestError("Request must be valid UTF-8 JSON.") from exc
    return normalize_request(payload)


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a declarative ALPHA component request.")
    parser.add_argument("request_json")
    parser.add_argument("--output")
    args = parser.parse_args()
    try:
        spec = load_request(args.request_json)
    except (ComponentRequestError, OSError, ValueError) as exc:
        parser.error(str(exc))
    rendered = json.dumps(spec, ensure_ascii=False, indent=2)
    if args.output:
        target = Path(args.output).expanduser()
        if not target.is_absolute() or target.is_symlink():
            parser.error("Output must be an absolute non-symbolic-link path.")
        target.write_text(rendered + "\n", encoding="utf-8")
    print(rendered)
    print("REQUEST_VALIDATED only: no source generation, build, tests, install, activation, execution, or grants.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
