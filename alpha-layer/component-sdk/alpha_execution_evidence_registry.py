"""Append-only intake for *unverified* ALPHA test execution claims.

This module does not execute tests and does not authenticate a runner. Records
remain claims until a future Guardian/runtime attestation verifier exists.
"""
from __future__ import annotations

import fcntl
import hashlib
import json
import os
import re
import stat
import tempfile
from pathlib import Path
from typing import Any


MAX_REGISTRY_BYTES = 16 * 1024 * 1024
MAX_RECORDS = 100_000
MAX_CASES = 10_000
_DIGEST = re.compile(r"[0-9a-f]{64}")
_TOP_KEYS = {
    "schema_version", "receipt_type", "execution_id", "execution_request_sha256",
    "component_id", "component_version", "component_source_sha256",
    "generation_manifest_sha256", "acceptance_plan_sha256", "validated_design_sha256",
    "runner_id", "runtime_id", "isolation_profile_id", "observed_at_utc",
    "duration_ms", "exit_code", "case_results", "stdout_sha256", "stderr_sha256",
    "artifact_sha256",
}
_CASE_KEYS = {"test_case_id", "status", "duration_ms", "diagnostic_sha256"}
_RECORD_KEYS = _TOP_KEYS | {
    "evidence_status", "execution_claimed", "runner_identity_verified",
    "runtime_attestation_verified", "isolation_attested", "guardian_admission_verified",
    "results_verified", "coverage_established", "approval_status", "evidence_id",
}


class ExecutionEvidenceError(ValueError):
    """An execution claim is malformed, conflicting, or unsafe to persist."""


def _canonical(value: Any) -> bytes:
    try:
        return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise ExecutionEvidenceError("Execution claim is not canonical JSON.") from exc


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value)).hexdigest()


def _require_digest(value: Any, label: str) -> str:
    if not isinstance(value, str) or not _DIGEST.fullmatch(value):
        raise ExecutionEvidenceError(f"{label} must be a lowercase SHA-256 digest.")
    return value


def create_unverified_execution_claim(receipt: dict[str, Any]) -> dict[str, Any]:
    """Validate shape and bind hashes; deliberately make no authenticity claim."""
    if not isinstance(receipt, dict) or set(receipt) != _TOP_KEYS:
        raise ExecutionEvidenceError("Execution receipt fields do not match schema v1.")
    if type(receipt["schema_version"]) is not int or receipt["schema_version"] != 1:
        raise ExecutionEvidenceError("Unsupported execution receipt schema.")
    if receipt["receipt_type"] != "alpha-test-execution-receipt-claim":
        raise ExecutionEvidenceError("Unsupported execution receipt type.")
    for field in ("execution_id", "component_id", "component_version", "runner_id", "runtime_id", "isolation_profile_id", "observed_at_utc"):
        value = receipt[field]
        if not isinstance(value, str) or not value or value != value.strip():
            raise ExecutionEvidenceError(f"{field} must be a non-empty exact string.")
    for field in (
        "execution_request_sha256", "component_source_sha256", "generation_manifest_sha256",
        "acceptance_plan_sha256", "validated_design_sha256", "stdout_sha256", "stderr_sha256",
    ):
        _require_digest(receipt[field], field)
    if type(receipt["duration_ms"]) is not int or not 0 <= receipt["duration_ms"] <= 86_400_000:
        raise ExecutionEvidenceError("Execution duration is outside its bounds.")
    if receipt["exit_code"] is not None and type(receipt["exit_code"]) is not int:
        raise ExecutionEvidenceError("Exit code must be an integer or null.")
    cases = receipt["case_results"]
    if not isinstance(cases, list) or not cases or len(cases) > MAX_CASES:
        raise ExecutionEvidenceError("Case result list is empty or exceeds its limit.")
    seen = set()
    normalized_cases = []
    for case in cases:
        if not isinstance(case, dict) or set(case) != _CASE_KEYS:
            raise ExecutionEvidenceError("Case result fields do not match schema v1.")
        case_id = case["test_case_id"]
        if not isinstance(case_id, str) or not case_id or case_id in seen:
            raise ExecutionEvidenceError("Test case identity is invalid or duplicated.")
        seen.add(case_id)
        if not isinstance(case["status"], str) or case["status"] not in {"passed", "failed", "skipped", "error"}:
            raise ExecutionEvidenceError("Unsupported test case status.")
        if type(case["duration_ms"]) is not int or not 0 <= case["duration_ms"] <= receipt["duration_ms"]:
            raise ExecutionEvidenceError("Test case duration is invalid.")
        _require_digest(case["diagnostic_sha256"], "Case diagnostic digest")
        normalized_cases.append(dict(case))
    artifacts = receipt["artifact_sha256"]
    if not isinstance(artifacts, list) or len(artifacts) > 1024:
        raise ExecutionEvidenceError("Artifact digest list is invalid.")
    if any(not isinstance(value, str) for value in artifacts):
        raise ExecutionEvidenceError("Artifact digest list must contain strings.")
    if len(set(artifacts)) != len(artifacts):
        raise ExecutionEvidenceError("Artifact digest list contains duplicates.")
    for value in artifacts:
        _require_digest(value, "Artifact digest")
    payload = dict(receipt)
    payload["case_results"] = normalized_cases
    payload["artifact_sha256"] = sorted(artifacts)
    payload.update({
        "evidence_status": "unverified_execution_claim",
        "execution_claimed": True,
        "runner_identity_verified": False,
        "runtime_attestation_verified": False,
        "isolation_attested": False,
        "guardian_admission_verified": False,
        "results_verified": False,
        "coverage_established": False,
        "approval_status": "not_approved",
    })
    payload["evidence_id"] = _digest(payload)
    return payload


def _load(path: Path) -> dict[str, Any]:
    if path.is_symlink():
        raise ExecutionEvidenceError("Execution evidence registry must not be a symbolic link.")
    if not path.exists():
        return {"schema_version": 1, "records": []}
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > MAX_REGISTRY_BYTES:
        raise ExecutionEvidenceError("Execution evidence registry is not a regular file or exceeds its limit.")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ExecutionEvidenceError("Execution evidence registry is not valid UTF-8 JSON.") from exc
    if not isinstance(document, dict) or set(document) != {"schema_version", "records"}:
        raise ExecutionEvidenceError("Execution evidence registry structure is invalid.")
    if type(document["schema_version"]) is not int or document["schema_version"] != 1:
        raise ExecutionEvidenceError("Unsupported execution evidence registry schema.")
    records = document["records"]
    if not isinstance(records, list) or len(records) > MAX_RECORDS:
        raise ExecutionEvidenceError("Execution evidence record list is invalid.")
    seen = set()
    for record in records:
        if (not isinstance(record, dict) or set(record) != _RECORD_KEYS
                or record.get("evidence_status") != "unverified_execution_claim"
                or record.get("execution_claimed") is not True):
            raise ExecutionEvidenceError("Registry contains a malformed or non-claim record.")
        evidence_id = record.get("evidence_id")
        payload = dict(record)
        payload.pop("evidence_id", None)
        if evidence_id in seen or evidence_id != _digest(payload):
            raise ExecutionEvidenceError("Registry contains a duplicate or invalid evidence ID.")
        if any(record.get(field) is not False for field in (
            "runner_identity_verified", "runtime_attestation_verified", "isolation_attested",
            "guardian_admission_verified", "results_verified", "coverage_established",
        )) or record.get("approval_status") != "not_approved":
            raise ExecutionEvidenceError("Unverified claim cannot assert trust, coverage, or approval.")
        seen.add(evidence_id)
    return document


def register_unverified_execution_claim(registry_path: str | Path, receipt: dict[str, Any]) -> dict[str, Any]:
    """Append a structurally valid claim; never upgrades it to verified evidence."""
    record = create_unverified_execution_claim(receipt)
    path = Path(registry_path).expanduser()
    if not path.is_absolute():
        raise ExecutionEvidenceError("Execution evidence registry path must be absolute.")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink() or path.is_symlink():
        raise ExecutionEvidenceError("Execution evidence registry path must not traverse a symbolic link.")
    lock_path = path.with_name(path.name + ".lock")
    flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0)
    lock_fd = os.open(lock_path, flags, 0o600)
    try:
        os.fchmod(lock_fd, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        document = _load(path)
        for existing in document["records"]:
            if existing["evidence_id"] == record["evidence_id"]:
                if existing == record:
                    return existing
                raise ExecutionEvidenceError("Execution evidence ID collision.")
        if len(document["records"]) >= MAX_RECORDS:
            raise ExecutionEvidenceError("Execution evidence record limit reached.")
        document["records"].append(record)
        document["records"].sort(key=lambda item: item["evidence_id"])
        fd, temporary = tempfile.mkstemp(prefix=".alpha-execution-evidence-", dir=str(path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                os.fchmod(stream.fileno(), 0o600)
                json.dump(document, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                stream.write("\n")
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, path)
            directory_fd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
        return record
    finally:
        fcntl.flock(lock_fd, fcntl.LOCK_UN)
        os.close(lock_fd)


def list_execution_claims(registry_path: str | Path) -> list[dict[str, Any]]:
    """Return claims after validating the registry; no trust upgrade is performed."""
    path = Path(registry_path).expanduser()
    if not path.is_absolute():
        raise ExecutionEvidenceError("Execution evidence registry path must be absolute.")
    return _load(path)["records"]
