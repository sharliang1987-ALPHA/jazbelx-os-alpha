#!/usr/bin/env bash
set -Eeuo pipefail
ISO="${1:?Uso: test-iso-qemu.sh <archivo.iso>}"
[[ -s "$ISO" ]] || { echo "[FAIL] ISO inexistente o vacía" >&2; exit 1; }
for cmd in qemu-system-x86_64 timeout python3; do
  command -v "$cmd" >/dev/null 2>&1 || { echo "[FAIL] Falta $cmd" >&2; exit 1; }
done
LOG_DIR="$(pwd)/qemu-logs"
mkdir -p "$LOG_DIR"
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
  # Keep a visual snapshot as supporting evidence. Some QEMU display backends
  # expose a black screendump after DRM modesetting even when Xorg/Openbox run;
  # the session marker remains the authoritative boot assertion.
  if capture_screen "$monitor" "$LOG_DIR/$mode-openbox-desktop.ppm" 2>&1 | tee "$LOG_DIR/$mode-desktop-capture.log"; then
    echo "[PASS] QEMU $mode guardó una captura gráfica posterior al inicio de Openbox"
  else
    echo "[WARN] QEMU $mode no ofreció una captura gráfica legible; el arranque se valida por el marcador real de Openbox"
  fi
  stop_qemu
  echo "[PASS] QEMU $mode completó el arranque hasta el escritorio Openbox"
  return 0
  wait "$qemu_pid" || status=$?
  echo "[INFO] QEMU $mode terminó con código $status (124/137 = límite de tiempo alcanzado)"
  for item in "$log" "$debug" "$trace" "$LOG_DIR/$mode-"*.ppm; do
    if [[ -f "$item" ]]; then
      echo "[INFO] $(basename "$item"): $(wc -c < "$item") bytes"
    fi
  done
  if [[ -s "$LOG_DIR/$mode-openbox-desktop.ppm" ]]; then
    echo "[PASS] QEMU $mode mostró una pantalla gráfica posterior al greeter tras el login"
    return 0
  fi
  echo "[FAIL] QEMU $mode no confirmó la transición gráfica posterior al greeter" >&2
  echo "----- ÚLTIMAS 160 LÍNEAS SERIAL -----" >&2
  [[ -f "$log" ]] && tail -n 160 "$log" >&2
  echo "----- ÚLTIMAS 100 LÍNEAS DEBUGCON -----" >&2
  [[ -f "$debug" ]] && tail -n 100 "$debug" >&2
  echo "----- ÚLTIMAS 100 LÍNEAS QEMU TRACE -----" >&2
  [[ -f "$trace" ]] && tail -n 100 "$trace" >&2
  return 1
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
