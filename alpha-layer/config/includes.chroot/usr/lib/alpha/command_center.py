#!/usr/bin/env python3
"""ALPHA Command Center: read-only overview of device telemetry and Alpha activity."""
from __future__ import annotations

import sys
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

LIB = Path(__file__).resolve().parent
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from activity_log import read_events
from system_monitor import (
    cpu_percent, format_bytes, format_uptime, memory_info,
    process_count, read_cpu_times, uptime_seconds,
)
import shutil

BG = "#080f1c"
PANEL = "#111c2e"
CYAN = "#58e1d4"
TEXT = "#edf4ff"
MUTED = "#9aabc4"


def metric_snapshot(previous_cpu):
    current = read_cpu_times()
    cpu = cpu_percent(previous_cpu, current)
    memory = memory_info()
    try:
        disk = shutil.disk_usage("/")
        disk_text = f"{format_bytes(disk.used)} / {format_bytes(disk.total)}"
    except OSError:
        disk_text = "No disponible"
    return {
        "cpu": "No disponible" if cpu is None else f"{cpu:.1f}%",
        "ram": "No disponible" if memory is None else
               f"{format_bytes(memory[0])} / {format_bytes(memory[1])}",
        "disk": disk_text,
        "processes": process_count(),
        "uptime": format_uptime(uptime_seconds()),
        "cpu_times": current,
    }


def event_lines(events):
    lines = []
    for event in events:
        stamp = time.strftime("%H:%M:%S", time.localtime(event.get("timestamp", 0)))
        severity = str(event.get("severity", "info")).upper()
        source = str(event.get("source", "Alpha"))
        message = str(event.get("message", ""))
        lines.append(f"{stamp}  [{severity}]  {source}: {message}")
    return lines


class CommandCenter:
    def __init__(self, root):
        self.root = root
        self.root.title("JAZBELX OS ALPHA · COMMAND CENTER")
        self.root.geometry("1040x680")
        self.root.minsize(760, 540)
        self.root.configure(bg=BG)
        self.previous_cpu = read_cpu_times()
        self.values = {key: tk.StringVar(value="Leyendo…") for key in
                       ("cpu", "ram", "disk", "processes", "uptime")}
        self.updated = tk.StringVar(value="Inicializando supervisión local")
        self._build()
        self.refresh()

    def _build(self):
        header = tk.Frame(self.root, bg=BG)
        header.pack(fill="x", padx=24, pady=(22, 16))
        tk.Label(header, text="JAZBELX  /  ALPHA OS", bg=BG, fg=CYAN,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w")
        tk.Label(header, text="COMMAND CENTER", bg=BG, fg=TEXT,
                 font=("DejaVu Sans", 24, "bold")).pack(anchor="w", pady=(4, 0))
        tk.Label(header, text="Visibilidad del sistema · Telemetría local · Registro de actividad",
                 bg=BG, fg=MUTED, font=("DejaVu Sans", 9)).pack(anchor="w", pady=(5, 0))

        body = tk.Frame(self.root, bg=BG)
        body.pack(fill="both", expand=True, padx=18, pady=4)
        left = tk.Frame(body, bg=BG)
        left.pack(side="left", fill="both", expand=True, padx=(0, 8))
        right = tk.Frame(body, bg=BG)
        right.pack(side="left", fill="both", expand=True, padx=(8, 0))

        tk.Label(left, text="RECURSOS DEL DISPOSITIVO", bg=BG, fg=CYAN,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", pady=(0, 8))
        cards = [
            ("CPU", "cpu"), ("MEMORIA RAM", "ram"),
            ("ALMACENAMIENTO /", "disk"), ("PROCESOS", "processes"),
            ("TIEMPO ENCENDIDO", "uptime"),
        ]
        for title, key in cards:
            card = tk.Frame(left, bg=PANEL, padx=14, pady=12,
                            highlightthickness=1, highlightbackground="#263852")
            card.pack(fill="x", pady=5)
            tk.Label(card, text=title, bg=PANEL, fg=MUTED,
                     font=("DejaVu Sans", 8, "bold")).pack(anchor="w")
            tk.Label(card, textvariable=self.values[key], bg=PANEL, fg=TEXT,
                     font=("DejaVu Sans", 15, "bold")).pack(anchor="w", pady=(5, 0))

        tk.Label(right, text="ACTIVIDAD RECIENTE DE ALPHA", bg=BG, fg=CYAN,
                 font=("DejaVu Sans", 10, "bold")).pack(anchor="w", pady=(0, 8))
        activity_panel = tk.Frame(right, bg=PANEL, padx=10, pady=10)
        activity_panel.pack(fill="both", expand=True)
        self.activity = tk.Text(activity_panel, bg=PANEL, fg=TEXT, insertbackground=TEXT,
                                relief="flat", wrap="word", font=("DejaVu Sans", 9),
                                padx=8, pady=8, state="disabled")
        scroll = ttk.Scrollbar(activity_panel, orient="vertical", command=self.activity.yview)
        self.activity.configure(yscrollcommand=scroll.set)
        self.activity.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        apps = tk.Frame(right, bg=PANEL, padx=14, pady=12)
        apps.pack(fill="x", pady=(10, 0))
        tk.Label(apps, text="MÓDULOS ALPHA", bg=PANEL, fg=CYAN,
                 font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
        tk.Label(apps, text="• Alpha Assistant  · interfaz conversacional\n"
                            "• System Monitor  · telemetría detallada\n"
                            "• Activity Journal  · bitácora local",
                 bg=PANEL, fg=TEXT, justify="left",
                 font=("DejaVu Sans", 9), pady=8).pack(anchor="w")

        footer = tk.Frame(self.root, bg=BG)
        footer.pack(fill="x", padx=24, pady=(8, 18))
        tk.Label(footer, textvariable=self.updated, bg=BG, fg=MUTED,
                 font=("DejaVu Sans", 8)).pack(side="left")
        tk.Button(footer, text="ACTUALIZAR", command=self.refresh,
                  bg="#123b4b", fg=TEXT, activebackground="#176078",
                  relief="flat", padx=16, pady=8).pack(side="right")

    def refresh(self):
        snapshot = metric_snapshot(self.previous_cpu)
        self.previous_cpu = snapshot.pop("cpu_times")
        for key, value in snapshot.items():
            self.values[key].set("No disponible" if value is None else str(value))
        try:
            lines = event_lines(read_events(30))
        except (OSError, ValueError):
            lines = ["No fue posible leer la bitácora local."]
        if not lines:
            lines = ["Sin eventos registrados todavía."]
        self.activity.configure(state="normal")
        self.activity.delete("1.0", "end")
        self.activity.insert("1.0", "\n\n".join(lines))
        self.activity.configure(state="disabled")
        self.updated.set("Actualizado: " + time.strftime("%H:%M:%S") +
                         "  ·  Solo lectura  ·  Actualización cada 3 s")
        self.root.after(3000, self.refresh)


def main():
    root = tk.Tk()
    CommandCenter(root)
    root.mainloop()


if __name__ == "__main__":
    main()
