#!/usr/bin/env python3
"""Read-only local health report for ALPHA OS and ALPHA ASSISTANT."""
from __future__ import annotations
import os
import platform
import shutil
import subprocess
from datetime import datetime, timezone

def command(args: list[str], timeout: int = 5) -> str:
    if not shutil.which(args[0]):
        return f"No instalado: {args[0]}"
    try:
        p = subprocess.run(args, text=True, stdout=subprocess.PIPE,
                           stderr=subprocess.STDOUT, timeout=timeout, check=False)
        output = p.stdout.strip()
        return output[:12000] if output else f"Sin salida (código {p.returncode})"
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"No disponible: {exc}"

def section(title: str, body: str) -> None:
    print(f"\n=== {title} ===\n{body}")

def main() -> int:
    print("ALPHA OS — DIAGNÓSTICO LOCAL DE SOLO LECTURA")
    print("Generado UTC:", datetime.now(timezone.utc).isoformat())
    section("SISTEMA", f"{platform.platform()}\nKernel: {platform.release()}\nArquitectura: {platform.machine()}\nUsuario: {os.getuid()}\nSesión: DISPLAY={os.getenv('DISPLAY', 'no definido')} WAYLAND_DISPLAY={os.getenv('WAYLAND_DISPLAY', 'no definido')}")
    section("TIEMPO ACTIVO", command(["uptime", "-p"]))
    section("MEMORIA", command(["free", "-h"]))
    section("ALMACENAMIENTO", command(["df", "-hT"]))
    section("DISCOS Y PARTICIONES", command(["lsblk", "-o", "NAME,TYPE,SIZE,FSTYPE,MOUNTPOINTS"]))
    section("CPU", command(["sh", "-c", "grep -m1 'model name' /proc/cpuinfo; nproc"]))
    section("PCI / GPU / RED", command(["sh", "-c", "lspci 2>/dev/null | grep -Ei 'vga|3d|display|network|ethernet' || true"]))
    section("INTERFACES DE RED", command(["ip", "-brief", "address"]))
    section("RUTAS", command(["ip", "route"]))
    section("SERVICIOS SYSTEMD FALLIDOS", command(["systemctl", "--failed", "--no-pager", "--plain"]))
    section("SERVICIOS GRÁFICOS", command(["sh", "-c", "for s in lightdm NetworkManager; do systemctl is-active \"$s\" 2>&1; done"]))
    section("PROCESOS DEL ESCRITORIO", command(["sh", "-c", "pgrep -a -u \"$(id -u)\" 'openbox|pcmanfm|tint2|alpha-assistant|alpha-desktop-guardian' || true"]))
    section("ESTADO X11", command(["sh", "-c", "if [ -n \"$DISPLAY\" ]; then xset -display \"$DISPLAY\" q 2>&1 | head -35; else echo 'DISPLAY no definido'; fi"]))
    section("ERRORES DEL ARRANQUE", command(["journalctl", "-b", "-p", "err", "--no-pager", "-n", "60"], timeout=8))
    section("REGISTROS DE COMPONENTES ALPHA", command(["sh", "-c", "for f in /tmp/alpha-assistant.log /tmp/alpha-desktop-guardian.log /tmp/alpha-pcmanfm-desktop.log /tmp/alpha-tint2.log; do if [ -r \"$f\" ]; then echo \"--- $f\"; tail -40 \"$f\"; fi; done"]))
    print("\nFIN DEL INFORME. No se ejecutaron reparaciones ni se modificó configuración.")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
