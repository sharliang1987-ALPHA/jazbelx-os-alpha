#!/usr/bin/env python3
"""Read-only local telemetry dashboard for ALPHA OS. No privileged operations."""
from __future__ import annotations

import os
import shutil
import time
import tkinter as tk
from pathlib import Path
from tkinter import ttk

PROC = Path("/proc")


def read_cpu_times() -> tuple[int, int] | None:
    try:
        fields = (PROC / "stat").read_text(encoding="ascii").splitlines()[0].split()[1:]
        values = [int(value) for value in fields]
        idle = values[3] + (values[4] if len(values) > 4 else 0)
        return sum(values), idle
    except (OSError, ValueError, IndexError):
        return None


def cpu_percent(previous: tuple[int, int] | None, current: tuple[int, int] | None) -> float | None:
    if previous is None or current is None:
        return None
    total_delta = current[0] - previous[0]
    idle_delta = current[1] - previous[1]
    if total_delta <= 0:
        return None
    return max(0.0, min(100.0, 100.0 * (total_delta - idle_delta) / total_delta))


def memory_info() -> tuple[int, int] | None:
    try:
        values = {}
        for line in (PROC / "meminfo").read_text(encoding="ascii").splitlines():
            key, raw = line.split(":", 1)
            if key in ("MemTotal", "MemAvailable"):
                values[key] = int(raw.strip().split()[0]) * 1024
        total = values["MemTotal"]
        available = values["MemAvailable"]
        return total - available, total
    except (OSError, ValueError, KeyError, IndexError):
        return None


def process_count() -> int | None:
    try:
        return sum(1 for item in PROC.iterdir() if item.name.isdigit() and item.is_dir())
    except OSError:
        return None


def uptime_seconds() -> float | None:
    try:
        return float((PROC / "uptime").read_text(encoding="ascii").split()[0])
    except (OSError, ValueError, IndexError):
        return None


def format_bytes(value: int) -> str:
    amount = float(value)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if amount < 1024 or unit == "TB":
            return f"{amount:.1f} {unit}"
        amount /= 1024
    return f"{amount:.1f} TB"


def format_uptime(seconds: float | None) -> str:
    if seconds is None:
        return "No disponible"
    days, remainder = divmod(int(seconds), 86400)
    hours, remainder = divmod(remainder, 3600)
    minutes = remainder // 60
    return f"{days} d  {hours:02d}:{minutes:02d}"


class SystemMonitor:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title("ALPHA SYSTEM MONITOR")
        self.root.geometry("760x500")
        self.root.minsize(560, 400)
        self.root.configure(bg="#0b1220")
        self.previous_cpu = read_cpu_times()
        self.cpu_value = tk.StringVar(value="Midiendo…")
        self.ram_value = tk.StringVar(value="Leyendo…")
        self.disk_value = tk.StringVar(value="Leyendo…")
        self.process_value = tk.StringVar(value="Leyendo…")
        self.uptime_value = tk.StringVar(value="Leyendo…")
        self.updated_value = tk.StringVar(value="Actualizando cada 2 segundos")
        self._build()
        self.refresh()

    def _build(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("Alpha.TFrame", background="#111c2e")
        style.configure("Alpha.TLabel", background="#111c2e", foreground="#e5efff")
        style.configure("Metric.TLabel", background="#111c2e", foreground="#5eead4",
                        font=("DejaVu Sans", 19, "bold"))
        header = tk.Frame(self.root, bg="#0b1220")
        header.pack(fill="x", padx=22, pady=(20, 14))
        tk.Label(header, text="ALPHA", bg="#0b1220", fg="#5eead4",
                 font=("DejaVu Sans", 12, "bold")).pack(anchor="w")
        tk.Label(header, text="CENTRO DE SUPERVISIÓN", bg="#0b1220", fg="#f4f7ff",
                 font=("DejaVu Sans", 20, "bold")).pack(anchor="w")
        tk.Label(header, text="Estado del dispositivo · Solo lectura · Sin ejecutar comandos",
                 bg="#0b1220", fg="#9aabc4", font=("DejaVu Sans", 9)).pack(anchor="w", pady=(4, 0))
        grid = tk.Frame(self.root, bg="#0b1220")
        grid.pack(fill="both", expand=True, padx=16, pady=8)
        cards = [
            ("PROCESADOR", self.cpu_value, "%"),
            ("MEMORIA RAM", self.ram_value, ""),
            ("ALMACENAMIENTO /", self.disk_value, ""),
            ("PROCESOS", self.process_value, ""),
            ("TIEMPO ENCENDIDO", self.uptime_value, ""),
        ]
        for index, (heading, variable, suffix) in enumerate(cards):
            card = tk.Frame(grid, bg="#111c2e", padx=16, pady=16,
                            highlightthickness=1, highlightbackground="#263852")
            row, col = divmod(index, 2)
            card.grid(row=row, column=col, sticky="nsew", padx=7, pady=7)
            tk.Label(card, text=heading, bg="#111c2e", fg="#9aabc4",
                     font=("DejaVu Sans", 9, "bold")).pack(anchor="w")
            tk.Label(card, textvariable=variable, bg="#111c2e", fg="#5eead4",
                     font=("DejaVu Sans", 18, "bold")).pack(anchor="w", pady=(10, 0))
            grid.grid_columnconfigure(col, weight=1)
            grid.grid_rowconfigure(row, weight=1)
        footer = tk.Frame(self.root, bg="#0b1220")
        footer.pack(fill="x", padx=22, pady=(4, 16))
        tk.Label(footer, textvariable=self.updated_value, bg="#0b1220",
                 fg="#9aabc4", font=("DejaVu Sans", 8)).pack(side="left")
        tk.Button(footer, text="Actualizar ahora", command=self.refresh,
                  bg="#123b4b", fg="#e5efff", activebackground="#176078",
                  relief="flat", padx=12, pady=7).pack(side="right")

    def refresh(self):
        current = read_cpu_times()
        usage = cpu_percent(self.previous_cpu, current)
        self.previous_cpu = current
        self.cpu_value.set("No disponible" if usage is None else f"{usage:.1f}%")
        memory = memory_info()
        self.ram_value.set("No disponible" if memory is None else
                           f"{format_bytes(memory[0])} / {format_bytes(memory[1])}")
        try:
            disk = shutil.disk_usage("/")
            self.disk_value.set(f"{format_bytes(disk.used)} / {format_bytes(disk.total)}")
        except OSError:
            self.disk_value.set("No disponible")
        count = process_count()
        self.process_value.set("No disponible" if count is None else str(count))
        self.uptime_value.set(format_uptime(uptime_seconds()))
        self.updated_value.set("Actualizado: " + time.strftime("%H:%M:%S") +
                               " · Próxima lectura en 2 s")
        self.root.after(2000, self.refresh)


def main():
    root = tk.Tk()
    SystemMonitor(root)
    root.mainloop()


if __name__ == "__main__":
    main()
