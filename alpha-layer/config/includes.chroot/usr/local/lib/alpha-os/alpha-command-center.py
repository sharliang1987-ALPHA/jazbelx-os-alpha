#!/usr/bin/env python3
"""GTK3 read-only ALPHA Command Center dashboard.

Shows live local resource observations and recent journal events. It starts the
read-only monitor as a child process for this user session. No commands are
executed and no system settings are changed.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

try:
    import gi
    gi.require_version("Gtk", "3.0")
    from gi.repository import Gtk, GLib, Gdk
except (ImportError, ValueError) as exc:
    print(f"ALPHA Command Center requiere GTK3/PyGObject: {exc}", file=sys.stderr)
    raise SystemExit(2)

BASE = Path(__file__).resolve().parent
OBSERVER_PATH = BASE / "alpha-resource-manager.py"
JOURNAL_PATH = BASE / "alpha-event-journal.py"
MONITOR_PATH = BASE / "alpha-command-center-monitor.py"
PROCESS_PATH = BASE / "alpha-process-inventory.py"
SERVICE_PATH = BASE / "alpha-service-inventory.py"\nJOB_PATH = BASE / "alpha-job-registry.py"


def load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Componente no disponible: {path.name}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fmt(value: Any, suffix: str = "") -> str:
    return f"{value}{suffix}" if isinstance(value, (int, float)) else "No disponible"


def human_bytes(value: Any) -> str:
    if not isinstance(value, (int, float)):
        return "No disponible"
    return f"{value / (1024 ** 3):.1f} GiB"


class MetricCard(Gtk.Frame):
    def __init__(self, heading: str):
        super().__init__()
        self.set_shadow_type(Gtk.ShadowType.IN)
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        box.set_border_width(14)
        self.add(box)
        title = Gtk.Label(label=heading)
        title.set_xalign(0)
        title.get_style_context().add_class("metric-heading")
        box.pack_start(title, False, False, 0)
        self.value = Gtk.Label(label="Leyendo…")
        self.value.set_xalign(0)
        self.value.get_style_context().add_class("metric-value")
        box.pack_start(self.value, False, False, 0)
        self.detail = Gtk.Label(label="Esperando observación")
        self.detail.set_xalign(0)
        self.detail.get_style_context().add_class("muted")
        box.pack_start(self.detail, False, False, 0)

    def update(self, value: str, detail: str):
        self.value.set_text(value)
        self.detail.set_text(detail)


class CommandCenter(Gtk.Window):
    def __init__(self):
        super().__init__(title="ALPHA OS — Command Center")
        self.set_default_size(1080, 720)
        self.set_border_width(20)
        self.connect("destroy", self.on_destroy)
        self.observer = load_module("alpha_cc_observer", OBSERVER_PATH)
        self.journal = load_module("alpha_cc_journal", JOURNAL_PATH)
        self.processes = load_module("alpha_cc_processes", PROCESS_PATH)
        self.services = load_module("alpha_cc_services", SERVICE_PATH)\n        self.jobs = load_module("alpha_cc_jobs", JOB_PATH)
        self.monitor_process = None
        self.last_sample_time = None
        self.process_view = None
        self.service_view = None
        self._apply_style()
        self._build_ui()
        self._start_monitor()
        self.refresh()
        GLib.timeout_add_seconds(5, self.refresh)

    def _apply_style(self):
        css = b"""
        window { background: #070b18; color: #e8f1ff; }
        .hero { color: #f4f8ff; font-size: 23px; font-weight: 700; }
        .subhero { color: #83a0c7; font-size: 12px; }
        .metric-heading { color: #8fa8ca; font-size: 12px; }
        .metric-value { color: #4bdcff; font-size: 25px; font-weight: 700; }
        .muted { color: #8192ad; font-size: 11px; }
        .section { color: #dce9ff; font-size: 15px; font-weight: 600; }
        .status { color: #58e0b0; font-weight: 600; }
        textview, textview text { background: #0c1426; color: #d7e5fb; }
        button { background: #142746; color: #eaf4ff; border: 1px solid #24517b; padding: 7px 12px; }
        """
        provider = Gtk.CssProvider()
        provider.load_from_data(css)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider,
            Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
        )

    def _build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        self.add(root)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        identity = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        title = Gtk.Label(label="ALPHA COMMAND CENTER")
        title.set_xalign(0)
        title.get_style_context().add_class("hero")
        identity.pack_start(title, False, False, 0)
        subtitle = Gtk.Label(label="Centro de mando · Supervisión local en tiempo real")
        subtitle.set_xalign(0)
        subtitle.get_style_context().add_class("subhero")
        identity.pack_start(subtitle, False, False, 0)
        header.pack_start(identity, True, True, 0)
        self.connection = Gtk.Label(label="INICIANDO MONITOR")
        self.connection.get_style_context().add_class("status")
        header.pack_end(self.connection, False, False, 4)
        root.pack_start(header, False, False, 0)

        grid = Gtk.Grid(column_spacing=12, row_spacing=12)
        self.cards = {
            "cpu": MetricCard("CPU · CARGA POR NÚCLEO"),
            "memory": MetricCard("MEMORIA RAM"),
            "thermal": MetricCard("TEMPERATURA MÁXIMA"),
            "power": MetricCard("BATERÍA"),
        }
        positions = [(0, 0), (1, 0), (0, 1), (1, 1)]
        for (name, card), (column, row) in zip(self.cards.items(), positions):
            card.set_hexpand(True)
            card.set_vexpand(False)
            grid.attach(card, column, row, 1, 1)
        root.pack_start(grid, False, False, 0)

        status_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        status_title = Gtk.Label(label="ESTADO OPERATIVO")
        status_title.set_xalign(0)
        status_title.get_style_context().add_class("section")
        status_row.pack_start(status_title, False, False, 0)
        self.mode = Gtk.Label(label="Perfil recomendado: calculando…")
        self.mode.set_xalign(0)
        self.mode.get_style_context().add_class("status")
        status_row.pack_start(self.mode, True, True, 0)
        refresh_button = Gtk.Button(label="Actualizar")
        refresh_button.connect("clicked", lambda _button: self.refresh())
        status_row.pack_end(refresh_button, False, False, 0)
        root.pack_start(status_row, False, False, 0)

        process_title = Gtk.Label(label="PROCESOS · MAYOR CONSUMO DE MEMORIA")
        process_title.set_xalign(0)
        process_title.get_style_context().add_class("section")
        root.pack_start(process_title, False, False, 0)
        process_scroller = Gtk.ScrolledWindow()
        process_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        process_scroller.set_min_content_height(130)
        self.process_view = Gtk.TextView()
        self.process_view.set_editable(False)
        self.process_view.set_cursor_visible(False)
        self.process_view.set_wrap_mode(Gtk.WrapMode.NONE)
        self.process_view.set_left_margin(12)
        self.process_view.set_right_margin(12)
        self.process_view.set_top_margin(8)
        self.process_view.set_bottom_margin(8)
        process_scroller.add(self.process_view)
        root.pack_start(process_scroller, False, True, 0)

        service_title = Gtk.Label(label="SERVICIOS DEL SISTEMA")
        service_title.set_xalign(0)
        service_title.get_style_context().add_class("section")
        root.pack_start(service_title, False, False, 0)
        service_scroller = Gtk.ScrolledWindow()
        service_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        service_scroller.set_min_content_height(110)
        self.service_view = Gtk.TextView()
        self.service_view.set_editable(False)
        self.service_view.set_cursor_visible(False)
        self.service_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.service_view.set_left_margin(12)
        self.service_view.set_right_margin(12)
        self.service_view.set_top_margin(8)
        self.service_view.set_bottom_margin(8)
        service_scroller.add(self.service_view)
        root.pack_start(service_scroller, False, True, 0)

        jobs_title = Gtk.Label(label="TAREAS EN SEGUNDO PLANO")
        jobs_title.set_xalign(0)
        jobs_title.get_style_context().add_class("section")
        root.pack_start(jobs_title, False, False, 0)
        jobs_scroller = Gtk.ScrolledWindow()
        jobs_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        jobs_scroller.set_min_content_height(105)
        self.jobs_view = Gtk.TextView()
        self.jobs_view.set_editable(False)
        self.jobs_view.set_cursor_visible(False)
        self.jobs_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.jobs_view.set_left_margin(12)
        self.jobs_view.set_right_margin(12)
        self.jobs_view.set_top_margin(8)
        self.jobs_view.set_bottom_margin(8)
        jobs_scroller.add(self.jobs_view)
        root.pack_start(jobs_scroller, False, True, 0)

        events_title = Gtk.Label(label="ACTIVIDAD RECIENTE")
        events_title.set_xalign(0)
        events_title.get_style_context().add_class("section")
        root.pack_start(events_title, False, False, 0)

        scroller = Gtk.ScrolledWindow()
        scroller.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scroller.set_vexpand(True)
        self.events_view = Gtk.TextView()
        self.events_view.set_editable(False)
        self.events_view.set_cursor_visible(False)
        self.events_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.events_view.set_left_margin(12)
        self.events_view.set_right_margin(12)
        self.events_view.set_top_margin(10)
        self.events_view.set_bottom_margin(10)
        scroller.add(self.events_view)
        root.pack_start(scroller, True, True, 0)

        footer = Gtk.Label(label="Modo de solo lectura · Las recomendaciones no se ejecutan · Sin telemetría")
        footer.set_xalign(0)
        footer.get_style_context().add_class("muted")
        root.pack_start(footer, False, False, 0)

    def _start_monitor(self):
        if not MONITOR_PATH.is_file():
            self.connection.set_text("MONITOR NO DISPONIBLE")
            return
        try:
            self.monitor_process = subprocess.Popen(
                [sys.executable, str(MONITOR_PATH), "--watch", "--interval", "5", "--heartbeat", "60"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL, start_new_session=True,
            )
        except OSError:
            self.connection.set_text("MONITOR NO INICIADO")

    def refresh(self):
        try:
            sample = self.observer.observe()
            recommendation = self.observer.recommend(sample)
            cpu = sample.get("cpu") or {}
            memory = sample.get("memory") or {}
            thermal = sample.get("thermal") or {}
            power = sample.get("power") or {}
            self.cards["cpu"].update(
                fmt(cpu.get("load_per_cpu")),
                f"Carga 1 min: {fmt(cpu.get('load_1m'))} · Núcleos: {fmt(cpu.get('logical_cpus'))}",
            )
            self.cards["memory"].update(
                fmt(memory.get("used_percent"), "%"),
                f"Usada: {human_bytes(memory.get('total_bytes') - memory.get('available_bytes')) if isinstance(memory.get('total_bytes'), (int, float)) and isinstance(memory.get('available_bytes'), (int, float)) else 'No disponible'} · Total: {human_bytes(memory.get('total_bytes'))}",
            )
            self.cards["thermal"].update(
                fmt(thermal.get("max_c"), " °C"),
                f"Sensores disponibles: {len(thermal.get('temperatures_c') or [])}",
            )
            self.cards["power"].update(
                fmt(power.get("battery_percent"), "%") if power.get("battery_present") else "Sin batería detectada",
                f"Estado: {power.get('battery_status', 'unknown')}",
            )
            self.mode.set_text(
                f"Perfil recomendado: {str(recommendation.get('mode', 'unknown')).upper()} · "
                f"{', '.join(recommendation.get('signals') or ['sin alertas detectadas'])}"
            )
            self.last_sample_time = sample.get("observed_at_unix")
            monitor_alive = self.monitor_process is not None and self.monitor_process.poll() is None
            age = max(0, int(datetime.now().timestamp()) - int(self.last_sample_time)) if isinstance(self.last_sample_time, (int, float)) else None
            freshness = "DATOS RECIENTES" if age is not None and age <= 15 else "DATOS DESACTUALIZADOS"
            monitor_state = "MONITOR ACTIVO" if monitor_alive else "MONITOR DETENIDO"
            self.connection.set_text(f"{monitor_state} · {freshness}")
        except Exception as exc:
            monitor_alive = self.monitor_process is not None and self.monitor_process.poll() is None
            monitor_state = "MONITOR ACTIVO" if monitor_alive else "MONITOR DETENIDO"
            self.connection.set_text(f"{monitor_state} · OBSERVADOR CON ERROR: {type(exc).__name__}")

        try:
            process_data = self.processes.inventory(limit=2000)
            process_lines = [
                f"Procesos detectados: {process_data.get('process_count', 0)} · Límite de lectura: {process_data.get('scan_limit', 2000)}",
                "PID     ESTADO   RAM       PROCESO",
            ]
            for item in process_data.get("top_memory", []):
                rss = human_bytes(item.get("rss_bytes"))
                process_lines.append(f"{item.get('pid', '?'):<7} {item.get('state', '?'):<8} {rss:<9} {item.get('name', 'desconocido')}")
            if not process_data.get("top_memory"):
                process_lines.append("No hay datos de memoria de procesos disponibles.")
            if process_data.get("scan_truncated"):
                process_lines.append("Inventario limitado: se alcanzó el máximo de procesos por lectura.")
            self.process_view.get_buffer().set_text("\n".join(process_lines))
        except Exception as exc:
            self.process_view.get_buffer().set_text(f"Inventario de procesos no disponible: {type(exc).__name__}")

        try:
            service_data = self.services.inventory()
            service_lines = []
            if service_data.get("status") == "observed":
                service_lines.append(
                    f"Servicios observados: {service_data.get('service_count', 0)} · "
                    f"Fallidos: {service_data.get('failed_count', 0)}"
                )
                for item in service_data.get("services", [])[:12]:
                    service_lines.append(
                        f"{item.get('unit', '?')} · {item.get('active', '?')}/{item.get('sub', '?')} · "
                        f"{item.get('description', '')}"
                    )
                if service_data.get("scan_truncated"):
                    service_lines.append("Inventario limitado al máximo configurado.")
            else:
                service_lines.append(
                    f"Servicios: {str(service_data.get('status', 'unknown')).upper()} · "
                    f"{service_data.get('reason', 'motivo no disponible')}"
                )
            self.service_view.get_buffer().set_text("\n".join(service_lines))
        except Exception as exc:
            self.service_view.get_buffer().set_text(
                f"Inventario de servicios no disponible: {type(exc).__name__}"
            )

        try:
            events = self.journal.read_recent(limit=40)
            lines = []
            for event in reversed(events):
                timestamp = event.get("timestamp_utc", "hora desconocida")
                source = event.get("source", "sistema")
                severity = str(event.get("severity", "info")).upper()
                summary = event.get("summary", "Evento sin descripción")
                lines.append(f"{timestamp}  [{severity}]  {source}\n{summary}\n")
            if not lines:
                lines = ["Todavía no hay eventos registrados. El monitor está iniciando su primera observación."]
            self.events_view.get_buffer().set_text("\n".join(lines))
        except Exception:
            self.events_view.get_buffer().set_text("No fue posible leer el diario local de eventos.")

        return True

    def on_destroy(self, *_args):
        if self.monitor_process and self.monitor_process.poll() is None:
            self.monitor_process.terminate()
            try:
                self.monitor_process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.monitor_process.kill()
        Gtk.main_quit()


def main():
    missing = [path.name for path in (OBSERVER_PATH, JOURNAL_PATH, PROCESS_PATH, SERVICE_PATH, JOB_PATH) if not path.is_file()]
    if missing:
        print("Faltan componentes: " + ", ".join(missing), file=sys.stderr)
        return 2
    window = CommandCenter()
    window.show_all()
    Gtk.main()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
