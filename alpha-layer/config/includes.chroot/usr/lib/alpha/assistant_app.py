#!/usr/bin/env python3
"""ALPHA ASSISTANT desktop shell; Jan remains an optional local model engine."""
from __future__ import annotations

import configparser
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from assistant_client import AssistantError, DEFAULT_BASE_URL, JanClient
from assistant_memory import ConversationMemory
from agent_client import AgentError, AlphaAgentClient, DEFAULT_AGENT_URL
from activity_log import record_event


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
        self.agent_client = None
        self.engine = "Jan"
        self.model_id = ""
        self.memory = None
        self.conversation_id = ""
        self.messages = []
        try:
            self.memory = ConversationMemory()
            self.conversation_id, self.messages = self.memory.latest_or_create()
        except (OSError, ValueError):
            self.memory = None
        self._build()
        log_activity("Interfaz de Alpha Assistant iniciada")
        if self.messages:
            for item in self.messages:
                self._append("TÚ" if item["role"] == "user" else "ALPHA", item["content"])
        else:
            self._append("ALPHA", "Estoy listo. El historial se guarda localmente. Puedes conectarme con Jan o con ALPHA AGENT.")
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
        ttk.Label(controls, text="Motor:").pack(side="left")
        self.engine_box = ttk.Combobox(controls, state="readonly", width=14, values=["Jan", "ALPHA AGENT"])
        self.engine_box.set("Jan")
        self.engine_box.pack(side="left", padx=(6, 10))
        self.engine_box.bind("<<ComboboxSelected>>", self._select_engine)
        ttk.Label(controls, text="Modelo:").pack(side="left")
        self.model_box = ttk.Combobox(controls, state="readonly", width=24)
        self.model_box.pack(side="left", padx=8)
        self.model_box.bind("<<ComboboxSelected>>", self._select_model)
        ttk.Button(controls, text="Comprobar conexión", command=self.refresh_models).pack(side="left")
        ttk.Button(controls, text="Nueva conversación", command=self.new_conversation).pack(side="right")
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
        ttk.Label(self.root, text="Las herramientas del sistema aún no están habilitadas. No se ejecutan comandos desde el chat.",
                  padding=(12, 0, 12, 10), foreground="#aab8ce").pack(anchor="w")

    def _append(self, speaker: str, text: str):
        self.chat.configure(state="normal")
        self.chat.insert("end", speaker + "\n", "speaker")
        self.chat.insert("end", text + "\n\n")
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _select_model(self, _event=None):
        selected = self.model_box.get()
        self.model_id = self.model_map.get(selected, "")

    def _select_engine(self, _event=None):
        self.engine = self.engine_box.get()
        self.model_box.configure(state="readonly" if self.engine == "Jan" else "disabled")
        self.model_box.set("" if self.engine != "Jan" else self.model_box.get())
        self.refresh_models()

    def _get_agent_client(self):
        if self.agent_client is None:
            parser = configparser.ConfigParser()
            parser.read(CONFIG)
            url = parser.get("assistant", "agent_url", fallback=DEFAULT_AGENT_URL)
            self.agent_client = AlphaAgentClient(url)
        return self.agent_client

    def refresh_models(self):
        self.status.configure(text="● Comprobando motor…", foreground="#ffbf69")
        if self.engine == "ALPHA AGENT":
            def check_agent():
                try:
                    result = self._get_agent_client().health()
                    if result.get("status") != "ready":
                        raise AgentError("ALPHA AGENT aún no está listo.")
                    self.root.after(0, lambda: self._agent_ready())
                except AgentError as exc:
                    self.root.after(0, lambda: self._connection_failed(str(exc)))
            threading.Thread(target=check_agent, daemon=True).start()
            return
        def worker():
            try:
                models = self.client.models()
                self.root.after(0, lambda: self._models_ready(models))
            except AssistantError as exc:
                self.root.after(0, lambda: self._connection_failed(str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def _agent_ready(self):
        self.status.configure(text="● ALPHA AGENT conectado", foreground="#5eead4")
        log_activity("Backend ALPHA AGENT conectado")
        self._append("SISTEMA", "Conectado al cerebro ALPHA AGENT.")

    def _models_ready(self, models):
        self.model_map = {item["id"]: item["id"] for item in models}
        self.model_box["values"] = list(self.model_map)
        if models:
            self.model_box.current(0)
            self._select_model()
            self.status.configure(text=("● ALPHA AGENT conectado" if self.engine == "ALPHA AGENT" else "● Jan conectado"), foreground="#5eead4")
            log_activity("Motor Jan conectado")
        else:
            self.model_id = ""
            self.status.configure(text="● Jan activo, sin modelos", foreground="#ffbf69")
            log_activity("Motor Jan activo sin modelos", "warning")

    def _connection_failed(self, reason):
        self.status.configure(text="● Motor desconectado", foreground="#ffbf69")
        log_activity("No se pudo conectar con el motor seleccionado", "warning")
        self._append("SISTEMA", reason)

    def _send_shortcut(self, _event):
        self.send()
        return "break"

    def send(self):
        prompt = self.entry.get("1.0", "end").strip()
        if not prompt:
            return
        if self.engine == "Jan" and not self.model_id:
            messagebox.showinfo("ALPHA ASSISTANT", "No hay un modelo disponible. Abre Jan, carga un modelo e inicia la API local.")
            return
        self.entry.delete("1.0", "end")
        self._append("TÚ", prompt)
        log_activity("Solicitud enviada al motor; contenido omitido por privacidad")
        self.messages.append({"role": "user", "content": prompt})
        conversation_id = self.conversation_id
        if self.memory:
            try:
                self.memory.append(conversation_id, "user", prompt)
            except (OSError, ValueError):
                self._append("SISTEMA", "No se pudo guardar este mensaje en el historial local.")
        self.status.configure(text="● Pensando…", foreground="#ffbf69")
        self._append("ALPHA", "Procesando solicitud…")
        history = list(self.messages[-20:])
        selected_model = self.model_id
        selected_engine = self.engine
        def worker():
            try:
                if selected_engine == "ALPHA AGENT":
                    result = self._get_agent_client().chat(prompt, conversation_id)
                    answer = result["response"]
                    provider = result.get("provider", "ALPHA AGENT")
                else:
                    answer = self.client.chat(history, selected_model)
                    provider = "Jan"
                self.messages.append({"role": "assistant", "content": answer})
                if self.memory:
                    self.memory.append(conversation_id, "assistant", answer)
                self.root.after(0, lambda: self._response_ready(answer, provider))
            except (AssistantError, AgentError, OSError, ValueError) as exc:
                self.root.after(0, lambda: self._connection_failed(str(exc)))
        threading.Thread(target=worker, daemon=True).start()

    def new_conversation(self):
        if self.memory:
            try:
                self.conversation_id = self.memory.new_conversation()
            except (OSError, ValueError):
                messagebox.showwarning("ALPHA ASSISTANT", "No se pudo crear una conversación nueva.")
                return
        self.messages = []
        self.chat.configure(state="normal")
        self.chat.delete("1.0", "end")
        self.chat.configure(state="disabled")
        self._append("ALPHA", "Nueva conversación. La anterior permanece guardada localmente.")

    def _response_ready(self, answer, provider="Jan"):
        self.chat.configure(state="normal")
        content = self.chat.get("1.0", "end-1c")
        marker = "ALPHA\nProcesando solicitud…\n\n"
        if marker in content:
            content = content.rsplit(marker, 1)[0]
            self.chat.delete("1.0", "end")
            self.chat.insert("end", content)
        self.chat.configure(state="disabled")
        self._append("ALPHA", answer)
        log_activity("Respuesta del motor recibida correctamente", "success")
        label = "ALPHA AGENT" if self.engine == "ALPHA AGENT" else "Jan"
        self.status.configure(text=f"● {label} conectado", foreground="#5eead4")


def main():
    root = tk.Tk()
    AlphaAssistant(root)
    root.mainloop()


if __name__ == "__main__":
    main()
