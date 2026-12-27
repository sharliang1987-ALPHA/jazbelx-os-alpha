"""Authenticated client for the persistent per-user ALPHA AGENT service."""
from __future__ import annotations

import json
import hashlib
import re
import os
import stat
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from uuid import UUID

class AgentRuntimeError(RuntimeError):
    """Safe, user-facing failure from the local Agent service."""

API_URL = "http://127.0.0.1:8765"
UNIT = "alpha-agent.service"

class AgentRuntime:
    """Connects to the session service; closing the UI never stops the service."""
    def __init__(self, model_base_url: str | None = None, *, data_dir=None):
        self.data_dir = Path(data_dir) if data_dir else Path.home() / ".local/share/alpha/agent"
        self._token = None

    def _load_token(self):
        path = self.data_dir / "api.token"
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(path, flags)
        except OSError as exc:
            raise AgentRuntimeError("No existe la identidad local de ALPHA. Inicia el servicio de sesión.") from exc
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) & 0o077 or info.st_size > 256):
                raise AgentRuntimeError("La identidad local de ALPHA no supera la validación de permisos.")
            token = os.read(fd, 257).decode("ascii").strip()
        except (UnicodeError, OSError) as exc:
            raise AgentRuntimeError("No se pudo leer la identidad local de ALPHA.") from exc
        finally:
            os.close(fd)
        if len(token) < 32:
            raise AgentRuntimeError("La identidad local de ALPHA es inválida.")
        self._token = token
        return token

    @staticmethod
    def _validate_project_id(project_id):
        if not isinstance(project_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9:._/-]{0,99}", project_id):
            raise AgentRuntimeError("El identificador del proyecto no es válido.")
        return project_id

    def _conversation_path(self, project_id):
        project_id = self._validate_project_id(project_id)
        digest = hashlib.sha256(project_id.encode("utf-8")).hexdigest()
        return self.data_dir / f"conversation-{digest}.id"

    def _load_conversation_id(self, project_id="personal"):
        path = self._conversation_path(project_id)
        try:
            return str(UUID(path.read_text(encoding="ascii").strip()))
        except (OSError, ValueError, UnicodeError):
            # Backward compatibility: migrate the old single conversation only
            # into the personal project, never into a named project.
            if project_id == "personal":
                try:
                    return str(UUID((self.data_dir / "conversation.id").read_text(encoding="ascii").strip()))
                except (OSError, ValueError, UnicodeError):
                    pass
            return None

    def _save_conversation_id(self, value, project_id="personal"):
        try:
            normalized = str(UUID(value))
        except (ValueError, TypeError, AttributeError) as exc:
            raise AgentRuntimeError("ALPHA AGENT devolvió un identificador de conversación inválido.") from exc
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        destination = self._conversation_path(project_id)
        temporary = destination.with_suffix(".id.new")
        fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC |
                     getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(normalized)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, destination)

    def start(self, model_id: str | None = None):
        if model_id is not None and (not isinstance(model_id, str) or not model_id.strip() or len(model_id) > 200):
            raise AgentRuntimeError("Selecciona un identificador de modelo válido.")
        session_env = {"PATH": "/usr/bin:/bin", "HOME": str(Path.home())}
        for key in ("XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS"):
            value = os.environ.get(key)
            if value:
                session_env[key] = value
        try:
            result = subprocess.run(
                ["/usr/bin/systemctl", "--user", "start", UNIT],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE, text=True, timeout=12, check=False,
                env=session_env,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise AgentRuntimeError("No se pudo solicitar el inicio del servicio ALPHA AGENT.") from exc
        if result.returncode != 0:
            raise AgentRuntimeError("systemd no pudo iniciar ALPHA AGENT. Comprueba el servicio de sesión.")
        deadline = time.monotonic() + 8
        while time.monotonic() < deadline:
            try:
                request = urllib.request.Request(API_URL + "/health/ready", headers={"Accept":"application/json"})
                with urllib.request.urlopen(request, timeout=0.5) as response:
                    health = json.loads(response.read(4096).decode("utf-8"))
                if isinstance(health, dict) and health.get("status") == "ready":
                    self._load_token()
                    return
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, UnicodeError):
                time.sleep(0.2)
        raise AgentRuntimeError("ALPHA AGENT no alcanzó el estado preparado. El servicio puede seguir activo; revisa su registro.")

    def _request(self, path, payload, *, timeout=100):
        if self._token is None:
            self._load_token()
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(data) > 256 * 1024:
            raise AgentRuntimeError("La solicitud supera el límite permitido.")
        request = urllib.request.Request(
            API_URL + path, data=data, method="POST",
            headers={"Authorization": f"Bearer {self._token}",
                     "Content-Type": "application/json", "Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read(1024 * 1024 + 1)
            if len(raw) > 1024 * 1024:
                raise AgentRuntimeError("La respuesta de ALPHA AGENT supera el límite permitido.")
            result = json.loads(raw.decode("utf-8"))
            if not isinstance(result, dict):
                raise AgentRuntimeError("ALPHA AGENT devolvió una respuesta no válida.")
            return result
        except urllib.error.HTTPError as exc:
            raise AgentRuntimeError(f"ALPHA AGENT respondió con HTTP {exc.code}.") from exc
        except (urllib.error.URLError, TimeoutError, OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise AgentRuntimeError("No se pudo completar la comunicación local con ALPHA AGENT.") from exc

    def chat(self, message: str, model_id: str, *, use_memory: bool = False,
             project_id: str = "personal") -> str:
        project_id = self._validate_project_id(project_id)
        self.start(model_id)
        payload = {"message": message, "use_memory": bool(use_memory),
                   "model_id": model_id, "project_id": project_id}
        conversation_id = self._load_conversation_id(project_id)
        if conversation_id:
            payload["conversation_id"] = conversation_id
        result = self._request("/api/v1/chat", payload)
        new_conversation_id, answer = result.get("conversation_id"), result.get("response")
        if not isinstance(new_conversation_id, str) or not isinstance(answer, str) or not answer.strip():
            raise AgentRuntimeError("ALPHA AGENT devolvió una respuesta incompleta.")
        self._save_conversation_id(new_conversation_id, project_id)
        return answer.strip()

    def import_github_repository(self, repository_url: str, model_id: str, ref: str = "main") -> dict:
        self.start(model_id)
        result = self._request("/api/v1/repositories/import",
            {"repository_url": repository_url, "ref": ref}, timeout=220)
        if result.get("imported") is not True:
            raise AgentRuntimeError("ALPHA AGENT no confirmó la importación del repositorio.")
        return result

    def close(self):
        # Deliberately do not stop the user service when the window closes.
        return None
