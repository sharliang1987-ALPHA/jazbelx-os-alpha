"""Secure desktop-session AF_UNIX listener for the Guardian PCM broker.

The desktop-session process owns the socket. The socket is group-accessible
only to the configured alpha-voice-transport group. The worker's systemd
unit must receive this group through SupplementaryGroups= before connecting. The accepted peer is still authenticated by
GuardianPCMStreamBroker using SO_PEERCRED.
"""
from __future__ import annotations

import os
import socket
import stat
from pathlib import Path


class GuardianPCMListenerError(PermissionError):
    """PCM listener path, permissions, or lifecycle are invalid."""


class GuardianPCMUnixListener:
    def __init__(
        self,
        socket_path: str | Path,
        *,
        allowed_gid: int,
        backlog: int = 1,
        mode: int = 0o660,
    ):
        self.path = Path(socket_path)
        if not self.path.is_absolute():
            raise ValueError("PCM socket path must be absolute")
        if type(allowed_gid) is not int or allowed_gid < 0:
            raise ValueError("allowed_gid must be a non-negative integer")
        if type(backlog) is not int or not 1 <= backlog <= 16:
            raise ValueError("backlog must be between 1 and 16")
        if mode != 0o660:
            raise ValueError("PCM socket mode must be exactly 0660")
        self.allowed_gid = allowed_gid
        self._backlog = backlog
        self._socket: socket.socket | None = None

    def bind(self) -> None:
        if self._socket is not None:
            raise GuardianPCMListenerError("PCM listener is already bound")
        try:
            parent = self.path.parent.lstat()
        except OSError as exc:
            raise GuardianPCMListenerError("PCM socket parent is unavailable") from exc
        if (not stat.S_ISDIR(parent.st_mode)
                or parent.st_uid != os.getuid()
                or parent.st_gid != self.allowed_gid
                or stat.S_IMODE(parent.st_mode) != 0o710):
            raise GuardianPCMListenerError(
                "PCM socket parent must be desktop-owned, transport-group, mode 0710"
            )
        if self.path.exists() or self.path.is_symlink():
            raise GuardianPCMListenerError("refusing to replace an existing PCM socket path")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(str(self.path))
            os.chown(self.path, os.getuid(), self.allowed_gid)
            os.chmod(self.path, 0o660)
            info = self.path.lstat()
            if (not stat.S_ISSOCK(info.st_mode)
                    or info.st_uid != os.getuid()
                    or info.st_gid != self.allowed_gid
                    or stat.S_IMODE(info.st_mode) != 0o660):
                raise GuardianPCMListenerError("PCM socket ownership or mode verification failed")
            server.listen(self._backlog)
            self._socket = server
        except Exception:
            server.close()
            try:
                info = self.path.lstat()
                if stat.S_ISSOCK(info.st_mode) and info.st_uid == os.getuid():
                    self.path.unlink()
            except OSError:
                pass
            raise

    def accept(self, *, timeout_seconds: float = 0.25) -> socket.socket | None:
        if self._socket is None:
            raise GuardianPCMListenerError("PCM listener is not bound")
        if type(timeout_seconds) not in (int, float) or timeout_seconds <= 0:
            raise ValueError("accept timeout must be positive")
        self._socket.settimeout(timeout_seconds)
        try:
            connection, _ = self._socket.accept()
            return connection
        except socket.timeout:
            return None
        except OSError as exc:
            if self._socket is None:
                return None
            raise GuardianPCMListenerError("PCM listener accept failed") from exc

    def close(self) -> None:
        server, self._socket = self._socket, None
        if server is not None:
            server.close()
        try:
            info = self.path.lstat()
            if (stat.S_ISSOCK(info.st_mode)
                    and info.st_uid == os.getuid()
                    and info.st_gid == self.allowed_gid):
                self.path.unlink()
        except FileNotFoundError:
            pass

    def __enter__(self):
        self.bind()
        return self

    def __exit__(self, *_args):
        self.close()
