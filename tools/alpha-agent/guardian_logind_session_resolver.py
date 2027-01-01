"""Resolve a kernel-authenticated peer PID to an active local logind session.

This adapter is read-only. It never trusts XDG_SESSION_ID or a session ID
provided by the peer. A match requires stable process identity, effective UID,
membership in the session's systemd cgroup, and active/local logind properties.
"""
from __future__ import annotations

import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Callable


class GuardianSessionResolutionError(RuntimeError):
    """The peer cannot be bound to one verified active local session."""


@dataclass(frozen=True)
class GuardianLogindSession:
    session_id: str
    uid: int
    seat: str
    session_type: str
    session_class: str
    state: str
    leader_pid: int


class LogindPeerSessionResolver:
    """Map a SO_PEERCRED PID/UID pair to a live local logind session."""

    def __init__(
        self,
        *,
        loginctl: str = "/usr/bin/loginctl",
        proc_root: str | os.PathLike[str] = "/proc",
        run: Callable[..., object] = subprocess.run,
        timeout_seconds: float = 2.0,
    ) -> None:
        if not isinstance(loginctl, str) or not loginctl.startswith("/"):
            raise ValueError("loginctl must be an absolute executable path")
        if not isinstance(timeout_seconds, (int, float)) or isinstance(timeout_seconds, bool) or not 0.1 <= timeout_seconds <= 10:
            raise ValueError("timeout_seconds must be between 0.1 and 10")
        if not callable(run):
            raise TypeError("run must be callable")
        self._loginctl = loginctl
        self._proc = Path(proc_root)
        self._run = run
        self._timeout = float(timeout_seconds)

    def _command(self, *args: str) -> str:
        try:
            result = self._run(
                [self._loginctl, *args],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.DEVNULL,
                close_fds=True,
                check=False,
                timeout=self._timeout,
                text=True,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise GuardianSessionResolutionError("logind query failed") from exc
        if getattr(result, "returncode", None) != 0:
            raise GuardianSessionResolutionError("logind query returned an error")
        output = getattr(result, "stdout", None)
        if not isinstance(output, str) or len(output) > 65536:
            raise GuardianSessionResolutionError("logind response is invalid or oversized")
        return output

    def _process_identity(self, pid: int) -> tuple[int, int]:
        if type(pid) is not int or pid <= 0:
            raise GuardianSessionResolutionError("invalid peer PID")
        base = self._proc / str(pid)
        try:
            stat_line = (base / "stat").read_text(encoding="ascii")
            status = (base / "status").read_text(encoding="ascii")
            cgroup = (base / "cgroup").read_text(encoding="ascii")
        except (OSError, UnicodeError) as exc:
            raise GuardianSessionResolutionError("peer process disappeared or is unreadable") from exc
        close = stat_line.rfind(")")
        if close < 0:
            raise GuardianSessionResolutionError("malformed process stat")
        fields = stat_line[close + 1:].split()
        if len(fields) <= 19:
            raise GuardianSessionResolutionError("truncated process stat")
        try:
            start_time = int(fields[19])
        except ValueError as exc:
            raise GuardianSessionResolutionError("invalid process start time") from exc
        uid_line = next((line for line in status.splitlines() if line.startswith("Uid:")), None)
        if uid_line is None:
            raise GuardianSessionResolutionError("peer effective UID is unavailable")
        uid_fields = uid_line.split()
        if len(uid_fields) < 3:
            raise GuardianSessionResolutionError("malformed peer UID record")
        try:
            effective_uid = int(uid_fields[2])
        except ValueError as exc:
            raise GuardianSessionResolutionError("invalid peer effective UID") from exc
        return effective_uid, start_time

    def _session_properties(self, session_id: str) -> dict[str, str]:
        if not re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", session_id):
            raise GuardianSessionResolutionError("invalid logind session identifier")
        output = self._command(
            "show-session", session_id, "--no-pager",
            "-p", "User", "-p", "Seat", "-p", "Type", "-p", "Class",
            "-p", "State", "-p", "Active", "-p", "Remote", "-p", "Leader",
        )
        properties: dict[str, str] = {}
        for line in output.splitlines():
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            if key in properties:
                raise GuardianSessionResolutionError("duplicate logind property")
            properties[key] = value
        required = {"User", "Seat", "Type", "Class", "State", "Active", "Remote", "Leader"}
        if set(properties) != required:
            raise GuardianSessionResolutionError("logind session properties are incomplete")
        return properties

    def resolve(self, peer_pid: int, peer_uid: int) -> GuardianLogindSession:
        if type(peer_uid) is not int or peer_uid < 0:
            raise GuardianSessionResolutionError("invalid peer UID")
        effective_uid, start_before = self._process_identity(peer_pid)
        if effective_uid != peer_uid:
            raise GuardianSessionResolutionError("kernel peer UID does not match process identity")

        listing = self._command("list-sessions", "--no-legend", "--no-pager")
        session_ids = []
        for line in listing.splitlines():
            fields = line.split()
            if fields and re.fullmatch(r"[A-Za-z0-9_.-]{1,64}", fields[0]):
                session_ids.append(fields[0])

        matches: list[GuardianLogindSession] = []
        for session_id in session_ids:
            props = self._session_properties(session_id)
            try:
                session_uid = int(props["User"])
                leader_pid = int(props["Leader"])
            except ValueError as exc:
                raise GuardianSessionResolutionError("invalid numeric logind property") from exc
            if session_uid != peer_uid or props["Active"] != "yes" or props["Remote"] != "no":
                continue
            if props["Class"] != "user" or not props["Seat"] or props["State"] != "active":
                continue
            if props["Type"] not in {"x11", "wayland", "tty"}:
                continue
            cgroup_path = self._proc / str(peer_pid) / "cgroup"
            try:
                cgroups = cgroup_path.read_text(encoding="utf-8")
            except (OSError, UnicodeError) as exc:
                raise GuardianSessionResolutionError("peer cgroup disappeared") from exc
            expected = f"/session-{session_id}.scope"
            if not any(line.endswith(expected) for line in cgroups.splitlines()):
                continue
            matches.append(GuardianLogindSession(
                session_id=session_id,
                uid=session_uid,
                seat=props["Seat"],
                session_type=props["Type"],
                session_class=props["Class"],
                state=props["State"],
                leader_pid=leader_pid,
            ))

        effective_uid_after, start_after = self._process_identity(peer_pid)
        if effective_uid_after != peer_uid or start_after != start_before:
            raise GuardianSessionResolutionError("peer process identity changed during resolution")
        if len(matches) != 1:
            raise GuardianSessionResolutionError("peer does not belong to exactly one active local session")
        return matches[0]
