#!/usr/bin/env python3
"""Read-only local health report for ALPHA OS and ALPHA ASSISTANT."""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
from datetime import datetime, timezone


def command(args: list[str], timeout: int = 5, limit: int = 12000) -> str:
    """Run a fixed diagnostic command without a shell and bound its output."""
    if not shutil.which(args[0]):
        return f"No instalado: {args[0]}"
    try:
        p = subprocess.run(
            args, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, timeout=timeout, check=False,
        )
        output = p.stdout.strip()
        if not output:
            return f"Sin salida (código {p.returncode})"
        suffix = "\n[Salida truncada por límite del diagnóstico]" if len(output) > limit else ""
        return output[:limit] + suffix
    except (OSError, subprocess.TimeoutExpired) as exc:
        return f"No disponible: {exc}"


def section(title: str, body: str) -> None:
    print(f"\n=== {title} ===\n{body}")


def main() -> int:
    print("ALPHA OS — DIAGNÓSTICO LOCAL DE SOLO LECTURA")
    print("Generado UTC:", datetime.now(timezone.utc).isoformat())
    section(
        "SISTEMA",
        f"{platform.platform()}\nKernel: {platform.release()}\n"
        f"Arquitectura: {platform.machine()}\nUID: {os.getuid()} GID: {os.getgid()}\n"
        f"Sesión: DISPLAY={os.getenv('DISPLAY', 'no definido')} "
        f"WAYLAND_DISPLAY={os.getenv('WAYLAND_DISPLAY', 'no definido')}\n"
        f"XDG_SESSION_ID={os.getenv('XDG_SESSION_ID', 'no definido')} "
        f"XDG_RUNTIME_DIR={os.getenv('XDG_RUNTIME_DIR', 'no definido')}",
    )
    section("TIEMPO ACTIVO", command(["uptime", "-p"]))
    section("MEMORIA", command(["free", "-h"]))
    section("ALMACENAMIENTO", command(["df", "-hT"]))
    section("DISCOS Y PARTICIONES", command(["lsblk", "-o", "NAME,TYPE,SIZE,FSTYPE,MOUNTPOINTS"]))
    section("CPU", command(["sh", "-c", "grep -m1 'model name' /proc/cpuinfo; nproc"]))
    section("PCI / GPU / RED", command(["sh", "-c", "lspci 2>/dev/null | grep -Ei 'vga|3d|display|network|ethernet' || true"]))
    section("INTERFACES DE RED", command(["ip", "-brief", "address"]))
    section("RUTAS", command(["ip", "route"]))

    section("PAQUETES DE PLATAFORMA Y AUDIO", command([
        "dpkg-query", "-W",
        "-f=${binary:Package} ${Version} ${Status}\\n",
        "pipewire", "pipewire-bin", "pipewire-pulse", "wireplumber",
        "pulseaudio-utils", "libspa-0.2-bluetooth",
        "systemd", "libpam-systemd", "dbus", "polkitd",
        "xdg-desktop-portal", "xdg-desktop-portal-gtk",
        "lightdm", "openbox",
    ], timeout=8))
    section("EJECUTABLES DE AUDIO Y SESIÓN", "\n".join(
        f"{name}: {shutil.which(name) or 'no disponible'}"
        for name in ("systemctl", "loginctl", "pw-cli", "pw-dump", "wpctl", "pactl")
    ))
    section("SERVICIOS SYSTEMD FALLIDOS", command(["systemctl", "--failed", "--no-pager", "--plain"]))
    section("SERVICIOS DE SESIÓN Y AUDIO", command([
        "sh", "-c",
        "for s in systemd-logind dbus lightdm pipewire pipewire-pulse wireplumber; "
        "do printf '\\n--- %s ---\\n' \"$s\"; systemctl is-active \"$s\" 2>&1; "
        "systemctl is-enabled \"$s\" 2>&1; done",
    ], timeout=8))
    section("SESIONES LOGIND", command(["loginctl", "list-sessions", "--no-legend"]))
    session_id = os.getenv("XDG_SESSION_ID", "")
    if session_id and session_id.replace("_", "").isalnum():
        section("DETALLE DE SESIÓN ACTUAL", command([
            "loginctl", "show-session", session_id,
            "-p", "Name", "-p", "User", "-p", "Seat", "-p", "Type",
            "-p", "Class", "-p", "State", "-p", "Active", "-p", "Remote",
        ]))

    section("PIPEWIRE — DISPOSITIVOS Y NODOS", command(["pw-dump"], timeout=8, limit=12000))
    section("WIREPLUMBER — ESTADO", command(["wpctl", "status"], timeout=8))
    section("COMPATIBILIDAD PULSE — ESTADO", command(["pactl", "info"], timeout=8))
    section("DISPOSITIVOS ALSA DEL KERNEL", command([
        "sh", "-c",
        "if [ -d /dev/snd ]; then ls -la /dev/snd; else echo '/dev/snd no existe'; fi; "
        "if [ -r /proc/asound/cards ]; then cat /proc/asound/cards; "
        "else echo '/proc/asound/cards no disponible'; fi",
    ]))
    section("DIRECTORIO RUNTIME DE USUARIO", command([
        "sh", "-c",
        "if [ -n \"$XDG_RUNTIME_DIR\" ]; then "
        "stat -c '%A %U:%G %n' \"$XDG_RUNTIME_DIR\"; "
        "else echo 'XDG_RUNTIME_DIR no definido'; fi",
    ]))
    section("SERVICIOS GRÁFICOS", command([
        "sh", "-c",
        "for s in lightdm NetworkManager; do systemctl is-active \"$s\" 2>&1; done",
    ]))
    section("PROCESOS DEL ESCRITORIO", command([
        "sh", "-c",
        "pgrep -a -u \"$(id -u)\" 'openbox|pcmanfm|tint2|alpha-assistant|alpha-desktop-guardian|pipewire|wireplumber' || true",
    ]))
    section("ESTADO X11", command([
        "sh", "-c",
        "if [ -n \"$DISPLAY\" ]; then xset -display \"$DISPLAY\" q 2>&1 | head -35; "
        "else echo 'DISPLAY no definido'; fi",
    ]))
    section("ERRORES DEL ARRANQUE", command(["journalctl", "-b", "-p", "err", "--no-pager", "-n", "60"], timeout=8))
    section("REGISTROS DE COMPONENTES ALPHA", command([
        "sh", "-c",
        "for f in /tmp/alpha-assistant.log /tmp/alpha-desktop-guardian.log "
        "/tmp/alpha-pcmanfm-desktop.log /tmp/alpha-tint2.log; do "
        "if [ -r \"$f\" ]; then echo \"--- $f\"; tail -40 \"$f\"; fi; done",
    ]))
    print("\nFIN DEL INFORME. No se ejecutaron reparaciones ni se modificó configuración.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
