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
# The Live session must prove that the compressed root filesystem is mounted
# at the canonical live-boot path, not merely that the desktop process started.
LIVE_MEDIA_SQUASHFS="/run/live/medium/live/filesystem.squashfs"
# Keep the expected mount-path evidence literal so static validation can verify it.
LIVE_MEDIA_READY_MARKER="ALPHA_LIVE_MEDIA_SQUASHFS_READY path=/run/live/medium/live/filesystem.squashfs"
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
import socket, sys, time, os, re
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
            match = re.match(rb"P6\s+(?:#.*\s+)*(\d+)\s+(\d+)\s+(\d+)\s", data)
            if not match:
                print("[FAIL] Captura no es un PPM P6 válido: " + output); sys.exit(1)
            pixels = data[match.end():]
            stride = max(1, len(pixels) // 50000)
            nonblack = sum(value != 0 for value in pixels[::stride])
            if nonblack < 20:
                print("[FAIL] Captura negra: " + output); sys.exit(1)
            print("[PASS] Captura gráfica no negra: " + output); sys.exit(0)
        if "Error" in response: print("[WARN] QEMU screendump: " + response.strip())
        time.sleep(1)
    except (OSError, TimeoutError): time.sleep(1)
print("[FAIL] No se pudo capturar pantalla desde el monitor QEMU"); sys.exit(1)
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
    -machine accel=tcg -cpu core2duo -smp 2 -m 3072 -display sdl \
    -monitor "unix:$monitor,server,nowait" -serial "file:$log" -debugcon "file:$debug" \
    -global isa-debugcon.iobase=0xe9 -d guest_errors,cpu_reset -D "$trace" \
    -no-reboot -cdrom "$ISO" -boot order=d "$@" &
  local qemu_pid=$!
  stop_qemu() {
    kill -- "-$qemu_pid" 2>/dev/null || kill "$qemu_pid" 2>/dev/null || true
    wait "$qemu_pid" 2>/dev/null || true
  }
  sleep 8
  if kill -0 "$qemu_pid" 2>/dev/null; then
    capture_screen "$monitor" "$LOG_DIR/$mode-before-key.ppm" || { stop_qemu; return 1; }
    python3 - "$monitor" <<'PYMON'
import socket, sys, time
s=socket.socket(socket.AF_UNIX,socket.SOCK_STREAM); s.settimeout(3); s.connect(sys.argv[1])
try: s.recv(4096)
except socket.timeout: pass
s.sendall(b"sendkey ret\n"); time.sleep(0.2)
try: s.recv(4096)
except socket.timeout: pass
s.close()
PYMON
  fi
  wait_marker() {
    marker="$1"
    for attempt in $(seq 1 180); do
      # A missing-media marker is an explicit negative result, not a timeout.
      # Check it before accepting READY so a contradictory log can never pass.
      if [[ "$marker" == "$LIVE_MEDIA_READY_MARKER" ]] && grep -Fq 'ALPHA_LIVE_MEDIA_SQUASHFS_MISSING' "$log"; then
        echo "[FAIL] QEMU $mode detectó que falta el SquashFS del medio Live:" >&2
        grep -F 'ALPHA_LIVE_MEDIA_SQUASHFS_MISSING' "$log" >&2 || true
        return 1
      fi
      grep -Fq "$marker" "$log" && return 0
      kill -0 "$qemu_pid" 2>/dev/null || break
      sleep 2
    done
    return 1
  }
  if ! wait_marker 'Started lightdm.service' && ! wait_marker 'Started Light Display Manager'; then
    echo "[FAIL] QEMU $mode no registró el inicio de LightDM" >&2
    tail -n 200 "$log" >&2 || true; stop_qemu; return 1
  fi
  for marker in ALPHA_OS_PCFM_DESKTOP_VISIBLE ALPHA_OS_TINT2_PANEL_VISIBLE ALPHA_OS_OPENBOX_SESSION_READY "$LIVE_MEDIA_READY_MARKER"; do
    if ! wait_marker "$marker"; then
      echo "[FAIL] QEMU $mode no confirmó ventana visible / sesión: $marker" >&2
      grep -Ein 'lightdm|openbox|Xorg|pcmanfm|tint2|visible|failed|error' "$log" | tail -n 180 >&2 || true
      stop_qemu; return 1
    fi
    echo "[PASS] QEMU $mode confirmó $marker"
  done
  if ! capture_screen "$monitor" "$LOG_DIR/$mode-openbox-desktop.ppm"; then
    echo "[FAIL] QEMU $mode no ofreció captura gráfica legible" >&2
    stop_qemu; return 1
  fi
  stop_qemu
  echo "[PASS] QEMU $mode completó el arranque hasta las ventanas del escritorio"
}
BIOS_STATUS=0
run_boot BIOS || BIOS_STATUS=$?
OVMF_CODE=""; OVMF_VARS=""
for candidate in /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/OVMF/OVMF_CODE.fd /usr/share/edk2/ovmf/OVMF_CODE.fd /usr/share/edk2/ovmf/OVMF_CODE_4M.fd; do
  [[ -s "$candidate" ]] && { OVMF_CODE="$candidate"; break; }
done
for candidate in /usr/share/OVMF/OVMF_VARS_4M.fd /usr/share/OVMF/OVMF_VARS.fd /usr/share/edk2/ovmf/OVMF_VARS.fd /usr/share/edk2/ovmf/OVMF_VARS_4M.fd; do
  [[ -s "$candidate" ]] && { OVMF_VARS="$candidate"; break; }
done
if [[ -z "$OVMF_CODE" || -z "$OVMF_VARS" ]]; then
  echo "[FAIL] No se encontraron ambos archivos OVMF CODE/VARS" >&2
  find /usr/share -type f -iname '*OVMF*' -print >&2 || true
  exit 1
fi
cp "$OVMF_VARS" "$LOG_DIR/UEFI_VARS.fd"
UEFI_STATUS=0
run_boot UEFI -drive "if=pflash,format=raw,unit=0,readonly=on,file=$OVMF_CODE" -drive "if=pflash,format=raw,unit=1,file=$LOG_DIR/UEFI_VARS.fd" || UEFI_STATUS=$?
if (( BIOS_STATUS != 0 || UEFI_STATUS != 0 )); then
  echo "[FAIL] Resultado de arranque: BIOS=$BIOS_STATUS UEFI=$UEFI_STATUS" >&2; exit 1
fi
echo "[PASS] Pruebas de arranque BIOS y UEFI en QEMU completadas"
echo "[INFO] La prueba comprueba ventanas X11 visibles; no sustituye validación física."
