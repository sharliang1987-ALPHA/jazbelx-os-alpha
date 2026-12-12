#!/usr/bin/env python3
"""Local append-only event journal for ALPHA Command Center.

The journal stores bounded operational metadata only. It is not a security
boundary against root and does not collect arbitrary process output or secrets.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

STATE_HOME = Path(os.environ.get("XDG_STATE_HOME", str(Path.home() / ".local" / "state")))\nDEFAULT_PATH = Path(os.environ.get("ALPHA_EVENT_JOURNAL", str(STATE_HOME / "alpha-os" / "events.jsonl")))
MAX_RECORD_BYTES = 8192
MAX_READ_EVENTS = 500
ALLOWED_SEVERITIES = {"debug", "info", "notice", "warning", "error", "critical"}
ALLOWED_STATUSES = {"observed", "started", "running", "completed", "failed", "blocked", "pending"}
ALLOWED_SOURCES = {
    "system", "resource-manager", "session", "command-policy",
    "alpha-agent", "cloud", "security", "installer", "user",
}
ALLOWED_TYPES = {
    "system.health", "resource.sample", "process.state", "service.state",
    "job.state", "agent.state", "command.requested", "command.approved",
    "command.denied", "command.completed", "security.alert", "cloud.state",
    "session.state", "system.notice",
}
SENSITIVE_KEYS = {
    "password", "token", "secret", "authorization", "credential",
    "transcript", "audio", "microphone", "private_key",
}


def _is_sensitive_key(value: Any) -> bool:
    normalized = str(value).lower().replace("-", "_")
    return any(term in normalized for term in SENSITIVE_KEYS)


def _short_text(value: Any, field: str, limit: int = 240) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"invalid-{field}")
    cleaned = " ".join(value.split())
    if len(cleaned) > limit:
        raise ValueError(f"{field}-too-long")
    return cleaned


def normalize_event(document: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(document, dict):
        raise ValueError("event-must-be-an-object")
    forbidden = {str(key) for key in document if _is_sensitive_key(key)}
    if forbidden:
        raise ValueError("sensitive-field-not-accepted")
    source = document.get("source")
    event_type = document.get("event_type")
    severity = document.get("severity", "info")
    status = document.get("status", "observed")
    if source not in ALLOWED_SOURCES:
        raise ValueError("unsupported-event-source")
    if event_type not in ALLOWED_TYPES:
        raise ValueError("unsupported-event-type")
    if severity not in ALLOWED_SEVERITIES:
        raise ValueError("invalid-severity")
    if status not in ALLOWED_STATUSES:
        raise ValueError("invalid-status")

    event: dict[str, Any] = {
        "schema_version": 1,
        "event_id": str(uuid.uuid4()),
        "timestamp_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "source": source,
        "event_type": event_type,
        "severity": severity,
        "status": status,
        "summary": _short_text(document.get("summary"), "summary"),
    }
    for field in ("device_id", "correlation_id", "job_id", "approval_id"):
        value = document.get(field)
        if value is not None:
            event[field] = _short_text(value, field, 128)
    details = document.get("details")
    if details is not None:
        if not isinstance(details, dict) or len(details) > 12:
            raise ValueError("details-must-be-a-small-object")
        clean_details: dict[str, str | int | float | bool | None] = {}
        for key, value in details.items():
            if not isinstance(key, str) or _is_sensitive_key(key):
                raise ValueError("sensitive-or-invalid-detail-key")
            if not key.replace("_", "").isalnum() or len(key) > 40:
                raise ValueError("invalid-detail-key")
            if isinstance(value, str):
                clean_details[key] = _short_text(value, f"details.{key}", 120)
            elif value is None or isinstance(value, (bool, int, float)):
                clean_details[key] = value
            else:
                raise ValueError("detail-values-must-be-scalars")
        event["details"] = clean_details

    encoded = (json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
    if len(encoded) > MAX_RECORD_BYTES:
        raise ValueError("event-record-too-large")
    return event


def append_event(document: dict[str, Any], path: Path = DEFAULT_PATH) -> dict[str, Any]:
    event = normalize_event(document)
    path = Path(path)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.is_symlink():
        raise ValueError("journal-path-must-not-be-a-symlink")
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as stream:
            fd = -1
            fcntl.flock(stream.fileno(), fcntl.LOCK_EX)
            stream.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
            stream.flush()
            os.fsync(stream.fileno())
            fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
    finally:
        if fd >= 0:
            os.close(fd)
    return event


def read_recent(path: Path = DEFAULT_PATH, limit: int = 50) -> list[dict[str, Any]]:
    if not isinstance(limit, int) or limit < 1 or limit > MAX_READ_EVENTS:
        raise ValueError(f"limit-must-be-between-1-and-{MAX_READ_EVENTS}")
    path = Path(path)
    if path.is_symlink():
        raise ValueError("journal-path-must-not-be-a-symlink")
    try:
        with path.open("r", encoding="utf-8") as stream:
            lines = stream.readlines()[-limit:]
    except FileNotFoundError:
        return []
    events = []
    for line in lines:
        try:
            item = json.loads(line)
            if isinstance(item, dict) and item.get("schema_version") == 1:
                events.append(item)
        except json.JSONDecodeError:
            continue
    return events


def main() -> int:
    parser = argparse.ArgumentParser(description="Leer o registrar eventos locales de ALPHA OS.")
    parser.add_argument("--journal", type=Path, default=DEFAULT_PATH)
    parser.add_argument("--read", action="store_true", help="Mostrar eventos recientes.")
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args()
    try:
        if args.read:
            print(json.dumps(read_recent(args.journal, args.limit), ensure_ascii=False, indent=2))
        else:
            document = json.load(sys.stdin)
            print(json.dumps(append_event(document, args.journal), ensure_ascii=False))
        return 0
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
