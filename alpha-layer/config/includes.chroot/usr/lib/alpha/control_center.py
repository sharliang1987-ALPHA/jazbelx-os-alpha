#!/usr/bin/env python3
"""ALPHA Control Center: launches existing desktop settings tools."""
from __future__ import annotations
import shutil, subprocess, tkinter as tk
from tkinter import ttk, messagebox

TOOLS = [
    ("Red e Internet", "nm-connection-editor", ["nm-connection-editor"]),
    ("Archivos", "pcmanfm", ["pcmanfm"]),
    ("Terminal", "lxterminal", ["lxterminal"]),
    ("Editor de texto", "mousepad", ["mousepad"]),
    ("Aplicaciones", "rofi", ["rofi", "-show", "drun"]),
    ("ALPHA ASSISTANT", "alpha-assistant", ["alpha-assistant"]),
]
def main():
    root=tk.Tk(); root.title("ALPHA Control Center"); root.geometry("620x500"); root.minsize(500,380); root.configure(bg="#101522")
    style=ttk.Style(); style.theme_use("clam"); style.configure("TFrame",background="#101522"); style.configure("TLabel",background="#101522",foreground="#e8f1ff"); style.configure("TButton",padding=10)
    body=ttk.Frame(root,padding=24); body.pack(fill="both",expand=True)
    ttk.Label(body,text="ALPHA CONTROL CENTER",font=("DejaVu Sans",10,"bold")).pack(anchor="w")
    ttk.Label(body,text="Configuración del sistema",font=("DejaVu Sans",21,"bold")).pack(anchor="w",pady=(8,18))
    for label, binary, command in TOOLS:
        row=ttk.Frame(body); row.pack(fill="x",pady=4)
        ttk.Label(row,text=label).pack(side="left",fill="x",expand=True)
        def run(cmd=command, exe=binary):
            if not shutil.which(exe):
                messagebox.showwarning("ALPHA OS",f"La herramienta {exe} no está instalada.")
                return
            try: subprocess.Popen(cmd,start_new_session=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            except OSError as exc: messagebox.showerror("ALPHA OS",str(exc))
        ttk.Button(row,text="Abrir",command=run).pack(side="right")
    ttk.Label(body,text="Los cambios administrativos y de seguridad requieren autorización explícita.").pack(anchor="w",pady=(20,0))
    root.mainloop()
if __name__ == "__main__": main()
