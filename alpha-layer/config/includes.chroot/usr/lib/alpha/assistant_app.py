#!/usr/bin/env python3
"""ALPHA ASSISTANT desktop shell connected to the persistent ALPHA AGENT service."""
from __future__ import annotations

import configparser
import os
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog, ttk

from assistant_client import AssistantError, DEFAULT_BASE_URL, LocalModelClient
from agent_runtime import AgentRuntime, AgentRuntimeError
from memory_window import MemoryWindow
from activity_log import record_event

def log_activity(message: str, severity: str = "info") -> None:
    try:
        record_event("agent", "alpha-assistant", message, severity)
    except (OSError, ValueError):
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
        self.client = LocalModelClient(load_endpoint())
        self.agent = AgentRuntime()
        self.model_id = ""
        self.model_map = {}
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        log_activity("Interfaz ALPHA ASSISTANT iniciada")
        self._append("ALPHA", "ALPHA AGENT funciona como servicio de sesión independiente. El motor de inferencia es un componente separado.")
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
        self.status = ttk.Label(header, text="● ALPHA AGENT: comprobando", foreground="#ffbf69")
        self.status.pack(side="right")
        controls = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        controls.pack(fill="x")
        ttk.Label(controls, text="Proyecto:").pack(side="left")
        self.project_var = tk.StringVar(value="personal")
        self.project_entry = ttk.Entry(controls, textvariable=self.project_var, width=20)
        self.project_entry.pack(side="left", padx=(6, 10))
        ttk.Label(controls, text="Modelo local:").pack(side="left")
        self.model_box = ttk.Combobox(controls, state="readonly", width=28)
        self.model_box.pack(side="left", padx=8)
        self.model_box.bind("<<ComboboxSelected>>", self._select_model)
        ttk.Button(controls, text="Comprobar motor", command=self.refresh_models).pack(side="left")
        memory_installed = Path("/usr/bin/alpha-memory").is_file() and os.access("/usr/bin/alpha-memory", os.X_OK)
        self.memory_var = tk.BooleanVar(value=False)
        self.memory_toggle = ttk.Checkbutton(controls, text="Consultar ALPHA MEMORY", variable=self.memory_var)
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
        ttk.Label(self.root, text="ALPHA AGENT conserva su ciclo de vida durante la sesión aunque cierres esta ventana.",
                  padding=(12, 0, 12, 10), foreground="#aab8ce").pack(anchor="w")

    def open_memory(self):
        MemoryWindow(self.root)

    def import_github_repository(self):
        if not self.model_id:
            messagebox.showinfo("ALPHA ASSISTANT", "No hay un modelo local disponible.")
            return
        repository_url = simpledialog.askstring("Importar repositorio GitHub",
            "Pega el enlace HTTPS del repositorio público de GitHub:", parent=self.root)
        if not repository_url:
            return
        ref = simpledialog.askstring("Rama o referencia", "Rama o referencia que deseas copiar:",
                                     initialvalue="main", parent=self.root)
        if not ref:
            return
        confirmed = messagebox.askyesno("Confirmar importación",
            "Alpha descargará una copia de solo lectura. No ejecutará código ni sobrescribirá copias existentes.\n\n"
            "Límites: 250 archivos, 2 MiB por archivo, 25 MiB total y 180 segundos.\n\n¿Continuar?",
            parent=self.root)
        if not confirmed:
            return
        self.github_button.configure(state="disabled")
        self.status.configure(text="● Importando repositorio…", foreground="#ffbf69")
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
        self._append("ALPHA", f"Repositorio: {result.get('repository')}\nCommit: {result.get('commit_sha')}\n"
                     f"Archivos: {result.get('file_count')} · Bytes: {result.get('total_bytes')}\n"
                     f"Ubicación: {result.get('destination')}\nEl código se guardó sin ejecutarse.")
        analysis = result.get("analysis", {})
        if analysis.get("integrity_verified"):
            self._append("ANÁLISIS", f"{analysis.get('summary', 'Análisis estático completado.')}\n"
                         f"Frameworks: {', '.join(analysis.get('framework_hints', [])) or 'No identificados'}\n"
                         f"Dependencias: {len(analysis.get('dependencies', []))}. No se ejecutó código.")
        else:
            self._append("ANÁLISIS", "La copia se importó, pero el análisis estático no pudo completarse.")
        log_activity("Snapshot GitHub importado", "success")

    def _github_import_failed(self, reason):
        self.github_button.configure(state="normal")
        self.status.configure(text="● Importación no completada", foreground="#ffbf69")
        self._append("SISTEMA", reason)
        log_activity("Importación GitHub no completada", "warning")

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
        self.status.configure(text="● Comprobando ALPHA AGENT y motor…", foreground="#ffbf69")
        def worker():
            try:
                self.agent.start()
                models = self.client.models()
                self.root.after(0, lambda: self._models_ready(models))
            except (AssistantError, AgentRuntimeError) as exc:
                self.root.after(0, lambda: self._connection_failed(str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def _models_ready(self, models):
        self.model_map = {item["id"]: item["id"] for item in models}
        self.model_box["values"] = list(self.model_map)
        if models:
            self.model_box.current(0)
            self._select_model()
            self.status.configure(text="● ALPHA AGENT activo · motor disponible", foreground="#5eead4")
            log_activity("ALPHA AGENT y motor local disponibles")
        else:
            self.model_id = ""
            self.status.configure(text="● ALPHA AGENT activo · sin modelo", foreground="#ffbf69")
            log_activity("ALPHA AGENT activo sin motor disponible", "warning")

    def _connection_failed(self, reason):
        self.status.configure(text="● ALPHA AGENT o motor no disponible", foreground="#ffbf69")
        log_activity("No se pudo comprobar ALPHA AGENT o el motor local", "warning")
        self._append("SISTEMA", reason)

    def _send_shortcut(self, _event):
        self.send()
        return "break"

    def send(self):
        prompt = self.entry.get("1.0", "end").strip()
        if not prompt:
            return
        if not self.model_id:
            messagebox.showinfo("ALPHA ASSISTANT", "No hay un modelo local disponible. ALPHA AGENT puede seguir activo sin inferencia.")
            return
        self.entry.delete("1.0", "end")
        self._append("TÚ", prompt)
        log_activity("Solicitud enviada a ALPHA AGENT; contenido omitido por privacidad")
        project_id = self.project_var.get().strip() or "personal"
        use_memory = self.memory_var.get()
        model_id = self.model_id
        self.status.configure(text="● ALPHA AGENT procesando…", foreground="#ffbf69")
        self._append("ALPHA", "Procesando solicitud…")
        def worker():
            try:
                answer = self.agent.chat(prompt, model_id,
                                         use_memory=use_memory,
                                         project_id=project_id)
                self.root.after(0, lambda: self._response_ready(answer))
            except (AgentRuntimeError, AssistantError) as exc:
                self.root.after(0, lambda: self._agent_failed(str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def _agent_failed(self, reason):
        self._remove_pending()
        self._append("SISTEMA", reason)
        log_activity("ALPHA AGENT no pudo completar la solicitud", "warning")
        self.status.configure(text="● ALPHA AGENT no disponible", foreground="#ffbf69")

    def _remove_pending(self):
        self.chat.configure(state="normal")
        content = self.chat.get("1.0", "end-1c")
        marker = "ALPHA\nProcesando solicitud…\n\n"
        if marker in content:
            content = content.rsplit(marker, 1)[0]
            self.chat.delete("1.0", "end")
            self.chat.insert("end", content)
        self.chat.configure(state="disabled")

    def close(self):
        # The persistent user service is intentionally left running.
        self.root.destroy()

    def _response_ready(self, answer):
        self._remove_pending()
        self._append("ALPHA", answer)
        log_activity("Respuesta de ALPHA AGENT recibida", "success")
        self.status.configure(text="● ALPHA AGENT activo · motor disponible", foreground="#5eead4")

def main():
    root = tk.Tk()
    AlphaAssistant(root)
    root.mainloop()

if __name__ == "__main__":
    main()
