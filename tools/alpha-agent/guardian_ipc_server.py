"""Authenticated, bounded Unix-domain IPC ingress for Guardian voice events.

Transport authentication is performed with Linux SO_PEERCRED. The server accepts
one newline-delimited JSON event per connection and forwards only validated
events to GuardianEventAdapter. It never opens audio devices or grants consent.
"""
from __future__ import annotations
import json, os, socket, stat, struct, threading
from pathlib import Path
from guardian_event_adapter import GuardianEventAdapter, GuardianEventError, GuardianEventType, VerifiedGuardianEvent

class GuardianIPCError(RuntimeError):
    pass

class GuardianUnixIPCServer:
    MAX_MESSAGE_BYTES = 4096
    READ_TIMEOUT_SECONDS = 1.0

    def __init__(self, socket_path, adapter, *, expected_uid, allowed_gid=None, on_verified_event=None):
        if not isinstance(adapter, GuardianEventAdapter):
            raise TypeError("adapter must be a GuardianEventAdapter")
        if type(expected_uid) is not int or expected_uid < 0:
            raise ValueError("expected_uid must be a non-negative integer")
        if allowed_gid is not None and (type(allowed_gid) is not int or allowed_gid < 0):
            raise ValueError("allowed_gid must be a non-negative integer")
        self.path = Path(socket_path)
        if not self.path.is_absolute() or len(os.fsencode(self.path)) >= 104:
            raise ValueError("socket_path must be absolute and fit AF_UNIX limits")
        if on_verified_event is not None and not callable(on_verified_event):
            raise TypeError("on_verified_event must be callable")
        self.adapter, self.expected_uid, self.allowed_gid = adapter, expected_uid, allowed_gid
        self.on_verified_event = on_verified_event
        self._server = None
        self._stop = threading.Event()
        self._socket_identity = None

    def bind(self):
        if self._server is not None:
            raise GuardianIPCError("server is already bound")
        try:
            parent = self.path.parent.stat()
        except OSError as exc:
            raise GuardianIPCError("socket parent directory is unavailable") from exc
        if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != os.geteuid() or parent.st_mode & 0o022:
            raise GuardianIPCError("socket parent must be service-user-owned and not group/world writable")
        if self.path.exists() or self.path.is_symlink():
            raise GuardianIPCError("refusing to replace an existing socket path")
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
                raise GuardianIPCError("bound socket ownership, group, mode or type is invalid")
            self._socket_identity = (info.st_dev, info.st_ino)
            server.listen(8)
            server.settimeout(0.25)
            self._server = server
        except Exception:
            server.close()
            self._remove_owned_socket()
            raise

    def close(self):
        self._stop.set()
        server, self._server = self._server, None
        if server is not None:
            server.close()
        self._remove_owned_socket()

    def serve_forever(self):
        if self._server is None:
            raise GuardianIPCError("bind() must be called before serving")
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

    def _handle_connection(self, connection):
        connection.settimeout(self.READ_TIMEOUT_SECONDS)
        try:
            uid, gid, _pid = self._peer_credentials(connection)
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
            event = self._decode_event(raw)
            affected = self.adapter.handle_verified_event(event)
            if self.on_verified_event is not None:
                try:
                    self.on_verified_event(event, affected)
                except Exception:
                    # Guardian has already invalidated the gate and interrupted
                    # sessions. Report failed process revocation without
                    # terminating the IPC accept loop.
                    self._reply(connection, False, "revocation_failed", list(affected))
                    return
            self._reply(connection, True, "accepted", list(affected))
        except (GuardianIPCError, GuardianEventError, OSError, ValueError, TypeError):
            self._reply(connection, False, "event_rejected")

    @staticmethod
    def _peer_credentials(connection):
        if not hasattr(socket, "SO_PEERCRED"):
            raise GuardianIPCError("SO_PEERCRED is unavailable")
        raw = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        pid, uid, gid = struct.unpack("3i", raw)
        if pid <= 0 or uid < 0 or gid < 0:
            raise GuardianIPCError("invalid kernel peer credentials")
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
    def _decode_event(cls, raw):
        try:
            payload = json.loads(raw.decode("utf-8"), object_pairs_hook=cls._unique_object)
        except (UnicodeError, json.JSONDecodeError, ValueError) as exc:
            raise GuardianIPCError("invalid JSON event") from exc
        required, optional = {"source", "sequence", "generation", "captured_monotonic_ms", "event_type"}, {"session_id"}
        if not isinstance(payload, dict) or not required.issubset(payload) or set(payload) - required - optional:
            raise GuardianIPCError("event fields do not match protocol")
        if not isinstance(payload["source"], str) or not isinstance(payload["event_type"], str):
            raise GuardianIPCError("source and event_type must be text")
        for field in ("sequence", "generation", "captured_monotonic_ms"):
            if type(payload[field]) is not int or payload[field] < 0:
                raise GuardianIPCError("invalid " + field)
        try:
            kind = GuardianEventType(payload["event_type"])
        except ValueError as exc:
            raise GuardianIPCError("unknown event_type") from exc
        session_id = payload.get("session_id")
        if session_id is not None and not isinstance(session_id, str):
            raise GuardianIPCError("session_id must be text or null")
        return VerifiedGuardianEvent(payload["source"], payload["sequence"], payload["generation"],
                                     payload["captured_monotonic_ms"], kind, session_id)

    @staticmethod
    def _reply(connection, ok, code, affected=None):
        response = {"ok": ok, "code": code}
        if affected is not None:
            response["affected_sessions"] = affected
        try:
            connection.sendall(json.dumps(response, separators=(",", ":")).encode() + b"\n")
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
