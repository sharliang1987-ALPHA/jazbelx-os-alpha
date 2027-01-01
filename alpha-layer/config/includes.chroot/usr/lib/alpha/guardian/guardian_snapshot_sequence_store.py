"""Durable, fail-closed sequence allocation for Guardian snapshot IPC.

The state directory must be provisioned for the Guardian service account and
must not be writable by group/other. The allocator never creates directories.
"""
from __future__ import annotations

import fcntl
import json
import os
import secrets
import stat
from pathlib import Path


class GuardianSequenceStoreError(RuntimeError):
    """Sequence state cannot be trusted or safely updated."""


class FileGuardianSequenceProvider:
    """Allocate process-safe, restart-persistent monotonically increasing IDs.

    Each call commits the next value before returning it. A crash after commit
    but before transmission may create a harmless gap; it cannot reuse a value.
    """

    VERSION = 1

    def __init__(self, state_path: str | Path) -> None:
        self.path = Path(state_path)
        if not self.path.is_absolute():
            raise ValueError("state_path must be absolute")
        if self.path.name in ("", ".", ".."):
            raise ValueError("state_path must name a file")
        self.lock_path = self.path.with_name(self.path.name + ".lock")

    def __call__(self) -> int:
        self._validate_directory()
        lock_fd = self._open_lock()
        try:
            fcntl.flock(lock_fd, fcntl.LOCK_EX)
            current = self._read_last_sequence()
            if current >= (2**63 - 1):
                raise GuardianSequenceStoreError("sequence space exhausted")
            next_sequence = current + 1
            self._atomic_write(next_sequence)
            return next_sequence
        except OSError as exc:
            raise GuardianSequenceStoreError("sequence state I/O failed") from exc
        finally:
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_UN)
            finally:
                os.close(lock_fd)

    def _validate_directory(self) -> None:
        try:
            info = self.path.parent.lstat()
        except OSError as exc:
            raise GuardianSequenceStoreError("state directory is unavailable") from exc
        if (not stat.S_ISDIR(info.st_mode) or info.st_uid != os.geteuid()
                or info.st_mode & 0o022):
            raise GuardianSequenceStoreError(
                "state directory must be service-user-owned and not group/world writable"
            )

    def _open_lock(self) -> int:
        flags = os.O_CREAT | os.O_RDWR
        flags |= getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(self.lock_path, flags, 0o600)
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_mode & 0o077 or self.lock_path.is_symlink()):
                os.close(fd)
                raise GuardianSequenceStoreError("sequence lock file is unsafe")
            return fd
        except GuardianSequenceStoreError:
            raise
        except OSError as exc:
            raise GuardianSequenceStoreError("cannot safely open sequence lock") from exc

    def _read_last_sequence(self) -> int:
        flags = os.O_RDONLY | getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(self.path, flags)
        except FileNotFoundError:
            return -1
        except OSError as exc:
            raise GuardianSequenceStoreError("cannot safely open sequence state") from exc
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_mode & 0o077 or self.path.is_symlink()):
                raise GuardianSequenceStoreError("sequence state file is unsafe")
            raw = os.read(fd, 4097)
            if len(raw) > 4096 or os.read(fd, 1):
                raise GuardianSequenceStoreError("sequence state file is oversized")
        finally:
            os.close(fd)
        try:
            payload = json.loads(raw.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise GuardianSequenceStoreError("sequence state is corrupt") from exc
        if (not isinstance(payload, dict) or set(payload) != {"version", "last_sequence"}
                or type(payload["version"]) is not int or payload["version"] != self.VERSION
                or type(payload["last_sequence"]) is not int
                or payload["last_sequence"] < 0):
            raise GuardianSequenceStoreError("sequence state schema is invalid")
        return payload["last_sequence"]

    def _atomic_write(self, sequence: int) -> None:
        payload = json.dumps(
            {"version": self.VERSION, "last_sequence": sequence},
            separators=(",", ":"), sort_keys=True,
        ).encode("utf-8") + b"\n"
        temp = self.path.with_name(
            f".{self.path.name}.{os.getpid()}.{secrets.token_hex(8)}.tmp"
        )
        flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
        flags |= getattr(os, "O_CLOEXEC", 0) | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(temp, flags, 0o600)
        try:
            os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb", closefd=False) as stream:
                stream.write(payload)
                stream.flush()
                os.fsync(fd)
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            try:
                temp.unlink()
            except FileNotFoundError:
                pass
            raise
        else:
            os.close(fd)
        try:
            os.replace(temp, self.path)
            directory_fd = os.open(
                self.path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                | getattr(os, "O_CLOEXEC", 0),
            )
            try:
                os.fsync(directory_fd)
            finally:
                os.close(directory_fd)
        except OSError:
            try:
                temp.unlink()
            except FileNotFoundError:
                pass
            raise
