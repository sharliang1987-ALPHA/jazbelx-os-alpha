"""Bounded stdio adapter for the Rust ALPHA MEMORY engine.

This adapter validates request shapes and responses; it does not authenticate
principals or authorize project access. Call it only behind the gateway.
"""
import json
import uuid
from alpha_memory_response import validate_response
from alpha_memory_transport import invoke_engine, MemoryTransportError

ACTION_FIELDS = {
    "init_project": ({"project_id", "name"}, set()),
    "save": ({"project_id", "record_id", "kind", "title", "content"}, set()),
    "search": ({"project_id", "query"}, {"limit"}),
    "delete": ({"project_id", "record_id"}, set()),
}
class AlphaMemoryAdapterError(RuntimeError):
    pass
class AlphaMemoryAdapter:
    def __init__(self, executable="/usr/bin/alpha-memory", *, home, timeout=8.0,
                 max_request=1_048_576, max_response=1_048_576):
        self.executable, self.home, self.timeout = executable, home, timeout
        self.max_request, self.max_response = max_request, max_response
    def call(self, action, **payload):
        if action not in ACTION_FIELDS:
            raise AlphaMemoryAdapterError("memory action is not allowlisted")
        required, optional = ACTION_FIELDS[action]
        keys = set(payload)
        if not required.issubset(keys) or not keys.issubset(required | optional):
            raise AlphaMemoryAdapterError("memory action payload fields are invalid")
        for key, value in payload.items():
            if key == "limit":
                if not isinstance(value, int) or isinstance(value, bool) or not 1 <= value <= 8:
                    raise AlphaMemoryAdapterError("limit must be an integer from 1 to 8")
            elif not isinstance(value, str):
                raise AlphaMemoryAdapterError(key + " must be a string")
            elif key == "project_id" and (not value.strip() or len(value) > 100):
                raise AlphaMemoryAdapterError("project_id must be a non-empty string up to 100 characters")
        request_id = uuid.uuid4().hex
        request = {"protocol_version": 1, "request_id": request_id, "action": action, **payload}
        try:
            encoded = (json.dumps(request, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n").encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise AlphaMemoryAdapterError("request cannot be serialized") from exc
        if len(encoded) > self.max_request:
            raise AlphaMemoryAdapterError("request exceeds configured limit")
        try:
            response = invoke_engine(self.executable, encoded, home=self.home,
                                     timeout=self.timeout, max_output=self.max_response)
            return validate_response(response, action=action, request_id=request_id)
        except (MemoryTransportError, ValueError) as exc:
            raise AlphaMemoryAdapterError(str(exc)) from exc
