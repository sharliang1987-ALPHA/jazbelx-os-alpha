"""Authenticated Unix-socket ingress for ALPHA desktop session authority.

This endpoint binds/revalidates the kernel-authenticated peer's logind session
and records/revokes explicit resource consent for that bound session. It does
not grant OS permissions, publish voice snapshots, or accept caller-supplied
PID, UID, session ID, or permission evidence.
"""
from __future__ import annotations

import json
import os
import socket
import stat
import struct
import threading
from pathlib import Path

from guardian_authority_lifecycle import GuardianLifecycleSnapshot
from guardian_session_binding_coordinator import GuardianSessionBindingCoordinator
from guardian_capture_process_verifier import (
    GuardianCaptureProcessError,
    GuardianCaptureProcessIdentity,
    GuardianCaptureProcessVerifier,
)


class GuardianSessionRequestIPCError(RuntimeError):
    pass


class GuardianSessionRequestUnixServer:
    MAX_MESSAGE_BYTES = 1024
    READ_TIMEOUT_SECONDS = 1.0
    PROTOCOL = "alpha.guardian.session-request.v1"

    def __init__(
        self,
        socket_path: str | os.PathLike[str],
        coordinator: GuardianSessionBindingCoordinator,
        *,
        expected_uid: int,
        allowed_gid: int | None = None,
        capture_verifier: GuardianCaptureProcessVerifier | None = None,
    ) -> None:
        if not isinstance(coordinator, GuardianSessionBindingCoordinator):
            raise TypeError("coordinator must be a GuardianSessionBindingCoordinator")
        if type(expected_uid) is not int or expected_uid < 0:
            raise ValueError("expected_uid must be a non-negative integer")
        if type(allowed_gid) is not int or allowed_gid < 0:
            raise ValueError("allowed_gid is required and must be a non-negative integer")
        self.path = Path(socket_path)
        if not self.path.is_absolute() or len(os.fsencode(self.path)) >= 104:
            raise ValueError("socket_path must be absolute and fit AF_UNIX limits")
        self.coordinator = coordinator
        self.expected_uid = expected_uid
        self.allowed_gid = allowed_gid
        if capture_verifier is not None and not isinstance(capture_verifier, GuardianCaptureProcessVerifier):
            raise TypeError("capture_verifier must be a GuardianCaptureProcessVerifier")
        self._capture_verifier = capture_verifier or GuardianCaptureProcessVerifier()
        self._capture_identity: GuardianCaptureProcessIdentity | None = None
        self._capture_binding: tuple[tuple[int, int], str, int] | None = None
        self._server: socket.socket | None = None
        self._stop = threading.Event()
        self._socket_identity: tuple[int, int] | None = None
        self._peer_lock = threading.RLock()
        self._active_peer: tuple[int, int] | None = None

    @property
    def active_peer(self) -> tuple[int, int] | None:
        with self._peer_lock:
            return self._active_peer

    def clear_active_peer(self, peer: tuple[int, int], _snapshot=None) -> None:
        """Clear only the peer whose session was just revoked by the monitor."""
        with self._peer_lock:
            if self._active_peer == peer:
                self._active_peer = None

    def bind(self) -> None:
        if self._server is not None:
            raise GuardianSessionRequestIPCError("server is already bound")
        try:
            parent = self.path.parent.lstat()
        except OSError as exc:
            raise GuardianSessionRequestIPCError("socket parent directory is unavailable") from exc
        if (stat.S_ISLNK(parent.st_mode) or not stat.S_ISDIR(parent.st_mode)
                or parent.st_uid != os.geteuid()
                or parent.st_gid != self.allowed_gid
                or not (parent.st_mode & stat.S_IXGRP)
                or parent.st_mode & (stat.S_IWGRP | 0o007)):
            raise GuardianSessionRequestIPCError(
                "socket parent must be service-owned, peer-group-owned, group-traversable, "
                "and not writable by group or others"
            )
        if self.path.exists() or self.path.is_symlink():
            raise GuardianSessionRequestIPCError("refusing to replace an existing socket path")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(str(self.path))
            os.chown(self.path, -1, self.allowed_gid)
            os.chmod(self.path, 0o660)
            info = self.path.lstat()
            if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid()
                    or info.st_gid != self.allowed_gid or stat.S_IMODE(info.st_mode) != 0o660):
                raise GuardianSessionRequestIPCError("bound socket ownership, mode, or type is invalid")
            self._socket_identity = (info.st_dev, info.st_ino)
            server.listen(8)
            server.settimeout(0.25)
            self._server = server
        except Exception:
            server.close()
            self._remove_owned_socket()
            raise

    def serve_forever(self) -> None:
        if self._server is None:
            raise GuardianSessionRequestIPCError("bind() must be called before serving")
        while not self._stop.is_set():
            try:
                connection, _ = self._server.accept()
            except socket.timeout:
                continue
            except OSError:
                if self._stop.is_set():
                    break
                raise
            with connection:
                self._handle_connection(connection)

    def close(self) -> None:
        self._stop.set()
        server, self._server = self._server, None
        if server is not None:
            server.close()
        self._remove_owned_socket()

    def _handle_connection(self, connection: socket.socket) -> None:
        connection.settimeout(self.READ_TIMEOUT_SECONDS)
        try:
            pid, uid, gid = self._peer_credentials(connection)
            if uid != self.expected_uid:
                self._reply(connection, False, "peer_uid_denied")
                return
            if self.allowed_gid is not None and not self._peer_has_allowed_group(
                connection, gid, self.allowed_gid
            ):
                self._reply(connection, False, "peer_gid_denied")
                return
            request = self._read_request(connection)
            if request is None:
                self._reply(connection, False, "invalid_request")
                return
            operation = request["operation"]
            peer = (pid, uid)
            with self._peer_lock:
                if operation == "bind":
                    if self._active_peer is not None and self._active_peer != peer:
                        self._reply(connection, False, "peer_already_bound")
                        return
                    snapshot = self.coordinator.bind_peer(pid, uid)
                    self._active_peer = peer
                    self._capture_identity = None
                    self._capture_binding = None
                elif operation == "revalidate":
                    if self._active_peer != peer:
                        self._reply(connection, False, "peer_not_bound")
                        return
                    snapshot = self.coordinator.revalidate_peer(pid, uid)
                    if snapshot.session_id is None:
                        self._active_peer = None
                        self._capture_identity = None
                        self._capture_binding = None
                elif operation == "register_capture":
            if set(payload) != {"protocol", "operation", "capture_pid", "generation"}:
                return None
            if (type(payload.get("capture_pid")) is not int or payload["capture_pid"] <= 0
                    or type(payload.get("generation")) is not int or payload["generation"] <= 0):
                return None
        elif operation == "unregister_capture":
            if set(payload) != {"protocol", "operation", "capture_pid"}:
                return None
            if type(payload.get("capture_pid")) is not int or payload["capture_pid"] <= 0:
                return None
        elif operation == "grant_consent":
                    if self._active_peer != peer:
                        self._reply(connection, False, "peer_not_bound")
                        return
                    current = self.coordinator.revalidate_peer(pid, uid)
                    if current.session_id is None:
                        self._active_peer = None
                        self._capture_identity = None
                        self._capture_binding = None
                        self._reply(connection, False, "peer_session_lost")
                        return
                    snapshot = self.coordinator.grant_consent(request["resources"])
                elif operation == "revoke_consent":
                    if self._active_peer != peer:
                        self._reply(connection, False, "peer_not_bound")
                        return
                    current = self.coordinator.revalidate_peer(pid, uid)
                    if current.session_id is None:
                        self._active_peer = None
                        self._reply(connection, False, "peer_session_lost")
                        return
                    snapshot = self.coordinator.revoke_consent(resources=request.get("resources"))
                    if "microphone" not in snapshot.consent_resources:
                        self._capture_identity = None
                        self._capture_binding = None
                elif operation == "register_capture":
                    if self._active_peer != peer:
                        self._reply(connection, False, "peer_not_bound")
                        return
                    current = self.coordinator.revalidate_peer(pid, uid)
                    if (current.session_id is None or current.state.value != "authorized"
                            or "microphone" not in current.consent_resources):
                        self._capture_identity = None
                        self._capture_binding = None
                        self._reply(connection, False, "microphone_not_authorized")
                        return
                    if request["generation"] != current.generation:
                        self._reply(connection, False, "stale_generation")
                        return
                    identity = self._capture_verifier.verify(
                        request["capture_pid"], peer_pid=pid, peer_uid=uid,
                        session_id=current.session_id,
                    )
                    self._capture_identity = identity
                    self._capture_binding = (peer, current.session_id, current.generation)
                    snapshot = current
                elif operation == "unregister_capture":
                    if self._active_peer != peer:
                        self._reply(connection, False, "peer_not_bound")
                        return
                    if (self._capture_identity is None or self._capture_binding is None
                            or self._capture_identity.pid != request["capture_pid"]
                            or self._capture_binding[0] != peer):
                        self._reply(connection, False, "capture_not_registered")
                        return
                    self._capture_identity = None
                    self._capture_binding = None
                    snapshot = self.coordinator.revalidate_peer(pid, uid)
                else:
                    self._reply(connection, False, "unsupported_operation")
                    return
            self._reply(connection, True, "accepted", snapshot)
        except Exception:
            # Never leak internal resolver, process, or policy details to clients.
            self._reply(connection, False, "request_rejected")

    @staticmethod
    def _peer_has_allowed_group(
        connection: socket.socket, primary_gid: int, allowed_gid: int
    ) -> bool:
        """Authorize the socket group from primary or kernel-reported supplementary groups.

        SO_PEERCRED reports only the effective primary GID. A desktop user
        normally receives the Guardian socket group as a supplementary group,
        so use Linux SO_PEERGROUPS rather than trusting client-supplied group
        claims. If the kernel/API cannot provide the group list, fail closed.
        """
        if primary_gid == allowed_gid:
            return True
        option = getattr(socket, "SO_PEERGROUPS", 59)
        try:
            raw = connection.getsockopt(
                socket.SOL_SOCKET, option, 4 * 65536
            )
        except OSError:
            return False
        if not raw or len(raw) % 4:
            return False
        try:
            groups = struct.unpack(f"{len(raw) // 4}I", raw)
        except struct.error:
            return False
        return allowed_gid in groups

    @staticmethod
    def _peer_credentials(connection: socket.socket) -> tuple[int, int, int]:
        if not hasattr(socket, "SO_PEERCRED"):
            raise GuardianSessionRequestIPCError("SO_PEERCRED is unavailable")
        raw = connection.getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
        )
        pid, uid, gid = struct.unpack("3i", raw)
        if pid <= 0 or uid < 0 or gid < 0:
            raise GuardianSessionRequestIPCError("invalid kernel peer credentials")
        return pid, uid, gid

    @classmethod
    def _read_request(cls, connection: socket.socket) -> dict[str, object] | None:
        data = bytearray()
        while len(data) <= cls.MAX_MESSAGE_BYTES:
            chunk = connection.recv(min(256, cls.MAX_MESSAGE_BYTES + 1 - len(data)))
            if not chunk:
                break
            newline = chunk.find(b"\n")
            if newline >= 0:
                data.extend(chunk[:newline])
                if chunk[newline + 1:].strip():
                    return None
                break
            data.extend(chunk)
        if not data or len(data) > cls.MAX_MESSAGE_BYTES:
            return None
        try:
            payload = json.loads(data.decode("utf-8"), object_pairs_hook=cls._unique_object)
        except (UnicodeError, json.JSONDecodeError, ValueError):
            return None
        if not isinstance(payload, dict) or payload.get("protocol") != cls.PROTOCOL:
            return None
        operation = payload.get("operation")
        if operation in {"bind", "revalidate"}:
            if set(payload) != {"protocol", "operation"}:
                return None
        elif operation == "revoke_consent":
            if set(payload) not in (
                {"protocol", "operation"},
                {"protocol", "operation", "resources"},
            ):
                return None
            if "resources" in payload:
                resources = payload.get("resources")
                if (not isinstance(resources, list) or not resources
                        or len(resources) > 2
                        or any(not isinstance(item, str) for item in resources)
                        or len(set(resources)) != len(resources)
                        or not set(resources).issubset({"microphone", "speaker"})):
                    return None
        elif operation == "grant_consent":
            if set(payload) != {"protocol", "operation", "resources"}:
                return None
            resources = payload.get("resources")
            if (not isinstance(resources, list) or not resources
                    or len(resources) > 3
                    or any(not isinstance(item, str) for item in resources)
                    or len(set(resources)) != len(resources)
                    or not set(resources).issubset({"microphone", "speaker", "renderer"})):
                return None
        else:
            return None
        return payload

    @staticmethod
    def _unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    @staticmethod
    def _reply(
        connection: socket.socket,
        ok: bool,
        code: str,
        snapshot: GuardianLifecycleSnapshot | None = None,
    ) -> None:
        response: dict[str, object] = {"ok": ok, "code": code}
        if snapshot is not None:
            response["state"] = snapshot.state.value
            response["session_id"] = snapshot.session_id
            response["generation"] = snapshot.generation
            response["reason"] = snapshot.reason
        try:
            connection.sendall(json.dumps(response, separators=(",", ":")).encode() + b"\n")
        except OSError:
            pass

    def _remove_owned_socket(self) -> None:
        identity, self._socket_identity = self._socket_identity, None
        if identity is None:
            return
        try:
            info = self.path.lstat()
            if stat.S_ISSOCK(info.st_mode) and (info.st_dev, info.st_ino) == identity:
                self.path.unlink()
        except FileNotFoundError:
            pass

    def __enter__(self):
        self.bind()
        return self

    def __exit__(self, *_args):
        self.close()
