#!/usr/bin/env bash
set -Eeuo pipefail
ISO="${1:?Uso: test-iso-qemu.sh <archivo.iso>}"
[[ -s "$ISO" ]] || { echo "[FAIL] ISO inexistente o vacía" >&2; exit 1; }
for cmd in qemu-system-x86_64 timeout; do
  command -v "$cmd" >/dev/null 2>&1 || { echo "[FAIL] Falta $cmd" >&2; exit 1; }
done
LOG_DIR="$(pwd)/qemu-logs"
mkdir -p "$LOG_DIR"
run_boot() {
  local mode="$1"; shift
  local log="$LOG_DIR/$mode.serial.log"
  local debug="$LOG_DIR/$mode.debugcon.log"
  local trace="$LOG_DIR/$mode.qemu-trace.log"
  local status=0
  rm -f "$log" "$debug" "$trace"
  echo "[INFO] Iniciando prueba QEMU $mode (hasta 120 segundos)"
  timeout --signal=TERM 120s qemu-system-x86_64 \
    -machine accel=tcg \
    -m 2048 \
    -display none \
    -monitor none \
    -serial "file:$log" \
    -debugcon "file:$debug" \
    -global isa-debugcon.iobase=0xe9 \
    -d guest_errors,cpu_reset \
    -D "$trace" \
    -no-reboot \
    -cdrom "$ISO" \
    -boot order=d \
    "$@" || status=$?
  echo "[INFO] QEMU $mode terminó con código $status (124/137 = límite de tiempo alcanzado)"
  for item in "$log" "$debug" "$trace"; do
    if [[ -f "$item" ]]; then
      echo "[INFO] $(basename "$item"): $(wc -c < "$item") bytes"
    else
      echo "[WARN] No se generó $(basename "$item")"
    fi
  done
  if grep -Eiq 'Started .*Light Display Manager|Started lightdm\.service|Reached target .*Graphical Interface' "$log"; then
    echo "[PASS] QEMU $mode alcanzó el inicio del gestor gráfico"
    grep -Ei 'Light Display Manager|lightdm\.service|Graphical Interface' "$log" | tail -n 10 || true
    return 0
  fi
  echo "[FAIL] QEMU $mode no confirmó el inicio gráfico" >&2
  echo "----- ÚLTIMAS 160 LÍNEAS SERIAL -----" >&2
  [[ -f "$log" ]] && tail -n 160 "$log" >&2
  echo "----- ÚLTIMAS 100 LÍNEAS DEBUGCON -----" >&2
  [[ -f "$debug" ]] && tail -n 100 "$debug" >&2
  echo "----- ÚLTIMAS 100 LÍNEAS QEMU TRACE -----" >&2
  [[ -f "$trace" ]] && tail -n 100 "$trace" >&2
  return 1
}
run_boot BIOS
OVMF_CODE=""
for candidate in /usr/share/OVMF/OVMF_CODE.fd /usr/share/OVMF/OVMF_CODE_4M.fd /usr/share/edk2/ovmf/OVMF_CODE.fd; do
  if [[ -s "$candidate" ]]; then OVMF_CODE="$candidate"; break; fi
done
[[ -n "$OVMF_CODE" ]] || { echo "[FAIL] No se encontró firmware OVMF para UEFI" >&2; exit 1; }
run_boot UEFI -bios "$OVMF_CODE"
echo "[PASS] Pruebas de arranque BIOS y UEFI en QEMU completadas"
echo "[INFO] Esto verifica el arranque hasta LightDM; la interacción gráfica Openbox y el hardware físico requieren pruebas adicionales."
