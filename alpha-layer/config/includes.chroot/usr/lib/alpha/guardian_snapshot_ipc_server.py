"""Authenticated Unix-socket ingress for Guardian voice capability snapshots.

The kernel supplies peer credentials. Message fields never assert the sender's
UID or PID. Only after peer verification and strict protocol decoding does this
server publish a snapshot into GuardianVoiceSnapshotStore.
"""
from __future__ import annotations

import json
import os
import socket
import stat
import struct
import threading
from pathlib import Path

from guardian_voice_gate import GuardianVoiceSnapshot
from guardian_voice_snapshot_provider import (
    GuardianSnapshotProviderError,
    GuardianVoiceSnapshotStore,
)


class GuardianSnapshotIPCError(RuntimeError):
    pass


class GuardianSnapshotUnixIPCServer:
    MAX_MESSAGE_BYTES = 4096
    READ_TIMEOUT_SECONDS = 1.0

    _SNAPSHOT_FIELDS = {
        "guardian_healthy", "user_consent",
        "microphone_permission", "microphone_available",
        "speaker_permission", "speaker_available",
        "renderer_permission", "renderer_available",
        "captured_monotonic_ms", "generation",
    }
    _REQUIRED_FIELDS = {"protocol", "sequence", "snapshot"}

    def __init__(self, socket_path, store, *, expected_uid, allowed_gid=None, on_snapshot=None):
        if not isinstance(store, GuardianVoiceSnapshotStore):
            raise TypeError("store must be a GuardianVoiceSnapshotStore")
        if type(expected_uid) is not int or expected_uid < 0:
            raise ValueError("expected_uid must be a non-negative integer")
        if allowed_gid is not None and (type(allowed_gid) is not int or allowed_gid < 0):
            raise ValueError("allowed_gid must be a non-negative integer")
        self.path = Path(socket_path)
        if not self.path.is_absolute() or len(os.fsencode(self.path)) >= 104:
            raise ValueError("socket_path must be absolute and fit AF_UNIX limits")
        if on_snapshot is not None and not callable(on_snapshot):
            raise TypeError("on_snapshot must be callable")
        self.store = store
        self.on_snapshot = on_snapshot
        self.expected_uid = expected_uid
        self.allowed_gid = allowed_gid
        self._server = None
        self._stop = threading.Event()
        self._socket_identity = None

    def bind(self):
        if self._server is not None:
            raise GuardianSnapshotIPCError("server is already bound")
        try:
            parent = self.path.parent.lstat()
        except OSError as exc:
            raise GuardianSnapshotIPCError("socket parent directory is unavailable") from exc
        if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid()
                or parent.st_mode & 0o022):
            raise GuardianSnapshotIPCError("socket parent must be a real service-user-owned directory and not group/world writable")
        if self.allowed_gid is not None and (
            parent.st_gid != self.allowed_gid
            or not parent.st_mode & 0o010
            or parent.st_mode & 0o007
        ):
            raise GuardianSnapshotIPCError("group-accessible socket parent must be owned by the configured group, searchable by it, and private from world")
        if self.path.exists() or self.path.is_symlink():
            raise GuardianSnapshotIPCError("refusing to replace an existing socket path")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(str(self.path))
            if self.allowed_gid is not None:
                os.chown(self.path, -1, self.allowed_gid)
                os.chmod(self.path, 0o660)
            else:
                os.chmod(self.path, 0o600)
            info = self.path.lstat()
            expected_mode = 0o660 if self.allowed_gid is not None else 0o600
            if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.geteuid()
                    or (self.allowed_gid is not None and info.st_gid != self.allowed_gid)
                    or stat.S_IMODE(info.st_mode) != expected_mode):
                raise GuardianSnapshotIPCError("bound socket ownership, group, mode or type is invalid")
            self._socket_identity = (info.st_dev, info.st_ino)
            server.listen(8)
            server.settimeout(0.25)
            self._server = server
        except Exception:
            server.close()
            self._remove_owned_socket()
            raise

    def serve_forever(self):
        if self._server is None:
            raise GuardianSnapshotIPCError("bind() must be called before serving")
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

    def close(self):
        self._stop.set()
        server, self._server = self._server, None
        if server is not None:
            server.close()
        self._remove_owned_socket()

    def _handle_connection(self, connection):
        connection.settimeout(self.READ_TIMEOUT_SECONDS)
        try:
            uid, gid, pid = self._peer_credentials(connection)
            if uid != self.expected_uid:
                self._reply(connection, False, "peer_uid_denied")
                return
            if self.allowed_gid is not None and gid != self.allowed_gid:
                self._reply(connection, False, "peer_gid_denied")
                return
            raw = self._read_one_message(connection)
            if raw is None:
                self._reply(connection, False, "invalid_frame")
                return
            sequence, snapshot = self._decode_snapshot(raw)
            self.store.publish_authenticated(
                snapshot, peer_uid=uid, peer_pid=pid, sequence=sequence
            )
            if self.on_snapshot is not None:
                try:
                    self.on_snapshot(snapshot)
                except Exception:
                    # The snapshot is already committed to the trusted store;
                    # report the interruption failure and keep the IPC loop alive.
                    self._reply(connection, False, "snapshot_revocation_failed", sequence)
                    return
            self._reply(connection, True, "accepted", sequence)
        except (GuardianSnapshotIPCError, GuardianSnapshotProviderError,
                OSError, ValueError, TypeError):
            self._reply(connection, False, "snapshot_rejected")

    @staticmethod
    def _peer_credentials(connection):
        if not hasattr(socket, "SO_PEERCRED"):
            raise GuardianSnapshotIPCError("SO_PEERCRED is unavailable")
        raw = connection.getsockopt(
            socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")
        )
        pid, uid, gid = struct.unpack("3i", raw)
        if pid <= 0 or uid < 0 or gid < 0:
            raise GuardianSnapshotIPCError("invalid kernel peer credentials")
        return uid, gid, pid

    def _read_one_message(self, connection):
        data = bytearray()
        while len(data) <= self.MAX_MESSAGE_BYTES:
            chunk = connection.recv(min(512, self.MAX_MESSAGE_BYTES + 1 - len(data)))
            if not chunk:
                break
            newline = chunk.find(b"\n")
            if newline >= 0:
                data.extend(chunk[:newline])
                if chunk[newline + 1:].strip():
                    return None
                break
            data.extend(chunk)
        return bytes(data) if data and len(data) <= self.MAX_MESSAGE_BYTES else None

    @staticmethod
    def _unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    @classmethod
    def _decode_snapshot(cls, raw):
        try:
            payload = json.loads(
                raw.decode("utf-8"), object_pairs_hook=cls._unique_object
            )
        except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
            raise GuardianSnapshotIPCError("invalid JSON snapshot") from exc
        if (not isinstance(payload, dict)
                or set(payload) != cls._REQUIRED_FIELDS
                or payload.get("protocol") != "alpha.guardian.voice-snapshot.v1"):
            raise GuardianSnapshotIPCError("snapshot envelope does not match protocol")
        sequence = payload["sequence"]
        if type(sequence) is not int or sequence < 0:
            raise GuardianSnapshotIPCError("invalid snapshot sequence")
        fields = payload["snapshot"]
        if not isinstance(fields, dict) or set(fields) != cls._SNAPSHOT_FIELDS:
            raise GuardianSnapshotIPCError("snapshot fields do not match protocol")
        for name in cls._SNAPSHOT_FIELDS - {"captured_monotonic_ms", "generation"}:
            if type(fields[name]) is not bool:
                raise GuardianSnapshotIPCError("invalid capability field: " + name)
        for name in ("captured_monotonic_ms", "generation"):
            if type(fields[name]) is not int or fields[name] < 0:
                raise GuardianSnapshotIPCError("invalid numeric field: " + name)
        return sequence, GuardianVoiceSnapshot(**fields)

    @staticmethod
    def _reply(connection, ok, code, sequence=None):
        response = {"ok": ok, "code": code}
        if sequence is not None:
            response["sequence"] = sequence
        try:
            connection.sendall(
                json.dumps(response, separators=(",", ":")).encode() + b"\n"
            )
        except OSError:
            pass

    def _remove_owned_socket(self):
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
