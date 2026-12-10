#!/usr/bin/env python3
"""Strict one-shot client for the local ALPHA MEMORY stdio engine."""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path

ENGINE = Path("/usr/bin/alpha-memory")
MAX_REQUEST = 1_048_576
MAX_RESPONSE = 1_048_576


class MemoryError(RuntimeError):
    pass


def request(action: str, **fields):
    if action not in {"init_project", "save", "search", "delete"}:
        raise MemoryError("Operación de memoria no permitida.")
    payload = {"action": action, **fields}
    try:
        encoded = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    except (TypeError, ValueError) as exc:
        raise MemoryError("Solicitud de memoria no válida.") from exc
    if len(encoded) > MAX_REQUEST:
        raise MemoryError("La solicitud supera el límite permitido.")
    if not ENGINE.is_file():
        raise MemoryError("ALPHA MEMORY todavía no está instalado en este sistema.")

    # Preserve the desktop session environment (notably HOME and locale), while
    # keeping executable lookup deterministic. Never invoke a shell or proxy.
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
        result = json.loads(lines[0]) if lines else None
    except (ValueError, UnicodeError, IndexError) as exc:
        raise MemoryError("ALPHA MEMORY devolvió una respuesta inválida.") from exc
    if not isinstance(result, dict) or result.get("ok") is not True:
        raise MemoryError(
            result.get("error", "Operación de memoria rechazada.")
            if isinstance(result, dict) else "Respuesta inválida."
        )
    return result.get("data")
