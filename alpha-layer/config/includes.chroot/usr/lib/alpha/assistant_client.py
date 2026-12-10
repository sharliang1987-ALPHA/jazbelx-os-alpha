#!/usr/bin/env python3
"""Safe, minimal client for the local Jan OpenAI-compatible API."""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from urllib.parse import urlsplit

DEFAULT_BASE_URL = "http://127.0.0.1:1337/v1"


class AssistantError(RuntimeError):
    pass


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Keep the loopback-only trust boundary intact across HTTP responses."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_base_url(base_url: str) -> str:
    value = base_url.strip().rstrip("/")
    parsed = urlsplit(value)
    if parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "::1", "localhost"):
        raise AssistantError("El motor local solo puede usar HTTP en loopback (127.0.0.1/::1/localhost).")
    if parsed.username or parsed.password or parsed.query or parsed.fragment:
        raise AssistantError("La URL del motor contiene componentes no permitidos.")
    if parsed.path not in ("", "/", "/v1"):
        raise AssistantError("La ruta base debe ser /v1.")
    return value if parsed.path == "/v1" else value + "/v1"


class JanClient:
    def __init__(self, base_url: str = DEFAULT_BASE_URL, timeout: int = 12):
        self.base_url = validate_base_url(base_url)
        self.timeout = timeout
        # Do not inherit proxy settings or follow redirects: requests and prompts
        # must remain on the explicitly approved loopback endpoint.
        self._opener = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            _NoRedirect(),
        )

    def _request(self, path: str, payload: dict | None = None) -> dict:
        if path not in ("/models", "/chat/completions"):
            raise AssistantError("La ruta solicitada no está permitida.")
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        headers = {"Accept": "application/json", "User-Agent": "ALPHA-Assistant/0.1"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        request = urllib.request.Request(self.base_url + path, data=data, headers=headers)
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                raw = response.read(2 * 1024 * 1024 + 1)
                if len(raw) > 2 * 1024 * 1024:
                    raise AssistantError("La respuesta del motor supera el límite de 2 MiB.")
                result = json.loads(raw.decode("utf-8"))
                if not isinstance(result, dict):
                    raise AssistantError("El motor devolvió una respuesta no válida.")
                return result
        except urllib.error.HTTPError as exc:
            raise AssistantError(f"Jan respondió HTTP {exc.code}. Verifica el modelo y el servidor API.") from exc
        except (urllib.error.URLError, TimeoutError, UnicodeError, json.JSONDecodeError) as exc:
            raise AssistantError("No se pudo conectar con Jan. Abre Jan, carga un modelo e inicia su API local.") from exc

    def models(self) -> list[dict]:
        result = self._request("/models")
        items = result.get("data", [])
        if not isinstance(items, list):
            raise AssistantError("La lista de modelos de Jan tiene un formato inesperado.")
        return [item for item in items if isinstance(item, dict) and isinstance(item.get("id"), str)]

    def chat(self, messages: list[dict], model: str) -> str:
        if not model:
            raise AssistantError("No hay un modelo seleccionado. Carga uno en Jan e inténtalo de nuevo.")
        result = self._request("/chat/completions", {
            "model": model,
            "messages": messages,
            "stream": False,
        })
        choices = result.get("choices")
        if not isinstance(choices, list) or not choices:
            raise AssistantError("El motor no devolvió ninguna respuesta.")
        message = choices[0].get("message", {}) if isinstance(choices[0], dict) else {}
        content = message.get("content") if isinstance(message, dict) else None
        if isinstance(content, list):
            content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
        if not isinstance(content, str) or not content.strip():
            raise AssistantError("La respuesta del modelo llegó vacía o en un formato no compatible.")
        return content.strip()
