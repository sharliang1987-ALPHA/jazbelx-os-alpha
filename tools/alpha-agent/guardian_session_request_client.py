"""Strict desktop client for the authenticated ALPHA Guardian session socket.

The client sends intent only. It never supplies process identity, session IDs,
OS permission evidence, or claims about successful microphone enforcement.
Kernel peer credentials and policy decisions remain owned by the Guardian
service.
"""
from __future__ import annotations

import json
import socket
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


class GuardianSessionClientError(RuntimeError):
    """The Guardian session authority could not validate or complete a request."""


@dataclass(frozen=True)
class GuardianSessionRequestResult:
    state: str
    session_id: str | None
    generation: int
    reason: str


class GuardianSessionRequestClient:
    PROTOCOL = "alpha.guardian.session-request.v1"
    MAX_REPLY_BYTES = 512
    DEFAULT_TIMEOUT_SECONDS = 1.5
    RESOURCES = frozenset({"microphone", "speaker", "renderer"})

    def __init__(
        self,
        socket_path: str | Path = "/run/alpha-guardian/session.sock",
        *,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self.path = Path(socket_path)
        if not self.path.is_absolute() or len(str(self.path).encode()) >= 104:
            raise ValueError("Guardian socket path must be absolute and fit AF_UNIX limits")
        if type(timeout_seconds) not in (int, float) or not 0.1 <= timeout_seconds <= 10:
            raise ValueError("timeout must be in [0.1, 10] seconds")
        self._timeout = float(timeout_seconds)

    def bind(self) -> GuardianSessionRequestResult:
        return self._request("bind")

    def revalidate(self) -> GuardianSessionRequestResult:
        return self._request("revalidate")

    def register_capture(self, capture_pid: int, generation: int) -> GuardianSessionRequestResult:
        if type(capture_pid) is not int or capture_pid <= 0:
            raise ValueError("capture_pid must be a positive integer")
        if type(generation) is not int or generation <= 0:
            raise ValueError("generation must be a positive integer")
        return self._request("register_capture", capture_pid=capture_pid, generation=generation)

    def unregister_capture(self, capture_pid: int) -> GuardianSessionRequestResult:
        if type(capture_pid) is not int or capture_pid <= 0:
            raise ValueError("capture_pid must be a positive integer")
        return self._request("unregister_capture", capture_pid=capture_pid)

    def grant_consent(self, resources: Iterable[str]) -> GuardianSessionRequestResult:
        if isinstance(resources, (str, bytes)):
            raise ValueError("resources must be a collection of resource names")
        try:
            selected = tuple(resources)
        except TypeError as exc:
            raise ValueError("resources must be iterable") from exc
        if (not selected or len(selected) > 3
                or any(not isinstance(item, str) for item in selected)
                or len(set(selected)) != len(selected)
                or not set(selected).issubset(self.RESOURCES)):
            raise ValueError("resources must be unique supported Guardian resource names")
        return self._request("grant_consent", resources=list(selected))

    def revoke_consent(self, resources: Iterable[str] | None = None) -> GuardianSessionRequestResult:
        if resources is None:
            return self._request("revoke_consent")
        if isinstance(resources, (str, bytes)):
            raise ValueError("resources must be a collection of voice resource names")
        try:
            selected = tuple(resources)
        except TypeError as exc:
            raise ValueError("resources must be iterable") from exc
        if (not selected or len(selected) > 2
                or any(not isinstance(item, str) for item in selected)
                or len(set(selected)) != len(selected)
                or not set(selected).issubset({"microphone", "speaker"})):
            raise ValueError("revocation resources must be unique microphone/speaker names")
        return self._request("revoke_consent", resources=list(selected))

    def _request(self, operation: str, **fields) -> GuardianSessionRequestResult:
        payload = {"protocol": self.PROTOCOL, "operation": operation, **fields}
        raw = json.dumps(payload, separators=(",", ":"), allow_nan=False).encode("utf-8") + b"\n"
        if len(raw) > 1024:
            raise GuardianSessionClientError("Guardian request exceeds protocol limit")
        client = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            client.settimeout(self._timeout)
            client.connect(str(self.path))
            client.sendall(raw)
            response = self._read_reply(client)
        except OSError as exc:
            raise GuardianSessionClientError("Guardian session authority is unavailable") from exc
        finally:
            client.close()

        if not isinstance(response, dict) or response.get("ok") is not True:
            code = response.get("code", "invalid_reply") if isinstance(response, dict) else "invalid_reply"
            raise GuardianSessionClientError("Guardian rejected the request: " + str(code))
        required = {"ok", "code", "state", "session_id", "generation", "reason"}
        if set(response) != required or response.get("code") != "accepted":
            raise GuardianSessionClientError("Guardian returned an invalid success response")
        state = response.get("state")
        session_id = response.get("session_id")
        generation = response.get("generation")
        reason = response.get("reason")
        if (state not in {"ready", "session_bound", "authorized", "degraded", "stopping", "stopped", "failed"}
                or (session_id is not None and (not isinstance(session_id, str) or not session_id))
                or type(generation) is not int or generation < 0
                or not isinstance(reason, str)):
            raise GuardianSessionClientError("Guardian response fields are malformed")
        if operation in {"bind", "revalidate", "grant_consent", "revoke_consent", "register_capture", "unregister_capture"} and session_id is None:
            raise GuardianSessionClientError("Guardian returned no active desktop session")
        expected = {
            "bind": {"session_bound", "authorized"},
            "revalidate": {"session_bound", "authorized"},
            "grant_consent": {"authorized"},
            "revoke_consent": {"session_bound", "authorized"},
            "register_capture": {"authorized"},
            "unregister_capture": {"session_bound", "authorized"},
        }
        if state not in expected[operation]:
            raise GuardianSessionClientError("Guardian returned an unexpected lifecycle state")
        return GuardianSessionRequestResult(state, session_id, generation, reason)

    @classmethod
    def _read_reply(cls, client: socket.socket) -> dict:
        data = bytearray()
        while len(data) <= cls.MAX_REPLY_BYTES:
            chunk = client.recv(1)
            if not chunk:
                break
            if chunk == b"\n":
                trailing = client.recv(1)
                if trailing:
                    raise GuardianSessionClientError("Guardian reply contains trailing data")
                break
            data.extend(chunk)
        if not data or len(data) > cls.MAX_REPLY_BYTES:
            raise GuardianSessionClientError("Guardian reply is empty or oversized")
        try:
            response = json.loads(data.decode("utf-8"))
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise GuardianSessionClientError("Guardian reply is invalid JSON") from exc
        return response

