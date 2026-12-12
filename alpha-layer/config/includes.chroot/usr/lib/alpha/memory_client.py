#!/usr/bin/env python3
"""Strict protocol-v1 client for the local ALPHA MEMORY stdio engine."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from uuid import uuid4

ENGINE = Path("/usr/bin/alpha-memory")
PROTOCOL_VERSION = 1
MAX_REQUEST = 1_048_576
MAX_RESPONSE = 1_048_576


class MemoryError(RuntimeError):
    pass


def request(action: str, **fields):
    if action not in {"init_project", "save", "search", "delete"}:
        raise MemoryError("Operación de memoria no permitida.")
    request_id = uuid4().hex
    payload = {
        "protocol_version": PROTOCOL_VERSION,
        "request_id": request_id,
        "action": action,
        **fields,
    }
    try:
        encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise MemoryError("Solicitud de memoria no válida.") from exc
    if len(encoded) > MAX_REQUEST:
        raise MemoryError("La solicitud supera el límite permitido.")
    if not ENGINE.is_file():
        raise MemoryError("ALPHA MEMORY todavía no está instalado en este sistema.")

    child_env = os.environ.copy()
    child_env["PATH"] = "/usr/bin:/bin"
    child_env["HOME"] = os.path.expanduser("~")
    for proxy_name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                       "http_proxy", "https_proxy", "all_proxy"):
        child_env.pop(proxy_name, None)

    try:
        completed = subprocess.run(
            [str(ENGINE)], input=encoded + b"\n", stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=8, check=False, shell=False,
            env=child_env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise MemoryError("No se pudo iniciar ALPHA MEMORY.") from exc
    if completed.returncode != 0 or len(completed.stdout) > MAX_RESPONSE:
        raise MemoryError("ALPHA MEMORY terminó con un error.")
    try:
        lines = completed.stdout.decode("utf-8").splitlines()
        if len(lines) != 1 or not lines[0]:
            raise ValueError("expected exactly one response frame")
        result = json.loads(lines[0])
    except (ValueError, UnicodeError) as exc:
        raise MemoryError("ALPHA MEMORY devolvió una respuesta inválida.") from exc

    if not isinstance(result, dict):
        raise MemoryError("ALPHA MEMORY devolvió una respuesta inválida.")
    if result.get("protocol_version") != PROTOCOL_VERSION:
        raise MemoryError("Versión de protocolo de ALPHA MEMORY incompatible.")
    error = result.get("error")
    # Startup can fail before stdin is consumed, so no caller-generated ID
    # exists yet. Accept only this fixed, error-only startup envelope.
    startup_error = (
        result.get("request_id") == "startup"
        and result.get("ok") is False
        and isinstance(error, dict)
    )
    if result.get("request_id") != request_id and not startup_error:
        raise MemoryError("ALPHA MEMORY devolvió un identificador de solicitud distinto.")
    if result.get("ok") is not True:
        if isinstance(error, dict):
            code = error.get("code", "MEMORY_REJECTED")
            message = error.get("message", "Operación de memoria rechazada.")
            raise MemoryError(f"{code}: {message}")
        raise MemoryError("Operación de memoria rechazada.")
    return result.get("data")
