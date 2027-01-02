"""Verify a PipeWire capture child against Guardian-authenticated session context.

The PID is an untrusted claim until this verifier proves its parent, effective
UID, executable, command shape, session cgroup, and stable /proc start time.
The caller must supply peer PID/UID obtained from SO_PEERCRED and a session ID
already resolved by Guardian; never accept either from the desktop request.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


class GuardianCaptureProcessError(PermissionError):
    """A proposed PipeWire capture process is not bound to the Guardian peer."""


@dataclass(frozen=True)
class GuardianCaptureProcessIdentity:
    pid: int
    uid: int
    parent_pid: int
    start_time_ticks: int
    executable: str
    session_id: str


class GuardianCaptureProcessVerifier:
    """Read-only verifier for the pw-cat child spawned by an authenticated peer."""

    def __init__(self, *, proc_root: str | os.PathLike[str] = "/proc") -> None:
        self._proc = Path(proc_root)

    def verify(
        self,
        capture_pid: int,
        *,
        peer_pid: int,
        peer_uid: int,
        session_id: str,
        expected_executable: str = "/usr/bin/pw-cat",
    ) -> GuardianCaptureProcessIdentity:
        if any(type(value) is not int or value <= 0
               for value in (capture_pid, peer_pid, peer_uid)):
            raise GuardianCaptureProcessError("invalid process identity")
        if (not isinstance(session_id, str) or not session_id
                or any(ch not in "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_.-" for ch in session_id)):
            raise GuardianCaptureProcessError("invalid Guardian session identifier")
        if not isinstance(expected_executable, str) or not os.path.isabs(expected_executable):
            raise GuardianCaptureProcessError("capture executable must be an absolute path")

        first = self._read_identity(capture_pid)
        if first.uid != peer_uid or first.parent_pid != peer_pid:
            raise GuardianCaptureProcessError("capture process is not a direct child of the authenticated peer")
        expected = os.path.realpath(expected_executable)
        if first.executable != expected:
            raise GuardianCaptureProcessError("capture executable does not match the approved PipeWire binary")
        cgroup = self._read_text(capture_pid, "cgroup")
        if not any(line.endswith(f"/session-{session_id}.scope") for line in cgroup.splitlines()):
            raise GuardianCaptureProcessError("capture process is outside the bound logind session")
        argv = self._read_cmdline(capture_pid)
        if (not argv or os.path.realpath(argv[0]) != expected
                or "--record" not in argv or "--raw" not in argv or "-" not in argv):
            raise GuardianCaptureProcessError("capture process command line is not the approved raw-record operation")

        second = self._read_identity(capture_pid)
        if second != first:
            raise GuardianCaptureProcessError("capture process identity changed during verification")
        return GuardianCaptureProcessIdentity(
            pid=capture_pid,
            uid=first.uid,
            parent_pid=first.parent_pid,
            start_time_ticks=first.start_time_ticks,
            executable=first.executable,
            session_id=session_id,
        )

    def revalidate(self, identity: GuardianCaptureProcessIdentity, *, peer_pid: int) -> bool:
        if not isinstance(identity, GuardianCaptureProcessIdentity):
            raise TypeError("identity must be a GuardianCaptureProcessIdentity")
        current = self.verify(
            identity.pid,
            peer_pid=peer_pid,
            peer_uid=identity.uid,
            session_id=identity.session_id,
            expected_executable=identity.executable,
        )
        if current != identity:
            raise GuardianCaptureProcessError("capture process identity changed or PID was reused")
        return True

    def _read_identity(self, pid: int):
        base = self._proc / str(pid)
        try:
            stat_line = self._read_text(pid, "stat")
            status = self._read_text(pid, "status")
            executable = os.readlink(base / "exe")
        except OSError as exc:
            raise GuardianCaptureProcessError("capture process disappeared or is unreadable") from exc
        close = stat_line.rfind(")")
        if close < 0:
            raise GuardianCaptureProcessError("malformed capture process stat")
        fields = stat_line[close + 1:].split()
        if len(fields) <= 19:
            raise GuardianCaptureProcessError("truncated capture process stat")
        try:
            parent_pid = int(fields[1])
            start_time = int(fields[19])
        except ValueError as exc:
            raise GuardianCaptureProcessError("invalid capture process stat fields") from exc
        uid_line = next((line for line in status.splitlines() if line.startswith("Uid:")), None)
        if uid_line is None:
            raise GuardianCaptureProcessError("capture process UID is unavailable")
        uid_fields = uid_line.split()
        if len(uid_fields) < 3:
            raise GuardianCaptureProcessError("malformed capture process UID")
        try:
            effective_uid = int(uid_fields[2])
        except ValueError as exc:
            raise GuardianCaptureProcessError("invalid capture process effective UID") from exc
        if parent_pid <= 0 or start_time < 0 or effective_uid < 0:
            raise GuardianCaptureProcessError("invalid capture process identity fields")
        return _Identity(effective_uid, parent_pid, start_time, os.path.realpath(executable))

    def _read_cmdline(self, pid: int) -> list[str]:
        try:
            raw = (self._proc / str(pid) / "cmdline").read_bytes()
        except OSError as exc:
            raise GuardianCaptureProcessError("capture process command line is unavailable") from exc
        if not raw or raw[-1:] != b"\\0":
            raise GuardianCaptureProcessError("capture process command line is malformed")
        try:
            return [part.decode("utf-8") for part in raw[:-1].split(b"\\0")]
        except UnicodeError as exc:
            raise GuardianCaptureProcessError("capture process command line is not UTF-8") from exc

    def _read_text(self, pid: int, name: str) -> str:
        try:
            return (self._proc / str(pid) / name).read_text(encoding="ascii")
        except (OSError, UnicodeError) as exc:
            raise GuardianCaptureProcessError(f"capture process {name} is unavailable") from exc


@dataclass(frozen=True)
class _Identity:
    uid: int
    parent_pid: int
    start_time_ticks: int
    executable: str
