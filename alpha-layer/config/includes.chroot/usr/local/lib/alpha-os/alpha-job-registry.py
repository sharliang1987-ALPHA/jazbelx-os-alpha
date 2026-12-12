#!/usr/bin/env python3
"""Local, append-only job ledger for ALPHA OS. It records state; it never runs jobs."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import fcntl
import json
import os
import re
import stat
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

STATUSES = {"queued", "accepted", "running", "waiting-for-device", "needs-approval",
            "succeeded", "failed", "cancelled"}
TERMINAL = {"succeeded", "failed", "cancelled"}
TRANSITIONS = {
    "queued": {"accepted", "cancelled", "needs-approval"},
    "accepted": {"running", "waiting-for-device", "needs-approval", "cancelled"},
    "running": {"waiting-for-device", "needs-approval", "succeeded", "failed", "cancelled"},
    "waiting-for-device": {"accepted", "running", "needs-approval", "cancelled"},
    "needs-approval": {"accepted", "cancelled"},
}
SAFE_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")
SAFE_CODE = re.compile(r"^[A-Z0-9_.-]{1,64}$")
MAX_EVENTS = 20000
MAX_FILE_BYTES = 8 * 1024 * 1024


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _clean_label(value, limit=120):
    if not isinstance(value, str):
        raise ValueError("label must be text")
    value = " ".join("".join(c for c in value if c.isprintable()).split())
    if not value or len(value) > limit:
        raise ValueError("label is empty or too long")
    lowered = value.lower()
    if any(x in lowered for x in ("token", "password", "secret", "credential", "private key")):
        raise ValueError("sensitive label rejected")
    return value


def _path(value=None):
    if value:
        return Path(value)
    root = Path(os.environ.get("XDG_STATE_HOME", Path.home() / ".local/state"))
    return root / "alpha-os" / "jobs.jsonl"


def _read_events(path):
    if not path.exists():
        return []
    if path.is_symlink():
        raise ValueError("job ledger symlink rejected")
    if path.stat().st_size > MAX_FILE_BYTES:
        raise ValueError("job ledger exceeds safety limit")
    with path.open("r", encoding="utf-8") as handle:
        lines = handle.readlines()
    if len(lines) > MAX_EVENTS:
        raise ValueError("job ledger exceeds event limit")
    events = []
    for line in lines:
        try:
            event = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            raise ValueError("job ledger contains an invalid record")
        if not isinstance(event, dict):
            raise ValueError("job ledger record must be an object")
        events.append(event)
    return events


def _reduce(events):
    jobs = {}
    for event in events:
        job_id = event.get("job_id")
        if not isinstance(job_id, str) or not SAFE_ID.fullmatch(job_id):
            continue
        kind = event.get("kind")
        if kind == "created":
            if job_id in jobs:
                continue
            jobs[job_id] = {k: event.get(k) for k in (
                "job_id", "correlation_id", "agent_id", "title", "scope",
                "status", "progress", "created_at", "updated_at", "started_at",
                "finished_at", "error_code", "approval_required", "approval_id")}
        elif kind == "updated" and job_id in jobs:
            jobs[job_id].update({k: event.get(k) for k in (
                "status", "progress", "updated_at", "started_at", "finished_at",
                "error_code", "approval_required", "approval_id") if k in event})
    return jobs


@contextmanager
def _transaction(path):
    """Acquire a sidecar lock across read/validate/append state transitions."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    lock_path = path.with_name(path.name + ".lock")
    flags = os.O_CREAT | os.O_RDWR
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(lock_path, flags, 0o600)
    try:
        os.fchmod(fd, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        os.close(fd)


def _append(path, event):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    flags = os.O_WRONLY | os.O_APPEND | os.O_CREAT
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode):
            raise ValueError("job ledger is not a regular file")
        os.fchmod(fd, 0o600)
        fcntl.flock(fd, fcntl.LOCK_EX)
        if info.st_size > MAX_FILE_BYTES:
            raise ValueError("job ledger exceeds safety limit")
        payload = (json.dumps(event, ensure_ascii=True, separators=(",", ":")) + "\n").encode()
        if info.st_size + len(payload) > MAX_FILE_BYTES:
            raise ValueError("job ledger capacity reached")
        with os.fdopen(os.dup(fd), "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
    finally:
        os.close(fd)


def create_job(title, agent_id="alpha-agent", scope="local", correlation_id=None,
               approval_required=False, path=None):
    title = _clean_label(title)
    agent_id = _clean_label(agent_id, 96)
    if scope not in {"local", "cloud"}:
        raise ValueError("scope must be local or cloud")
    correlation_id = correlation_id or str(uuid.uuid4())
    if not SAFE_ID.fullmatch(correlation_id):
        raise ValueError("invalid correlation_id")
    path = _path(path)
    with _transaction(path):
        jobs = _reduce(_read_events(path))
        job_id = str(uuid.uuid4())
        now = _now()
        event = {"kind": "created", "job_id": job_id, "correlation_id": correlation_id,
                 "agent_id": agent_id, "title": title, "scope": scope, "status": "queued",
                 "progress": 0, "created_at": now, "updated_at": now, "started_at": None,
                 "finished_at": None, "error_code": None, "approval_required": bool(approval_required),
                 "approval_id": None}
        if len(jobs) >= 1000:
            raise ValueError("job registry capacity reached")
        _append(path, event)
        return event


def update_job(job_id, status, progress=None, error_code=None, approval_id=None, path=None):
    if not SAFE_ID.fullmatch(job_id or ""):
        raise ValueError("invalid job_id")
    if status not in STATUSES:
        raise ValueError("invalid status")
    path = _path(path)
    with _transaction(path):
        jobs = _reduce(_read_events(path))
        current = jobs.get(job_id)
        if current is None:
            raise ValueError("unknown job_id")
        if current["status"] in TERMINAL or status not in TRANSITIONS.get(current["status"], set()):
            raise ValueError("invalid or terminal state transition")
        if progress is None:
            progress = current["progress"]
        if not isinstance(progress, int) or isinstance(progress, bool) or not 0 <= progress <= 100:
            raise ValueError("progress must be an integer from 0 to 100")
        if progress < current["progress"]:
            raise ValueError("progress cannot move backwards")
        if status == "succeeded" and progress != 100:
            raise ValueError("successful job must report 100 percent")
        if status != "failed" and error_code is not None:
            raise ValueError("error_code is only valid for failed jobs")
        if error_code is not None and not SAFE_CODE.fullmatch(error_code):
            raise ValueError("invalid error_code")
        if status == "needs-approval":
            if not approval_id or not SAFE_ID.fullmatch(approval_id):
                raise ValueError("needs-approval requires an approval_id")
        elif approval_id is not None:
            raise ValueError("approval_id is only valid for needs-approval")
        now = _now()
        event = {"kind": "updated", "job_id": job_id, "status": status, "progress": progress,
                 "updated_at": now, "error_code": error_code,
                 "approval_required": status == "needs-approval",
                 "approval_id": approval_id}
        if status == "running" and current["started_at"] is None:
            event["started_at"] = now
        if status in TERMINAL:
            event["finished_at"] = now
        _append(path, event)
        return {**current, **event}


def list_jobs(path=None, limit=20):
    if not isinstance(limit, int) or not 1 <= limit <= 100:
        raise ValueError("limit must be between 1 and 100")
    jobs = list(_reduce(_read_events(_path(path))).values())
    jobs.sort(key=lambda item: item.get("updated_at") or "", reverse=True)
    return jobs[:limit]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ledger")
    sub = parser.add_subparsers(dest="action", required=True)
    create = sub.add_parser("create")
    create.add_argument("--title", required=True)
    create.add_argument("--agent", default="alpha-agent")
    create.add_argument("--scope", choices=("local", "cloud"), default="local")
    create.add_argument("--correlation-id")
    create.add_argument("--approval-required", action="store_true")
    update = sub.add_parser("update")
    update.add_argument("--job-id", required=True)
    update.add_argument("--status", choices=sorted(STATUSES), required=True)
    update.add_argument("--progress", type=int)
    update.add_argument("--error-code")
    update.add_argument("--approval-id")
    show = sub.add_parser("list")
    show.add_argument("--limit", type=int, default=20)
    args = parser.parse_args()
    try:
        if args.action == "create":
            result = create_job(args.title, args.agent, args.scope, args.correlation_id,
                                args.approval_required, args.ledger)
        elif args.action == "update":
            result = update_job(args.job_id, args.status, args.progress, args.error_code,
                                args.approval_id, args.ledger)
        else:
            result = list_jobs(args.ledger, args.limit)
        print(json.dumps(result, ensure_ascii=True, indent=2))
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
