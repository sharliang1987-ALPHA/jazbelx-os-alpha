#!/usr/bin/env python3
"""Read-only graphical hardware preflight for ALPHA OS."""
from __future__ import annotations

import json
import hashlib
import subprocess
import tempfile
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from datetime import datetime, timezone
from pathlib import Path

INVENTORY = Path("/usr/local/lib/alpha-os/alpha-hardware-inventory.py")
PLANNER = Path("/usr/local/lib/alpha-os/alpha-compatibility-planner.py")
CONTRACT = Path("/usr/local/lib/alpha-os/alpha-profile-contract.py")
TARGET_INVENTORY = Path("/usr/local/lib/alpha-os/alpha-target-inventory.py")
OS_INSPECTOR = Path("/usr/local/lib/alpha-os/alpha-os-inspector.py")
ORCHESTRATOR = Path("/usr/local/lib/alpha-os/alpha-installation-orchestrator.py")
PARTITION_READER = Path("/usr/local/lib/alpha-os/alpha-partition-table-reader.py")
BG = "#080d1c"
PANEL = "#111a2e"
FG = "#e8f0ff"
MUTED = "#9aabc7"
ACCENT = "#45c7f5"


class PreflightApp:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        root.title("ALPHA OS · Evaluación del dispositivo")
        root.geometry("1000x760")
        root.minsize(820, 620)
        root.configure(bg=BG)
        self.last_report: dict | None = None
        self.inspection_results: dict[str, dict] = {}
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
        outer = ttk.Frame(self.root, padding=12)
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
        actions = ttk.Frame(top, style="Panel.TFrame")
        actions.pack(anchor="w")
        self.scan_button = ttk.Button(actions, text="Volver a analizar", style="Accent.TButton", command=self.scan)
        self.scan_button.pack(side="left", padx=(0, 8))
        self.export_button = ttk.Button(actions, text="Exportar plan de adaptación…", style="Accent.TButton",
                                        command=self.export_plan, state="disabled")
        self.export_button.pack(side="left")
        self.inspect_button = ttk.Button(actions, text="Inspeccionar sistema existente…", style="Accent.TButton", command=self.inspect_existing_os, state="disabled")
        self.inspect_button.pack(side="left", padx=(8, 0))
        self.protection_button = ttk.Button(actions, text="Revisar protección de instalación", style="Accent.TButton", command=self.review_installation_protection, state="disabled")
        self.protection_button.pack(side="left", padx=(8, 0))
        self.partition_button = ttk.Button(actions, text="Leer tabla de particiones (solo lectura)", style="Accent.TButton", command=self.read_partition_table, state="disabled")
        self.partition_button.pack(side="left", padx=(8, 0))
        self.export_status = ttk.Label(top, text="El plan todavía no se ha exportado.", style="Muted.TLabel")
        self.export_status.pack(anchor="w", pady=(7, 0))

        ttk.Label(outer, text="Estado de los componentes", style="Section.TLabel").pack(anchor="w", pady=(18, 8))
        columns = ("component", "status", "details")
        self.table = ttk.Treeview(outer, columns=columns, show="headings", height=7)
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
        self.policy = tk.Text(left, height=6, wrap="word", bg=PANEL, fg=FG, insertbackground=FG,
                              relief="flat", font=("DejaVu Sans", 9), padx=4, pady=6)
        self.policy.pack(fill="both", expand=True, pady=(6, 0))
        ttk.Label(right, text="Advertencias y verificaciones", style="Section.TLabel").pack(anchor="w")
        self.warnings = tk.Text(right, height=6, wrap="word", bg=PANEL, fg=FG, insertbackground=FG,
                                relief="flat", font=("DejaVu Sans", 9), padx=4, pady=6)
        self.warnings.pack(fill="both", expand=True, pady=(6, 0))
        ttk.Label(outer, text="Unidades detectadas · inspección de solo lectura",
                  style="Section.TLabel").pack(anchor="w", pady=(18, 8))
        disk_panel = ttk.Frame(outer, style="Panel.TFrame", padding=10)
        disk_panel.pack(fill="x")
        self.live_status = ttk.Label(disk_panel, text="Identificando medio de arranque…", style="Muted.TLabel")
        self.live_status.pack(anchor="w", pady=(0, 6))
        disk_columns = ("disk", "model", "capacity", "transport", "identity", "partitions", "status")
        self.disk_table = ttk.Treeview(disk_panel, columns=disk_columns, show="headings", height=3)
        for key, label, width in (
            ("disk", "UNIDAD", 100), ("model", "MODELO", 230),
            ("capacity", "CAPACIDAD", 110), ("transport", "CONEXIÓN", 100),
            ("identity", "IDENTIDAD PERSISTENTE", 180), ("partitions", "PARTICIONES", 150),
            ("status", "ELEGIBILIDAD PRELIMINAR", 300)
        ):
            self.disk_table.heading(key, text=label)
            self.disk_table.column(key, width=width, stretch=(key in {"model", "status"}))
        disk_table_frame = ttk.Frame(disk_panel, style="Panel.TFrame")
        disk_table_frame.pack(fill="both", expand=True)
        disk_xscroll = ttk.Scrollbar(disk_table_frame, orient="horizontal", command=self.disk_table.xview)
        disk_yscroll = ttk.Scrollbar(disk_table_frame, orient="vertical", command=self.disk_table.yview)
        self.disk_table.configure(xscrollcommand=disk_xscroll.set, yscrollcommand=disk_yscroll.set)
        self.disk_table.grid(row=0, column=0, sticky="nsew")
        disk_yscroll.grid(row=0, column=1, sticky="ns")
        disk_xscroll.grid(row=1, column=0, sticky="ew")
        disk_table_frame.grid_rowconfigure(0, weight=1)
        disk_table_frame.grid_columnconfigure(0, weight=1)
        self.disk_note = ttk.Label(
            disk_panel,
            text="La lista es informativa. No permite seleccionar ni modificar discos; falta validar identidad estable y el backend transaccional.",
            style="Muted.TLabel", wraplength=900
        )
        self.disk_note.pack(anchor="w", pady=(7, 0))
        ttk.Label(disk_panel, text="Protección de sistemas existentes · revisión previa", style="Section.TLabel").pack(anchor="w", pady=(12, 5))
        self.protection_view = tk.Text(disk_panel, height=5, wrap="word", bg=PANEL, fg=FG, insertbackground=FG, relief="flat", font=("DejaVu Sans", 9), padx=4, pady=6)
        self.protection_view.pack(fill="x", expand=False)
        self._set_text(self.protection_view, "Pendiente de revisión. No se autoriza ningún disco.")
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
            target_inventory = self._run_json(["/usr/bin/python3", str(TARGET_INVENTORY)])
            self.last_target_inventory = target_inventory
            self.inspection_results = {}
            self._render_disks(target_inventory)
            self.inspect_button.configure(state="normal")
            self.protection_button.configure(state="normal")
            self.partition_button.configure(state="normal")
            self._set_text(self.protection_view, "Inventario actualizado. Ejecuta la revisión para comprobar sistemas existentes; las particiones no inspeccionadas permanecerán como desconocidas.")
            self.last_report = report
            self.export_button.configure(state="normal")
            self.export_status.configure(text="Plan disponible para revisión y exportación manual.")
            self._render(report)
        except Exception as exc:
            self.last_report = None
            self.last_target_inventory = None
            self.inspect_button.configure(state="disabled")
            self.protection_button.configure(state="disabled")
            if hasattr(self, "partition_button"):
                self.partition_button.configure(state="disabled")
            if hasattr(self, "protection_view"):
                self._set_text(self.protection_view, "Revisión no disponible: el inventario o el análisis de hardware falló. No se autoriza ningún disco.")
            if hasattr(self, "disk_table"):
                for item in self.disk_table.get_children():
                    self.disk_table.delete(item)
                self.live_status.configure(text="No se pudo verificar el medio de arranque.")
            self.export_button.configure(state="disabled")
            self.profile.configure(text="No se pudo completar el análisis")
            self.summary.configure(text=f"Detalle técnico: {exc}")
            self._set_text(self.policy, "No se aplicó ninguna adaptación.")
            self._set_text(self.warnings, "Comprueba que el inventario y el planificador estén instalados. Puedes volver a intentarlo.")
        finally:
            self.scan_button.configure(state="normal")

    def _render_disks(self, inventory: dict) -> None:
        for item in self.disk_table.get_children():
            self.disk_table.delete(item)
        live = inventory.get("live_media", {})
        if live.get("status") == "identified":
            self.live_status.configure(text=f"Medio Live protegido: {live.get('disk')} · {live.get('reason', '')}")
        else:
            self.live_status.configure(text=f"Medio Live no identificado · todas las unidades bloqueadas. {live.get('reason', '')}")
        for disk in inventory.get("disks", []):
            size = disk.get("size_bytes")
            capacity = f"{size / (1024 ** 3):.1f} GiB" if isinstance(size, int) else "Desconocida"
            reasons = disk.get("blocked_reasons") or []
            partitions = disk.get("partitions") or []
            os_findings = []
            for partition in partitions:
                for mount in partition.get("mounts", []):
                    finding = self.inspection_results.get(mount.get("mountpoint", ""))
                    if finding:
                        os_findings.append(f"{partition.get('device_path', '?')}: {finding.get('status', 'sin determinar')}")
            status = "BLOQUEADA: " + "; ".join(reasons) if reasons else "CANDIDATA · NO SELECCIONABLE AÚN"
            if os_findings:
                status += " · SO: " + "; ".join(os_findings)
            aliases = disk.get("stable_ids") or []
            identity = ", ".join(aliases[:2]) if aliases else "SIN ID ESTABLE"
            partition_summary = ", ".join(
                part.get("device_path", "?") + " (" +
                str(round((part.get("size_bytes") or 0) / (1024 ** 3), 1)) + " GiB)" +
                (
                    " · " + "; ".join(
                        mount.get("mountpoint", "?") + " [" + mount.get("filesystem", "FS?") + "; " +
                        mount.get("mount_role", "función desconocida") + "]" +
                        (" RO" if mount.get("read_only") else "")
                        for mount in part.get("mounts", [])
                    ) if part.get("mounts") else ""
                )
                for part in partitions
            ) or "Sin particiones detectadas"
            self.disk_table.insert("", "end", values=(
                disk.get("device_path", "N/D"), disk.get("model") or disk.get("vendor") or "Modelo no disponible",
                capacity, disk.get("transport_hint") or "No identificado", identity, partition_summary, status,
            ))


    def read_partition_table(self) -> None:
        try:
            inventory = self._run_json(["/usr/bin/python3", str(TARGET_INVENTORY)])
        except Exception as exc:
            messagebox.showerror("Inventario no disponible", str(exc), parent=self.root)
            return
        candidates = []
        for disk in inventory.get("disks", []):
            aliases = disk.get("stable_ids") or []
            identity = sorted({item.strip() for item in aliases if isinstance(item, str) and item.strip()})
            if (disk.get("selectable") is True and disk.get("mounted") is False and
                    disk.get("swap_active") is False and disk.get("read_only") is False and
                    isinstance(disk.get("size_bytes"), int) and identity):
                candidates.append((disk, identity[0]))
        if not candidates:
            messagebox.showinfo("Sin unidades verificables", "No hay unidades desmontadas y con identidad persistente que cumplan los controles del inventario.", parent=self.root)
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Lectura de tabla · solo lectura")
        dialog.configure(bg=BG)
        dialog.transient(self.root)
        dialog.grab_set()
        ttk.Label(dialog, text="Selecciona manualmente una unidad:", style="Muted.TLabel").pack(anchor="w", padx=14, pady=(14, 8))
        listing = tk.Listbox(dialog, width=96, height=min(8, len(candidates)), bg=PANEL, fg=FG, selectbackground="#245a78", relief="flat", font=("DejaVu Sans", 9))
        listing.pack(fill="both", expand=True, padx=14, pady=4)
        for disk, identity in candidates:
            listing.insert("end", f"{disk.get('device_path')} · {disk.get('model') or 'Modelo N/D'} · {disk.get('size_bytes')} bytes · {identity}")
        listing.selection_set(0)
        ttk.Label(dialog, text="Escribe exactamente la identidad persistente:", style="Muted.TLabel").pack(anchor="w", padx=14, pady=(8, 4))
        identity_entry = ttk.Entry(dialog, width=90)
        identity_entry.pack(fill="x", padx=14, pady=4)
        def execute_read() -> None:
            selected = listing.curselection()
            if not selected:
                messagebox.showwarning("ALPHA OS", "Selecciona una unidad.", parent=dialog)
                return
            disk, identity = candidates[selected[0]]
            if identity_entry.get().strip() != identity:
                messagebox.showerror("Identidad no coincide", "La identidad escrita debe coincidir exactamente.", parent=dialog)
                return
            device = disk["device_path"]
            if not messagebox.askyesno("Confirmación explícita", f"Se ejecutará sfdisk --json {device}. La unidad se abrirá solo para lectura. No habrá particionado, formato ni escritura. ¿Confirmas?", parent=dialog):
                return
            payload = {"identity": identity, "serial": disk.get("serial"), "size_bytes": disk.get("size_bytes"), "model": disk.get("model"), "vendor": disk.get("vendor")}
            fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()
            self.partition_button.configure(state="disabled")
            dialog.destroy()
            self._set_text(self.protection_view, f"Leyendo tabla de {device} en modo de solo lectura…")
            self.root.update_idletasks()
            try:
                with tempfile.TemporaryDirectory(prefix="alpha-partition-read-") as temp_dir:
                    inventory_file = Path(temp_dir) / "inventory.json"
                    inventory_file.write_text(json.dumps(inventory), encoding="utf-8")
                    completed = subprocess.run(["/usr/bin/python3", str(PARTITION_READER), "--device", device, "--confirm-device", device, "--identity-fingerprint", fingerprint, "--disk-size-bytes", str(disk["size_bytes"]), "--inventory-json", str(inventory_file)], check=True, capture_output=True, text=True, timeout=25)
                result = json.loads(completed.stdout)
                output = [f"Tabla verificada: {result.get('table_type', 'desconocida').upper()}", f"Unidad: {device} · {result.get('disk_size_bytes')} bytes · sector {result.get('sector_size')} bytes", "PARTICIONES:"]
                for part in result.get("partitions", []):
                    output.append(f"• {part.get('device_path')} · {part.get('role')} · inicio {part.get('start_bytes')} bytes · tamaño {part.get('size_bytes')} bytes · SO no determinado")
                output.append("REGIONES LIBRES VERIFICADAS:")
                for extent in result.get("verified_free_extents", []):
                    output.append(f"• inicio {extent.get('start_bytes')} bytes · longitud {extent.get('length_bytes')} bytes")
                output.extend(["", "SEGURIDAD: solo lectura; sin escrituras, particionado ni formato.", "La ausencia de marcadores no demuestra que la unidad esté vacía.", "Este resultado no autoriza instalación ni diseño de particiones."])
                self._set_text(self.protection_view, "\n".join(output))
            except subprocess.CalledProcessError as exc:
                self._set_text(self.protection_view, "Lectura rechazada o no completada. Ningún cambio realizado.\n" + (exc.stderr.strip() or exc.stdout.strip() or str(exc)))
            except Exception as exc:
                self._set_text(self.protection_view, "No se pudo validar la tabla. Ningún cambio realizado.\n" + str(exc))
            finally:
                self.partition_button.configure(state="normal")
        ttk.Button(dialog, text="Confirmar identidad y leer", style="Accent.TButton", command=execute_read).pack(anchor="e", padx=14, pady=14)

    def inspect_existing_os(self) -> None:
        inventory = getattr(self, "last_target_inventory", None)
        if not inventory:
            messagebox.showwarning("ALPHA OS", "Primero completa el inventario de unidades.", parent=self.root)
            return
        choices: list[tuple[str, str, str]] = []
        for disk in inventory.get("disks", []):
            for partition in disk.get("partitions", []):
                for mount in partition.get("mounts", []):
                    mountpoint = mount.get("mountpoint")
                    role = mount.get("mount_role", "")
                    if (isinstance(mountpoint, str) and mountpoint.startswith("/") and
                            mountpoint not in {"/", "/boot", "/boot/efi", "/efi"} and
                            mount.get("read_only") is True and role == "manually-mounted-volume"):
                        choices.append((mountpoint, partition.get("device_path", "Unidad desconocida"),
                                        mount.get("filesystem", "FS desconocido")))
        unique = {item[0]: item for item in choices}
        if not unique:
            messagebox.showinfo(
                "Inspección no disponible",
                "No hay particiones de destino ya montadas y verificadas como solo lectura. "
                "ALPHA no montará ni cambiará ninguna unidad.", parent=self.root)
            return
        dialog = tk.Toplevel(self.root)
        dialog.title("Seleccionar volumen de solo lectura")
        dialog.configure(bg=BG)
        dialog.transient(self.root)
        dialog.grab_set()
        ttk.Label(dialog, text="Selecciona un volumen ya montado en solo lectura:",
                  style="Muted.TLabel", wraplength=560).pack(anchor="w", padx=14, pady=(14, 8))
        listing = tk.Listbox(dialog, width=78, height=min(8, len(unique)), bg=PANEL, fg=FG,
                             selectbackground="#245a78", relief="flat", font=("DejaVu Sans", 9))
        listing.pack(fill="both", expand=True, padx=14, pady=4)
        rows = list(unique.values())
        for mountpoint, device, filesystem in rows:
            listing.insert("end", f"{mountpoint}  ·  {device}  ·  {filesystem}  ·  SOLO LECTURA")
        listing.selection_set(0)
        listing.activate(0)

        def run_inspection() -> None:
            selected = listing.curselection()
            if not selected:
                messagebox.showwarning("ALPHA OS", "Selecciona un volumen.", parent=dialog)
                return
            mountpoint, device, filesystem = rows[selected[0]]
            approved = messagebox.askyesno(
                "Confirmar inspección de solo lectura",
                f"ALPHA leerá únicamente /etc/os-release en:\n{mountpoint}\n\n"
                f"Unidad: {device}\nSistema de archivos: {filesystem}\n\n"
                "No se montará, modificará ni ejecutará ningún archivo. ¿Autorizas esta lectura?",
                parent=dialog)
            if not approved:
                return
            try:
                result = self._run_json([
                    "/usr/bin/python3", str(OS_INSPECTOR), "--mountpoint", mountpoint,
                    "--confirm-read-only-inspection"])
            except subprocess.CalledProcessError as exc:
                detail = exc.stderr.strip() or exc.stdout.strip() or str(exc)
                messagebox.showerror("Inspección no completada", detail, parent=dialog)
                return
            except Exception as exc:
                messagebox.showerror("Inspección no completada", str(exc), parent=dialog)
                return
            dialog.destroy()
            status = result.get("status", "not-determined")
            self.inspection_results[mountpoint] = result
            self._render_disks(inventory)
            if status == "identified-linux":
                summary = (f"Sistema: {result.get('distribution_name', 'Linux')}\n"
                           f"ID: {result.get('distribution_id', 'unknown')}\n"
                           f"Versión: {result.get('version_id') or 'No determinada'}\n"
                           f"Confianza: {result.get('confidence', 'none')}\n"
                           "La identidad se basa en /etc/os-release; no se ha modificado el volumen.")
            elif status == "identified-windows":
                summary = ("Sistema: Microsoft Windows\n"
                           "Versión: No determinada (no se leyó el registro)\n"
                           f"Confianza: {result.get('confidence', 'none')}\n"
                           "Identificado por dos archivos de sistema; no se leyó su contenido.")
            elif status == "possible-windows-incomplete-evidence":
                summary = ("Posible instalación Windows, pero sin evidencia suficiente.\n"
                           "ALPHA no la clasifica como Windows ni asume compatibilidad.\n"
                           + result.get("reason", "Verificación adicional requerida."))
            else:
                summary = (f"Estado: {status}\n"
                           f"Motivo: {result.get('reason', 'No hay evidencia suficiente.')}\n"
                           "ALPHA conserva el sistema operativo como no determinado.")
            messagebox.showinfo("Resultado de inspección ALPHA", summary, parent=self.root)

        actions = ttk.Frame(dialog)
        actions.pack(fill="x", padx=14, pady=(8, 14))
        ttk.Button(actions, text="Inspeccionar", style="Accent.TButton", command=run_inspection).pack(side="left")
        ttk.Button(actions, text="Cancelar", command=dialog.destroy).pack(side="right")


    def review_installation_protection(self) -> None:
        if not self.last_report or not getattr(self, "last_target_inventory", None):
            messagebox.showwarning("ALPHA OS", "Completa primero el análisis de hardware y el inventario de unidades.", parent=self.root)
            return
        document = {
            "document_schema_version": 1,
            "product": "ALPHA OS",
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "source": "installer-hardware-preflight",
            "approval_status": "not-approved-for-application",
            "note": "Revisión previa en modo dry-run; no autoriza ni modifica discos.",
            "plan": self.last_report,
        }
        self.protection_button.configure(state="disabled")
        self._set_text(self.protection_view, "Evaluando protección de sistemas existentes…")
        self.root.update_idletasks()
        try:
            with tempfile.TemporaryDirectory(prefix="alpha-protection-") as temp_dir:
                inventory_file = Path(temp_dir) / "target-inventory.json"
                inspections_file = Path(temp_dir) / "inspections.json"
                inventory_file.write_text(json.dumps(self.last_target_inventory), encoding="utf-8")
                inspections_file.write_text(json.dumps(self.inspection_results), encoding="utf-8")
                completed = subprocess.run(
                    ["/usr/bin/python3", str(ORCHESTRATOR),
                     "--target-inventory", str(inventory_file),
                     "--inspections", str(inspections_file)],
                    input=json.dumps(document), check=True, capture_output=True,
                    text=True, timeout=30
                )
            transaction = json.loads(completed.stdout)
            protection = transaction.get("existing_os_protection")
            lines = [
                "Resultado: " + str(transaction.get("readiness", "no determinado")),
                "Modo: " + str(transaction.get("plan_mode", "no determinado")),
            ]
            if protection:
                for disk in protection.get("disks", []):
                    lines.append(
                        str(disk.get("disk", "Unidad desconocida")) + " — " +
                        str(disk.get("state", "estado desconocido"))
                    )
                    lines.extend("  • " + str(item) for item in disk.get("unknowns", []))
                    for finding in disk.get("findings", []):
                        lines.append(
                            "  • " + str(finding.get("mountpoint", "volumen")) + ": " +
                            str(finding.get("status", "sin determinar"))
                        )
            else:
                lines.append("Protección no evaluada: " + str(transaction.get("existing_os_protection_error", "error desconocido")))
            selection_review = transaction.get("target_selection_review") or {}
            lines.append("Candidatas de destino (solo evaluación):")
            for candidate in selection_review.get("candidates", []):
                lines.append(
                    "  " + str(candidate.get("device_path", "Unidad desconocida")) + " — " +
                    str(candidate.get("status", "sin evaluar"))
                )
                lines.extend("    • " + str(reason) for reason in candidate.get("reasons", []))
            lines.extend("BLOQUEO: " + str(item) for item in transaction.get("blockers", []))
            lines.append("SEGURIDAD: ningún disco seleccionado; sin acceso a dispositivos ni escrituras.")
            self._set_text(self.protection_view, "\n".join(lines))
        except Exception as exc:
            self._set_text(self.protection_view, "No se completó la revisión. Ningún disco queda autorizado.\n" + str(exc))
        finally:
            self.protection_button.configure(state="normal")

    def export_plan(self) -> None:
        if not self.last_report:
            messagebox.showwarning("ALPHA OS", "Primero debes completar el análisis del dispositivo.", parent=self.root)
            return
        destination = filedialog.asksaveasfilename(
            parent=self.root,
            title="Guardar plan de adaptación de ALPHA OS",
            initialfile="alpha-installation-plan.json",
            defaultextension=".json",
            filetypes=[("Plan ALPHA OS (JSON)", "*.json"), ("Todos los archivos", "*.*")],
        )
        if not destination:
            return
        document = {
            "document_schema_version": 1,
            "product": "ALPHA OS",
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "source": "installer-hardware-preflight",
            "approval_status": "not-approved-for-application",
            "note": "Exportación manual del diagnóstico. No instala ni aplica políticas.",
            "plan": self.last_report,
        }
        try:
            checked = subprocess.run(
                ["/usr/bin/python3", str(CONTRACT)],
                input=json.dumps(document), check=True, capture_output=True, text=True, timeout=15
            )
            validation = json.loads(checked.stdout)
            if validation.get("valid") is not True or not isinstance(validation.get("profile"), dict):
                raise ValueError("El validador no aprobó la estructura del perfil.")
            Path(destination).write_text(
                json.dumps(validation["profile"], indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8"
            )
        except (OSError, subprocess.SubprocessError, json.JSONDecodeError, ValueError) as exc:
            messagebox.showerror("No se pudo validar o guardar", str(exc), parent=self.root)
            return
        self.export_status.configure(text=f"Plan exportado: {Path(destination).name} · pendiente de aprobación.")
        messagebox.showinfo("ALPHA OS", "El plan se guardó. Todavía no se ha aplicado ninguna adaptación.", parent=self.root)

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
