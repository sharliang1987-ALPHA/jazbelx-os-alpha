#!/usr/bin/env python3
"""Bounded, read-only Linux process inventory for ALPHA OS.

Reads only /proc/<pid>/comm, stat and statm. It never reads cmdline,
environment variables, file descriptors, memory contents or user documents.
"""
from __future__ import annotations

import argparse
import json
import os
import re
import time
from pathlib import Path
from typing import Any

PROC_ROOT = Path(os.environ.get("ALPHA_PROC_ROOT", "/proc"))
MAX_PROCESSES = 2000
MAX_NAME_LENGTH = 96


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace").strip()
    except (OSError, UnicodeError):
        return ""


def _pid_from_name(name: str) -> int | None:
    if not name.isdigit():
        return None
    try:
        pid = int(name)
    except ValueError:
        return None
    return pid if pid > 0 else None


def _process_record(pid: int, root: Path, page_size: int) -> dict[str, Any] | None:
    base = root / str(pid)
    comm = _read(base / "comm")
    stat = _read(base / "stat")
    statm = _read(base / "statm")
    if not comm or not stat or not statm:
        return None
    # comm is kernel-provided process name, not the command line.
    name = re.sub(r"[\\x00-\\x1f\\x7f]", "?", comm)[:MAX_NAME_LENGTH]
    # The comm field in /proc/<pid>/stat is parenthesized and may contain spaces.
    closing = stat.rfind(")")
    if closing < 0:
        return None
    fields_after_comm = stat[closing + 1:].strip().split()
    if not fields_after_comm:
        return None
    state = fields_after_comm[0][:1]
    memory_fields = statm.split()
    try:
        resident_pages = int(memory_fields[1])
        rss_bytes = max(0, resident_pages * page_size)
    except (IndexError, ValueError):
        rss_bytes = None
    if state not in {"R", "S", "D", "Z", "T", "t", "W", "X", "I", "P"}:
        state = "?"
    return {"pid": pid, "name": name, "state": state, "rss_bytes": rss_bytes}


def inventory(proc_root: Path | str = PROC_ROOT, limit: int = MAX_PROCESSES) -> dict[str, Any]:
    root = Path(proc_root)
    if not 1 <= limit <= MAX_PROCESSES:
        raise ValueError(f"limit debe estar entre 1 y {MAX_PROCESSES}")
    try:
        page_size = int(os.sysconf("SC_PAGE_SIZE"))
    except (OSError, ValueError, AttributeError):
        page_size = 4096
    records: list[dict[str, Any]] = []
    try:
        entries = sorted(
            (entry for entry in root.iterdir() if _pid_from_name(entry.name) is not None),
            key=lambda item: int(item.name),
        )
    except OSError:
        entries = []
    selected_entries = entries[:limit]
    for entry in selected_entries:
        pid = _pid_from_name(entry.name)
        if pid is None:
            continue
        record = _process_record(pid, root, page_size)
        if record is not None:
            records.append(record)
    top_memory = sorted(
        (item for item in records if isinstance(item["rss_bytes"], int)),
        key=lambda item: item["rss_bytes"],
        reverse=True,
    )[:8]
    return {
        "schema_version": 1,
        "observer": "alpha-process-inventory",
        "observed_at_unix": int(time.time()),
        "collection": {
            "mode": "read-only",
            "source": "procfs",
            "network": False,
            "command_lines_read": False,
            "environment_read": False,
            "memory_contents_read": False,
        },
        "process_count": len(records),
        "scan_limit": limit,
        "scan_truncated": len(entries) > limit,
        "top_memory": top_memory,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Read-only bounded process inventory.")
    parser.add_argument("--limit", type=int, default=MAX_PROCESSES)
    args = parser.parse_args()
    try:
        print(json.dumps(inventory(limit=args.limit), ensure_ascii=False, indent=2, sort_keys=True))
    except (OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)}, ensure_ascii=False))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
