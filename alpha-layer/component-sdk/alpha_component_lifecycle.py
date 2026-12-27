"""Append-only, evidence-gated lifecycle ledger for ALPHA components.

This ledger records claims and evidence references; it never builds, installs,
activates, executes, or grants capabilities.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from alpha_component_registry import list_components

SCHEMA = 1
MAX_LEDGER_BYTES = 16 * 1024 * 1024
MAX_EVENTS = 50_000
STATES = {
    "REGISTERED", "BUILD_PENDING", "BUILT", "TESTED",
    "APPROVED", "INTEGRATED", "ACTIVE", "DISABLED", "ROLLED_BACK",
}
INITIAL = "REGISTERED"
TRANSITIONS = {
    "REGISTERED": {"BUILD_PENDING"},
    "BUILD_PENDING": {"BUILT"},
    "BUILT": {"TESTED"},
    "TESTED": {"APPROVED"},
    "APPROVED": {"INTEGRATED"},
    "INTEGRATED": {"ACTIVE"},
    "ACTIVE": {"DISABLED", "ROLLED_BACK"},
    "DISABLED": {"ACTIVE", "ROLLED_BACK"},
    "ROLLED_BACK": {"BUILD_PENDING"},
}
EVIDENCE_REQUIRED = {
    "BUILT": {"artifact", "build_record"},
    "TESTED": {"test_report"},
    "APPROVED": {"approval_record"},
    "INTEGRATED": {"integration_record"},
    "ACTIVE": {"activation_record"},
    "DISABLED": {"deactivation_record"},
    "ROLLED_BACK": {"rollback_record"},
}
HEX64 = re.compile(r"^[0-9a-f]{64}$")


class LifecycleError(ValueError):
    pass


def _digest_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _load(path: Path) -> dict:
    if path.is_symlink():
        raise LifecycleError("Lifecycle ledger must not be a symbolic link.")
    if not path.exists():
        return {"schema_version": SCHEMA, "events": []}
    if not path.is_file() or path.stat().st_size > MAX_LEDGER_BYTES:
        raise LifecycleError("Lifecycle ledger is not a regular file or exceeds 16 MiB.")
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LifecycleError("Lifecycle ledger is invalid UTF-8 JSON.") from exc
    if not isinstance(data, dict) or set(data) != {"schema_version", "events"}:
        raise LifecycleError("Lifecycle ledger structure is invalid.")
    if type(data["schema_version"]) is not int or data["schema_version"] != SCHEMA:
        raise LifecycleError("Unsupported lifecycle ledger schema.")
    if not isinstance(data["events"], list) or len(data["events"]) > MAX_EVENTS:
        raise LifecycleError("Lifecycle event list is invalid or too large.")
    for event in data["events"]:
        required = {
            "sequence", "component_id", "version", "source_sha256",
            "state", "previous_state", "evidence", "actor", "recorded_at",
        }
        if not isinstance(event, dict) or set(event) != required:
            raise LifecycleError("Lifecycle event has an invalid structure.")
        if event["state"] not in STATES:
            raise LifecycleError("Lifecycle event contains an unknown state.")
        if not isinstance(event["source_sha256"], str) or not HEX64.fullmatch(event["source_sha256"]):
            raise LifecycleError("Lifecycle event contains an invalid source digest.")
    return data


def _atomic_write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.parent.is_symlink():
        raise LifecycleError("Ledger parent directory must not be a symbolic link.")
    fd, tmp = tempfile.mkstemp(prefix=".alpha-lifecycle-", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            os.fchmod(stream.fileno(), 0o600)
            json.dump(data, stream, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
        dfd = os.open(path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
        try:
            os.fsync(dfd)
        finally:
            os.close(dfd)
    finally:
        try:
            os.unlink(tmp)
        except FileNotFoundError:
            pass


def _current(events: list[dict], component_id: str, version: str, digest: str) -> str | None:
    matches = [
        e for e in events
        if e["component_id"] == component_id
        and e["version"] == version
        and e["source_sha256"] == digest
    ]
    return matches[-1]["state"] if matches else None


def _validate_built_evidence(base: Path, component_id: str, version: str, source_sha256: str) -> None:
    def load(name: str) -> dict:
        path = base / (name + ".json")
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise LifecycleError(name + ".json must be valid UTF-8 JSON.") from exc
        if not isinstance(value, dict):
            raise LifecycleError(name + ".json must contain a JSON object.")
        return value

    artifact = load("artifact")
    for key, expected in {"schema_version": 1, "component_id": component_id, "version": version, "source_sha256": source_sha256}.items():
        if artifact.get(key) != expected:
            raise LifecycleError("Artifact evidence does not match registered " + key + ".")
    digest = artifact.get("artifact_sha256")
    if not isinstance(digest, str) or not HEX64.fullmatch(digest):
        raise LifecycleError("Artifact evidence has an invalid artifact SHA-256.")
    target = artifact.get("target_triple")
    if target not in {"x86_64-unknown-linux-gnu", "aarch64-unknown-linux-gnu"}:
        raise LifecycleError("Artifact evidence has an unsupported target triple.")
    if artifact.get("artifact_format") not in {"elf64", "ar-elf64"}:
        raise LifecycleError("Artifact evidence has an unsupported artifact format.")
    if type(artifact.get("artifact_size")) is not int or artifact["artifact_size"] <= 0:
        raise LifecycleError("Artifact evidence has an invalid artifact size.")
    if artifact.get("build_executed") is not False or artifact.get("artifact_executed") is not False or artifact.get("installed") is not False:
        raise LifecycleError("Artifact verifier evidence must attest no execution or installation.")
    abi_digest = artifact.get("abi_profile_sha256")
    if not isinstance(abi_digest, str) or not HEX64.fullmatch(abi_digest):
        raise LifecycleError("Artifact evidence has an invalid ABI profile digest.")
    build = load("build_record")
    expected_build = {"schema_version": 1, "component_id": component_id, "version": version,
        "source_sha256": source_sha256, "artifact_sha256": digest, "target_triple": target,
        "abi_profile_sha256": abi_digest}
    for key, expected in expected_build.items():
        if build.get(key) != expected:
            raise LifecycleError("Build record does not match artifact evidence: " + key + ".")
    for key in ("build_executed", "isolation_verified", "toolchain_verified"):
        if build.get(key) is not True:
            raise LifecycleError("Build record must attest " + key + "=true.")
    toolchain_digest = build.get("toolchain_sha256")
    if not isinstance(toolchain_digest, str) or not HEX64.fullmatch(toolchain_digest):
        raise LifecycleError("Build record has an invalid toolchain SHA-256.")

def record_transition(
    *,
    component_id: str,
    version: str,
    source_sha256: str,
    target_state: str,
    registry_path: str | Path,
    ledger_path: str | Path,
    evidence_dir: str | Path | None = None,
    actor: str = "local-user",
) -> dict:
    if not HEX64.fullmatch(source_sha256):
        raise LifecycleError("A lowercase SHA-256 source digest is required.")
    if target_state not in STATES:
        raise LifecycleError("Unknown lifecycle state.")
    if not isinstance(actor, str) or not actor.strip() or len(actor) > 128:
        raise LifecycleError("Actor must be a non-empty label of at most 128 characters.")

    registered = [
        r for r in list_components(registry_path)
        if r["component_id"] == component_id
        and r["version"] == version
        and r["source_sha256"] == source_sha256
    ]
    if len(registered) != 1:
        raise LifecycleError("Exact component ID/version/source digest is not present in the component registry.")

    evidence: dict[str, dict] = {}
    required = EVIDENCE_REQUIRED.get(target_state, set())
    if required:
        if evidence_dir is None:
            raise LifecycleError(f"State {target_state} requires evidence files: {sorted(required)}")
        base = Path(evidence_dir).expanduser()
        if base.is_symlink() or not base.is_dir():
            raise LifecycleError("Evidence directory must exist and must not be a symbolic link.")
        for name in sorted(required):
            candidate = base / f"{name}.json"
            if candidate.is_symlink() or not candidate.is_file():
                raise LifecycleError(f"Missing required evidence file: {candidate.name}")
            if candidate.stat().st_size > 1024 * 1024:
                raise LifecycleError("Evidence file exceeds 1 MiB.")
            evidence[name] = {"file": candidate.name, "sha256": _digest_file(candidate)}
        if target_state == "BUILT":
            _validate_built_evidence(base, component_id, version, source_sha256)

    ledger = Path(ledger_path).expanduser()
    ledger.parent.mkdir(parents=True, exist_ok=True)
    lock_path = ledger.with_name(ledger.name + ".lock")
    if lock_path.is_symlink():
        raise LifecycleError("Lifecycle lock must not be a symbolic link.")
    lock_fd = os.open(lock_path, os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0), 0o600)
    try:
        os.fchmod(lock_fd, 0o600)
        fcntl.flock(lock_fd, fcntl.LOCK_EX)
        data = _load(ledger)
        previous = _current(data["events"], component_id, version, source_sha256)
        if previous is None:
            if target_state != INITIAL:
                raise LifecycleError("First lifecycle event must be REGISTERED.")
        elif target_state not in TRANSITIONS.get(previous, set()):
            raise LifecycleError(f"Invalid lifecycle transition: {previous} -> {target_state}.")
        if len(data["events"]) >= MAX_EVENTS:
            raise LifecycleError("Lifecycle event limit reached.")
        event = {
            "sequence": len(data["events"]) + 1,
            "component_id": component_id,
            "version": version,
            "source_sha256": source_sha256,
            "state": target_state,
            "previous_state": previous,
            "evidence": evidence,
            "actor": actor.strip(),
            "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }
        data["events"].append(event)
        _atomic_write(ledger, data)
        return event
    finally:
        os.close(lock_fd)


def list_lifecycle(ledger_path: str | Path) -> list[dict]:
    return list(_load(Path(ledger_path).expanduser())["events"])


def main() -> int:
    parser = argparse.ArgumentParser(description="Record evidence-gated ALPHA component lifecycle transitions.")
    sub = parser.add_subparsers(dest="command", required=True)
    add = sub.add_parser("transition")
    add.add_argument("--id", required=True, dest="component_id")
    add.add_argument("--version", required=True)
    add.add_argument("--sha256", required=True)
    add.add_argument("--to", required=True, dest="target_state", choices=sorted(STATES))
    add.add_argument("--registry", required=True)
    add.add_argument("--ledger", required=True)
    add.add_argument("--evidence-dir")
    add.add_argument("--actor", default="local-user")
    show = sub.add_parser("list")
    show.add_argument("--ledger", required=True)
    args = parser.parse_args()
    try:
        if args.command == "transition":
            result = record_transition(
                component_id=args.component_id,
                version=args.version,
                source_sha256=args.sha256,
                target_state=args.target_state,
                registry_path=args.registry,
                ledger_path=args.ledger,
                evidence_dir=args.evidence_dir,
                actor=args.actor,
            )
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(json.dumps(list_lifecycle(args.ledger), ensure_ascii=False, indent=2))
    except (LifecycleError, OSError, ValueError) as exc:
        parser.error(str(exc))
    print("Ledger only: no build, install, activation, execution, rollback action, or permission grant was performed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
