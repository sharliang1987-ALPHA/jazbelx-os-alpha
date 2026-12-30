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
# The EFI GRUB configuration resolves its prefix to /boot/grub on the ISO.
# Verify the exact font path that failed in run #262 before launching QEMU.
GRUB_FONT="$LOG_DIR/unicode.pf2"
xorriso -osirrox on -indev "$ISO" -extract /boot/grub/fonts/unicode.pf2 "$GRUB_FONT" >/dev/null 2>&1
[[ -s "$GRUB_FONT" ]] || { echo "[FAIL] Falta /boot/grub/fonts/unicode.pf2 en la ISO" >&2; exit 1; }
echo "[PASS] Fuente UEFI presente en /boot/grub/fonts/unicode.pf2"
file "$GRUB_FONT" | tee "$LOG_DIR/grub-font-file.txt"
sha256sum "$EFI_LOADER" | tee "$LOG_DIR/efi-loader.sha256"
capture_screen() {
  local socket="$1" output="$2"
  python3 - "$socket" "$output" "${3:-}" <<'PY'
import socket, sys, time, os
sock_path, output = sys.argv[1:3]
wait_visible = len(sys.argv) >= 4 and sys.argv[3] == "wait-visible"
deadline = time.time() + (90 if wait_visible else 20)
reported_black = False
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
                if not reported_black:
                    print("[WARN] Captura todavía negra; esperando a que el escritorio termine de dibujarse: " + output)
                    reported_black = True
                if not wait_visible:
                    sys.exit(1)
                time.sleep(2)
                continue
            print("[PASS] Captura gráfica no negra: " + output)
            sys.exit(0)
        if "Error" in response:
            print("[WARN] QEMU screendump: " + response.strip())
        time.sleep(1)
    except (OSError, TimeoutError):
        time.sleep(1)
print("[FAIL] No se obtuvo una captura gráfica no negra dentro del plazo de espera")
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
  dump_boot_diagnostics() {
    echo "===== DIAGNÓSTICO QEMU $mode =====" >&2
    echo "--- Estado de procesos QEMU ---" >&2
    ps -o pid,ppid,stat,etime,args -p "$qemu_pid" >&2 || true
    echo "--- Marcadores y errores del arranque ---" >&2
    grep -Ein 'ALPHA_|Traceback|TclError|ImportError|ModuleNotFoundError|Exception|Error:|failed|fatal|segfault|killed process' "$log" | tail -n 240 >&2 || true
    echo "--- Últimas 300 líneas seriales ---" >&2
    tail -n 300 "$log" >&2 || true
    echo "--- Últimas 100 líneas debugcon ---" >&2
    tail -n 100 "$debug" >&2 || true
    echo "--- Últimas 100 líneas de traza QEMU ---" >&2
    tail -n 100 "$trace" >&2 || true
    echo "--- Archivos de diagnóstico disponibles ---" >&2
    ls -lh "$LOG_DIR/$mode".* "$LOG_DIR/$mode-"*.ppm 2>/dev/null >&2 || true
  }
  # Allow firmware time to enumerate the ISO before sending a key. A blind
  # 3-second ENTER can race OVMF's boot manager and obscure the actual failure.
  # Keep both pre- and post-key screenshots as diagnostics; neither is a pass
  # condition because a non-black frame may still be firmware or GRUB.
  sleep 8
  if kill -0 "$qemu_pid" 2>/dev/null; then
    capture_screen "$monitor" "$LOG_DIR/$mode-before-key.ppm" ||
      echo "[WARN] QEMU $mode no entregó captura pre-ENTER; se conservarán serial/debugcon/trace."
    echo "[INFO] Enviando ENTER al menú de arranque $mode tras esperar la inicialización del firmware"
    python3 - "$monitor" <<'PYMON'
import socket, sys, time
path = sys.argv[1]
deadline = time.time() + 20
last_error = None
while time.time() < deadline:
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(3)
    try:
        s.connect(path)
        try: s.recv(4096)
        except socket.timeout: pass
        s.sendall(b"sendkey ret\\n")
        time.sleep(0.2)
        try: print(s.recv(4096).decode(errors="replace").strip())
        except socket.timeout: pass
        s.close()
        break
    except OSError as exc:
        last_error = exc
        s.close()
        time.sleep(0.5)
else:
    raise SystemExit(f"No se pudo conectar al monitor QEMU para enviar ENTER: {last_error}")
PYMON
    capture_screen "$monitor" "$LOG_DIR/$mode-after-key.ppm" ||
      echo "[WARN] QEMU $mode no entregó captura post-ENTER; se continuará con validación de arranque real."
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
    dump_boot_diagnostics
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
    dump_boot_diagnostics
    stop_qemu
    return 1
  fi
  echo "[PASS] QEMU $mode confirmó ALPHA_OS_OPENBOX_SESSION_READY en el journal serie"
  # The desktop marker proves PCManFM/tint2 windows were mapped before
  # Assistant. The Assistant marker proves its own window became visible.
  desktop_visible=0
  assistant_visible=0
  for attempt in $(seq 1 150); do
    if grep -Fq 'ALPHA_OS_DESKTOP_NOT_VISIBLE' "$log"; then
      echo "[FAIL] QEMU $mode: PCManFM/tint2 no llegaron a ventanas visibles" >&2
      dump_boot_diagnostics
      stop_qemu
      return 1
    fi
    if grep -Fq 'ALPHA_ASSISTANT_WINDOW_NOT_VISIBLE' "$log"; then
      echo "[FAIL] QEMU $mode: ALPHA ASSISTANT no llegó a mostrarse" >&2
      dump_boot_diagnostics
      stop_qemu
      return 1
    fi
    grep -Fq 'ALPHA_OS_DESKTOP_VISIBLE' "$log" && desktop_visible=1
    grep -Fq 'ALPHA_ASSISTANT_WINDOW_VISIBLE' "$log" && assistant_visible=1
    if (( desktop_visible == 1 && assistant_visible == 1 )); then break; fi
    sleep 1
  done
  if (( desktop_visible == 0 || assistant_visible == 0 )); then
    echo "[FAIL] QEMU $mode no confirmó escritorio visible y ventana de ALPHA ASSISTANT" >&2
    grep -Ein 'ALPHA_OS_DESKTOP|ALPHA_ASSISTANT_WINDOW' "$log" | tail -n 80 >&2 || true
    dump_boot_diagnostics
    stop_qemu
    return 1
  fi
  echo "[PASS] QEMU $mode confirmó escritorio visible antes de ALPHA ASSISTANT"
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
    dump_boot_diagnostics
    stop_qemu
    return 1
  fi
  echo "[PASS] QEMU $mode confirmó el medio Live y el SquashFS en /run/live/medium/live/filesystem.squashfs"
  # The user-facing failure was a blank desktop. A session marker alone
  # does not prove that the graphical desktop is actually visible. Require a
  # non-black post-login screenshot before declaring the ISO validated.
  if ! capture_screen "$monitor" "$LOG_DIR/$mode-openbox-desktop.ppm" wait-visible 2>&1 | tee "$LOG_DIR/$mode-desktop-capture.log"; then
    echo "[FAIL] QEMU $mode llegó a Openbox, pero la pantalla siguió negra tras 90 segundos" >&2
    echo "----- EVIDENCIA GRÁFICA / LIGHTDM / XORG -----" >&2
    grep -Ein 'ALPHA BOOT DIAGNOSTICS|Xorg|lightdm|openbox|pcmanfm|tint2|error|failed|\\(EE\\)' "$log" | tail -n 220 >&2 || true
    echo "----- ÚLTIMAS 160 LÍNEAS SERIAL -----" >&2
    tail -n 160 "$log" >&2 || true
    dump_boot_diagnostics
    stop_qemu
    return 1
  fi
  echo "[PASS] QEMU $mode capturó el escritorio visible después del inicio de Openbox"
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
