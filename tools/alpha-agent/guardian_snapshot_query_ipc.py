"""Authenticated read-only Guardian snapshot query channel for alpha-voice.

The desktop session owns the trusted snapshot store and serves one-shot queries
only to the dedicated alpha-voice UID/GID. The worker authenticates the desktop
server with SO_PEERCRED and enforces sequence, generation, and freshness locally.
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
from guardian_voice_snapshot_provider import GuardianSnapshotProviderError, GuardianVoiceSnapshotStore


class GuardianSnapshotQueryError(PermissionError):
    pass


class GuardianSnapshotUnixQueryServer:
    PROTOCOL = "alpha.guardian.voice-snapshot-query.v1"
    MAX_REQUEST_BYTES = 256
    MAX_REPLY_BYTES = 4096

    def __init__(self, socket_path, store, *, expected_uid, allowed_gid):
        if not isinstance(store, GuardianVoiceSnapshotStore):
            raise TypeError("store must be GuardianVoiceSnapshotStore")
        if type(expected_uid) is not int or expected_uid < 1:
            raise ValueError("expected_uid must be a positive system UID")
        if type(allowed_gid) is not int or allowed_gid < 1:
            raise ValueError("allowed_gid must be a positive system GID")
        self.path = Path(socket_path)
        if not self.path.is_absolute() or len(os.fsencode(self.path)) >= 104:
            raise ValueError("socket path must be absolute and fit AF_UNIX limits")
        self.store = store
        self.expected_uid = expected_uid
        self.allowed_gid = allowed_gid
        self._server = None
        self._stop = threading.Event()
        self._identity = None

    def bind(self):
        if self._server is not None:
            raise GuardianSnapshotQueryError("query server is already bound")
        try:
            parent = self.path.parent.lstat()
        except OSError as exc:
            raise GuardianSnapshotQueryError("query socket directory is unavailable") from exc
        if (not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.getuid()
                or parent.st_gid != self.allowed_gid
                or stat.S_IMODE(parent.st_mode) != 0o710):
            raise GuardianSnapshotQueryError("query socket directory ownership or mode is invalid")
        if self.path.exists() or self.path.is_symlink():
            raise GuardianSnapshotQueryError("refusing to replace existing query socket")
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            server.bind(str(self.path))
            os.chown(self.path, os.getuid(), self.allowed_gid)
            os.chmod(self.path, 0o660)
            info = self.path.lstat()
            if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid()
                    or info.st_gid != self.allowed_gid or stat.S_IMODE(info.st_mode) != 0o660):
                raise GuardianSnapshotQueryError("query socket ownership or mode verification failed")
            self._identity = (info.st_dev, info.st_ino)
            server.listen(4)
            server.settimeout(0.25)
            self._server = server
        except Exception:
            server.close()
            self._remove_owned_socket()
            raise

    def serve_forever(self):
        if self._server is None:
            raise GuardianSnapshotQueryError("bind() must be called before serving")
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
                self._handle(connection)

    def _handle(self, connection):
        connection.settimeout(0.5)
        try:
            if not hasattr(socket, "SO_PEERCRED"):
                raise GuardianSnapshotQueryError("SO_PEERCRED is unavailable")
            raw = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            pid, uid, gid = struct.unpack("3i", raw)
            if (pid <= 0 or uid != self.expected_uid
                    or not self._peer_has_allowed_group(connection, gid, self.allowed_gid)):
                self._reply(connection, {"ok": False, "code": "peer_denied"})
                return
            request = self._read_request(connection)
            if request != {"protocol": self.PROTOCOL, "operation": "get_snapshot"}:
                self._reply(connection, {"ok": False, "code": "invalid_request"})
                return
            snapshot = self.store.get_snapshot()
            sequence = self.store.last_sequence
            if sequence < 0:
                raise GuardianSnapshotQueryError("trusted snapshot sequence is unavailable")
            fields = {name: getattr(snapshot, name) for name in (
                "guardian_healthy", "user_consent", "microphone_permission",
                "microphone_available", "speaker_permission", "speaker_available",
                "renderer_permission", "renderer_available", "captured_monotonic_ms",
                "generation")}
            self._reply(connection, {"ok": True, "code": "snapshot", "sequence": sequence,
                                     "snapshot": fields})
        except (OSError, ValueError, TypeError, GuardianSnapshotProviderError,
                GuardianSnapshotQueryError):
            self._reply(connection, {"ok": False, "code": "snapshot_unavailable"})

    @staticmethod
    def _peer_has_allowed_group(connection, primary_gid, allowed_gid):
        """Authorize primary or kernel-reported supplementary transport membership."""
        if primary_gid == allowed_gid:
            return True
        option = getattr(socket, "SO_PEERGROUPS", 59)
        try:
            raw = connection.getsockopt(socket.SOL_SOCKET, option, 4 * 65536)
        except OSError:
            return False
        if not raw or len(raw) % 4:
            return False
        try:
            groups = struct.unpack(f"{len(raw) // 4}I", raw)
        except struct.error:
            return False
        return allowed_gid in groups

    def _read_request(self, connection):
        data = bytearray()
        while len(data) <= self.MAX_REQUEST_BYTES:
            chunk = connection.recv(min(128, self.MAX_REQUEST_BYTES + 1 - len(data)))
            if not chunk:
                break
            newline = chunk.find(b"\n")
            if newline >= 0:
                data.extend(chunk[:newline])
                if chunk[newline + 1:].strip():
                    raise GuardianSnapshotQueryError("query request has trailing data")
                break
            data.extend(chunk)
        if not data or len(data) > self.MAX_REQUEST_BYTES:
            raise GuardianSnapshotQueryError("query request is empty or oversized")
        try:
            payload = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
        except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
            raise GuardianSnapshotQueryError("query request is invalid JSON") from exc
        return payload

    @classmethod
    def _reply(cls, connection, payload):
        try:
            raw = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"
            if len(raw) <= cls.MAX_REPLY_BYTES:
                connection.sendall(raw)
        except (OSError, ValueError):
            pass

    def _remove_owned_socket(self):
        identity, self._identity = self._identity, None
        if identity is None:
            return
        try:
            info = self.path.lstat()
            if stat.S_ISSOCK(info.st_mode) and (info.st_dev, info.st_ino) == identity:
                self.path.unlink()
        except FileNotFoundError:
            pass

    def close(self):
        self._stop.set()
        server, self._server = self._server, None
        if server is not None:
            server.close()
        self._remove_owned_socket()


class GuardianSnapshotUnixQueryClient:
    PROTOCOL = GuardianSnapshotUnixQueryServer.PROTOCOL
    MAX_REPLY_BYTES = GuardianSnapshotUnixQueryServer.MAX_REPLY_BYTES

    def __init__(self, socket_path, *, expected_peer_uid, clock_ms,
                 max_age_ms=1000, timeout_seconds=0.5):
        self.path = Path(socket_path)
        if not self.path.is_absolute() or len(os.fsencode(self.path)) >= 104:
            raise ValueError("socket path must be absolute and fit AF_UNIX limits")
        if type(expected_peer_uid) is not int or expected_peer_uid < 1:
            raise ValueError("expected_peer_uid must be a positive system UID")
        if not callable(clock_ms):
            raise TypeError("clock_ms must be callable")
        if type(max_age_ms) is not int or max_age_ms <= 0:
            raise ValueError("max_age_ms must be positive")
        if type(timeout_seconds) not in (int, float) or not 0.1 <= timeout_seconds <= 5:
            raise ValueError("timeout_seconds must be in [0.1, 5]")
        self._expected_uid = expected_peer_uid
        self._clock = clock_ms
        self._timeout = float(timeout_seconds)
        self._store = GuardianVoiceSnapshotStore(
            expected_uid=expected_peer_uid, clock_ms=clock_ms, max_age_ms=max_age_ms)

    def __call__(self):
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            client.settimeout(self._timeout)
            client.connect(str(self.path))
            if not hasattr(socket, "SO_PEERCRED"):
                raise GuardianSnapshotQueryError("SO_PEERCRED is unavailable")
            raw = client.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            pid, uid, gid = struct.unpack("3i", raw)
            if pid <= 0 or uid != self._expected_uid or gid < 0:
                raise GuardianSnapshotQueryError("snapshot query server identity denied")
            request = json.dumps({"protocol": self.PROTOCOL, "operation": "get_snapshot"},
                                 separators=(",", ":")).encode("utf-8") + b"\n"
            client.sendall(request)
            payload = self._read_reply(client)
        except GuardianSnapshotQueryError:
            raise
        except OSError as exc:
            raise GuardianSnapshotQueryError("Guardian snapshot query transport unavailable") from exc
        finally:
            client.close()
        if (not isinstance(payload, dict) or payload.get("ok") is not True
                or payload.get("code") != "snapshot"
                or set(payload) != {"ok", "code", "sequence", "snapshot"}):
            raise GuardianSnapshotQueryError("trusted Guardian snapshot query was denied")
        sequence, fields = payload["sequence"], payload["snapshot"]
        required = {"guardian_healthy", "user_consent", "microphone_permission",
                    "microphone_available", "speaker_permission", "speaker_available",
                    "renderer_permission", "renderer_available", "captured_monotonic_ms",
                    "generation"}
        if type(sequence) is not int or sequence < 0 or not isinstance(fields, dict) or set(fields) != required:
            raise GuardianSnapshotQueryError("snapshot query response schema is invalid")
        boolean_fields = required - {"captured_monotonic_ms", "generation"}
        if any(type(fields[name]) is not bool for name in boolean_fields):
            raise GuardianSnapshotQueryError("snapshot query contains invalid capability types")
        if any(type(fields[name]) is not int or fields[name] < 0
               for name in ("captured_monotonic_ms", "generation")):
            raise GuardianSnapshotQueryError("snapshot query contains invalid numeric fields")
        try:
            snapshot = GuardianVoiceSnapshot(**fields)
            if sequence == self._store.last_sequence:
                current = self._store.get_snapshot()
                if snapshot != current:
                    raise GuardianSnapshotQueryError("snapshot changed without a sequence increment")
                return current
            self._store.publish_authenticated(snapshot, peer_uid=uid, peer_pid=pid, sequence=sequence)
            return self._store.get_snapshot()
        except (GuardianSnapshotProviderError, TypeError, ValueError) as exc:
            raise GuardianSnapshotQueryError("snapshot query response failed trust validation") from exc

    @classmethod
    def _read_reply(cls, client):
        data = bytearray()
        while len(data) <= cls.MAX_REPLY_BYTES:
            chunk = client.recv(min(512, cls.MAX_REPLY_BYTES + 1 - len(data)))
            if not chunk:
                break
            newline = chunk.find(b"\n")
            if newline >= 0:
                data.extend(chunk[:newline])
                if chunk[newline + 1:].strip():
                    raise GuardianSnapshotQueryError("snapshot query reply has trailing data")
                break
            data.extend(chunk)
        if not data or len(data) > cls.MAX_REPLY_BYTES:
            raise GuardianSnapshotQueryError("snapshot query reply is empty or oversized")
        try:
            return json.loads(data.decode("utf-8"), object_pairs_hook=_unique_object)
        except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
            raise GuardianSnapshotQueryError("snapshot query reply is invalid JSON") from exc

def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result
