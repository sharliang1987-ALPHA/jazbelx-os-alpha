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
  python3 - "$socket" "$output" <<'PY'
import os, re, socket, sys, time
sock_path, output = sys.argv[1:3]
deadline = time.time() + 20
while time.time() < deadline:
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(2)
        s.connect(sock_path)
        try: s.recv(4096)
        except (socket.timeout, BlockingIOError): pass
        s.sendall(("screendump " + output + "\n").encode())
        time.sleep(.5)
        try: s.recv(4096)
        except (socket.timeout, BlockingIOError): pass
        s.close()
        if os.path.isfile(output) and os.path.getsize(output) > 1000:
            data = open(output, "rb").read()
            m = re.match(rb"P6\s+(?:#.*\s+)*(\d+)\s+(\d+)\s+(\d+)\s", data)
            if not m: raise SystemExit("[FAIL] Captura PPM inválida")
            pixels = data[m.end():]
            if len(pixels) != int(m.group(1))*int(m.group(2))*3: raise SystemExit("[FAIL] Captura incompleta")
            stride = max(1, len(pixels)//50000)
            lit = sum(v > 8 for v in pixels[::stride])
            if lit < 100: raise SystemExit("[FAIL] Pantalla negra")
            print("[PASS] Captura visible guardada: " + output)
            raise SystemExit(0)
    except (OSError, TimeoutError):
        time.sleep(1)
print("[FAIL] No se pudo capturar pantalla desde QEMU")
raise SystemExit(1)
PY
}
run_boot() {
  local mode="$1"; shift
  local log="$LOG_DIR/$mode.serial.log"
  local debug="$LOG_DIR/$mode.debugcon.log"
  local monitor="$LOG_DIR/$mode.monitor.sock"
  rm -f "$log" "$debug" "$monitor" "$LOG_DIR/$mode-"*.ppm
  echo "[INFO] Arranque QEMU $mode: Debian live → LightDM autologin → Openbox"
  setsid timeout --signal=TERM --kill-after=10s 420s xvfb-run -a qemu-system-x86_64 \
    -machine accel=tcg -m 2048 -display sdl \
    -monitor "unix:$monitor,server,nowait" \
    -serial "file:$log" -debugcon "file:$debug" \
    -global isa-debugcon.iobase=0xe9 -no-reboot \
    -cdrom "$ISO" -boot order=d "$@" &
  local pid=$!
  stop_qemu() {
    kill -- "-$pid" 2>/dev/null || kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
  }
  sleep 10
  if ! kill -0 "$pid" 2>/dev/null; then
    echo "[FAIL] QEMU $mode terminó antes de iniciar el sistema" >&2
    tail -n 100 "$log" >&2 || true
    return 1
  fi
  python3 - "$monitor" <<'PYMON'
import socket,sys,time
s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); s.settimeout(3)
try:
 s.connect(sys.argv[1])
 try: s.recv(4096)
 except socket.timeout: pass
 s.sendall(b"sendkey ret\n"); time.sleep(.2)
 s.close()
except OSError: pass
PYMON
  lightdm=0
  for _ in $(seq 1 180); do
    if grep -Eiq 'Started lightdm\.service|Started Light Display Manager' "$log"; then lightdm=1; break; fi
    if ! kill -0 "$pid" 2>/dev/null; then break; fi
    sleep 2
  done
  if (( lightdm == 0 )); then
    echo "[FAIL] $mode no alcanzó LightDM; revisar firmware/medio/kernel" >&2
    tail -n 160 "$log" >&2 || true
    stop_qemu
    return 1
  fi
  echo "[PASS] $mode inició LightDM"
  session=0
  for _ in $(seq 1 90); do
    if grep -Eiq 'pam_unix\(lightdm(-autologin)?:session\): session opened for user[ =]user' "$log"; then session=1; break; fi
    if ! kill -0 "$pid" 2>/dev/null; then break; fi
    sleep 2
  done
  if (( session == 0 )); then
    echo "[FAIL] $mode no abrió la sesión live de usuario" >&2
    tail -n 160 "$log" >&2 || true
    stop_qemu
    return 1
  fi
  echo "[PASS] $mode inició sesión live de usuario"
  # A PAM session and a non-black frame do not prove that the desktop process exists.
  # Wait for the guest-side diagnostic snapshot and require a real Openbox process.
  desktop_process=0
  for _ in $(seq 1 15); do
    if sed -n '/ALPHA BOOT DIAGNOSTICS: processes/,/ALPHA BOOT DIAGNOSTICS: display sockets/p' "$log" |
       grep -Eiq '(^|[[:space:]/])openbox([[:space:]]|$)'; then
      desktop_process=1
      break
    fi
    if ! kill -0 "$pid" 2>/dev/null; then break; fi
    sleep 2
  done
  if (( desktop_process == 0 )); then
    echo "[FAIL] $mode abrió PAM pero no se confirmó un proceso Openbox real" >&2
    tail -n 180 "$log" >&2 || true
    stop_qemu
    return 1
  fi
  echo "[PASS] $mode confirmó proceso Openbox en la sesión live"
  autostart_ready=0
  for _ in $(seq 1 10); do
    if grep -Fq 'ALPHA_OS_OPENBOX_SESSION_READY' "$log"; then autostart_ready=1; break; fi
    if ! kill -0 "$pid" 2>/dev/null; then break; fi
    sleep 2
  done
  if (( autostart_ready == 0 )); then
    echo "[FAIL] $mode Openbox inició, pero su autostart de escritorio no confirmó ejecución" >&2
    tail -n 180 "$log" >&2 || true
    stop_qemu
    return 1
  fi
  echo "[PASS] $mode ejecutó el autostart del escritorio"
  if ! capture_screen "$monitor" "$LOG_DIR/$mode-openbox-desktop.ppm"; then
    echo "[FAIL] $mode no mostró una pantalla gráfica utilizable" >&2
    tail -n 120 "$log" >&2 || true
    stop_qemu
    return 1
  fi
  stop_qemu
  echo "[PASS] $mode completó el arranque hasta Openbox"
}
run_boot BIOS
OVMF_CODE=""
OVMF_VARS=""
for candidate in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/ovmf/OVMF_CODE.fd /usr/share/edk2/ovmf/OVMF_CODE_4M.fd; do
  [[ -s "$candidate" ]] && { OVMF_CODE="$candidate"; break; }
done
for candidate in /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd /usr/share/edk2/ovmf/OVMF_VARS_4M.fd /usr/share/edk2/ovmf/OVMF_VARS.fd; do
  [[ -s "$candidate" ]] && { OVMF_VARS="$candidate"; break; }
done
[[ -n "$OVMF_CODE" && -n "$OVMF_VARS" ]] || { echo "[FAIL] No se encontraron archivos OVMF CODE/VARS" >&2; exit 1; }
cp "$OVMF_VARS" "$LOG_DIR/UEFI_VARS.fd"
run_boot UEFI -drive "if=pflash,format=raw,unit=0,readonly=on,file=$OVMF_CODE" -drive "if=pflash,format=raw,unit=1,file=$LOG_DIR/UEFI_VARS.fd"
echo "[PASS] BIOS y UEFI arrancan hasta el escritorio Openbox."
