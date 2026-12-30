"""Local, bounded control plane for ALPHA OS desktop and Guardian."""
from __future__ import annotations

import fcntl
import os
import subprocess
import time
import stat
import sys
import unicodedata
from pathlib import Path
from typing import Callable

GUARDIAN_PATH = Path("/usr/local/libexec/alpha-desktop-guardian")
WAKE_LOG = Path("/tmp/alpha-guardian-wake.log")


class SystemControlError(RuntimeError):
    """A requested local system operation could not be completed."""


def is_system_related_request(message: str) -> bool:
    """Return whether a message should be offered to the constrained system-action planner."""
    normalized = unicodedata.normalize("NFKD", str(message).lower())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    terms = (
        "guardian", "sistema", "escritorio", "barra", "tint2", "pcmanfm",
        "servicio", "servicios", "red", "wifi", "internet", "disco",
        "memoria", "cpu", "ram", "reinicia", "repara", "diagnostico",
        "actualizaciones", "administrador", "monitor", "command center",
        "networkmanager", "conectividad", "wifi", "conexion",
        "recupera", "activa", "inicia", "proceso",
    )
    return any(term in normalized for term in terms)


def classify_system_command(message: str) -> str | None:
    """Map explicit, bounded Spanish system commands to registered local actions."""
    normalized = unicodedata.normalize("NFKD", str(message).lower())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    if any(term in normalized for term in ("administrador del sistema", "gestor de actualizaciones", "system manager")) and any(word in normalized for word in ("abre", "abrir", "inicia", "muestra")):
        return "open_system_manager"
    if "command center" in normalized or "centro de comandos" in normalized:
        if any(word in normalized for word in ("abre", "abrir", "inicia", "muestra")):
            return "open_command_center"
    if "monitor" in normalized and any(word in normalized for word in ("abre", "abrir", "inicia", "muestra")):
        return "open_system_monitor"
    if any(term in normalized for term in ("resumen del sistema", "estado general", "recursos del equipo", "estado del equipo", "uso de recursos")):
        return "system_overview"
    if any(term in normalized for term in ("estado de red", "revisa la red", "conectividad", "estado de wifi", "estado de internet")):
        return "network_status"
    if any(term in normalized for term in ("reinicia la red", "reinicia networkmanager", "repara la conexion", "restablece la red")):
        return "restart_network_manager"
    if "guardian" in normalized:
        if any(word in normalized for word in ("despierta", "inicia", "activa", "levanta", "enciende")):
            return "guardian_wake"
        if any(word in normalized for word in ("comprueba", "verifica", "revisa", "estado", "funciona")):
            return "guardian_check"
    if any(term in normalized for term in ("diagnostico", "revisa el sistema", "estado del sistema", "revisa mi equipo")):
        return "system_diagnostics"
    if "tint2" in normalized or "barra" in normalized:
        if any(word in normalized for word in ("reinicia", "recupera", "restaura", "repara")):
            return "restart_tint2"
    if "pcmanfm" in normalized or "escritorio" in normalized:
        if any(word in normalized for word in ("reinicia", "recupera", "restaura", "repara")):
            return "restart_pcmanfm"
    return None


class GuardianController:
    """Inspect and start the session Guardian without creating duplicate instances."""

    def __init__(
        self,
        guardian_path: str | os.PathLike = GUARDIAN_PATH,
        *,
        proc_root: str | os.PathLike = "/proc",
        lock_path: str | os.PathLike | None = None,
        log_path: str | os.PathLike = WAKE_LOG,
        popen: Callable = subprocess.Popen,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.guardian_path = Path(os.environ.get("ALPHA_GUARDIAN_PATH", guardian_path))
        self.proc_root = Path(proc_root)
        uid = os.getuid()
        self.lock_path = Path(lock_path or f"/tmp/alpha-guardian-wake-{uid}.lock")
        self.log_path = Path(log_path)
        self._popen = popen
        self._sleep = sleep

    def _matching_pids(self) -> list[int]:
        expected = os.fsencode(str(self.guardian_path))
        matches: list[int] = []
        try:
            entries = list(self.proc_root.iterdir())
        except OSError as exc:
            raise SystemControlError(f"No se pudo inspeccionar /proc: {exc}") from exc
        for entry in entries:
            if not entry.name.isdigit():
                continue
            try:
                if entry.stat().st_uid != os.getuid():
                    continue
                raw = (entry / "cmdline").read_bytes()
            except OSError:
                continue
            argv = [part for part in raw.split(bytes([0])) if part]
            if expected in argv:
                matches.append(int(entry.name))
        return matches

    def status(self) -> dict:
        try:
            pids = self._matching_pids()
        except SystemControlError as exc:
            return {"state": "unknown", "running": None, "pids": [],
                    "guardian_path": str(self.guardian_path), "message": str(exc)}
        return {
            "state": "active" if pids else "stopped",
            "running": bool(pids),
            "pids": pids,
            "guardian_path": str(self.guardian_path),
        }

    def ensure_running(self) -> dict:
        if not self.guardian_path.is_file():
            return {"state": "missing", "running": False,
                    "message": f"No existe Guardian: {self.guardian_path}"}
        if not os.access(self.guardian_path, os.R_OK):
            return {"state": "permission_error", "running": False,
                    "message": "No hay permiso de lectura para el ejecutable de Guardian."}
        self.lock_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            flags = os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
            fd = os.open(self.lock_path, flags, 0o600)
            info = os.fstat(fd)
            if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                    or stat.S_IMODE(info.st_mode) & 0o077):
                os.close(fd)
                return {"state": "permission_error", "running": False,
                        "message": "El archivo de bloqueo de Guardian no supera la validación de seguridad."}
        except OSError as exc:
            return {"state": "start_failed", "running": False,
                    "message": f"No se pudo preparar el bloqueo de Guardian: {exc}"}
        with os.fdopen(fd, "r+") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            current = self.status()
            if current["running"] is None:
                return {"state": "status_unknown", "running": False,
                        "message": current.get("message", "No se pudo verificar /proc; no se inicia Guardian para evitar duplicados.")}
            if current["running"]:
                return {**current, "state": "already_running",
                        "message": "Guardian ya estaba activo; no se creó otra instancia."}
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
            with self.log_path.open("a", encoding="utf-8") as output:
                output.write(f"START attempt uid={os.getuid()} time={time.time():.3f}\n")
                output.flush()
                try:
                    self._popen(
                        ["/bin/sh", str(self.guardian_path)],
                        stdin=subprocess.DEVNULL,
                        stdout=output,
                        stderr=subprocess.STDOUT,
                        env=os.environ.copy(),
                        close_fds=True,
                        start_new_session=True,
                    )
                except OSError as exc:
                    output.write(f"FAIL spawn: {type(exc).__name__}: {exc}\n")
                    return {"state": "start_failed", "running": False,
                            "message": f"No se pudo iniciar Guardian: {exc}"}
            self._sleep(0.6)
            verified = self.status()
            if verified["running"]:
                with self.log_path.open("a", encoding="utf-8") as output:
                    output.write(f"OK Guardian active pids={verified['pids']}\n")
                return {**verified, "state": "started",
                        "message": "Guardian iniciado y verificado en ejecución."}
            with self.log_path.open("a", encoding="utf-8") as output:
                output.write("FAIL Guardian exited or did not appear in /proc\n")
            return {"state": "start_unverified", "running": False,
                    "message": "Se solicitó el inicio, pero Guardian no permaneció activo."}


class DesktopController:
    """Only exposes bounded, user-session desktop recovery operations."""

    def __init__(
        self,
        *,
        runner: Callable = subprocess.run,
        popen: Callable = subprocess.Popen,
        sleep: Callable[[float], None] = time.sleep,
        tool_paths: dict | None = None,
    ):
        self._runner = runner
        self._popen = popen
        self._sleep = sleep
        self.tool_paths = tool_paths or {
            "system_manager": ("/usr/lib/alpha/system_manager_ui.py", "system manager"),
            "command_center": ("/usr/lib/alpha/command_center.py", "command center"),
            "system_monitor": ("/usr/lib/alpha/system_monitor.py", "alpha system monitor"),
        }

    def status(self) -> dict:
        checks = {}
        for name, args in (
            ("pcmanfm_desktop", ["pgrep", "-a", "-u", str(os.getuid()), "-x", "pcmanfm"]),
            ("tint2", ["pgrep", "-u", str(os.getuid()), "-x", "tint2"]),
            ("openbox", ["pgrep", "-u", str(os.getuid()), "-x", "openbox"]),
        ):
            try:
                result = self._runner(args, capture_output=True, text=True, timeout=3, check=False)
                checks[name] = {"active": result.returncode == 0, "detail": result.stdout.strip()[:500]}
            except (OSError, subprocess.TimeoutExpired) as exc:
                checks[name] = {"active": False, "detail": str(exc)[:300]}
        return checks

    def system_overview(self) -> dict:
        """Collect bounded, read-only resource, storage, process and service health data."""
        commands = {
            "uptime": ["/usr/bin/uptime"],
            "memory": ["/usr/bin/free", "-h"],
            "storage": ["/usr/bin/df", "-h", "-x", "tmpfs", "-x", "devtmpfs"],
            "top_processes": ["/usr/bin/ps", "-eo", "pid,comm,%cpu,%mem", "--sort=-%cpu"],
            "failed_services": ["/usr/bin/systemctl", "--no-pager", "--plain", "--failed"],
        }
        details = {}
        for name, command in commands.items():
            try:
                result = self._runner(
                    command, capture_output=True, text=True, timeout=8, check=False,
                )
                output = (result.stdout or result.stderr or "").strip()
                if name == "top_processes":
                    output = "\\n".join(output.splitlines()[:9])
                details[name] = {
                    "available": result.returncode == 0,
                    "output": output[:5000],
                    "returncode": result.returncode,
                }
            except (OSError, subprocess.TimeoutExpired) as exc:
                details[name] = {
                    "available": False, "output": str(exc)[:500],
                    "returncode": None,
                }
        return {"state": "read", "details": details}

    def network_status(self) -> dict:
        """Read network-manager and interface state using fixed, non-mutating commands."""
        details = {}
        for key, command in (
            ("network_manager", ["nmcli", "-t", "-f", "STATE,CONNECTIVITY", "general"]),
            ("interfaces", ["ip", "-brief", "address"]),
        ):
            try:
                result = self._runner(command, capture_output=True, text=True, timeout=5, check=False)
                details[key] = {
                    "available": result.returncode == 0,
                    "output": (result.stdout or result.stderr or "").strip()[:2000],
                }
            except (OSError, subprocess.TimeoutExpired) as exc:
                details[key] = {"available": False, "output": str(exc)[:500]}
        return {"state": "read", "details": details}

    def restart_network_manager(self) -> dict:
        """Restart only NetworkManager through polkit, then verify service state."""
        try:
            result = self._runner(
                ["pkexec", "/usr/bin/systemctl", "restart", "NetworkManager.service"],
                capture_output=True, text=True, timeout=60, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"state": "failed", "message": f"No se pudo solicitar la autorización o reiniciar la red: {exc}"}
        if result.returncode != 0:
            detail = (result.stderr or result.stdout or "Operación cancelada o denegada.").strip()
            return {"state": "failed", "message": f"NetworkManager no se reinició: {detail[-1000:]}"}
        try:
            active = self._runner(
                ["/usr/bin/systemctl", "is-active", "NetworkManager.service"],
                capture_output=True, text=True, timeout=5, check=False,
            )
            connectivity = self._runner(
                ["nmcli", "-t", "-f", "CONNECTIVITY", "general"],
                capture_output=True, text=True, timeout=5, check=False,
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"state": "unverified", "message": f"El reinicio fue solicitado, pero no se pudo verificar: {exc}"}
        if active.returncode == 0 and active.stdout.strip() == "active":
            state = connectivity.stdout.strip() if connectivity.returncode == 0 else "no disponible"
            return {"state": "verified",
                    "message": f"NetworkManager está activo otra vez. Conectividad reportada por nmcli: {state}."}
        return {"state": "unverified",
                "message": "Se autorizó el reinicio, pero NetworkManager no aparece activo al verificarlo."}

    def open_alpha_tool(self, tool: str) -> dict:
        """Launch only installed ALPHA desktop tools and verify their X11 window."""
        if tool not in self.tool_paths:
            raise SystemControlError("Herramienta ALPHA no permitida.")
        script, marker = self.tool_paths[tool]
        path = Path(script)
        if not path.is_file():
            return {"state": "missing", "tool": tool, "message": f"No existe el módulo ALPHA: {path}"}
        try:
            process = self._popen(
                [sys.executable, str(path)],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, env=os.environ.copy(),
                close_fds=True, start_new_session=True,
            )
        except OSError as exc:
            return {"state": "failed", "tool": tool, "message": f"No se pudo abrir {tool}: {exc}"}
        for _ in range(10):
            if process.poll() is not None:
                return {"state": "failed", "tool": tool,
                        "message": f"{tool} terminó antes de mostrar su ventana (código {process.returncode})."}
            try:
                windows = self._runner(
                    ["xwininfo", "-root", "-tree"],
                    capture_output=True, text=True, timeout=2, check=False,
                )
                if windows.returncode == 0 and marker in windows.stdout.lower():
                    return {"state": "verified", "tool": tool,
                            "message": f"{tool} abierto y ventana detectada en X11."}
            except (OSError, subprocess.TimeoutExpired):
                pass
            self._sleep(0.5)
        return {"state": "unverified", "tool": tool,
                "message": f"Se inició {tool}, pero no se verificó su ventana en X11."}

    def restart_component(self, component: str) -> dict:
        if component == "tint2":
            stop = ["pkill", "-u", str(os.getuid()), "-x", "tint2"]
            start = ["tint2", "-c", "/etc/xdg/tint2/tint2rc"]
            marker = "tint2"
        elif component == "pcmanfm":
            stop = ["pkill", "-u", str(os.getuid()), "-x", "pcmanfm"]
            start = ["pcmanfm", "--desktop", "--profile=alpha"]
            marker = "pcmanfm"
        else:
            raise SystemControlError("Componente no permitido para recuperación automática.")
        try:
            self._runner(stop, capture_output=True, text=True, timeout=3, check=False)
            self._popen(start, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL, close_fds=True, start_new_session=True)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return {"state": "failed", "component": component, "message": str(exc)}
        for _ in range(10):
            try:
                process = self._runner(
                    ["pgrep", "-u", str(os.getuid()), "-x", component],
                    capture_output=True, text=True, timeout=2, check=False,
                )
                windows = self._runner(
                    ["xwininfo", "-root", "-tree"],
                    capture_output=True, text=True, timeout=2, check=False,
                )
                if process.returncode == 0 and windows.returncode == 0 and marker in windows.stdout.lower():
                    return {"state": "verified", "component": component,
                            "message": f"{component} reiniciado y ventana detectada en X11."}
            except (OSError, subprocess.TimeoutExpired):
                pass
            self._sleep(0.5)
        return {"state": "unverified", "component": component,
                "message": f"Se solicitó reiniciar {component}, pero no se verificó una ventana visible en X11."}
