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
  local status=0
  echo "[INFO] Iniciando prueba QEMU $mode (hasta 120 segundos)"
  timeout --signal=TERM 120s qemu-system-x86_64 \
    -machine accel=tcg \
    -m 2048 \
    -display none \
    -monitor none \
    -serial "file:$log" \
    -no-reboot \
    -cdrom "$ISO" \
    -boot order=d \
    "$@" || status=$?
  if [[ "$status" -ne 124 && "$status" -ne 137 ]]; then
    echo "[FAIL] QEMU $mode terminó inesperadamente con código $status" >&2
    [[ -f "$log" ]] && tail -n 100 "$log" >&2
    return 1
  fi
  if ! grep -Eiq 'Started .*Light Display Manager|Started lightdm\.service|Reached target .*Graphical Interface' "$log"; then
    echo "[FAIL] No se observó el inicio de LightDM/target gráfico en QEMU $mode" >&2
    [[ -f "$log" ]] && tail -n 160 "$log" >&2
    return 1
  fi
  echo "[PASS] QEMU $mode alcanzó el inicio del gestor gráfico"
  grep -Ei 'Light Display Manager|lightdm\.service|Graphical Interface' "$log" | tail -n 10 || true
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
