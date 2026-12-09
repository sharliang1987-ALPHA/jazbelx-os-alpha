#!/usr/bin/env python3
"""Preflight de configuración heredada y overlay Alpha; no modifica el ZIP."""
from pathlib import Path
import re
import sys
import zipfile

ARCHIVE = Path(sys.argv[1] if len(sys.argv) > 1 else "jazbelx-os-alpha-0.1.zip")
OVERLAY = Path(sys.argv[2] if len(sys.argv) > 2 else "alpha-layer")
TEST = Path(sys.argv[3] if len(sys.argv) > 3 else "ci/test-iso-qemu.sh")

def fail(message):
    print(f"[FAIL] {message}", file=sys.stderr)
    raise SystemExit(1)

def read_zip(zf, suffix):
    matches = [n for n in zf.namelist() if n.endswith(suffix)]
    if len(matches) != 1:
        fail(f"Se esperaba un archivo {suffix!r} único en el ZIP; encontrados: {matches}")
    try:
        return zf.read(matches[0]).decode("utf-8")
    except (KeyError, UnicodeDecodeError) as exc:
        fail(f"No se pudo leer {suffix}: {exc}")

def active_lines(text):
    """Quita comentarios completos y finales sin alterar valores."""
    result = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith(("#", ";")):
            continue
        result.append(line.split("#", 1)[0].strip())
    return "\\n".join(line for line in result if line)

def require(pattern, text, message):
    if not re.search(pattern, text, re.MULTILINE):
        fail(message)
    print(f"[PASS] {message}")

if not ARCHIVE.is_file() or ARCHIVE.stat().st_size == 0:
    fail(f"ZIP original ausente o vacío: {ARCHIVE}")
if not TEST.is_file():
    fail(f"No existe la prueba QEMU: {TEST}")
if not OVERLAY.is_dir():
    fail(f"No existe el overlay: {OVERLAY}")

try:
    with zipfile.ZipFile(ARCHIVE) as zf:
        bad = zf.testzip()
        if bad:
            fail(f"CRC inválido dentro del ZIP: {bad}")
        lightdm = read_zip(zf, "build/config/includes.chroot/etc/lightdm/lightdm.conf")
        base = read_zip(zf, "build/config/package-lists/base.list.chroot")
        desktop = read_zip(zf, "build/config/package-lists/desktop.list.chroot")
        auto_config = read_zip(zf, "build/auto/config")
        openbox_auto = read_zip(zf, "desktop/sources/openbox/autostart")
except zipfile.BadZipFile as exc:
    fail(f"ZIP inválido: {exc}")

core_path = OVERLAY / "config/package-lists/alpha-core.list.chroot"
greeter_path = OVERLAY / "config/includes.chroot/etc/lightdm/lightdm-gtk-greeter.conf"
if not core_path.is_file() or not greeter_path.is_file():
    fail("Falta la lista de paquetes Alpha o la configuración GTK Greeter")
core = core_path.read_text(encoding="utf-8")
greeter = greeter_path.read_text(encoding="utf-8")
qemu_test = TEST.read_text(encoding="utf-8")

require(r"(?m)^\s*greeter-session\s*=\s*lightdm-gtk-greeter\s*$",
        lightdm, "LightDM heredado selecciona lightdm-gtk-greeter")
require(r"(?m)^\s*user-session\s*=\s*openbox\s*$",
        lightdm, "LightDM heredado selecciona la sesión Openbox")
if re.search(r"(?m)^\s*autologin-user\s*=", lightdm):
    fail("LightDM tiene autologin-user activo; contradice la prueba de login manual")
print("[PASS] No se detectó autologin-user en la configuración heredada")

for package, text, label in (
    ("lightdm", base + "\n" + desktop, "fuente"),
    ("lightdm-gtk-greeter", core, "overlay"),
    ("openbox", core + "\n" + base + "\n" + desktop, "fuente/overlay"),
):
    if not re.search(rf"(?m)^\s*{re.escape(package)}\s*$", text):
        fail(f"Paquete requerido {package} no declarado en {label}")
    print(f"[PASS] Paquete {package} declarado")

require(r"(?m)^\s*user-session\s*=\s*openbox\s*$",
        lightdm, "Configuración de sesión coherente")
require(r"(?m)^\s*greeter-session\s*=\s*lightdm-gtk-greeter\s*$",
        lightdm, "Configuración de greeter coherente")
if "lightdm-gtk-greeter" not in core.split():
    fail("El overlay no instala explícitamente lightdm-gtk-greeter")
if "openbox" not in core.split():
    fail("El overlay no instala explícitamente Openbox")
if not re.search(r"(?i)openbox", openbox_auto):
    fail("El autostart heredado no contiene referencias a Openbox")
if not re.search(r"(?i)user/live", qemu_test):
    fail("La prueba QEMU ya no declara explícitamente las credenciales esperadas user/live")
print("[PASS] La prueba QEMU declara el acceso esperado user/live")
if not re.search(r"(?i)live-config", base + "\n" + desktop):
    fail("Las listas heredadas no declaran live-config; no se puede respaldar el usuario Live esperado")
print("[PASS] La fuente declara live-config; el usuario y contraseña efectivos se confirmarán en QEMU")
if not re.search(r"--initsystem\s+systemd", auto_config):
    fail("La configuración heredada no selecciona systemd")
print("[PASS] La fuente configura systemd")

print("[PASS] Preflight estático completado. No se ha modificado el ZIP ni se ha iniciado el build.")
