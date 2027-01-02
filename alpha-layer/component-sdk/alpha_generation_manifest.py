"""Create a deterministic provenance manifest for generated component artifacts.

The manifest records only files emitted by the constrained SDK generators. It
does not claim semantic coverage, compiler validation, test execution, or trust.
"""
from __future__ import annotations

import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any


MANIFEST_NAME = "alpha-generation-manifest.json"
MANIFEST_SCHEMA_VERSION = 1
GENERATOR_CONTRACT_VERSION = "1"


class GenerationManifestError(ValueError):
    """A generated artifact cannot be safely described."""


def _sha256_file(path: Path) -> tuple[str, int]:
    try:
        info = path.lstat()
    except OSError as exc:
        raise GenerationManifestError("Generated artifact is missing or inaccessible.") from exc
    if not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode):
        raise GenerationManifestError("Generated artifact must be a regular non-symlink file.")
    digest = hashlib.sha256()
    size = 0
    try:
        with path.open("rb") as stream:
            while True:
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                digest.update(chunk)
    except OSError as exc:
        raise GenerationManifestError("Generated artifact could not be read.") from exc
    return digest.hexdigest(), size


def _artifact_record(component_root: Path, *, generator_id: str,
                     generated_file: str | Path, input_ref: str,
                     reported_sha256: str | None) -> dict[str, Any]:
    candidate = Path(generated_file)
    if not candidate.is_absolute():
        candidate = component_root / candidate
    try:
        candidate_info = candidate.lstat()
    except OSError as exc:
        raise GenerationManifestError("Generated artifact is missing or inaccessible.") from exc
    if not stat.S_ISREG(candidate_info.st_mode) or stat.S_ISLNK(candidate_info.st_mode):
        raise GenerationManifestError("Generated artifact must be a regular non-symlink file.")
    try:
        resolved = candidate.resolve(strict=True)
        relative = resolved.relative_to(component_root)
    except (OSError, ValueError) as exc:
        raise GenerationManifestError("Generated artifact must resolve inside the component root.") from exc
    if not relative.parts or relative.parts[0] not in {"src", "tests"}:
        raise GenerationManifestError("Generated artifacts must be under src/ or tests/.")
    digest, size = _sha256_file(resolved)
    if reported_sha256 is not None and reported_sha256 != digest:
        raise GenerationManifestError("Generator-reported digest does not match the generated file.")
    return {
        "artifact_id": generator_id,
        "path": relative.as_posix(),
        "sha256": digest,
        "size_bytes": size,
        "generator": {
            "id": generator_id,
            "contract_version": GENERATOR_CONTRACT_VERSION,
        },
        "input_reference": input_ref,
        "execution_status": "generated_not_executed",
    }


def create_generation_manifest(*, component_dir: str | Path,
                               request: dict[str, Any],
                               specification: dict[str, Any],
                               interface_result: dict[str, Any],
                               types_result: dict[str, Any] | None = None,
                               operations_result: dict[str, Any] | None = None,
                               test_plan_result: dict[str, Any] | None = None) -> dict[str, Any]:
    """Hash actual generator outputs and bind them to request/specification digests."""
    supplied = Path(component_dir).expanduser()
    if supplied.is_symlink():
        raise GenerationManifestError("Component directory must not be a symbolic link.")
    root = supplied.resolve(strict=True)
    if not root.is_dir():
        raise GenerationManifestError("Component root must be a directory.")
    if not isinstance(request, dict) or not isinstance(specification, dict):
        raise GenerationManifestError("Normalized request and technical specification are required.")
    request_digest = request.get("request_sha256")
    specification_digest = specification.get("specification_sha256")
    for label, value in (("request", request_digest), ("specification", specification_digest)):
        if not isinstance(value, str) or len(value) != 64 or any(c not in "0123456789abcdef" for c in value):
            raise GenerationManifestError(f"{label} digest is invalid.")
    if specification.get("source_request_sha256") != request_digest:
        raise GenerationManifestError("Specification does not belong to the supplied request.")

    if not isinstance(interface_result, dict) or interface_result.get("status") != "GENERATED_DECLARATIONS":
        raise GenerationManifestError("A successful interface generator result is required.")
    artifact_specs = [
        ("interface", interface_result, "request.interface"),
    ]
    if types_result is not None:
        if not isinstance(types_result, dict) or types_result.get("status") != "GENERATED_TYPE_DECLARATIONS":
            raise GenerationManifestError("Type generator result is invalid.")
        artifact_specs.append(("types", types_result, "request.types"))
    if operations_result is not None:
        if not isinstance(operations_result, dict) or operations_result.get("status") != "GENERATED_PURE_IMPLEMENTATION":
            raise GenerationManifestError("Operation generator result is invalid.")
        artifact_specs.append(("implementation", operations_result, "request.operations"))
    if test_plan_result is not None:
        if not isinstance(test_plan_result, dict) or test_plan_result.get("status") != "GENERATED_ACCEPTANCE_TEST_PLAN":
            raise GenerationManifestError("Acceptance test plan result is invalid.")
        artifact_specs.append(("acceptance-test-plan", test_plan_result, "request.requirements.acceptance_criteria"))

    artifacts = []
    seen_paths = set()
    for generator_id, result, input_ref in artifact_specs:
        artifact = _artifact_record(
            root,
            generator_id=generator_id,
            generated_file=result.get("generated_file", ""),
            input_ref=input_ref,
            reported_sha256=result.get("source_sha256"),
        )
        if artifact["path"] in seen_paths:
            raise GenerationManifestError("Two generators reported the same output path.")
        seen_paths.add(artifact["path"])
        artifacts.append(artifact)

    document: dict[str, Any] = {
        "schema_version": MANIFEST_SCHEMA_VERSION,
        "manifest": "alpha-component-generation-provenance",
        "component_id": (request.get("component") or {}).get("component_id"),
        "source_request_sha256": request_digest,
        "technical_specification_sha256": specification_digest,
        "artifacts": artifacts,
        "traceability": {
            "functional_requirement_ids": [
                item["requirement_id"]
                for item in specification["requirements"]["functional"]
            ],
            "acceptance_criteria": [
                {
                    "criterion_id": item["criterion_id"],
                    "verification_status": "not_verified",
                    "test_obligation": "required",
                    "test_mapping_established": False,
                }
                for item in specification["requirements"]["acceptance"]
            ],
            "test_obligations": [
                {
                    "obligation_id": f"TEST-OBL-{index:03d}",
                    "criterion_id": item["criterion_id"],
                    "criterion_statement": item["statement"],
                    "required_test_kind": "acceptance",
                    "implementation_status": "design_plan_created" if test_plan_result is not None else "not_created",
                    "test_plan_file": Path(test_plan_result["generated_file"]).resolve(strict=True).relative_to(root).as_posix() if test_plan_result is not None else None,
                    "test_case_id": f"AT-{index:03d}" if test_plan_result is not None else None,
                    "executable_test_created": False,
                    "test_execution_performed": False,
                    "coverage_established": False,
                }
                for index, item in enumerate(specification["requirements"]["acceptance"], start=1)
            ],
            "semantic_coverage_claimed": False,
        },
        "validation": {
            "artifact_hashes_computed": True,
            "generator_hashes_cross_checked": True,
            "source_compiled": False,
            "tests_executed": False,
            "runtime_behavior_verified": False,
            "build_execution_permitted": False,
        },
    }
    canonical = json.dumps(document, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    document["manifest_sha256"] = hashlib.sha256(canonical).hexdigest()
    target = root / MANIFEST_NAME
    if target.exists() or target.is_symlink():
        raise GenerationManifestError("Generation manifest already exists; refusing to overwrite.")
    temporary = root / (MANIFEST_NAME + ".tmp")
    if temporary.exists() or temporary.is_symlink():
        raise GenerationManifestError("Temporary manifest path already exists.")
    try:
        with temporary.open("x", encoding="utf-8") as stream:
            json.dump(document, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.link(temporary, target, follow_symlinks=False)
        temporary.unlink()
        directory_fd = os.open(root, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    except OSError as exc:
        temporary.unlink(missing_ok=True)
        raise GenerationManifestError("Generation manifest could not be published atomically.") from exc
    return document
