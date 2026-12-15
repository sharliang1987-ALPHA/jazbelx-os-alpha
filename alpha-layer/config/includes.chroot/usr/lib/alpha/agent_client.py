#!/usr/bin/env python3
"""Authenticated client for the ALPHA AGENT API."""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit


DEFAULT_AGENT_URL = "http://127.0.0.1:8000"


class AgentError(RuntimeError):
    pass


def validate_agent_url(value: str) -> str:
    value = value.strip().rstrip("/")
    parsed = urlsplit(value)
    local = parsed.hostname in {"127.0.0.1", "localhost", "::1"}
    if parsed.scheme != "https" and not (parsed.scheme == "http" and local):
        raise AgentError("ALPHA AGENT requiere HTTPS; HTTP solo se permite en loopback.")
    if not parsed.hostname or parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise AgentError("La dirección de ALPHA AGENT no es válida.")
    if parsed.path not in {"", "/"}:
        raise AgentError("La dirección base no debe incluir una ruta.")
    return value


def load_agent_token() -> str:
    env_token = os.environ.get("ALPHA_API_TOKEN", "").strip()
    if env_token:
        return env_token
    token_file = Path.home() / ".config/alpha/agent-token"
    try:
        token = token_file.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise AgentError("Falta la credencial local de ALPHA AGENT.") from exc
    if not token or len(token) < 32:
        raise AgentError("La credencial local de ALPHA AGENT no es válida.")
    if os.name == "posix" and token_file.stat().st_mode & 0o077:
        raise AgentError("La credencial debe tener permisos privados (chmod 600).")
    return token


class AlphaAgentClient:
    def __init__(self, base_url: str = DEFAULT_AGENT_URL, token: str | None = None, timeout: int = 90):
        self.base_url = validate_agent_url(base_url)
        self.token = token if token is not None else load_agent_token()
        if len(self.token) < 32:
            raise AgentError("La credencial de ALPHA AGENT debe tener al menos 32 caracteres.")
        self.timeout = timeout

    def _request(self, path: str, payload: dict | None = None) -> dict:
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {
            "Accept": "application/json",
            "Authorization": f"Bearer {self.token}",
            "User-Agent": "ALPHA-OS-Desktop/0.1",
        }
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                raw = response.read(2 * 1024 * 1024 + 1)
                if len(raw) > 2 * 1024 * 1024:
                    raise AgentError("La respuesta de ALPHA AGENT supera 2 MiB.")
                result = json.loads(raw.decode("utf-8"))
                if not isinstance(result, dict):
                    raise AgentError("ALPHA AGENT devolvió una respuesta no válida.")
                return result
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise AgentError("ALPHA AGENT rechazó la credencial. Revisa el token local.") from exc
            if exc.code == 503:
                raise AgentError("ALPHA AGENT está iniciado, pero su motor de IA no está disponible.") from exc
            raise AgentError(f"ALPHA AGENT respondió HTTP {exc.code}.") from exc
        except (urllib.error.URLError, TimeoutError, UnicodeError, json.JSONDecodeError) as exc:
            raise AgentError("No se pudo conectar con ALPHA AGENT. Comprueba que el servicio esté iniciado.") from exc

    def health(self) -> dict:
        return self._request("/health/ready")

    def chat(self, message: str, conversation_id: str | None = None) -> dict:
        payload = {"message": message}
        if conversation_id:
            payload["conversation_id"] = conversation_id
        result = self._request("/api/v1/chat", payload)
        if not isinstance(result.get("response"), str) or not result["response"].strip():
            raise AgentError("ALPHA AGENT devolvió una respuesta vacía.")
        return result
