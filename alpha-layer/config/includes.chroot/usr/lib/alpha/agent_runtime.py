"""Local supervisor and authenticated client for the native ALPHA AGENT API."""
from __future__ import annotations
import json, os, secrets, socket, stat, subprocess, sys, time, urllib.error, urllib.request
from pathlib import Path
from uuid import UUID

NATIVE_ENGINE_ID = "alpha-symbolic-0.1"


class AgentRuntimeError(RuntimeError):
    """Safe, user-facing failure from the local Agent runtime."""


class AgentRuntime:
    """Starts the native ALPHA API as the desktop user; loopback only."""
    def __init__(self, model_base_url: str | None = None, *, agent_root="/usr/lib/alpha/agent",
                 data_dir: str | os.PathLike | None = None):
        # Kept as an ignored compatibility argument for older desktop integrations.
        if model_base_url not in (None, ""):
            parsed = str(model_base_url)
            if not parsed.startswith(("http://127.0.0.1", "http://localhost", "http://[::1]")):
                raise AgentRuntimeError("ALPHA AGENT only accepts local configuration.")
        self.agent_root = Path(agent_root).resolve()
        self.data_dir = Path(data_dir) if data_dir else Path.home() / ".local/share/alpha/agent"
        self.workspace = self.data_dir / "workspace"
        self._process = None
        self._model_id = None
        self._port = None
        self._token = None
        self._conversation_id = self._load_conversation_id()

    def _prepare_directories(self):
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.data_dir.chmod(0o700)
        self.workspace.mkdir(parents=True, exist_ok=True, mode=0o700)
        self.workspace.chmod(0o700)
        if not self.agent_root.is_dir():
            raise AgentRuntimeError("No se encontró el núcleo ALPHA AGENT instalado en ALPHA OS.")

    def _load_token(self):
        self._prepare_directories()
        path = self.data_dir / "api.token"
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        try:
            fd = os.open(path, flags)
        except FileNotFoundError:
            token = secrets.token_urlsafe(48)
            try:
                fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL |
                             getattr(os, "O_NOFOLLOW", 0), 0o600)
            except FileExistsError:
                fd = os.open(path, flags)
            else:
                with os.fdopen(fd, "w", encoding="ascii") as stream:
                    stream.write(token)
                    stream.flush()
                    os.fsync(stream.fileno())
                fd = os.open(path, flags)
        try:
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) & 0o077 or info.st_size > 256):
                raise AgentRuntimeError("El archivo de identidad local de ALPHA no supera la validación de permisos.")
            token = os.read(fd, 257).decode("ascii").strip()
        finally:
            os.close(fd)
        if len(token) < 32:
            raise AgentRuntimeError("La identidad local de ALPHA es inválida.")
        self._token = token
        return token

    def _load_conversation_id(self):
        try:
            return str(UUID((self.data_dir / "conversation.id").read_text(encoding="ascii").strip()))
        except (OSError, ValueError, UnicodeError):
            return None

    def _save_conversation_id(self, value):
        try:
            normalized = str(UUID(value))
        except (ValueError, TypeError, AttributeError) as exc:
            raise AgentRuntimeError("ALPHA AGENT devolvió un identificador de conversación inválido.") from exc
        self.data_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        path = self.data_dir / "conversation.id"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC |
                     getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w", encoding="ascii") as stream:
            stream.write(normalized)
            stream.flush()
            os.fsync(stream.fileno())
        self._conversation_id = normalized

    @staticmethod
    def _allocate_port():
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
            return int(sock.getsockname()[1])

    def start(self, model_id: str = NATIVE_ENGINE_ID):
        if model_id != NATIVE_ENGINE_ID:
            raise AgentRuntimeError("Este build solo permite el motor nativo de ALPHA.")
        if self._process is not None and self._process.poll() is None and self._port is not None:
            try:
                with urllib.request.urlopen(
                    f"http://127.0.0.1:{self._port}/health/ready", timeout=0.5
                ) as response:
                    health = json.loads(response.read(4096).decode("utf-8"))
                if isinstance(health, dict) and health.get("status") == "ready" and health.get("engine") == NATIVE_ENGINE_ID:
                    self._write_runtime_status()
                    return
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, UnicodeError):
                pass
        self.close()
        self._prepare_directories()
        token = self._load_token()
        self._port = self._allocate_port()
        env = os.environ.copy()
        for key in list(env):
            if key.startswith("ALPHA_"):
                env.pop(key, None)
        env.update({
            "ALPHA_API_TOKEN": token, "ALPHA_PROVIDER": "native",
            "ALPHA_LOCAL_BASE_URL": "", "ALPHA_LOCAL_MODEL": NATIVE_ENGINE_ID,
            "ALPHA_CLOUD_ENABLED": "false", "ALPHA_CLOUD_API_KEY": "",
            "ALPHA_CLOUD_BASE_URL": "", "ALPHA_CLOUD_MODEL": "",
            "ALPHA_DATABASE_PATH": str(self.data_dir / "conversations.sqlite3"),
            "ALPHA_TASK_DATABASE_PATH": str(self.data_dir / "tasks.sqlite3"),
            "ALPHA_APPROVAL_DATABASE_PATH": str(self.data_dir / "approvals.sqlite3"),
            "ALPHA_WORKSPACE_PATH": str(self.workspace), "ALPHA_CORS_ORIGINS": "",
            "ALPHA_REQUEST_TIMEOUT_SECONDS": "90", "ALPHA_MAX_MESSAGE_CHARS": "8000",
            "ALPHA_HISTORY_LIMIT": "12",
            "ALPHA_MEMORY_ENABLED": "true" if (Path("/usr/bin/alpha-memory").is_file()
                                                  and os.access("/usr/bin/alpha-memory", os.X_OK)) else "false",
            "ALPHA_MEMORY_ACL_DATABASE_PATH": str(self.data_dir / "memory-acl.sqlite3"),
            "PYTHONPATH": str(self.agent_root), "PYTHONNOUSERSITE": "1",
        })
        command = [sys.executable, "-m", "uvicorn", "alpha.main:app",
                   "--app-dir", str(self.agent_root), "--host", "127.0.0.1",
                   "--port", str(self._port), "--workers", "1",
                   "--log-level", "error", "--no-access-log"]
        try:
            self._process = subprocess.Popen(
                command, cwd=str(self.workspace), env=env,
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, shell=False, close_fds=True,
                start_new_session=True)
        except OSError as exc:
            self._process = None
            raise AgentRuntimeError("No se pudo iniciar ALPHA AGENT. Verifica las dependencias del sistema.") from exc
        self._model_id = model_id
        deadline = time.monotonic() + 15.0
        health_url = f"http://127.0.0.1:{self._port}/health/ready"
        while time.monotonic() < deadline:
            if self._process.poll() is not None:
                self.close()
                raise AgentRuntimeError("ALPHA AGENT se cerró durante el arranque. Revisa la instalación de sus dependencias.")
            try:
                with urllib.request.urlopen(health_url, timeout=0.4) as response:
                    result = json.loads(response.read(4096).decode("utf-8"))
                if isinstance(result, dict) and result.get("status") == "ready":
                    self._write_runtime_status()
                    return
            except (urllib.error.URLError, TimeoutError, OSError, ValueError, UnicodeError):
                time.sleep(0.15)
        self.close()
        raise AgentRuntimeError("ALPHA AGENT no alcanzó el estado listo dentro del tiempo permitido.")

    def _write_runtime_status(self):
        path = self.data_dir / "runtime.json"
        payload = json.dumps({
            "pid": self._process.pid if self._process is not None else None,
            "port": self._port,
            "engine": NATIVE_ENGINE_ID,
        }, separators=(",", ":"))
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC |
                     getattr(os, "O_NOFOLLOW", 0), 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())

    def _request(self, path, payload, *, timeout=100):
        if self._port is None or self._token is None:
            raise AgentRuntimeError("ALPHA AGENT no está iniciado.")
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        if len(data) > 256 * 1024:
            raise AgentRuntimeError("La solicitud supera el límite permitido.")
        request = urllib.request.Request(
            f"http://127.0.0.1:{self._port}{path}", data=data, method="POST",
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

    def chat(self, message: str, model_id: str = NATIVE_ENGINE_ID, *, use_memory: bool = False) -> str:
        self.start(model_id)
        payload = {"message": message, "use_memory": bool(use_memory)}
        if self._conversation_id:
            payload["conversation_id"] = self._conversation_id
        result = self._request("/api/v1/chat", payload)
        conversation_id, answer = result.get("conversation_id"), result.get("response")
        if not isinstance(conversation_id, str) or not isinstance(answer, str) or not answer.strip():
            raise AgentRuntimeError("ALPHA AGENT devolvió una respuesta incompleta.")
        self._save_conversation_id(conversation_id)
        return answer.strip()

    def import_github_repository(self, repository_url: str, model_id: str = NATIVE_ENGINE_ID, ref: str = "main") -> dict:
        self.start(model_id)
        result = self._request(
            "/api/v1/repositories/import",
            {"repository_url": repository_url, "ref": ref}, timeout=220)
        if result.get("imported") is not True:
            raise AgentRuntimeError("ALPHA AGENT no confirmó la importación del repositorio.")
        return result

    def close(self):
        process, self._process = self._process, None
        self._port = None
        self._model_id = None
        try:
            (self.data_dir / "runtime.json").unlink(missing_ok=True)
        except OSError:
            pass
        if process is not None and process.poll() is None:
            try:
                process.terminate()
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=2)
            except OSError:
                pass
