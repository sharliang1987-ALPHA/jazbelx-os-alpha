#!/usr/bin/env python3
"""ALPHA Welcome: safe first-session setup without privileged changes."""
from __future__ import annotations
import configparser, os, subprocess, tkinter as tk
from pathlib import Path
from tkinter import ttk, messagebox

STATE = Path.home() / ".config/alpha/first-run.ini"

def launch(command):
    try:
        subprocess.Popen(command, start_new_session=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except OSError as exc:
        messagebox.showerror("ALPHA Welcome", f"No se pudo abrir la herramienta: {exc}")

def main():
    root = tk.Tk()
    root.title("Bienvenido a ALPHA OS")
    root.geometry("640x500")
    root.minsize(520, 420)
    root.configure(bg="#101522")
    style = ttk.Style()
    style.theme_use("clam")
    style.configure("TFrame", background="#101522")
    style.configure("TLabel", background="#101522", foreground="#e8f1ff")
    style.configure("TButton", padding=9)
    frame = ttk.Frame(root, padding=24); frame.pack(fill="both", expand=True)
    ttk.Label(frame, text="JAZBELX LABS", font=("DejaVu Sans", 10, "bold")).pack(anchor="w")
    ttk.Label(frame, text="Bienvenido a ALPHA OS", font=("DejaVu Sans", 22, "bold")).pack(anchor="w", pady=(12, 4))
    ttk.Label(frame, text="Tu espacio de trabajo. Configura lo básico cuando estés listo.").pack(anchor="w", pady=(0, 20))
    ttk.Label(frame, text="Idioma preferido").pack(anchor="w")
    language = tk.StringVar(value="Español")
    ttk.Combobox(frame, textvariable=language, values=("Español", "English"), state="readonly").pack(fill="x", pady=(4, 14))
    ttk.Label(frame, text="Privacidad").pack(anchor="w")
    consent = tk.BooleanVar(value=False)
    ttk.Checkbutton(frame, text="Acepto que ALPHA guarde esta preferencia localmente en este usuario.", variable=consent).pack(anchor="w", pady=6)
    ttk.Label(frame, text="La conexión de red y los permisos se configuran manualmente. No se recopilan datos ni se indexan carpetas automáticamente.", wraplength=560).pack(anchor="w", pady=10)
    actions = ttk.Frame(frame); actions.pack(fill="x", pady=12)
    ttk.Button(actions, text="Configurar red", command=lambda: launch(["nm-connection-editor"])).pack(side="left")
    ttk.Button(actions, text="Centro de control", command=lambda: launch(["alpha-control-center"])).pack(side="left", padx=8)
    def save():
        if not consent.get():
            messagebox.showinfo("ALPHA OS", "Puedes continuar sin guardar preferencias. Marca la casilla solo si estás de acuerdo.")
            return
        STATE.parent.mkdir(parents=True, exist_ok=True)
        cfg=configparser.ConfigParser(); cfg["welcome"]={"language":language.get(),"consent_saved":"true"}
        with STATE.open("w", encoding="utf-8") as f: cfg.write(f)
        os.chmod(STATE, 0o600)
        messagebox.showinfo("ALPHA OS", "Preferencias guardadas en este usuario.")
        root.destroy()
    ttk.Button(frame, text="Guardar y terminar", command=save).pack(anchor="e", pady=(12, 0))
    root.mainloop()

if __name__ == "__main__": main()
