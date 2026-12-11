#!/usr/bin/env python3
"""Read-only graphical hardware preflight for ALPHA OS."""
from __future__ import annotations

import json
import subprocess
import tkinter as tk
from tkinter import ttk
from pathlib import Path

INVENTORY = Path("/usr/local/lib/alpha-os/alpha-hardware-inventory.py")
PLANNER = Path("/usr/local/lib/alpha-os/alpha-compatibility-planner.py")
BG = "#080d1c"
PANEL = "#111a2e"
FG = "#e8f0ff"
MUTED = "#9aabc7"
ACCENT = "#45c7f5"


class PreflightApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("ALPHA OS · Evaluación del dispositivo")
        root.geometry("980x720")
        root.minsize(760, 560)
        root.configure(bg=BG)
        self._style()
        self._build()
        self.scan()

    def _style(self) -> None:
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("Panel.TFrame", background=PANEL)
        style.configure("TLabel", background=BG, foreground=FG, font=("DejaVu Sans", 10))
        style.configure("Muted.TLabel", background=BG, foreground=MUTED, font=("DejaVu Sans", 9))
        style.configure("Title.TLabel", background=BG, foreground=FG, font=("DejaVu Sans", 20, "bold"))
        style.configure("Section.TLabel", background=PANEL, foreground=ACCENT, font=("DejaVu Sans", 11, "bold"))
        style.configure("Accent.TButton", font=("DejaVu Sans", 10, "bold"), padding=9)
        style.configure("Treeview", background=PANEL, foreground=FG, fieldbackground=PANEL, rowheight=28)
        style.configure("Treeview.Heading", background="#1b2944", foreground=FG, font=("DejaVu Sans", 9, "bold"))

    def _build(self) -> None:
        outer = ttk.Frame(self.root, padding=20)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="ALPHA OS", style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, text="Evaluación de hardware y adaptación previa a la instalación",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 14))

        top = ttk.Frame(outer, style="Panel.TFrame", padding=14)
        top.pack(fill="x")
        self.profile = ttk.Label(top, text="Escaneando dispositivo…", style="Section.TLabel")
        self.profile.pack(anchor="w")
        self.summary = ttk.Label(top, text="El análisis es de solo lectura.", style="Muted.TLabel")
        self.summary.pack(anchor="w", pady=(5, 8))
        self.scan_button = ttk.Button(top, text="Volver a analizar", style="Accent.TButton", command=self.scan)
        self.scan_button.pack(anchor="w")

        ttk.Label(outer, text="Estado de los componentes", style="Section.TLabel").pack(anchor="w", pady=(18, 8))
        columns = ("component", "status", "details")
        self.table = ttk.Treeview(outer, columns=columns, show="headings", height=10)
        self.table.heading("component", text="COMPONENTE")
        self.table.heading("status", text="ESTADO")
        self.table.heading("details", text="EVALUACIÓN")
        self.table.column("component", width=180, stretch=False)
        self.table.column("status", width=190, stretch=False)
        self.table.column("details", width=520, stretch=True)
        self.table.pack(fill="both", expand=True)

        lower = ttk.Frame(outer)
        lower.pack(fill="both", expand=True, pady=(14, 0))
        left = ttk.Frame(lower, style="Panel.TFrame", padding=12)
        left.pack(side="left", fill="both", expand=True, padx=(0, 7))
        right = ttk.Frame(lower, style="Panel.TFrame", padding=12)
        right.pack(side="left", fill="both", expand=True, padx=(7, 0))
        ttk.Label(left, text="Adaptaciones recomendadas", style="Section.TLabel").pack(anchor="w")
        self.policy = tk.Text(left, height=9, wrap="word", bg=PANEL, fg=FG, insertbackground=FG,
                              relief="flat", font=("DejaVu Sans", 9), padx=4, pady=6)
        self.policy.pack(fill="both", expand=True, pady=(6, 0))
        ttk.Label(right, text="Advertencias y verificaciones", style="Section.TLabel").pack(anchor="w")
        self.warnings = tk.Text(right, height=9, wrap="word", bg=PANEL, fg=FG, insertbackground=FG,
                                relief="flat", font=("DejaVu Sans", 9), padx=4, pady=6)
        self.warnings.pack(fill="both", expand=True, pady=(6, 0))
        footer = ttk.Label(outer, text="No se modifican discos, particiones, controladores ni protecciones. La instalación requiere un proceso y confirmación independientes.",
                           style="Muted.TLabel", wraplength=900)
        footer.pack(anchor="w", pady=(12, 0))

    def _run_json(self, command: list[str]) -> dict:
        result = subprocess.run(command, check=True, capture_output=True, text=True, timeout=30)
        return json.loads(result.stdout)

    def scan(self) -> None:
        self.scan_button.configure(state="disabled")
        self.profile.configure(text="Analizando componentes…")
        self.root.update_idletasks()
        try:
            inventory = self._run_json(["/usr/bin/python3", str(INVENTORY)])
            planned = subprocess.run(
                ["/usr/bin/python3", str(PLANNER)],
                input=json.dumps(inventory), check=True, capture_output=True, text=True, timeout=20
            )
            report = json.loads(planned.stdout)
            self._render(report)
        except Exception as exc:
            self.profile.configure(text="No se pudo completar el análisis")
            self.summary.configure(text=f"Detalle técnico: {exc}")
            self._set_text(self.policy, "No se aplicó ninguna adaptación.")
            self._set_text(self.warnings, "Comprueba que el inventario y el planificador estén instalados. Puedes volver a intentarlo.")
        finally:
            self.scan_button.configure(state="normal")

    @staticmethod
    def _set_text(widget: tk.Text, text: str) -> None:
        widget.configure(state="normal")
        widget.delete("1.0", "end")
        widget.insert("1.0", text)
        widget.configure(state="disabled")

    def _render(self, report: dict) -> None:
        self.profile.configure(text=f"Perfil recomendado: {report.get('profile', 'sin determinar').replace('-', ' ').upper()}")
        detected = report.get("detected", {})
        self.summary.configure(text=f"Arquitectura: {detected.get('architecture', 'no identificada')}  ·  "
                                    f"CPU lógicas: {detected.get('logical_cpus', 'N/D')}  ·  "
                                    f"Discos detectados: {detected.get('storage_devices', 'N/D')}  ·  "
                                    "Resultado orientativo, no certificación.")
        for item in self.table.get_children():
            self.table.delete(item)
        names = {
            "cpu": "Procesador", "memory": "Memoria RAM", "graphics": "Gráficos",
            "storage": "Almacenamiento", "network": "Red", "audio": "Audio",
            "usb_bluetooth_input": "USB / Bluetooth / entrada",
            "firmware": "BIOS / UEFI", "thermal_power": "Temperatura / energía"
        }
        for key, item in report.get("hardware_assessment", {}).items():
            self.table.insert("", "end", values=(names.get(key, key), item.get("status", "unknown"),
                                                   item.get("summary", "")))
        policy = report.get("feature_policy", {})
        policy_lines = [f"• {key.replace('_', ' ')}: {value}" for key, value in policy.items()]
        policy_lines += ["", "Perfil: " + report.get("desktop_mode", "no determinado"),
                         "", "Las recomendaciones no se aplican automáticamente."]
        self._set_text(self.policy, "\n".join(policy_lines))
        warnings = report.get("warnings", []) + report.get("limitations", [])
        self._set_text(self.warnings, "\n".join("• " + str(item) for item in warnings) or "Sin advertencias registradas.")

def main() -> None:
    root = tk.Tk()
    PreflightApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
