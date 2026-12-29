#!/usr/bin/env bash
set -Eeuo pipefail
SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
ISO="${1:?Uso: test-iso-qemu.sh <archivo.iso>}"
[[ -s "$ISO" ]] || { echo "[FAIL] ISO inexistente o vacía" >&2; exit 1; }
for cmd in qemu-system-x86_64 timeout python3; do
  command -v "$cmd" >/dev/null 2>&1 || { echo "[FAIL] Falta $cmd" >&2; exit 1; }
done
LOG_DIR="$(pwd)/qemu-logs"
mkdir -p "$LOG_DIR"

# Inspect the actual EFI fallback loader before starting firmware emulation.
# This separates a malformed/missing BOOTX64.EFI from a QEMU/OVMF boot issue.
for cmd in xorriso mdir mcopy file; do
  command -v "$cmd" >/dev/null 2>&1 || { echo "[FAIL] Falta $cmd para inspección UEFI" >&2; exit 1; }
done
EFI_IMAGE="$LOG_DIR/efi.img"
EFI_LOADER="$LOG_DIR/BOOTX64.EFI"
xorriso -osirrox on -indev "$ISO" -extract /boot/grub/efi.img "$EFI_IMAGE" >/dev/null 2>&1
[[ -s "$EFI_IMAGE" ]] || { echo "[FAIL] La ISO no contiene /boot/grub/efi.img" >&2; exit 1; }
mdir -i "$EFI_IMAGE" ::/EFI/BOOT/ | tee "$LOG_DIR/efi-directory.txt"
mcopy -i "$EFI_IMAGE" ::/EFI/BOOT/BOOTX64.EFI "$EFI_LOADER"
python3 "$SCRIPT_DIR/validate-efi-pe.py" "$EFI_LOADER"
file "$EFI_LOADER" | tee "$LOG_DIR/efi-loader-file.txt"
sha256sum "$EFI_LOADER" | tee "$LOG_DIR/efi-loader.sha256"
capture_screen() {
  local socket="$1" output="$2"
  python3 - "$socket" "$output" "${3:-}" <<'PY'
import socket, sys, time, os
sock_path, output = sys.argv[1:3]
deadline = time.time() + 20
while time.time() < deadline:
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(2)
        s.connect(sock_path)
        time.sleep(0.2)
        try: s.recv(4096)
        except (socket.timeout, BlockingIOError): pass
        s.sendall(("screendump " + output + "\n").encode())
        time.sleep(0.5)
        try: response = s.recv(4096).decode(errors="replace")
        except (socket.timeout, BlockingIOError): response = ""
        s.close()
        if os.path.isfile(output) and os.path.getsize(output) > 1000:
            data = open(output, "rb").read()
            import re
            match = re.match(rb"P6\s+(?:#.*\s+)*(\d+)\s+(\d+)\s+(\d+)\s", data)
            if not match:
                print("[FAIL] Captura no es un PPM P6 válido: " + output)
                sys.exit(1)
            pixels = data[match.end():]
            stride = max(1, len(pixels) // 50000)
            nonblack = sum(value != 0 for value in pixels[::stride])
            if nonblack < 20:
                print("[WARN] Captura negra; se conserva para diagnóstico: " + output)
                if len(sys.argv) < 4 or sys.argv[3] != "allow-black":
                    sys.exit(1)
                sys.exit(0)
            print("[PASS] Captura gráfica no negra: " + output)
            sys.exit(0)
        if "Error" in response:
            print("[WARN] QEMU screendump: " + response.strip())
        time.sleep(1)
    except (OSError, TimeoutError):
        time.sleep(1)
print("[FAIL] No se pudo capturar pantalla desde el monitor QEMU")
sys.exit(1)
PY
}
run_boot() {
  local mode="$1"; shift
  local log="$LOG_DIR/$mode.serial.log"
  local debug="$LOG_DIR/$mode.debugcon.log"
  local trace="$LOG_DIR/$mode.qemu-trace.log"
  local monitor="$LOG_DIR/$mode.monitor.sock"
  local status=0
  rm -f "$log" "$debug" "$trace" "$monitor" "$LOG_DIR/$mode-"*.ppm
  echo "[INFO] Iniciando prueba QEMU $mode (hasta 10 minutos)"
  setsid timeout --signal=TERM --kill-after=10s 600s xvfb-run -a qemu-system-x86_64 \
    -machine accel=tcg \
    -m 2048 \
    -display sdl \
    -monitor "unix:$monitor,server,nowait" \
    -serial "file:$log" \
    -debugcon "file:$debug" \
    -global isa-debugcon.iobase=0xe9 \
    -d guest_errors,cpu_reset \
    -D "$trace" \
    -no-reboot \
    -cdrom "$ISO" \
    -boot order=d \
    "$@" &
  local qemu_pid=$!
  stop_qemu() {
    kill -- "-$qemu_pid" 2>/dev/null || kill "$qemu_pid" 2>/dev/null || true
    wait "$qemu_pid" 2>/dev/null || true
  }
  sleep 8
  if kill -0 "$qemu_pid" 2>/dev/null; then
    if ! capture_screen "$monitor" "$LOG_DIR/$mode-before-key.ppm"; then
      echo "[FAIL] QEMU $mode no permitió capturar el menú inicial" >&2
      stop_qemu
      return 1
    fi
    echo "[INFO] Enviando ENTER al menú de arranque $mode"
    python3 - "$monitor" <<'PYMON'
import socket, sys, time
path = sys.argv[1]
s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
s.settimeout(3)
s.connect(path)
try: s.recv(4096)
except socket.timeout: pass
s.sendall(b"sendkey ret\n")
time.sleep(0.2)
try: print(s.recv(4096).decode(errors="replace").strip())
except socket.timeout: pass
s.close()
PYMON
  fi
  echo "[INFO] Validación visual activa: capturas PPM del monitor QEMU; no depende del journal serial."
  # Wait for LightDM's actual systemd start marker on the guest serial log.
  # A non-black frame alone can still be the GRUB menu or kernel loading screen.
  greeter_started=0
  for attempt in $(seq 1 180); do
    if grep -Eiq 'Started lightdm\.service|Started Light Display Manager' "$log"; then
      greeter_started=1
      break
    fi
    if ! kill -0 "$qemu_pid" 2>/dev/null; then break; fi
    sleep 2
  done
  if (( greeter_started == 0 )); then
    echo "[FAIL] QEMU $mode no registró el inicio real de lightdm.service" >&2
    echo "----- ÚLTIMAS 200 LÍNEAS SERIAL -----" >&2
    tail -n 200 "$log" >&2 || true
    stop_qemu
    return 1
  fi
  # Openbox autostart emits this marker only after LightDM has authenticated
  # the live user and launched the real desktop session. This is stronger than
  # accepting a LightDM service start or a serial-getty login.
  desktop_ready=0
  for attempt in $(seq 1 180); do
    if grep -Fq 'ALPHA_OS_OPENBOX_SESSION_READY' "$log"; then
      desktop_ready=1
      break
    fi
    if ! kill -0 "$qemu_pid" 2>/dev/null; then break; fi
    sleep 2
  done
  if (( desktop_ready == 0 )); then
    echo "[FAIL] QEMU $mode no confirmó el inicio real de la sesión Openbox del usuario Live" >&2
    echo "----- EVIDENCIA LIGHTDM / OPENBOX -----" >&2
    grep -Ein 'lightdm|openbox|Xorg|session|authentication|failed|error' "$log" | tail -n 180 >&2 || true
    stop_qemu
    return 1
  fi
  echo "[PASS] QEMU $mode confirmó ALPHA_OS_OPENBOX_SESSION_READY en el journal serie"
  if ! grep -Eiq 'Started alpha-guardian\.service|Started ALPHA Guardian' "$log"; then
    echo "[FAIL] QEMU $mode no confirmó el inicio real de alpha-guardian.service" >&2
    grep -Ein 'alpha-guardian|guardian' "$log" | tail -n 80 >&2 || true
    stop_qemu
    return 1
  fi
  echo "[PASS] QEMU $mode confirmó Guardian iniciado antes del escritorio"
  live_media_ready=0
  for attempt in $(seq 1 30); do
    if grep -Fq 'ALPHA_LIVE_MEDIA_SQUASHFS_READY' "$log"; then
      live_media_ready=1
      break
    fi
    if grep -Fq 'ALPHA_LIVE_MEDIA_SQUASHFS_MISSING' "$log"; then
      break
    fi
    if ! kill -0 "$qemu_pid" 2>/dev/null; then break; fi
    sleep 1
  done
  if (( live_media_ready == 0 )); then
    echo "[FAIL] QEMU $mode no confirmó /run/live/medium/live/filesystem.squashfs" >&2
    grep -Ein 'ALPHA_LIVE_MEDIA|live/medium|filesystem.squashfs' "$log" | tail -n 80 >&2 || true
    stop_qemu
    return 1
  fi
  echo "[PASS] QEMU $mode confirmó el medio Live y el SquashFS en /run/live/medium/live/filesystem.squashfs"
  # Require guest-side interaction evidence, not merely a running window manager
  # or a non-black framebuffer. The session probe performs a real right-click.
  menu_ready=0
  for attempt in $(seq 1 120); do
    if grep -Fq 'ALPHA_DESKTOP_SMOKE_CONTEXT_MENU_VISIBLE' "$log"; then
      menu_ready=1
      break
    fi
    if grep -Fq 'ALPHA_DESKTOP_SMOKE_FAILED' "$log"; then
      break
    fi
    if ! kill -0 "$qemu_pid" 2>/dev/null; then break; fi
    sleep 2
  done
  if (( menu_ready == 0 )); then
    echo "[FAIL] QEMU $mode no confirmó la apertura del menú contextual mediante clic derecho" >&2
    grep -Ein 'ALPHA_DESKTOP_SMOKE|alpha-desktop-smoke|PCMANFM_DESKTOP|TINT2_WINDOW|OPENBOX_CONFIG' "$log" | tail -n 120 >&2 || true
    stop_qemu
    return 1
  fi
  if ! capture_screen "$monitor" "$LOG_DIR/$mode-context-menu.ppm"; then
    echo "[FAIL] QEMU $mode no pudo capturar el menú contextual abierto" >&2
    stop_qemu
    return 1
  fi
  menu_ocr=$(tesseract "$LOG_DIR/$mode-context-menu.ppm" stdout --psm 11 2>/dev/null || true)
  if ! printf '%s\n' "$menu_ocr" | grep -Eiq 'ALPHA[[:space:]]+OS'; then
    echo "[FAIL] QEMU $mode capturó una ventana emergente, pero OCR no reconoció el menú ALPHA OS" >&2
    printf '%s\n' "$menu_ocr" >&2
    stop_qemu
    return 1
  fi
  echo "[PASS] QEMU $mode capturó y reconoció el menú contextual ALPHA OS"
  desktop_smoke=0
  for attempt in $(seq 1 60); do
    if grep -Fq 'ALPHA_DESKTOP_SMOKE_READY' "$log"; then
      desktop_smoke=1
      break
    fi
    if grep -Fq 'ALPHA_DESKTOP_SMOKE_FAILED' "$log"; then
      break
    fi
    if ! kill -0 "$qemu_pid" 2>/dev/null; then break; fi
    sleep 2
  done
  if (( desktop_smoke == 0 )); then
    echo "[FAIL] QEMU $mode no confirmó la recuperación automática de PCManFM" >&2
    grep -Ein 'ALPHA_DESKTOP_SMOKE|alpha-desktop-smoke|PCMANFM_DESKTOP|TINT2_WINDOW|OPENBOX_CONFIG' "$log" | tail -n 120 >&2 || true
    stop_qemu
    return 1
  fi
  for marker in ALPHA_DESKTOP_SMOKE_PCMANFM_VISIBLE ALPHA_DESKTOP_SMOKE_TINT2_VISIBLE ALPHA_DESKTOP_SMOKE_LAUNCHER_PRESENT ALPHA_DESKTOP_SMOKE_PCMANFM_RECOVERED; do
    grep -Fq "$marker" "$log" || {
      echo "[FAIL] QEMU $mode no registró $marker" >&2
      stop_qemu
      return 1
    }
  done
  echo "[PASS] QEMU $mode confirmó PCManFM, panel tint2, launcher y recuperación de PCManFM"
  # Keep a visual snapshot as supporting evidence. Some QEMU display backends
  # expose a black screendump after DRM modesetting even when Xorg/Openbox run;
  # the session marker remains the authoritative boot assertion.
  if ! capture_screen "$monitor" "$LOG_DIR/$mode-openbox-desktop.ppm" 2>&1 | tee "$LOG_DIR/$mode-desktop-capture.log"; then
    echo "[FAIL] QEMU $mode no mostró un escritorio gráfico visible; no se acepta solo el marcador de sesión" >&2
    stop_qemu
    return 1
  fi
  echo "[PASS] QEMU $mode mostró un framebuffer gráfico no negro después del inicio de Openbox"
  desktop_ocr=$(tesseract "$LOG_DIR/$mode-openbox-desktop.ppm" stdout --psm 11 2>/dev/null || true)
  if ! printf '%s\n' "$desktop_ocr" | grep -Eiq 'ALPHA[[:space:]]+Assistant'; then
    echo "[FAIL] QEMU $mode no pudo reconocer el icono/etiqueta ALPHA Assistant en el escritorio" >&2
    printf '%s\n' "$desktop_ocr" >&2
    stop_qemu
    return 1
  fi
  echo "[PASS] QEMU $mode reconoció visualmente el lanzador ALPHA Assistant en el escritorio"
  # The QEMU-only smoke probe now disables its session supervisor and PCManFM.
  # Require Guardian to detect stale desktop heartbeats, restart LightDM, and
  # bring the second live desktop session back successfully.
  guardian_recovered=0
  for attempt in $(seq 1 150); do
    if grep -Fq 'ALPHA_GUARDIAN_SMOKE_INJECTED' "$log" &&
       grep -Fq 'ALPHA_GUARDIAN_SMOKE_SESSION_SUPERVISOR_STOPPED' "$log" &&
       grep -Fq 'desktop_incomplete' "$log" &&
       grep -E 'repair_requested.*lightdm\.service' "$log" >/dev/null; then
      guardian_recovered=1
      break
    fi
    if ! kill -0 "$qemu_pid" 2>/dev/null; then break; fi
    sleep 2
  done
  if (( guardian_recovered == 0 )); then
    echo "[FAIL] QEMU $mode no confirmó que Guardian recuperara LightDM tras perder el supervisor gráfico" >&2
    grep -Ein 'ALPHA_GUARDIAN_SMOKE|desktop_incomplete|repair_requested|repair_failed|alpha-guardian' "$log" | tail -n 160 >&2 || true
    stop_qemu
    return 1
  fi
  session_reentered=0
  for attempt in $(seq 1 90); do
    sessions=$(grep -Fc 'ALPHA_OS_OPENBOX_SESSION_READY' "$log" || true)
    smoke_runs=$(grep -Fc 'ALPHA_DESKTOP_SMOKE_READY' "$log" || true)
    if (( sessions >= 2 && smoke_runs >= 2 )); then
      session_reentered=1
      break
    fi
    if ! kill -0 "$qemu_pid" 2>/dev/null; then break; fi
    sleep 2
  done
  if (( session_reentered == 0 )); then
    echo "[FAIL] QEMU $mode Guardian reinició LightDM, pero el escritorio no volvió a estar listo" >&2
    grep -Ein 'ALPHA_OS_OPENBOX_SESSION_READY|ALPHA_DESKTOP_SMOKE|lightdm|alpha-guardian' "$log" | tail -n 180 >&2 || true
    stop_qemu
    return 1
  fi
  echo "[PASS] QEMU $mode Guardian detectó el fallo, reinició LightDM y recuperó la segunda sesión gráfica"
  stop_qemu
  echo "[PASS] QEMU $mode completó el arranque hasta el escritorio Openbox"
  return 0

}
BIOS_STATUS=0
run_boot BIOS || BIOS_STATUS=$?
OVMF_CODE=""
OVMF_VARS=""
for candidate in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/ovmf/OVMF_CODE.fd /usr/share/edk2/ovmf/OVMF_CODE_4M.fd; do
  if [[ -s "$candidate" ]]; then OVMF_CODE="$candidate"; break; fi
done
for candidate in /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd /usr/share/edk2/ovmf/OVMF_VARS.fd /usr/share/edk2/ovmf/OVMF_VARS_4M.fd; do
  if [[ -s "$candidate" ]]; then OVMF_VARS="$candidate"; break; fi
done
if [[ -z "$OVMF_CODE" || -z "$OVMF_VARS" ]]; then
  echo "[FAIL] No se encontraron ambos archivos OVMF CODE/VARS" >&2
  find /usr/share -type f -iname '*OVMF*' -print >&2 || true
  exit 1
fi
cp "$OVMF_VARS" "$LOG_DIR/UEFI_VARS.fd"
UEFI_STATUS=0
run_boot UEFI \
  -drive "if=pflash,format=raw,unit=0,readonly=on,file=$OVMF_CODE" \
  -drive "if=pflash,format=raw,unit=1,file=$LOG_DIR/UEFI_VARS.fd" || UEFI_STATUS=$?
if (( BIOS_STATUS != 0 || UEFI_STATUS != 0 )); then
  echo "[FAIL] Resultado de arranque: BIOS=$BIOS_STATUS UEFI=$UEFI_STATUS" >&2
  exit 1
fi
echo "[PASS] Pruebas de arranque BIOS y UEFI en QEMU completadas"
echo "[INFO] Esto verifica el escritorio Openbox en QEMU; el hardware físico requiere pruebas adicionales."
