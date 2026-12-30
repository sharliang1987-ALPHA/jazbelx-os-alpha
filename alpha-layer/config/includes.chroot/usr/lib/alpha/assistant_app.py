#!/usr/bin/env python3
"""ALPHA ASSISTANT desktop shell; Jan remains an optional local model engine."""
from __future__ import annotations

import configparser
import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

from assistant_client import AssistantError, DEFAULT_BASE_URL, JanClient
from agent_runtime import AgentRuntime, AgentRuntimeError
from memory_window import MemoryWindow
from activity_log import record_event
from system_control import DesktopController, GuardianController, classify_system_command, is_system_related_request


def log_activity(message: str, severity: str = "info") -> None:
    try:
        record_event("agent", "alpha-assistant", message, severity)
    except (OSError, ValueError):
        # Logging must never prevent the assistant UI from starting or responding.
        pass

CONFIG = Path("/etc/alpha/assistant.conf")


def load_endpoint() -> str:
    parser = configparser.ConfigParser()
    if parser.read(CONFIG) and parser.has_section("assistant"):
        return parser.get("assistant", "base_url", fallback=DEFAULT_BASE_URL)
    return DEFAULT_BASE_URL


class AlphaAssistant:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("ALPHA ASSISTANT — ALPHA OS")
        self.root.geometry("820x620")
        self.root.minsize(600, 440)
        self.root.configure(bg="#101522")
        self.client = JanClient(load_endpoint())
        self.agent = AgentRuntime(self.client.base_url)
        self.guardian = GuardianController()
        self.desktop = DesktopController()
        self.model_id = ""
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        log_activity("Interfaz de Alpha Assistant iniciada")
        self._append("ALPHA", "Estoy listo. Conecta el motor local y selecciona un modelo. Al enviar tu primer mensaje iniciaré el núcleo ALPHA AGENT de forma local.")
        self.refresh_models()
        self.root.after(1200, self.wake_guardian)
        self.root.after(15000, self._guardian_watchdog)

    def _build(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#101522")
        style.configure("TLabel", background="#101522", foreground="#e8f1ff")
        style.configure("TButton", padding=7)
        header = ttk.Frame(self.root, padding=12)
        header.pack(fill="x")
        ttk.Label(header, text="ALPHA ASSISTANT", font=("DejaVu Sans", 16, "bold")).pack(side="left")
        self.status = ttk.Label(header, text="● Motor desconectado", foreground="#ffbf69")
        self.status.pack(side="right")
        controls = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        controls.pack(fill="x")
        ttk.Label(controls, text="Modelo:").pack(side="left")
        self.model_box = ttk.Combobox(controls, state="readonly", width=34)
        self.model_box.pack(side="left", padx=8)
        self.model_box.bind("<<ComboboxSelected>>", self._select_model)
        ttk.Button(controls, text="Comprobar Jan", command=self.refresh_models).pack(side="left")
        ttk.Button(controls, text="Diagnóstico del sistema", command=self.run_diagnostics).pack(side="left", padx=(8, 0))
        memory_installed = Path("/usr/bin/alpha-memory").is_file() and os.access("/usr/bin/alpha-memory", os.X_OK)
        self.memory_var = tk.BooleanVar(value=False)
        self.memory_toggle = ttk.Checkbutton(controls, text="Consultar registros ALPHA MEMORY", variable=self.memory_var)
        self.memory_toggle.pack(side="left", padx=(8, 0))
        if not memory_installed:
            self.memory_toggle.configure(state="disabled")
        ttk.Button(controls, text="ALPHA MEMORY", command=self.open_memory).pack(side="left", padx=(8, 0))
        system_controls = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        system_controls.pack(fill="x")
        self.guardian_status = ttk.Label(system_controls, text="Guardian: comprobando…", foreground="#ffbf69")
        self.guardian_status.pack(side="left", padx=(0, 12))
        self.guardian_check_button = ttk.Button(system_controls, text="Comprobar Guardian", command=self.check_guardian)
        self.guardian_check_button.pack(side="left")
        self.guardian_wake_button = ttk.Button(system_controls, text="Despertar Guardian", command=self.wake_guardian)
        self.guardian_wake_button.pack(side="left", padx=(8, 0))
        ttk.Button(system_controls, text="Reiniciar barra", command=lambda: self.recover_desktop_component("tint2")).pack(side="left", padx=(8, 0))
        ttk.Button(system_controls, text="Recuperar escritorio", command=lambda: self.recover_desktop_component("pcmanfm")).pack(side="left", padx=(8, 0))
        tool_controls = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        tool_controls.pack(fill="x")
        ttk.Button(tool_controls, text="Gestor de actualizaciones", command=lambda: self.open_alpha_tool("system_manager")).pack(side="left")
        ttk.Button(tool_controls, text="Command Center", command=lambda: self.open_alpha_tool("command_center")).pack(side="left", padx=(8, 0))
        ttk.Button(tool_controls, text="Monitor del sistema", command=lambda: self.open_alpha_tool("system_monitor")).pack(side="left", padx=(8, 0))
        ttk.Button(tool_controls, text="Resumen del sistema", command=self.show_system_overview).pack(side="left", padx=(8, 0))
        ttk.Button(tool_controls, text="Estado de red", command=self.show_network_status).pack(side="left", padx=(8, 0))
        ttk.Button(tool_controls, text="Reiniciar red", command=self.restart_network_manager).pack(side="left", padx=(8, 0))
        self.github_button = ttk.Button(controls, text="Importar GitHub", command=self.import_github_repository)
        self.github_button.pack(side="left", padx=(8, 0))
        self.chat = tk.Text(self.root, wrap="word", bg="#182235", fg="#e8f1ff", insertbackground="white",
                            relief="flat", padx=14, pady=12, font=("DejaVu Sans", 10), state="disabled")
        self.chat.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.chat.tag_configure("speaker", foreground="#5eead4", font=("DejaVu Sans", 10, "bold"))
        compose = ttk.Frame(self.root, padding=12)
        compose.pack(fill="x")
        self.entry = tk.Text(compose, height=3, wrap="word", bg="#182235", fg="#e8f1ff",
                             insertbackground="white", relief="flat", padx=10, pady=8)
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Control-Return>", self._send_shortcut)
        ttk.Button(compose, text="Enviar", command=self.send).pack(side="left", padx=(8, 0))
        ttk.Label(self.root, text="Memoria continua activa: Alpha conserva conversaciones y operaciones; cada semana comprime el historial en archivos verificables.",
                  padding=(12, 0, 12, 10), foreground="#aab8ce").pack(anchor="w")

    def _guardian_watchdog(self):
        self.check_guardian(auto_wake=True)
        self.root.after(15000, self._guardian_watchdog)

    def check_guardian(self, auto_wake=False):
        def worker():
            result = self.guardian.status()
            self.root.after(0, lambda: self._guardian_status_ready(result, auto_wake))
        threading.Thread(target=worker, daemon=True).start()

    def _guardian_status_ready(self, result, auto_wake=False):
        if result.get("running"):
            pids = ", ".join(map(str, result.get("pids", [])))
            self.guardian_status.configure(text=f"Guardian: activo (PID {pids})", foreground="#5eead4")
            if not auto_wake:
                self._append("GUARDIAN", "Guardian está activo. No se inició otra instancia.")
            return
        self.guardian_status.configure(text="Guardian: detenido", foreground="#ffbf69")
        if auto_wake:
            self.wake_guardian()
        else:
            self._append("GUARDIAN", "Guardian no está ejecutándose.")

    def wake_guardian(self):
        self.guardian_wake_button.configure(state="disabled")
        self.guardian_status.configure(text="Guardian: intentando iniciar…", foreground="#ffbf69")
        def worker():
            try:
                result = self.guardian.ensure_running()
            except (OSError, RuntimeError) as exc:
                result = {"state": "start_failed", "running": False,
                          "message": f"No se pudo comprobar o iniciar Guardian: {exc}"}
            self.root.after(0, lambda: self._guardian_wake_ready(result))
        threading.Thread(target=worker, daemon=True).start()

    def _guardian_wake_ready(self, result):
        self.guardian_wake_button.configure(state="normal")
        if result.get("running"):
            self.guardian_status.configure(text="Guardian: activo", foreground="#5eead4")
            log_activity("Guardian verificado activo: " + result.get("state", "unknown"), "success")
        else:
            self.guardian_status.configure(text="Guardian: " + result.get("state", "error"), foreground="#ff6b6b")
            log_activity("Guardian no pudo iniciarse: " + result.get("state", "unknown"), "warning")
        self._append("GUARDIAN", result.get("message", "No se recibió un resultado del controlador."))

    def recover_desktop_component(self, component):
        label = "barra tint2" if component == "tint2" else "escritorio PCManFM"
        if not messagebox.askyesno("Recuperación del escritorio",
            f"¿Confirmas reiniciar {label}? Las ventanas abiertas de ese componente pueden cerrarse.",
            parent=self.root):
            return
        self.status.configure(text=f"● Recuperando {label}…", foreground="#ffbf69")
        def worker():
            result = self.desktop.restart_component(component)
            self.root.after(0, lambda: self._desktop_recovery_ready(result))
        threading.Thread(target=worker, daemon=True).start()

    def _desktop_recovery_ready(self, result):
        if result.get("state") == "verified":
            self.status.configure(text="● Escritorio recuperado y verificado", foreground="#5eead4")
        else:
            self.status.configure(text="● Recuperación no verificada", foreground="#ff6b6b")
        self._append("RECUPERACIÓN", result.get("message", "Sin resultado."))
        log_activity("Recuperación de escritorio " + result.get("state", "unknown"),
                     "success" if result.get("state") == "verified" else "warning")

    def open_alpha_tool(self, tool):
        labels = {
            "system_manager": "Administrador de actualizaciones",
            "command_center": "Command Center",
            "system_monitor": "Monitor del sistema",
        }
        label = labels.get(tool, "herramienta ALPHA")
        self.status.configure(text=f"● Abriendo {label}…", foreground="#ffbf69")
        def worker():
            try:
                result = self.desktop.open_alpha_tool(tool)
            except (OSError, RuntimeError) as exc:
                result = {"state": "failed", "tool": tool, "message": str(exc)}
            self.root.after(0, lambda: self._alpha_tool_ready(result, label))
        threading.Thread(target=worker, daemon=True).start()

    def _alpha_tool_ready(self, result, label):
        verified = result.get("state") == "verified"
        self.status.configure(
            text=("● " + label + " abierto y verificado") if verified else ("● " + label + " no verificado"),
            foreground="#5eead4" if verified else "#ff6b6b",
        )
        self._append("HERRAMIENTA ALPHA", result.get("message", "Sin resultado."))
        log_activity("Apertura de herramienta " + result.get("tool", "unknown") + ": " + result.get("state", "unknown"),
                     "success" if verified else "warning")

    def show_system_overview(self):
        self.status.configure(text="● Analizando recursos y servicios…", foreground="#ffbf69")
        def worker():
            try:
                result = self.desktop.system_overview()
            except (OSError, RuntimeError) as exc:
                result = {"state": "failed", "details": {"error": {"available": False, "output": str(exc)}}}
            self.root.after(0, lambda: self._system_overview_ready(result))
        threading.Thread(target=worker, daemon=True).start()

    def _system_overview_ready(self, result):
        details = result.get("details", {})
        labels = {
            "uptime": "TIEMPO ACTIVO",
            "memory": "MEMORIA",
            "storage": "ALMACENAMIENTO",
            "top_processes": "PROCESOS PRINCIPALES (CPU)",
            "failed_services": "SERVICIOS FALLIDOS",
            "error": "ERROR",
        }
        sections = []
        failures = []
        for name, item in details.items():
            output = item.get("output") or "No disponible"
            sections.append(labels.get(name, name.upper()) + "\n" + output)
            if not item.get("available"):
                failures.append(name)
        report = "\n\n".join(sections) or "No se obtuvo información del sistema."
        self._append("RESUMEN DEL SISTEMA", report)
        if failures:
            self.status.configure(text="● Resumen parcial: herramientas no disponibles", foreground="#ffbf69")
            log_activity("Resumen de sistema parcial: " + ", ".join(failures), "warning")
        else:
            self.status.configure(text="● Resumen del sistema completado", foreground="#5eead4")
            log_activity("Resumen de recursos y servicios completado", "success")

    def show_network_status(self):
        self.status.configure(text="● Consultando estado de red…", foreground="#ffbf69")
        def worker():
            result = self.desktop.network_status()
            self.root.after(0, lambda: self._network_status_ready(result))
        threading.Thread(target=worker, daemon=True).start()

    def _network_status_ready(self, result):
        details = result.get("details", {})
        lines = []
        for name, item in details.items():
            lines.append(name + ": " + (item.get("output") or "No disponible"))
        self._append("ESTADO DE RED", "\n".join(lines) or "No se obtuvo información de red.")
        self.status.configure(text="● Estado de red consultado", foreground="#5eead4")
        log_activity("Diagnóstico de red local completado", "success")

    def restart_network_manager(self):
        if not messagebox.askyesno(
            "Reiniciar conexión de red",
            "La conexión puede interrumpirse temporalmente. Se solicitará autorización administrativa mediante PolicyKit. ¿Continuar?",
            parent=self.root,
        ):
            return
        self.status.configure(text="● Solicitando autorización para reiniciar red…", foreground="#ffbf69")
        def worker():
            result = self.desktop.restart_network_manager()
            self.root.after(0, lambda: self._network_restart_ready(result))
        threading.Thread(target=worker, daemon=True).start()

    def _network_restart_ready(self, result):
        verified = result.get("state") == "verified"
        self.status.configure(
            text="● NetworkManager activo y verificado" if verified else "● Red no verificada",
            foreground="#5eead4" if verified else "#ff6b6b",
        )
        self._append("RECUPERACIÓN DE RED", result.get("message", "Sin resultado."))
        log_activity("Reinicio NetworkManager: " + result.get("state", "unknown"),
                     "success" if verified else "warning")

    def run_diagnostics(self):
        self.status.configure(text="● Ejecutando diagnóstico local…", foreground="#ffbf69")
        self._append("SISTEMA", "Recopilando estado del equipo, almacenamiento, memoria, red, servicios y sesión gráfica. No se modifica el sistema.")
        def worker():
            try:
                import subprocess
                result = subprocess.run(
                    ["/usr/bin/python3", "/usr/lib/alpha/system_diagnostics.py"],
                    capture_output=True, text=True, timeout=45, check=False,
                )
                report = result.stdout.strip() or result.stderr.strip() or "El diagnóstico no produjo salida."
                self.root.after(0, lambda: self._diagnostics_ready(report, result.returncode))
            except (OSError, subprocess.TimeoutExpired) as exc:
                reason = str(exc)
                self.root.after(0, lambda: self._diagnostics_ready(f"No se pudo completar el diagnóstico: {reason}", 1))
        threading.Thread(target=worker, daemon=True).start()

    def _diagnostics_ready(self, report, returncode):
        self._append("INFORME DE GUARDIAN", report)
        if returncode == 0:
            self.status.configure(text="● Diagnóstico completado", foreground="#5eead4")
            log_activity("Diagnóstico local completado", "success")
        else:
            self.status.configure(text="● Diagnóstico con incidencias", foreground="#ffbf69")
            log_activity("Diagnóstico local con incidencias", "warning")

    def open_memory(self):
        MemoryWindow(self.root)

    def import_github_repository(self):
        if not self.model_id:
            messagebox.showinfo("ALPHA ASSISTANT", "Selecciona un modelo local para iniciar ALPHA AGENT.")
            return
        repository_url = simpledialog.askstring(
            "Importar repositorio GitHub",
            "Pega el enlace HTTPS del repositorio público de GitHub:",
            parent=self.root,
        )
        if not repository_url:
            return
        ref = simpledialog.askstring(
            "Rama o referencia",
            "Rama o referencia que deseas copiar:",
            initialvalue="main",
            parent=self.root,
        )
        if not ref:
            return
        confirmed = messagebox.askyesno(
            "Confirmar importación",
            "Alpha descargará una copia de solo lectura del repositorio.\n"
            "No ejecutará su código ni sobrescribirá copias existentes.\n\n"
            "Límites: 250 archivos, 2 MiB por archivo, 25 MiB total y 180 segundos.\n\n"
            "¿Deseas continuar?",
            parent=self.root,
        )
        if not confirmed:
            return
        self.github_button.configure(state="disabled")
        self.status.configure(text="● Importando repositorio GitHub…", foreground="#ffbf69")
        self._append("SISTEMA", "Validando repositorio y preparando una copia aislada…")

        def worker():
            try:
                result = self.agent.import_github_repository(repository_url.strip(), self.model_id, ref.strip())
                self.root.after(0, lambda: self._github_import_ready(result))
            except (AgentRuntimeError, AssistantError) as exc:
                reason = str(exc)
                self.root.after(0, lambda: self._github_import_failed(reason))

        threading.Thread(target=worker, daemon=True).start()

    def _github_import_ready(self, result):
        self.github_button.configure(state="normal")
        self.status.configure(text="● Repositorio importado", foreground="#5eead4")
        self._append(
            "ALPHA",
            f"Repositorio importado y verificado.\n"
            f"Proyecto: {result.get('repository')}\n"
            f"Commit: {result.get('commit_sha')}\n"
            f"Archivos: {result.get('file_count')} · Bytes: {result.get('total_bytes')}\n"
            f"Ubicación: {result.get('destination')}\n"
            "El código se guardó sin ejecutarse.",
        )
        analysis = result.get("analysis", {})
        if analysis.get("integrity_verified"):
            self._append(
                "ANÁLISIS",
                f"{analysis.get('summary', 'Análisis estático completado.')}\n"
                f"Frameworks: {', '.join(analysis.get('framework_hints', [])) or 'No identificados'}\n"
                f"Dependencias detectadas: {len(analysis.get('dependencies', []))}\n"
                "El análisis fue estático; no se ejecutó código ni se instalaron dependencias.",
            )
        else:
            self._append("ANÁLISIS", "La copia se importó, pero el análisis estático no pudo completarse.")
        log_activity("Snapshot de repositorio GitHub importado", "success")

    def _github_import_failed(self, reason):
        self.github_button.configure(state="normal")
        self.status.configure(text="● Importación no completada", foreground="#ffbf69")
        self._append("SISTEMA", reason)
        log_activity("Importación de repositorio GitHub no completada", "warning")

    def _append(self, speaker: str, text: str):
        self.chat.configure(state="normal")
        self.chat.insert("end", speaker + "\n", "speaker")
        self.chat.insert("end", text + "\n\n")
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _select_model(self, _event=None):
        selected = self.model_box.get()
        self.model_id = self.model_map.get(selected, "")

    def refresh_models(self):
        self.status.configure(text="● Comprobando motor…", foreground="#ffbf69")
        def worker():
            try:
                models = self.client.models()
                self.root.after(0, lambda: self._models_ready(models))
            except AssistantError as exc:
                reason = str(exc)
                self.root.after(0, lambda: self._connection_failed(reason))
        threading.Thread(target=worker, daemon=True).start()

    def _models_ready(self, models):
        self.model_map = {item["id"]: item["id"] for item in models}
        self.model_box["values"] = list(self.model_map)
        if models:
            self.model_box.current(0)
            self._select_model()
            self.status.configure(text="● Jan conectado", foreground="#5eead4")
            log_activity("Motor Jan conectado")
        else:
            self.model_id = ""
            self.status.configure(text="● Jan activo, sin modelos", foreground="#ffbf69")
            log_activity("Motor Jan activo sin modelos", "warning")

    def _connection_failed(self, reason):
        self.status.configure(text="● Motor desconectado", foreground="#ffbf69")
        log_activity("No se pudo conectar con el motor Jan", "warning")
        self._append("SISTEMA", reason)

    def _send_shortcut(self, _event):
        self.send()
        return "break"

    def send(self):
        prompt = self.entry.get("1.0", "end").strip()
        if not prompt:
            return
        intent = classify_system_command(prompt)
        if intent is None and not self.model_id:
            messagebox.showinfo("ALPHA ASSISTANT", "El motor de razonamiento no está disponible. Los comandos locales de Guardian, diagnóstico y recuperación siguen disponibles.")
            return
        self.entry.delete("1.0", "end")
        self._append("TÚ", prompt)
        if intent:
            log_activity("Comando local de sistema solicitado: " + intent)
            self._append("ALPHA", "Voy a ejecutar una operación local permitida: " + intent.replace("_", " ") + ".")
            if intent == "guardian_check":
                self.check_guardian()
            elif intent == "guardian_wake":
                self.wake_guardian()
            elif intent == "system_diagnostics":
                self.run_diagnostics()
            elif intent == "restart_tint2":
                self.recover_desktop_component("tint2")
            elif intent == "restart_pcmanfm":
                self.recover_desktop_component("pcmanfm")
            elif intent == "open_system_manager":
                self.open_alpha_tool("system_manager")
            elif intent == "open_command_center":
                self.open_alpha_tool("command_center")
            elif intent == "open_system_monitor":
                self.open_alpha_tool("system_monitor")
            elif intent == "system_overview":
                self.show_system_overview()
            elif intent == "network_status":
                self.show_network_status()
            elif intent == "restart_network_manager":
                self.restart_network_manager()
            return
        log_activity("Solicitud enviada a ALPHA AGENT; contenido omitido por privacidad")
        self.status.configure(text="● ALPHA AGENT pensando…", foreground="#ffbf69")
        self._append("ALPHA", "Iniciando núcleo y procesando solicitud…")
        def worker():
            try:
                if is_system_related_request(prompt):
                    try:
                        plan = self.client.plan_system_action(prompt, self.model_id)
                    except AssistantError:
                        plan = {"action": "none", "reason": ""}
                    if plan["action"] != "none":
                        self.root.after(0, lambda: self._execute_system_action(plan))
                        return
                answer = self.agent.chat(prompt, self.model_id, use_memory=self.memory_var.get())
                self.root.after(0, lambda: self._response_ready(answer))
            except (AgentRuntimeError, AssistantError) as exc:
                reason = str(exc)
                self.root.after(0, lambda: self._agent_failed(reason))
        threading.Thread(target=worker, daemon=True).start()

    def _execute_system_action(self, plan):
        action = plan.get("action", "none")
        reason = plan.get("reason", "")
        self._append("ALPHA · PLAN DE SISTEMA", reason or "Acción local seleccionada.")
        if action == "guardian_check":
            self.check_guardian()
        elif action == "guardian_wake":
            self.wake_guardian()
        elif action == "system_diagnostics":
            self.run_diagnostics()
        elif action == "restart_tint2":
            self.recover_desktop_component("tint2")
        elif action == "restart_pcmanfm":
            self.recover_desktop_component("pcmanfm")
        elif action == "open_system_manager":
            self.open_alpha_tool("system_manager")
        elif action == "open_command_center":
            self.open_alpha_tool("command_center")
        elif action == "open_system_monitor":
            self.open_alpha_tool("system_monitor")
        elif action == "system_overview":
            self.show_system_overview()
        elif action == "network_status":
            self.show_network_status()
        elif action == "restart_network_manager":
            self.restart_network_manager()
        else:
            self._append("ALPHA", "No se ejecutó ninguna operación del sistema.")

    def _agent_failed(self, reason):
        self.chat.configure(state="normal")
        content = self.chat.get("1.0", "end-1c")
        marker = "ALPHA\nIniciando núcleo y procesando solicitud…\n\n"
        if marker in content:
            content = content.rsplit(marker, 1)[0]
            self.chat.delete("1.0", "end")
            self.chat.insert("end", content)
        self.chat.configure(state="disabled")
        self._append("SISTEMA", reason)
        log_activity("ALPHA AGENT no pudo completar la solicitud", "warning")
        self.status.configure(text="● ALPHA AGENT no disponible", foreground="#ffbf69")

    def close(self):
        try:
            self.agent.close()
        finally:
            self.root.destroy()

    def _response_ready(self, answer):
        self.chat.configure(state="normal")
        content = self.chat.get("1.0", "end-1c")
        marker = "ALPHA\nIniciando núcleo y procesando solicitud…\n\n"
        if marker in content:
            content = content.rsplit(marker, 1)[0]
            self.chat.delete("1.0", "end")
            self.chat.insert("end", content)
        self.chat.configure(state="disabled")
        self._append("ALPHA", answer)
        log_activity("Respuesta de ALPHA AGENT recibida correctamente", "success")
        self.status.configure(text="● ALPHA activo · Jan conectado", foreground="#5eead4")


def main():
    root = tk.Tk()
    AlphaAssistant(root)
    root.mainloop()


if __name__ == "__main__":
    main()
