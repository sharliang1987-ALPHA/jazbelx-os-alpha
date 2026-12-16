#!/usr/bin/env python3
"""Unprivileged ALPHA update-status viewer. It never installs or changes packages."""
import json
import tkinter as tk
from pathlib import Path
from tkinter import ttk

REPORT = Path("/var/lib/alpha/system-manager/update-status.json")

class UpdateWindow:
    def __init__(self, root):
        self.root = root
        root.title("ALPHA SYSTEM MANAGER")
        root.geometry("720x520")
        root.minsize(540, 380)
        root.configure(bg="#0b1220")
        self.status = tk.StringVar(value="Consultando el estado registrado…")
        self.count = tk.StringVar(value="—")
        self.checked = tk.StringVar(value="Todavía no hay comprobaciones registradas")
        self._build()
        self.reload()

    def _build(self):
        tk.Label(self.root, text="ALPHA", bg="#0b1220", fg="#5eead4",
                 font=("DejaVu Sans", 12, "bold")).pack(anchor="w", padx=22, pady=(20, 2))
        tk.Label(self.root, text="SYSTEM MANAGER", bg="#0b1220", fg="#f4f7ff",
                 font=("DejaVu Sans", 21, "bold")).pack(anchor="w", padx=22)
        tk.Label(self.root, text="Centro de actualizaciones · Vista informativa",
                 bg="#0b1220", fg="#9aabc4").pack(anchor="w", padx=22, pady=(4, 16))
        panel = tk.Frame(self.root, bg="#111c2e", padx=18, pady=16)
        panel.pack(fill="x", padx=18)
        tk.Label(panel, text="ESTADO", bg="#111c2e", fg="#9aabc4").pack(anchor="w")
        tk.Label(panel, textvariable=self.status, bg="#111c2e", fg="#5eead4",
                 font=("DejaVu Sans", 13, "bold")).pack(anchor="w", pady=(5, 10))
        tk.Label(panel, text="Actualizaciones detectadas", bg="#111c2e",
                 fg="#9aabc4").pack(anchor="w")
        tk.Label(panel, textvariable=self.count, bg="#111c2e", fg="#f4f7ff",
                 font=("DejaVu Sans", 24, "bold")).pack(anchor="w")
        tk.Label(panel, textvariable=self.checked, bg="#111c2e",
                 fg="#9aabc4", wraplength=640, justify="left").pack(anchor="w", pady=(8, 0))
        tk.Label(self.root, text="PAQUETES DISPONIBLES", bg="#0b1220",
                 fg="#9aabc4", font=("DejaVu Sans", 9, "bold")).pack(anchor="w", padx=22, pady=(18, 6))
        self.packages = tk.Listbox(self.root, bg="#111c2e", fg="#e5efff",
                                   selectbackground="#176078", relief="flat",
                                   highlightthickness=1, highlightbackground="#263852")
        self.packages.pack(fill="both", expand=True, padx=18)
        footer = tk.Frame(self.root, bg="#0b1220")
        footer.pack(fill="x", padx=18, pady=14)
        tk.Label(footer, text="Esta versión solo consulta. No instala ni reinicia.",
                 bg="#0b1220", fg="#fbbf24", font=("DejaVu Sans", 8)).pack(side="left")
        tk.Button(footer, text="Volver a leer", command=self.reload, bg="#123b4b",
                  fg="#e5efff", relief="flat", padx=12, pady=7).pack(side="right")

    def reload(self):
        try:
            data = json.loads(REPORT.read_text(encoding="utf-8"))
            if data.get("status") != "ok":
                raise ValueError("El informe no indica un estado correcto")
            packages = data.get("packages", [])
            self.status.set("Comprobación completada")
            self.count.set(str(data.get("upgrade_count", len(packages))))
            self.checked.set("Última comprobación: " + str(data.get("checked_at", "sin fecha")))
            self.packages.delete(0, tk.END)
            if packages:
                for package in packages:
                    self.packages.insert(tk.END, str(package))
            else:
                self.packages.insert(tk.END, "No se detectaron actualizaciones.")
        except FileNotFoundError:
            self.status.set("Pendiente de la primera comprobación programada")
            self.count.set("—")
            self.checked.set("El servicio diario todavía no ha generado un informe.")
            self.packages.delete(0, tk.END)
            self.packages.insert(tk.END, "Sin datos disponibles.")
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            self.status.set("No se pudo leer el informe")
            self.count.set("—")
            self.checked.set(str(exc))
            self.packages.delete(0, tk.END)
            self.packages.insert(tk.END, "Revisa el registro del servicio del sistema.")

def main():
    root = tk.Tk()
    UpdateWindow(root)
    root.mainloop()

if __name__ == "__main__":
    main()
