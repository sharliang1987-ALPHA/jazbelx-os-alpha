#!/usr/bin/env python3
"""Preflight de configuración heredada y overlay Alpha; no modifica el ZIP."""
from pathlib import Path
import ast
import re
import subprocess
import sys
import zipfile

ARCHIVE = Path(sys.argv[1] if len(sys.argv) > 1 else "jazbelx-os-alpha-0.1.zip")
OVERLAY = Path(sys.argv[2] if len(sys.argv) > 2 else "alpha-layer")
TEST = Path(sys.argv[3] if len(sys.argv) > 3 else "ci/test-iso-qemu.sh")
EFI_VALIDATOR = Path("ci/validate-efi-pe.py")
WORKFLOW = Path(sys.argv[4] if len(sys.argv) > 4 else ".github/workflows/build-iso.yml")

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
    return "\n".join(line for line in result if line)

def require(pattern, text, message):
    if not re.search(pattern, text, re.MULTILINE):
        fail(message)
    print(f"[PASS] {message}")

for path, label in ((ARCHIVE, "ZIP original"), (TEST, "prueba QEMU"), (EFI_VALIDATOR, "validador PE EFI"),
                    (WORKFLOW, "workflow"), (OVERLAY, "overlay")):
    if not path.exists() or (path.is_file() and path.stat().st_size == 0):
        fail(f"{label} ausente o vacío: {path}")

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
hardware_path = OVERLAY / "config/package-lists/alpha-hardware.list.chroot"
greeter_path = OVERLAY / "config/includes.chroot/etc/lightdm/lightdm-gtk-greeter.conf"
if not core_path.is_file() or not hardware_path.is_file() or not greeter_path.is_file():
    fail("Falta una lista de paquetes Alpha/hardware o la configuración GTK Greeter")
core = core_path.read_text(encoding="utf-8")
hardware = active_lines(hardware_path.read_text(encoding="utf-8")).splitlines()
greeter = greeter_path.read_text(encoding="utf-8")
qemu_test = TEST.read_text(encoding="utf-8")
workflow = WORKFLOW.read_text(encoding="utf-8")
if "validate-efi-pe.py" not in qemu_test:
    fail("La prueba QEMU no utiliza el validador PE EFI independiente")
print("[PASS] QEMU delega la validación PE EFI al validador probado")
smoke_script = OVERLAY / "config/includes.chroot/usr/lib/alpha/guardian/desktop-smoke-test.sh"
autostart_path = OVERLAY / "config/includes.chroot/etc/xdg/openbox/autostart"
menu_path = OVERLAY / "config/includes.chroot/etc/xdg/openbox/menu.xml"
rc_path = OVERLAY / "config/includes.chroot/etc/xdg/openbox/rc.xml"
for required_path, label in ((smoke_script, "prueba gráfica de sesión"), (autostart_path, "autostart gráfico"),
                             (menu_path, "menú Openbox"), (rc_path, "configuración de interacción Openbox")):
    if not required_path.is_file() or required_path.stat().st_size == 0:
        fail(f"Falta {label}: {required_path}")
smoke_text = smoke_script.read_text(encoding="utf-8")
autostart_text = autostart_path.read_text(encoding="utf-8")
menu_text = menu_path.read_text(encoding="utf-8")
rc_text = rc_path.read_text(encoding="utf-8")
if "desktop-smoke-test.sh" not in autostart_text or "ALPHA_DESKTOP_SMOKE_READY" not in smoke_text:
    fail("La sesión Openbox no ejecuta ni reporta la prueba gráfica real")
if "sys_vendor" not in autostart_text or "QEMU" not in autostart_text:
    fail("La inyección de fallos gráficos no está limitada a máquinas virtuales QEMU")
for marker in ("ALPHA_GUARDIAN_SMOKE_INJECTED", "ALPHA_GUARDIAN_SMOKE_SESSION_SUPERVISOR_STOPPED",
               "ALPHA_GUARDIAN_SMOKE_REENTRY"):
    if marker not in smoke_text:
        fail(f"Falta la prueba de recuperación Guardian: {marker}")
for marker in ("desktop_incomplete", "repair_requested", "ALPHA_GUARDIAN_SMOKE_SESSION_SUPERVISOR_STOPPED",
               "ALPHA_OS_OPENBOX_SESSION_READY"):
    if marker not in qemu_test:
        fail(f"QEMU no verifica recuperación Guardian: {marker}")
if "show_wm_menu=1" not in autostart_text or "desktop-items-0.conf" not in autostart_text:
    fail("PCManFM no delega el clic derecho a Openbox ni declara la configuración de escritorio")
if "alpha-os-wallpaper.png" not in autostart_text or "show_trash=1" not in autostart_text:
    fail("PCManFM no tiene wallpaper y elementos visibles de escritorio configurados")
if "xdotool" not in active_lines(core) or "procps" not in active_lines(core):
    fail("Faltan xdotool/procps para probar interacción y recuperación de la sesión")
if "tesseract-ocr" not in workflow or "tesseract" not in qemu_test:
    fail("La prueba QEMU no tiene OCR instalado para verificar visualmente menú e icono de escritorio")
if '<context name="Root">' not in rc_text or '<mousebind button="Right" action="Press">' not in rc_text or '<menu>root-menu</menu>' not in rc_text:
    fail("Openbox no enlaza el clic derecho del escritorio con root-menu")
if '<menu id="root-menu" label="ALPHA OS">' not in menu_text or "ALPHA ASSISTANT" not in menu_text:
    fail("El menú contextual no declara el menú ALPHA OS y su lanzador")
for marker in ("ALPHA_DESKTOP_SMOKE_PCMANFM_VISIBLE", "ALPHA_DESKTOP_SMOKE_TINT2_VISIBLE",
               "ALPHA_DESKTOP_SMOKE_LAUNCHER_PRESENT", "ALPHA_DESKTOP_SMOKE_CONTEXT_MENU_REQUESTED",
               "ALPHA_DESKTOP_SMOKE_PCMANFM_RECOVERED"):
    if marker not in qemu_test:
        fail(f"QEMU no exige evidencia de escritorio: {marker}")
try:
    subprocess.run(["/bin/sh", "-n", str(smoke_script)], check=True, capture_output=True, text=True)
except (OSError, subprocess.CalledProcessError) as exc:
    fail(f"Error de sintaxis en la prueba gráfica de sesión: {exc}")
print("[PASS] Prueba gráfica: PCManFM visible, launcher, clic derecho y menú contextual")
lightdm_overlay_path = OVERLAY / "config/includes.chroot/etc/lightdm/lightdm.conf.d/90-alpha-diagnostics.conf"
if not lightdm_overlay_path.is_file():
    fail("Falta el override LightDM de Alpha")
lightdm_active = active_lines(lightdm + "\n" + lightdm_overlay_path.read_text(encoding="utf-8"))
source_packages = active_lines(base + "\n" + desktop).splitlines()
overlay_packages = active_lines(core).splitlines()

# Hardware baseline: common firmware families, legacy Xorg fallbacks, and inventory tools.
required_hardware = (
    "firmware-linux-free", "firmware-misc-nonfree", "firmware-intel-graphics",
    "firmware-amd-graphics", "firmware-nvidia-graphics", "firmware-iwlwifi",
    "firmware-atheros", "firmware-brcm80211", "firmware-realtek",
    "firmware-mediatek", "firmware-sof-signed", "intel-microcode",
    "amd64-microcode", "xserver-xorg-video-all", "xserver-xorg-video-intel",
    "xserver-xorg-video-vesa", "xserver-xorg-video-fbdev",
    "pciutils", "usbutils", "lshw",
)
missing_hardware = [package for package in required_hardware if package not in hardware]
if missing_hardware:
    fail("Faltan paquetes de compatibilidad de hardware: " + ", ".join(missing_hardware))
print("[PASS] Perfil de firmware, gráficos heredados e inventario de hardware completo")
if "alpha-hardware.list.chroot" not in workflow:
    fail("El workflow no incorpora alpha-hardware.list.chroot al árbol live-build")
print("[PASS] El workflow incorpora el perfil de hardware a la imagen")
if '--archive-areas "main contrib non-free non-free-firmware"' not in workflow:
    fail("El workflow no habilita non-free-firmware para los paquetes de dispositivos")
print("[PASS] live-build habilita el componente Debian non-free-firmware")

# A separate failsafe menu entry must disable KMS without weakening the normal boot.
require(r'--bootappend-live-failsafe\s+"[^"]*nomodeset[^"]*loglevel=7[^"]*ignore_loglevel[^"]*systemd.log_target=console[^"]*systemd.show_status=1[^"]*rd.systemd.show_status=1[^"]*plymouth.enable=0[^"]*udev.log_level=info[^"]*"',
        workflow, "La entrada failsafe muestra diagnóstico temprano de kernel, systemd, initramfs, Plymouth y udev")

require(r"(?m)^\s*greeter-session\s*=\s*lightdm-gtk-greeter\s*$",
        lightdm_active, "LightDM heredado selecciona lightdm-gtk-greeter")
require(r"(?m)^\s*user-session\s*=\s*openbox\s*$",
        lightdm_active, "LightDM heredado selecciona la sesión Openbox")
require(r"(?m)^\s*autologin-user\s*=\s*user\s*$",
        lightdm_active, "LightDM inicia automáticamente el usuario Live")
require(r"(?m)^\s*autologin-user-timeout\s*=\s*0\s*$",
        lightdm_active, "El inicio automático no espera interacción")
require(r"(?m)^\s*autologin-session\s*=\s*openbox\s*$",
        lightdm_active, "LightDM abre directamente la sesión Openbox")

combined_packages = source_packages + overlay_packages
for package, packages, label in (
    ("lightdm", combined_packages, "fuente/overlay"),
    ("lightdm-gtk-greeter", overlay_packages, "overlay"),
    ("openbox", overlay_packages, "overlay"),
):
    if package not in packages:
        fail(f"Paquete requerido {package} no declarado en {label}")
    print(f"[PASS] Paquete {package} declarado")

overlay_autostart_path = OVERLAY / "config/includes.chroot/etc/xdg/openbox/autostart"
if not overlay_autostart_path.is_file():
    fail("Falta el autostart de Openbox del overlay Alpha")
overlay_autostart = overlay_autostart_path.read_text(encoding="utf-8")
if "ALPHA_OS_OPENBOX_SESSION_READY" not in overlay_autostart:
    fail("El autostart Alpha no registra el marcador de sesión Openbox esperado por QEMU")
if "ALPHA_OS_OPENBOX_SESSION_READY" not in qemu_test:
    fail("La prueba QEMU no espera el marcador de sesión real Openbox")
print("[PASS] El autostart Alpha y la prueba QEMU comparten el marcador Openbox")

# El workflow normaliza la lista de paquetes después del preflight y antes del build.
# Aceptar el paquete en la fuente o exigir la inyección explícita y comprobable.
if "live-config-systemd" not in source_packages:
    require(r'required\s*=\s*\([^)]*["\']live-config-systemd["\']',
            workflow,
            "El workflow incorpora live-config-systemd a la lista base antes de compilar")
else:
    print("[PASS] La fuente ya declara live-config-systemd")
if not re.search(r"--initsystem\s+[\"']?systemd", active_lines(auto_config)):
    # La fuente ZIP es inmutable: aceptar únicamente la adaptación explícita
    # que el workflow aplica después del preflight y antes de ejecutar live-build.
    require(r'--initsystem\s+systemd', workflow,
            "El workflow adapta build/auto/config para seleccionar systemd")
else:
    print("[PASS] La fuente configura systemd")

greeter_active = active_lines(greeter)
require(r"(?m)^\s*\[greeter\]\s*$", greeter_active,
        "Configuración GTK Greeter contiene [greeter]")
require(r"(?m)^\s*show-manual-login\s*=\s*true\s*$", greeter_active,
        "GTK Greeter habilita el inicio de sesión manual")

# Diagnóstico de pantalla: enviar registros de Xorg/LightDM a la consola serie.
diagnostics_config_path = OVERLAY / "config/includes.chroot/etc/lightdm/lightdm.conf.d/90-alpha-diagnostics.conf"
diagnostics_script_path = OVERLAY / "config/includes.chroot/usr/local/libexec/alpha-boot-diagnostics"
if not diagnostics_config_path.is_file() or not diagnostics_script_path.is_file():
    fail("Falta la configuración o el script de diagnóstico gráfico Alpha")
diagnostics_config = active_lines(diagnostics_config_path.read_text(encoding="utf-8"))
diagnostics_script = diagnostics_script_path.read_text(encoding="utf-8")
if re.search(r"(?m)^\s*log-level\s*=", diagnostics_config):
    fail("La configuración contiene la opción LightDM no reconocida log-level")
print("[PASS] Sin opciones LightDM no reconocidas en el overlay")
require(r"(?m)^\s*xserver-command\s*=.*-logfile /var/log/Xorg\.0\.log.*-logverbose 6",
        diagnostics_config, "Xorg conserva su registro detallado")
require(r"(?m)^\s*greeter-setup-script\s*=\s*/bin/sh /usr/local/libexec/alpha-boot-diagnostics\s*$",
        diagnostics_config, "LightDM ejecuta el diagnóstico antes del GTK Greeter")
if "ALPHA BOOT DIAGNOSTICS BEGIN" not in diagnostics_script or "Xorg.0.log" not in diagnostics_script or "lightdm.service" not in diagnostics_script:
    fail("El script de diagnóstico no recopila los registros de Xorg y LightDM")
print("[PASS] El script de diagnóstico recopila Xorg/LightDM para la consola serie")

# Guardian must be present in the image and enabled through a systemd preset.
guardian_script = OVERLAY / "config/includes.chroot/usr/lib/alpha/guardian/guardian.py"
guardian_policy = OVERLAY / "config/includes.chroot/etc/alpha-guardian/policy.json"
guardian_unit = OVERLAY / "config/includes.chroot/etc/systemd/system/alpha-guardian.service"
guardian_preset = OVERLAY / "config/includes.chroot/etc/systemd/system-preset/90-alpha-guardian.preset"
guardian_hook = OVERLAY / "config/hooks/live/999-alpha-guardian.hook.chroot"
if not all(path.is_file() for path in (guardian_script, guardian_policy, guardian_unit, guardian_preset, guardian_hook)):
    fail("ALPHA GUARDIAN incompleto: falta daemon, política, unidad, preset o hook de habilitación")
if "enable alpha-guardian.service" not in guardian_preset.read_text(encoding="utf-8"):
    fail("El preset systemd no documenta la habilitación de ALPHA GUARDIAN")
hook_text = guardian_hook.read_text(encoding="utf-8")
if "systemctl --root=/ enable alpha-guardian.service" not in hook_text or "test -L /etc/systemd/system/multi-user.target.wants/alpha-guardian.service" not in hook_text:
    fail("El hook live-build no habilita y verifica el enlace de Guardian en el sistema destino")
if "python3" not in overlay_packages or "systemd-sysv" not in source_packages:
    fail("La imagen no declara Python 3 y systemd-sysv, requeridos por Guardian")
if "999-alpha-guardian.hook.chroot" not in workflow or "install -m 0755" not in workflow:
    fail("El workflow no instala el hook ejecutable de habilitación de Guardian")
guardian_unit_text = guardian_unit.read_text(encoding="utf-8")
guardian_policy_text = guardian_policy.read_text(encoding="utf-8")
guardian_daemon_text = guardian_script.read_text(encoding="utf-8")
if "StateDirectory=alpha-guardian" not in guardian_unit_text or "NoNewPrivileges=true" not in guardian_unit_text:
    fail("La unidad Guardian perdió su aislamiento o directorio de estado administrado")
if "Before=display-manager.service" not in guardian_unit_text:
    fail("Guardian no está ordenado antes del gestor gráfico")
if '"desktop_boot_grace_seconds": 180' not in guardian_policy_text:
    fail("La política Guardian no define la ventana de arranque gráfico")
if '"x11_probe_stale_seconds": 60' not in guardian_policy_text:
    fail("La política Guardian no define la vigencia máxima del heartbeat X11")
for marker in ("def x11_probe_status", "def openbox_wm_status", "def openbox_config_status", '"openbox_wm": openbox_wm_status(x11_stale_after)', '"openbox_config": openbox_config_status(x11_stale_after)', "OPENBOX_WM_(OK|FAILED|PROBE_UNAVAILABLE)", "X11_PROBE_(OK|FAILED|UNAVAILABLE)", 'desktop_snapshot(policy.get("x11_probe_stale_seconds", 60))', "def process_present", "def tint2_window_status", '"tint2_window": tint2_window_status(x11_stale_after)', "def desktop_snapshot", "def check_desktop", "def report", "def openbox_session_ready", "def openbox_session_status", "diagnostic-uncertain", "def collect_graphics_diagnostics", "def unit_state", "systemd-state-unknown", "xorg_file", "desktop_recovered", "desktop-components-missing", "journalctl"):
    if marker not in guardian_daemon_text:
        fail(f"Guardian no contiene la supervisión/reporte gráfico esperados: {marker}")
session_supervisor = OVERLAY / "config/includes.chroot/usr/lib/alpha/guardian/session-component-supervisor.sh"
if not session_supervisor.is_file():
    fail("Falta el supervisor de componentes dentro de la sesión Openbox")
session_supervisor_text = session_supervisor.read_text(encoding="utf-8")
if not all(marker in session_supervisor_text for marker in (
    "probe_tint2_window", "TINT2_WINDOW_VISIBLE", "TINT2_WINDOW_NOT_VISIBLE",
    "TINT2_WINDOW_MISSING", "TINT2_WINDOW_PROBE_UNAVAILABLE", "xdotool",
    'search --onlyvisible --class tint2',
    '"$TIMEOUT" 5 "$XDOTOOL" search --onlyvisible --class tint2',
)):
    fail("El supervisor no comprueba que la ventana real de tint2 esté mapeada y visible")
try:
    subprocess.run(["/bin/sh", "-n", str(session_supervisor)], check=True, capture_output=True, text=True)
except (OSError, subprocess.CalledProcessError) as exc:
    fail(f"Error de sintaxis shell en el supervisor de sesión: {exc}")
print("[PASS] Supervisor de sesión: sintaxis shell y verificación de ventana tint2")
if "TINT2_START" not in session_supervisor_text or "TINT2_EXIT" not in session_supervisor_text or "sleep" not in session_supervisor_text:
    fail("El supervisor de sesión no contiene el ciclo acotado de recuperación de tint2")
if "trap stop_children TERM INT HUP" not in session_supervisor_text or "SESSION_SUPERVISOR_STOPPED" not in session_supervisor_text:
    fail("El supervisor no detiene y confirma el apagado de sus trabajadores")
if "OPENBOX_WM_OK" not in session_supervisor_text or "OPENBOX_WM_FAILED" not in session_supervisor_text or "OPENBOX_WM_PROBE_UNAVAILABLE" not in session_supervisor_text or "_NET_SUPPORTING_WM_CHECK" not in session_supervisor_text or "_NET_WM_NAME" not in session_supervisor_text or '"Openbox' not in session_supervisor_text:
    fail("El supervisor no verifica el gestor de ventanas mediante la propiedad EWMH")
if "X11_PROBE_OK" not in session_supervisor_text or "X11_PROBE_FAILED" not in session_supervisor_text or "X11_PROBE_UNAVAILABLE" not in session_supervisor_text or '"$TIMEOUT" 5 "$XSET" q' not in session_supervisor_text:
    fail("El supervisor no comprueba la capacidad de respuesta del servidor X11 con timeout")
if session_supervisor_text.index("probe_x11 &") > session_supervisor_text.index('if [ -z "$TINT2" ]'):
    fail("La comprobación X11 debe mantenerse activa aunque tint2 no esté instalado")
if 'wait "$probe_pid"' not in session_supervisor_text:
    fail("La ausencia de tint2 debe conservar vivo el proceso de comprobación X11")
if "x11-xserver-utils" not in overlay_packages or "x11-utils" not in overlay_packages:
    fail("Faltan x11-xserver-utils/x11-utils, requeridos por xset y xprop para las comprobaciones gráficas")
if "session-component-supervisor.sh" not in overlay_autostart or "/bin/sh" not in overlay_autostart:
    fail("Openbox no inicia el supervisor de tint2 dentro de la sesión del usuario")
shell_check = subprocess.run(["/bin/sh", "-n", str(session_supervisor)], capture_output=True, text=True, check=False)
if shell_check.returncode != 0:
    fail("El supervisor de sesión contiene errores de sintaxis: " + shell_check.stderr.strip())
print("[PASS] Supervisor tint2 con sintaxis válida y ejecución dentro de la sesión Openbox")
if "ALPHA_OS_OPENBOX_SESSION_READY" not in guardian_daemon_text or "ALPHA_OS_OPENBOX_SESSION_READY" not in overlay_autostart:
    fail("Guardian y autostart no comparten la prueba de inicio real de Openbox")
guardian_tests = (Path(__file__).resolve().parent / "test-alpha-guardian.py").read_text(encoding="utf-8")
try:
    ast.parse(guardian_daemon_text, filename=str(guardian_script))
    ast.parse(guardian_tests, filename="ci/test-alpha-guardian.py")
except SyntaxError as exc:
    fail(f"Error de sintaxis Python en Guardian o sus pruebas: {exc}")
print("[PASS] Guardian y sus pruebas no contienen errores de sintaxis Python")
for marker in ("test_desktop_boot_grace_prevents_premature_recovery", "test_missing_desktop_triggers_bounded_lightdm_recovery_after_grace", "test_desktop_recovery_cooldown_prevents_restart_loop", "test_desktop_incomplete_event_is_not_repeated_every_poll", "test_tint2_window_status_requires_recent_viewable_window", "test_tint2_window_missing_requires_two_consecutive_observations", "test_missing_tint2_window_is_degraded_not_full_desktop_failure", "test_process_inspection_error_is_unknown_not_missing", "test_process_inspection_unknown_prevents_desktop_restart", "test_desktop_process_snapshot_requires_openbox_autostart_marker", "test_systemd_unknown_state_is_not_treated_as_healthy", "test_unknown_systemd_state_does_not_trigger_restart", "test_openbox_journal_status_distinguishes_missing_from_unavailable", "test_uncertain_desktop_diagnostic_is_reported_only_once", "test_unknown_openbox_journal_does_not_restart_lightdm", "test_tint2_only_failure_does_not_restart_lightdm", "test_openbox_wm_status_requires_recent_ewmh_success", "test_openbox_wm_probe_unavailable_is_unknown", "test_openbox_wm_failure_requires_two_consecutive_failures", "test_x11_probe_status_parses_recent_success", "test_x11_probe_status_detects_failure_and_stale_heartbeat", "test_x11_probe_journal_error_is_unknown_not_failure", "test_x11_probe_tool_unavailable_is_unknown", "test_unresponsive_x11_triggers_bounded_graphical_recovery"):
    if marker not in guardian_tests:
        fail(f"Falta prueba de Guardian: {marker}")
if "lightdm.service" not in guardian_policy.read_text(encoding="utf-8"):
    fail("La política Guardian no supervisa LightDM")
if "NetworkManager.service" in guardian_policy.read_text(encoding="utf-8"):
    fail("Guardian no debe reiniciar automáticamente NetworkManager en esta versión")
guardian_unit_contract = guardian_unit.read_text(encoding="utf-8")
if "ExecStart=/usr/bin/python3 /usr/lib/alpha/guardian/guardian.py" not in guardian_unit_contract or "WantedBy=multi-user.target" not in guardian_unit_contract:
    fail("Unidad systemd Guardian inválida: faltan daemon o habilitación multi-user")
print("[PASS] ALPHA GUARDIAN inicia antes del gestor gráfico, diagnostica el escritorio y registra recuperaciones limitadas")


# Secure Boot auto-selected signed shim/GRUB in the previous build. For this
# release, validate standard UEFI first with the unsigned Debian GRUB EFI path.
require(r'--uefi-secure-boot\s+disable', workflow,
        "live-build desactiva la selección automática de Secure Boot y conserva UEFI estándar")

print("[PASS] Preflight estático completado. No se ha modificado el ZIP ni se ha iniciado el build.")
