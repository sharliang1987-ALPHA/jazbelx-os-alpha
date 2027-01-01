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
from alpha_voice_ui_controller import AlphaVoiceUiController
from alpha_voice_bootstrap import create_voice_runtime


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
    def __init__(self, root: tk.Tk, voice_runtime_factory=None):
        self.root = root
        self.root.title("ALPHA ASSISTANT — ALPHA OS")
        self.root.geometry("820x620")
        self.root.minsize(600, 440)
        self.root.configure(bg="#101522")
        self.client = JanClient(load_endpoint())
        self.agent = AgentRuntime(self.client.base_url)
        self.model_id = ""
        self._voice_runtime_factory = voice_runtime_factory
        self._voice_controller = None
        self._build()
        if callable(voice_runtime_factory):
            self._start_voice_runtime()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        log_activity("Interfaz de Alpha Assistant iniciada")
        self._append("ALPHA", "Estoy listo. Conecta el motor local y selecciona un modelo. Al enviar tu primer mensaje iniciaré el núcleo ALPHA AGENT de forma local.")
        self.refresh_models()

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
        self.voice_var = tk.BooleanVar(value=False)
        self.voice_toggle = ttk.Checkbutton(controls, text="Leer respuestas en voz alta (consentimiento Guardian)", variable=self.voice_var, command=self._voice_consent_changed)
        self.voice_toggle.pack(side="left", padx=(8, 0))
        self.voice_toggle.configure(state="disabled")
        self.memory_var = tk.BooleanVar(value=False)
        self.memory_toggle = ttk.Checkbutton(controls, text="Consultar registros ALPHA MEMORY", variable=self.memory_var)
        self.memory_toggle.pack(side="left", padx=(8, 0))
        if not memory_installed:
            self.memory_toggle.configure(state="disabled")
        ttk.Button(controls, text="ALPHA MEMORY", command=self.open_memory).pack(side="left", padx=(8, 0))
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

    def _start_voice_runtime(self):
        try:
            runtime = self._voice_runtime_factory()
            self._voice_controller = AlphaVoiceUiController(self.root, runtime)
            self._voice_controller.start_async(self._voice_ready, self._voice_failed)
        except Exception as exc:
            self._voice_failed(str(exc))

    def _voice_ready(self):
        if self._voice_controller is not None and self._voice_controller.output_capable:
            self.voice_toggle.configure(state='normal')
            self.status.configure(text='● Guardian activo · salida de voz disponible', foreground='#5eead4')
        else:
            self.voice_var.set(False)
            self.voice_toggle.configure(state='disabled')
            self.status.configure(text='● Guardian activo · permisos de audio pendientes', foreground='#ffbf69')
            self._append('VOZ ALPHA', 'La sesión Guardian está vinculada, pero todavía no existe evidencia válida de permisos de altavoz y renderer. La voz permanece deshabilitada.')
        log_activity('Runtime de voz Guardian iniciado; capacidades comprobadas', 'success')

    def _voice_failed(self, reason):
        self.voice_var.set(False)
        self.voice_toggle.configure(state='disabled')
        self._append('VOZ ALPHA', 'Voz no disponible; se mantiene el modo de texto. ' + reason)
        log_activity('Runtime de voz no disponible; modo texto conservado', 'warning')

    def _voice_consent_changed(self):
        enabled = bool(self.voice_var.get())
        if self._voice_controller is None:
            self.voice_var.set(False)
            return
        if enabled and not self._voice_controller.output_capable:
            self.voice_var.set(False)
            messagebox.showwarning(
                "ALPHA VOZ",
                "Guardian todavía no ha validado los permisos del altavoz y del renderer. No se concedió consentimiento.",
                parent=self.root,
            )
            return
        self.voice_toggle.configure(state='disabled')
        accepted = self._voice_controller.set_consent_async(
            enabled, self._voice_consent_ready, self._voice_consent_failed
        )
        if not accepted:
            self.voice_var.set(False)
            self.voice_toggle.configure(state='normal' if self._voice_controller.output_capable else 'disabled')

    def _voice_consent_ready(self, enabled):
        self.voice_var.set(enabled)
        self.voice_toggle.configure(state='normal' if self._voice_controller.output_capable else 'disabled')
        if enabled:
            self.status.configure(text='● ALPHA voz autorizada por Guardian', foreground='#5eead4')
            log_activity('Consentimiento explícito de salida de voz concedido', 'success')
        else:
            self.status.configure(text='● Consentimiento de voz revocado', foreground='#ffbf69')
            log_activity('Consentimiento de salida de voz revocado', 'info')

    def _voice_consent_failed(self, reason):
        self.voice_var.set(False)
        self.voice_toggle.configure(state='normal' if self._voice_controller and self._voice_controller.output_capable else 'disabled')
        self._append('VOZ ALPHA', 'Guardian no confirmó el consentimiento. ' + reason)
        log_activity('Consentimiento de voz no confirmado por Guardian', 'warning')

    def _voice_started(self, session_id):
        if session_id:
            log_activity('Sesión de voz ALPHA iniciada', 'success')

    def _voice_playback_failed(self, reason):
        self.voice_var.set(False)
        self._append('VOZ ALPHA', 'No se pudo reproducir la respuesta. ' + reason)
        log_activity('Reproducción de voz no completada; revocando consentimiento', 'warning')
        if self._voice_controller is not None:
            self.voice_toggle.configure(state='disabled')
            self._voice_controller.set_consent_async(
                False, self._voice_consent_ready, self._voice_consent_failed
            )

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
                self.root.after(0, lambda: self._github_import_failed(str(exc)))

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
                self.root.after(0, lambda: self._connection_failed(str(exc)))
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
        if not self.model_id:
            messagebox.showinfo("ALPHA ASSISTANT", "No hay un modelo disponible. Abre Jan, carga un modelo e inicia la API local.")
            return
        self.entry.delete("1.0", "end")
        self._append("TÚ", prompt)
        log_activity("Solicitud enviada a ALPHA AGENT; contenido omitido por privacidad")
        self.status.configure(text="● ALPHA AGENT pensando…", foreground="#ffbf69")
        self._append("ALPHA", "Iniciando núcleo y procesando solicitud…")
        def worker():
            try:
                answer = self.agent.chat(prompt, self.model_id, use_memory=self.memory_var.get())
                self.root.after(0, lambda: self._response_ready(answer))
            except (AgentRuntimeError, AssistantError) as exc:
                self.root.after(0, lambda: self._agent_failed(str(exc)))
        threading.Thread(target=worker, daemon=True).start()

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
        self.voice_var.set(False)
        try:
            self.agent.close()
        finally:
            if self._voice_controller is not None:
                self.voice_toggle.configure(state='disabled')
                self._voice_controller.close_async(self.root.destroy)
            else:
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
        if self.voice_var.get() and self._voice_controller is not None:
            accepted = self._voice_controller.speak_async(answer, self._voice_started, self._voice_playback_failed)
            if not accepted:
                self._voice_playback_failed("El runtime no está disponible.")


def main():
    root = tk.Tk()
    AlphaAssistant(root, voice_runtime_factory=create_voice_runtime)
    root.mainloop()


if __name__ == "__main__":
    main()
