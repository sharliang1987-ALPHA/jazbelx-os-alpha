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
  # Service activation is not the same as a visible GTK greeter. Wait for PAM
  # to confirm that LightDM opened the greeter session before taking a frame.
  greeter_session=0
  for attempt in $(seq 1 90); do
    if grep -Eiq 'pam_unix\(lightdm-greeter:session\): session opened for user lightdm|Greeter connected version=' "$log"; then
      greeter_session=1
      break
    fi
    if ! kill -0 "$qemu_pid" 2>/dev/null; then break; fi
    sleep 2
  done
  if (( greeter_session == 0 )); then
    echo "[FAIL] QEMU $mode inició LightDM pero no abrió la sesión gráfica del greeter" >&2
    grep -n -A 220 -B 3 "ALPHA BOOT DIAGNOSTICS" "$log" >&2 || true
    tail -n 200 "$log" >&2 || true
    stop_qemu
    return 1
  fi
  # Give the greeter a short paint interval after its session is confirmed.
  sleep 8
  if ! capture_screen "$monitor" "$LOG_DIR/$mode-lightdm-greeter.ppm" allow-black 2>&1 | tee "$LOG_DIR/$mode-greeter-capture.log"; then
    echo "[FAIL] QEMU $mode no pudo guardar la captura del greeter" >&2
    stop_qemu
    return 1
  fi
  greeter_frame_black=0
  if grep -q "Captura negra; se conserva" "$LOG_DIR/$mode-greeter-capture.log"; then
    greeter_frame_black=1
  fi
  # Wait for the CI-only independent Tk/X11 client and capture its visible window.
  probe_ready=0
  for attempt in $(seq 1 90); do
    if grep -q 'ALPHA_X_PROBE_WINDOW_MAPPED=1' "$log"; then
      probe_ready=1
      break
    fi
    if grep -q 'ALPHA_X_PROBE_FAILED=' "$log"; then break; fi
    sleep 1
  done
  if (( probe_ready == 0 )); then
    echo "[FAIL] QEMU $mode no confirmó que un cliente X independiente pudiera mapear una ventana" >&2
    grep -n -A 30 -B 3 "ALPHA X PROBE" "$log" >&2 || true
    stop_qemu
    
    return 1
  fi
  if ! capture_screen "$monitor" "$LOG_DIR/$mode-x11-independent-probe.ppm"; then
    echo "[FAIL] QEMU $mode no pudo capturar la ventana X independiente" >&2
    stop_qemu
    
    return 1
  fi
  python3 - "$LOG_DIR/$mode-x11-independent-probe.ppm" <<'PYPROBE'
import re,sys
data=open(sys.argv[1],"rb").read()
m = re.match(rb"P6\s+(?:#.*\s+)*(\d+)\s+(\d+)\s+(\d+)\s", data)
if not m: raise SystemExit("[FAIL] PPM inválido en prueba X11")
w,h,mx=map(int,m.groups()); p=data[m.end():]
if mx!=255 or len(p)!=w*h*3: raise SystemExit("[FAIL] PPM incompleto")
stride=max(1,(w*h)//100000)
pink=0; total=0
for i in range(0,len(p)-2,3*stride):
    r,g,b=p[i:i+3]; total+=1
    if r>220 and g<45 and 120<b<220: pink+=1
ratio=pink/max(total,1)
print(f"[INFO] ALPHA X11 probe magenta pixels={pink}/{total} ({ratio:.3%})")
if ratio<0.005: raise SystemExit("[FAIL] No se detectó el área magenta de la ventana X independiente")
print("[PASS] Cliente X independiente dibujó una ventana visible")
PYPROBE
  # The second probe uses GTK3 directly, isolating GTK rendering from greeter-specific behavior.
  gtk_probe_ready=0
  for attempt in $(seq 1 30); do
    if grep -q 'ALPHA_GTK_PROBE_WINDOW_MAPPED=1' "$log"; then
      gtk_probe_ready=1
      break
    fi
    if grep -q 'ALPHA_GTK_PROBE_FAILED=' "$log"; then break; fi
    sleep 1
  done
  if (( gtk_probe_ready == 0 )); then
    echo "[FAIL] QEMU $mode no confirmó que una aplicación GTK3 independiente pudiera mapear una ventana" >&2
    grep -n -A 40 -B 3 "ALPHA X PROBE" "$log" >&2 || true
    stop_qemu
    return 1
  fi
  if ! capture_screen "$monitor" "$LOG_DIR/$mode-gtk3-independent-probe.ppm"; then
    echo "[FAIL] QEMU $mode no pudo capturar la ventana GTK3 independiente" >&2
    stop_qemu
    return 1
  fi
  python3 - "$LOG_DIR/$mode-gtk3-independent-probe.ppm" <<'PYGTK'
import re,sys
data=open(sys.argv[1],"rb").read()
m=re.match(rb"P6\s+(?:#.*\s+)*(\d+)\s+(\d+)\s+(\d+)\s",data)
if not m: raise SystemExit("[FAIL] PPM inválido en prueba GTK3")
w,h,mx=map(int,m.groups()); p=data[m.end():]
if mx!=255 or len(p)!=w*h*3: raise SystemExit("[FAIL] PPM incompleto en prueba GTK3")
stride=max(1,(w*h)//100000); pink=total=0
for i in range(0,len(p)-2,3*stride):
    r,g,b=p[i:i+3]; total+=1
    if r>220 and g<45 and 120<b<230: pink+=1
ratio=pink/max(total,1)
print(f"[INFO] ALPHA GTK3 probe magenta pixels={pink}/{total} ({ratio:.3%})")
if ratio<0.005: raise SystemExit("[FAIL] GTK3 independiente no produjo un frame magenta visible")
print("[PASS] Aplicación GTK3 independiente dibujó una ventana visible")
PYGTK
  if (( greeter_frame_black == 1 )); then
    echo "[FAIL] QEMU $mode: X11 y GTK3 independientes funcionan, pero el frame de LightDM GTK Greeter permanece negro" >&2
    echo "----- DIAGNÓSTICOS COMPLETOS DEL INVITADO -----" >&2
    grep -n -A 320 -B 3 "ALPHA BOOT DIAGNOSTICS" "$log" >&2 || true
    tail -n 240 "$log" >&2 || true
    stop_qemu
    return 1
  fi
  # The temporary X11 probe window can take keyboard focus. Wait until it closes before typing credentials into LightDM.
  probe_closed=0
  for attempt in $(seq 1 30); do
    if grep -q 'ALPHA_X_PROBE_WINDOW_CLOSED=1' "$log"; then
      probe_closed=1
      break
    fi
    if ! kill -0 "$qemu_pid" 2>/dev/null; then break; fi
    sleep 1
  done
  if (( probe_closed == 0 )); then
    echo "[FAIL] QEMU $mode no confirmó el cierre de la ventana temporal X11 antes del login" >&2
    grep -n -A 30 -B 3 "ALPHA X PROBE" "$log" >&2 || true
    stop_qemu
    
    return 1
  fi
  echo "[INFO] LightDM confirmado por serial; introduciendo credenciales Debian Live user/live"
  python3 - "$monitor" <<'PYMON'
import socket, sys, time
path = sys.argv[1]
def send(key):
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    s.settimeout(2)
    s.connect(path)
    try: s.recv(4096)
    except socket.timeout: pass
    s.sendall(("sendkey " + key + "\n").encode())
    time.sleep(0.22)
    try: s.recv(4096)
    except socket.timeout: pass
    s.close()
for key in ("u", "s", "e", "r", "ret", "l", "i", "v", "e", "ret"):
    send(key)
PYMON
  # Confirm LightDM PAM opened the graphical session. Do not accept a serial-getty login: it is unrelated to the display manager.
  login_ready=0
  for attempt in $(seq 1 60); do
    if grep -Eiq 'pam_unix\(lightdm:session\): session opened for user=user|ALPHA_OS_OPENBOX_SESSION_READY|JAZBELX_OPENBOX_SESSION_READY' "$log"; then
      login_ready=1
      break
    fi
    if ! kill -0 "$qemu_pid" 2>/dev/null; then break; fi
    sleep 2
  done
  if (( login_ready == 0 )); then
    echo "[FAIL] QEMU $mode no confirmó la sesión gráfica del usuario Debian Live 'user'" >&2
    tail -n 80 "$log" >&2 || true
    stop_qemu
    
    return 1
  fi
  # The desktop must render a different visible frame after authentication.
  desktop_ready=0
  for attempt in $(seq 1 45); do
    if capture_screen "$monitor" "$LOG_DIR/$mode-openbox-desktop.ppm" &&
       python3 - "$LOG_DIR/$mode-lightdm-greeter.ppm" "$LOG_DIR/$mode-openbox-desktop.ppm" <<'PYDIFF'
import re, sys
def read_ppm(path):
    data = open(path, "rb").read()
    m = re.match(rb"P6\s+(?:#.*\s+)*(\d+)\s+(\d+)\s+(\d+)\s", data)
    if not m: raise SystemExit(2)
    w, h, maximum = map(int, m.groups())
    if maximum != 255: raise SystemExit(2)
    pixels = data[m.end():]
    if len(pixels) != w * h * 3: raise SystemExit(2)
    return w, h, pixels
aw, ah, a = read_ppm(sys.argv[1])
bw, bh, b = read_ppm(sys.argv[2])
# The greeter and the user's X session can select different display modes.
# Compare both frames on the same normalized 64x64 sampling grid.
changed = 0
samples = 64 * 64
for gy in range(64):
    ay = round(gy * (ah - 1) / 63)
    by = round(gy * (bh - 1) / 63)
    for gx in range(64):
        ax = round(gx * (aw - 1) / 63)
        bx = round(gx * (bw - 1) / 63)
        pa = a[(ay * aw + ax) * 3:(ay * aw + ax) * 3 + 3]
        pb = b[(by * bw + bx) * 3:(by * bw + bx) * 3 + 3]
        if pa != pb: changed += 1
if changed < 100:
    raise SystemExit(1)
print(f"[PASS] La pantalla cambió tras el login ({changed}/{samples} muestras distintas; {aw}x{ah} -> {bw}x{bh})")
PYDIFF
    then
      desktop_ready=1
      break
    fi
    if ! kill -0 "$qemu_pid" 2>/dev/null; then break; fi
    sleep 3
  done
  if (( desktop_ready == 0 )); then
    echo "[FAIL] QEMU $mode no mostró un escritorio distinto del greeter después del login" >&2
    stop_qemu
    
    return 1
  fi
  # The graphical desktop has been captured and validated; stop the guest now.
  # Do not leave QEMU running until the 600-second safety timeout.
  stop_qemu
  echo "[INFO] QEMU $mode detenido después de validar la sesión gráfica."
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
if [[ "${ALPHA_DIAGNOSTIC_SKIP_UEFI:-0}" == "1" ]]; then
  echo "[INFO] UEFI omitido temporalmente: diagnóstico enfocado en greeter BIOS."
  UEFI_STATUS=0
else
  cp "$OVMF_VARS" "$LOG_DIR/UEFI_VARS.fd"
  UEFI_STATUS=0
  run_boot UEFI \
    -drive "if=pflash,format=raw,unit=0,readonly=on,file=$OVMF_CODE" \
    -drive "if=pflash,format=raw,unit=1,file=$LOG_DIR/UEFI_VARS.fd" || UEFI_STATUS=$?
fi
if (( BIOS_STATUS != 0 || UEFI_STATUS != 0 )); then
  echo "[FAIL] Resultado de arranque: BIOS=$BIOS_STATUS UEFI=$UEFI_STATUS" >&2
  exit 1
fi
if [[ "${ALPHA_DIAGNOSTIC_SKIP_UEFI:-0}" == "1" ]]; then
  echo "[PASS] Prueba de arranque BIOS en QEMU completada; UEFI omitido por configuración diagnóstica."
else
  echo "[PASS] Pruebas de arranque BIOS y UEFI en QEMU completadas"
fi
echo "[INFO] Esto verifica el escritorio Openbox en QEMU; el hardware físico requiere pruebas adicionales."
