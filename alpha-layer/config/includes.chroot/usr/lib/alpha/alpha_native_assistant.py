#!/usr/bin/env python3
"""Native ALPHA desktop assistant; no Jan or external model selector."""
from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from agent_runtime import AgentRuntime, AgentRuntimeError, NATIVE_ENGINE_ID
from activity_log import record_event
from memory_window import MemoryWindow
from alpha_voice import AlphaVoice, VoiceError
from alpha_degraded_mode import CapabilityHealth, can_handle_text, can_handle_voice, can_execute_sensitive
from alpha_capability_supervisor import CapabilitySupervisor, RecoveryPolicy, SupervisorState


def log_activity(message: str, severity: str = "info") -> None:
    try:
        record_event("agent", "alpha-assistant", message, severity)
    except (OSError, ValueError):
        pass


class AlphaNativeAssistant:
    def __init__(self, root: tk.Tk):
        self.root = root
        self._closing = False
        self.root.title("ALPHA ASSISTANT — ALPHA OS")
        self.root.geometry("860x640")
        self.root.minsize(620, 460)
        self.root.configure(bg="#101522")
        self.agent = AgentRuntime()
        self.capability_health = {
            "core": CapabilityHealth.unavailable("runtime starting"),
            "voice": CapabilityHealth.unavailable("voice not started"),
            "authorization": CapabilityHealth.unavailable("no trusted authenticator configured"),
            "guardian": CapabilityHealth.unavailable("Guardian health not yet attested"),
            "memory": CapabilityHealth.unavailable("optional memory not probed"),
            "network": CapabilityHealth.unavailable("optional network not probed"),
        }
        self.ready = False
        self.busy = False
        self.voice = None
        self.voice_enabled = False
        self.voice_starting = False
        self.capability_supervisor = CapabilitySupervisor({
            "voice": RecoveryPolicy(max_attempts=3, cooldown_seconds=30.0, retry_delays=(2.0, 5.0, 10.0))
        })
        self.voice_recovery_scheduled = False
        self.voice_recovery_in_progress = False
        self.voice_user_stopping = False
        self._guardian_voice_stale = threading.Event()
        self._build()
        self.root.protocol("WM_DELETE_WINDOW", self.close)
        self._append("ALPHA", "Iniciando el núcleo nativo de ALPHA. No se utiliza Jan ni un proveedor externo.")
        self._set_status("● Iniciando ALPHA…", "#ffbf69")
        threading.Thread(target=self._start_agent, daemon=True).start()
        try:
            signal.signal(signal.SIGUSR1, self._receive_guardian_voice_signal)
        except (AttributeError, ValueError):
            pass
        self.root.after(1000, self._poll_guardian_voice_signal)

    def _build(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#101522")
        style.configure("TLabel", background="#101522", foreground="#e8f1ff")
        style.configure("TButton", padding=7)
        header = ttk.Frame(self.root, padding=12)
        header.pack(fill="x")
        ttk.Label(header, text="ALPHA ASSISTANT", font=("DejaVu Sans", 16, "bold")).pack(side="left")
        self.status = ttk.Label(header, text="● Iniciando…", foreground="#ffbf69")
        self.status.pack(side="right")
        controls = ttk.Frame(self.root, padding=(12, 0, 12, 8))
        controls.pack(fill="x")
        self.memory_var = tk.BooleanVar(value=False)
        memory_installed = os.path.isfile("/usr/bin/alpha-memory") and os.access("/usr/bin/alpha-memory", os.X_OK)
        self.memory_toggle = ttk.Checkbutton(controls, text="Consultar ALPHA MEMORY", variable=self.memory_var)
        self.memory_toggle.pack(side="left")
        if not memory_installed:
            self.memory_toggle.configure(state="disabled")
        ttk.Button(controls, text="ALPHA MEMORY", command=self.open_memory).pack(side="left", padx=6)
        ttk.Button(controls, text="Diagnóstico", command=self.run_diagnostics).pack(side="left")
        self.voice_button = ttk.Button(controls, text="Activar voz", command=self.toggle_voice)
        self.voice_button.pack(side="left", padx=6)
        self.github_button = ttk.Button(controls, text="Importar GitHub", command=self.import_github_repository)
        self.github_button.pack(side="left", padx=6)
        self.chat = tk.Text(self.root, wrap="word", bg="#182235", fg="#e8f1ff",
                            insertbackground="white", relief="flat", padx=14, pady=12,
                            font=("DejaVu Sans", 10), state="disabled")
        self.chat.pack(fill="both", expand=True, padx=12, pady=(0, 8))
        self.chat.tag_configure("speaker", foreground="#5eead4", font=("DejaVu Sans", 10, "bold"))
        compose = ttk.Frame(self.root, padding=12)
        compose.pack(fill="x")
        self.entry = tk.Text(compose, height=3, wrap="word", bg="#182235", fg="#e8f1ff",
                             insertbackground="white", relief="flat", padx=10, pady=8)
        self.entry.pack(side="left", fill="x", expand=True)
        self.entry.bind("<Control-Return>", self._send_shortcut)
        self.send_button = ttk.Button(compose, text="Enviar", command=self.send, state="disabled")
        self.send_button.pack(side="left", padx=(8, 0))
        ttk.Label(self.root, text="Motor: ALPHA Symbolic 0.1 · ejecución local · sin proveedores externos",
                  padding=(12, 0, 12, 10), foreground="#aab8ce").pack(anchor="w")

    def _set_capability(self, name, health, detail=""):
        self.capability_health[name] = health(detail) if callable(health) else health

    def sensitive_action_decision(self):
        return can_execute_sensitive(self.capability_health)

    def _set_status(self, text, color):
        self.status.configure(text=text, foreground=color)

    def _append(self, speaker, text):
        self.chat.configure(state="normal")
        self.chat.insert("end", speaker + "\n", "speaker")
        self.chat.insert("end", text + "\n\n")
        self.chat.see("end")
        self.chat.configure(state="disabled")

    def _start_agent(self):
        try:
            self.agent.start(NATIVE_ENGINE_ID)
            self.root.after(0, self._agent_started)
        except AgentRuntimeError as exc:
            reason = str(exc)
            self.root.after(0, lambda: self._agent_start_failed(reason))

    def _agent_started(self):
        self.ready = True
        self._set_capability("core", CapabilityHealth.healthy, "native runtime started")
        self.send_button.configure(state="normal")
        self._set_status("● ALPHA nativo activo", "#5eead4")
        self._append("ALPHA", "Núcleo nativo iniciado. Mi razonamiento actual es simbólico y acotado; no soy todavía un modelo neuronal generativo.")
        log_activity("ALPHA native runtime started", "success")

    def _agent_start_failed(self, reason):
        self.ready = False
        self._set_capability("core", CapabilityHealth.unavailable, reason)
        self._set_status("● ALPHA no disponible", "#ffbf69")
        self._append("SISTEMA", reason)
        log_activity("ALPHA native runtime failed to start", "error")

    def _send_shortcut(self, _event):
        self.send()
        return "break"

    def send(self):
        if self.busy or not can_handle_text(self.capability_health).allowed:
            return
        prompt = self.entry.get("1.0", "end").strip()
        if not prompt:
            return
        self.entry.delete("1.0", "end")
        self._append("TÚ", prompt)
        self.busy = True
        self.send_button.configure(state="disabled")
        self._set_status("● ALPHA procesando…", "#ffbf69")

        def worker():
            try:
                answer = self.agent.chat(prompt, NATIVE_ENGINE_ID, use_memory=self.memory_var.get())
                self.root.after(0, lambda: self._response_ready(answer))
            except AgentRuntimeError as exc:
                reason = str(exc)
                self.root.after(0, lambda: self._response_failed(reason))
        threading.Thread(target=worker, daemon=True).start()

    def _response_ready(self, answer):
        self.busy = False
        self.send_button.configure(state="normal" if self.ready else "disabled")
        self._append("ALPHA", answer)
        if self.voice_enabled and self.voice is not None:
            threading.Thread(target=self.voice.speak, args=(answer,), daemon=True).start()
        self._set_status("● ALPHA nativo activo", "#5eead4")
        log_activity("Native ALPHA response delivered", "success")

    def _response_failed(self, reason):
        self.busy = False
        self.send_button.configure(state="normal" if self.ready else "disabled")
        self._append("SISTEMA", reason)
        self._set_status("● Error de ALPHA", "#ffbf69")
        log_activity("Native ALPHA request failed", "error")

    def toggle_voice(self):
        if self.voice_starting:
            return
        if self.voice_enabled and self.voice is not None:
            self.voice_enabled = False
            self._set_capability("voice", CapabilityHealth.unavailable, "voice stopped by user")
            self.voice_user_stopping = True
            try:
                self.voice.stop()
            except VoiceError as exc:
                self.voice_enabled = True
                self.voice_user_stopping = False
                self._append("VOZ", str(exc))
                self._set_status("● Voz finalizando con demora", "#ffbf69")
                return
            self.voice_button.configure(text="Activar voz", state="normal")
            self._set_status("● Voz desactivada", "#aab8ce")
            self.voice_user_stopping = False
            self.voice_recovery_scheduled = False
            return
        self.voice = AlphaVoice(
            on_command=lambda command: self.root.after(0, lambda: self._submit_voice_command(command)),
            on_status=lambda status: self.root.after(0, lambda: self._voice_status(status)),
        )
        self._set_capability("voice", CapabilityHealth.unavailable, "voice startup in progress")
        self.voice_starting = True
        self.voice_button.configure(text="Iniciando voz…", state="disabled")
        self._set_status("● Comprobando micrófono y modelo…", "#ffbf69")

        def worker():
            try:
                self.voice.start()
                self.root.after(0, self._voice_start_finished, None)
            except Exception as exc:
                # A dependency, device backend, or callback may raise something
                # other than VoiceError. Convert it into a controlled UI failure
                # so voice_starting cannot remain latched forever.
                reason = f"Fallo inesperado al iniciar voz: {type(exc).__name__}: {exc}"
                self.root.after(0, self._voice_start_finished, reason)

        threading.Thread(target=worker, name="alpha-voice-start", daemon=True).start()

    def _voice_start_finished(self, error):
        self.voice_starting = False
        if error is None and (self.voice is None or not self.voice.active):
            error = "El servicio de escucha terminó durante la confirmación de arranque."
        if error:
            self._set_capability("voice", CapabilityHealth.unavailable, error)
            self.voice_enabled = False
            self.voice_button.configure(text="Activar voz", state="normal")
            self._append("VOZ", error)
            self._set_status("● Voz no disponible", "#ffbf69")
            return
        self.voice_enabled = True
        self._set_capability("voice", CapabilityHealth.healthy, "capture and recognizer active")
        self.capability_supervisor.report_success("voice", "manual voice startup completed")
        self.voice_recovery_scheduled = False
        self.voice_recovery_in_progress = False
        self.voice_user_stopping = False
        self.voice_button.configure(text="Desactivar voz", state="normal")
        self._set_status("● Voz activa", "#5eead4")

    def _receive_guardian_voice_signal(self, _signum, _frame):
        # Signal handlers only set a flag; all Tk and recovery work stays on the UI thread.
        self._guardian_voice_stale.set()

    def _poll_guardian_voice_signal(self):
        try:
            if not self.root.winfo_exists():
                return
            if self._guardian_voice_stale.is_set():
                self._guardian_voice_stale.clear()
                self._append("GUARDIAN", "Heartbeat de audio obsoleto. Solicitando recuperación controlada.")
                if self.voice_enabled and not self.voice_user_stopping:
                    self._voice_status("Error de voz: Guardian detectó heartbeat obsoleto")
            self.root.after(1000, self._poll_guardian_voice_signal)
        except tk.TclError:
            return

    def _voice_status(self, status):
        try:
            if not self.root.winfo_exists():
                return
            failed = status.startswith(("Error de voz:", "Escucha detenida."))
            if failed:
                self._set_capability("voice", CapabilityHealth.unavailable, status)
            if failed and self.voice_enabled and not self.voice_user_stopping:
                self._set_status("● Fallo de audio; Guardian solicita recuperación", "#ffbf69")
                self._schedule_voice_recovery(status)
                return
            self._set_status("● " + status, "#5eead4" if "Escuchando" in status or "Micrófono listo" in status else "#ffbf69")
        except tk.TclError:
            return

    def _schedule_voice_recovery(self, reason):
        # Status callbacks can race with a worker completion. Only one scheduled
        # or active recovery may own the microphone lifecycle at a time.
        if self.voice_recovery_scheduled or self.voice_recovery_in_progress:
            return
        if not self.voice_enabled or self.voice_user_stopping:
            return
        status = self.capability_supervisor.report_failure("voice", reason)
        if status.state is SupervisorState.OPEN:
            self._voice_recovery_exhausted(status.reason)
            return
        delay = max(0.0, status.next_retry_at - time.monotonic()) if status.next_retry_at is not None else 0.0
        self.voice_recovery_scheduled = True
        self._append("GUARDIAN", f"Recuperación de voz programada ({status.attempts + 1}/3) en {delay:.1f} s…")
        self.root.after(int(delay * 1000), self._restart_voice_worker)

    def _voice_recovery_exhausted(self, reason):
        self.voice_enabled = False
        self.voice_recovery_scheduled = False
        self.voice_recovery_in_progress = False
        self._set_capability("voice", CapabilityHealth.unavailable, "recovery circuit open: " + str(reason))
        self.voice_button.configure(text="Activar voz", state="normal")
        self._append("GUARDIAN", "La recuperación automática de voz alcanzó su límite y abrió el circuito. La voz queda aislada; revisa el micrófono y vuelve a activarla manualmente.")
        log_activity("ALPHA Voice recovery circuit opened", "error")

    def _restart_voice_worker(self):
        self.voice_recovery_scheduled = False
        if not self.voice_enabled or self.voice_user_stopping:
            return
        if not self.capability_supervisor.begin_attempt("voice"):
            status = self.capability_supervisor.status("voice")
            if status.state is SupervisorState.OPEN:
                self._voice_recovery_exhausted(status.reason)
            else:
                self.voice_recovery_scheduled = True
                self.root.after(250, self._restart_voice_worker)
            return
        self.voice_recovery_in_progress = True
        previous = self.voice
        recovered_voice = AlphaVoice(
            on_command=lambda command: self.root.after(0, lambda: self._submit_voice_command(command)),
            on_status=lambda status: self.root.after(0, lambda: self._voice_status(status)),
        )

        def worker():
            try:
                # Abort and join the old capture worker off the Tk thread before
                # opening another device stream; never overlap microphone owners.
                if previous is not None:
                    previous.stop(timeout=3.0)
                recovered_voice.start()
                self.root.after(0, self._voice_recovery_finished, None, recovered_voice)
            except Exception as exc:
                # Preserve the failed instance: its worker may still need a
                # later stop/join before another instance can own the microphone.
                reason = f"Fallo inesperado al recuperar voz: {type(exc).__name__}: {exc}"
                self.root.after(0, self._voice_recovery_finished, reason, recovered_voice)

        threading.Thread(target=worker, name="alpha-voice-recovery", daemon=True).start()

    def _voice_recovery_finished(self, error, recovered_voice=None):
        self.voice_recovery_in_progress = False
        if not self.voice_enabled or self.voice_user_stopping:
            if recovered_voice is not None:
                try:
                    recovered_voice.stop()
                except Exception as exc:
                    # Shutdown is best-effort here; keep the instance referenced
                    # so a surviving worker cannot be mistaken for a free device.
                    self.voice = recovered_voice
                    log_activity(
                        f"Voice cleanup after cancelled recovery failed: {type(exc).__name__}: {exc}",
                        "error",
                    )
            return
        if error is None and (recovered_voice is None or not recovered_voice.active):
            error = "El servicio de escucha terminó durante la recuperación."
        if error:
            # Keep ownership of the failed instance so the next recovery attempt
            # can stop/join it before opening another microphone stream.
            if recovered_voice is not None:
                self.voice = recovered_voice
            self._append("GUARDIAN", "No se pudo recuperar la voz: " + error)
            self._schedule_voice_recovery(error)
            return
        self.voice = recovered_voice
        self.capability_supervisor.report_success("voice", "voice recovery completed")
        self._set_capability("voice", CapabilityHealth.healthy, "voice recovery completed")
        self._set_status("● Voz recuperada", "#5eead4")
        self._append("GUARDIAN", "Micrófono y reconocimiento de voz recuperados.")
        log_activity("ALPHA Voice recovered", "success")

    def _submit_voice_command(self, command):
        if not self.root.winfo_exists():
            return
        if not can_handle_voice(self.capability_health).allowed:
            self._append("VOZ", can_handle_voice(self.capability_health).reason)
            return
        if not self.ready:
            self._append("VOZ", "ALPHA todavía no está listo para procesar órdenes.")
            return
        if self.busy:
            self._append("VOZ", "ALPHA está ocupado; vuelve a dar la orden cuando termine.")
            return
        self.entry.delete("1.0", "end")
        self.entry.insert("1.0", command)
        self._append("VOZ", "Orden recibida: " + command)
        self.send()

    def open_memory(self):
        MemoryWindow(self.root)

    def run_diagnostics(self):
        self._set_status("● Ejecutando diagnóstico…", "#ffbf69")
        def worker():
            try:
                result = subprocess.run(
                    ["/usr/bin/python3", "/usr/lib/alpha/system_diagnostics.py"],
                    capture_output=True, text=True, timeout=45, check=False)
                report = result.stdout.strip() or result.stderr.strip() or "El diagnóstico no produjo salida."
                self.root.after(0, lambda: self._diagnostics_ready(report, result.returncode))
            except (OSError, subprocess.TimeoutExpired) as exc:
                reason = str(exc)
                self.root.after(0, lambda: self._diagnostics_ready(reason, 1))
        threading.Thread(target=worker, daemon=True).start()

    def _diagnostics_ready(self, report, code):
        self._append("DIAGNÓSTICO", report)
        self._set_status("● Diagnóstico completado" if code == 0 else "● Diagnóstico con incidencias",
                         "#5eead4" if code == 0 else "#ffbf69")

    def import_github_repository(self):
        if not self.ready or self.busy:
            return
        url = simpledialog.askstring("Importar GitHub", "Enlace HTTPS de un repositorio público:", parent=self.root)
        if not url:
            return
        ref = simpledialog.askstring("Referencia", "Rama, etiqueta o commit:", initialvalue="main", parent=self.root)
        if not ref:
            return
        if not messagebox.askyesno("Confirmar", "Se importará una copia estática. No se ejecutará código ni se sobrescribirán archivos.", parent=self.root):
            return
        self.github_button.configure(state="disabled")
        self._set_status("● Importando repositorio…", "#ffbf69")
        def worker():
            try:
                result = self.agent.import_github_repository(url.strip(), NATIVE_ENGINE_ID, ref.strip())
                self.root.after(0, lambda: self._github_ready(result))
            except AgentRuntimeError as exc:
                reason = str(exc)
                self.root.after(0, lambda: self._github_failed(reason))
        threading.Thread(target=worker, daemon=True).start()

    def _github_ready(self, result):
        self.github_button.configure(state="normal")
        self._append("ALPHA", f"Snapshot importado.\nRepositorio: {result.get('repository')}\nCommit: {result.get('commit_sha')}\nArchivos: {result.get('file_count')}\nUbicación: {result.get('destination')}\nCódigo ejecutado: no.")
        self._set_status("● ALPHA nativo activo", "#5eead4")

    def _github_failed(self, reason):
        self.github_button.configure(state="normal")
        self._append("SISTEMA", reason)
        self._set_status("● Error de importación", "#ffbf69")

    def close(self):
        if self._closing:
            return
        self._closing = True
        try:
            if self.voice is not None:
                # Permanent shutdown prevents an in-flight startup/recovery from
                # reopening the microphone after the desktop window is closed.
                self.voice.shutdown()
            self.agent.close()
        finally:
            try:
                self.root.destroy()
            except tk.TclError:
                pass


def main():
    root = tk.Tk()
    AlphaNativeAssistant(root)
    root.mainloop()


if __name__ == "__main__":
    main()
