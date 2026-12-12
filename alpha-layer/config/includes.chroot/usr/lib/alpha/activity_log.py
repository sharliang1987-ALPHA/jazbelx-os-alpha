#!/usr/bin/env python3
"""Bounded, privacy-conscious activity journal for Alpha components.

This module records only events explicitly submitted by trusted Alpha components.
It does not inspect process arguments, window titles, keystrokes, or user content.
"""
from __future__ import annotations

import argparse
import fcntl
import json
import os
import re
import time
from pathlib import Path
from typing import Any

MAX_BYTES = 256 * 1024
MAX_EVENTS = 1000
MAX_MESSAGE = 240
MAX_SOURCE = 48
DEFAULT_DIR = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state")) / "alpha"
ALLOWED_CATEGORIES = {"system", "application", "service", "agent", "security"}
ALLOWED_SEVERITIES = {"info", "warning", "error", "success"}
_SECRET_PATTERNS = (
    re.compile(r"(?i)\b(password|passwd|token|api[_ -]?key|secret|authorization)\s*[:=]\s*[^\s,;]+"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]+"),
)


def _clean(value: Any, limit: int) -> str:
    text = str(value)
    text = "".join(ch if ch >= " " and ch != "\x7f" else " " for ch in text)
    for pattern in _SECRET_PATTERNS:
        text = pattern.sub(r"\1=[REDACTED]" if "Bearer" not in pattern.pattern else "Bearer [REDACTED]", text)
    return " ".join(text.split())[:limit]


def _journal_path(path: str | os.PathLike[str] | None = None) -> Path:
    return Path(path) if path is not None else DEFAULT_DIR / "activity.jsonl"


def record_event(
    category: str,
    source: str,
    message: str,
    severity: str = "info",
    *,
    path: str | os.PathLike[str] | None = None,
    timestamp: float | None = None,
) -> dict[str, Any]:
    """Append one sanitized event and rotate the journal within a fixed size bound."""
    if category not in ALLOWED_CATEGORIES:
        raise ValueError("unsupported activity category")
    if severity not in ALLOWED_SEVERITIES:
        raise ValueError("unsupported activity severity")
    event = {
        "timestamp": round(time.time() if timestamp is None else float(timestamp), 3),
        "category": category,
        "severity": severity,
        "source": _clean(source, MAX_SOURCE),
        "message": _clean(message, MAX_MESSAGE),
    }
    target = _journal_path(path)
    target.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock_path = target.with_suffix(target.suffix + ".lock")
    with lock_path.open("a", encoding="utf-8") as lock:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
        with target.open("a+", encoding="utf-8") as stream:
            stream.seek(0, os.SEEK_END)
            stream.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\\n")
            stream.flush()
            os.fsync(stream.fileno())
            if stream.tell() > MAX_BYTES:
                stream.seek(0)
                retained = stream.readlines()[-MAX_EVENTS:]
                while retained and sum(len(line.encode("utf-8")) for line in retained) > MAX_BYTES:
                    retained.pop(0)
                temp = target.with_suffix(target.suffix + ".tmp")
                with temp.open("w", encoding="utf-8") as rotated:
                    rotated.writelines(retained)
                    rotated.flush()
                    os.fsync(rotated.fileno())
                os.replace(temp, target)
        fcntl.flock(lock.fileno(), fcntl.LOCK_UN)
    try:
        target.chmod(0o600)
    except OSError:
        pass
    return event


def read_events(
    limit: int = 100,
    *,
    path: str | os.PathLike[str] | None = None,
) -> list[dict[str, Any]]:
    """Return newest valid events first; tolerate a missing or partially written file."""
    if not isinstance(limit, int) or limit < 1 or limit > MAX_EVENTS:
        raise ValueError(f"limit must be between 1 and {MAX_EVENTS}")
    target = _journal_path(path)
    try:
        with target.open("r", encoding="utf-8") as stream:
            lines = stream.readlines()[-limit:]
    except FileNotFoundError:
        return []
    events = []
    for line in reversed(lines):
        try:
            item = json.loads(line)
            if isinstance(item, dict) and {"timestamp", "category", "severity", "source", "message"} <= item.keys():
                events.append(item)
        except (json.JSONDecodeError, TypeError):
            continue
    return events


def main() -> int:
    parser = argparse.ArgumentParser(description="Registrar eventos explícitos de Alpha.")
    parser.add_argument("category", choices=sorted(ALLOWED_CATEGORIES))
    parser.add_argument("source")
    parser.add_argument("message")
    parser.add_argument("--severity", choices=sorted(ALLOWED_SEVERITIES), default="info")
    args = parser.parse_args()
    record_event(args.category, args.source, args.message, args.severity)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
