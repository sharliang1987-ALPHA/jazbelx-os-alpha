#!/usr/bin/env bash
set -Eeuo pipefail
ISO="${1:?Uso: validate-iso-boot-media.sh <archivo.iso>}"
command -v xorriso >/dev/null 2>&1 || { echo "[FAIL] xorriso no está instalado" >&2; exit 1; }
[[ -s "$ISO" ]] || { echo "[FAIL] ISO inexistente o vacía: $ISO" >&2; exit 1; }
REPORT="$(mktemp)"
trap 'rm -f "$REPORT"' EXIT
xorriso -indev "$ISO" -report_el_torito plain >"$REPORT" 2>&1 || { cat "$REPORT"; exit 1; }
cat "$REPORT"
grep -Eiq 'BIOS|isolinux|syslinux' "$REPORT" || { echo "[FAIL] No se identificó entrada de arranque BIOS en el catálogo El Torito" >&2; exit 1; }
echo "[PASS] Entrada de arranque BIOS detectada en catálogo El Torito"
grep -Eiq 'UEFI|EFI' "$REPORT" || { echo "[FAIL] No se identificó entrada EFI/UEFI en el catálogo El Torito" >&2; exit 1; }
echo "[PASS] Entrada de arranque EFI/UEFI detectada en catálogo El Torito"
FONT_TMP="$(mktemp)"
trap 'rm -f "$REPORT" "$FONT_TMP"' EXIT
if ! xorriso -osirrox on -indev "$ISO" -extract /boot/grub/fonts/unicode.pf2 "$FONT_TMP" >/dev/null 2>&1; then
  echo "[FAIL] La ISO no contiene /boot/grub/fonts/unicode.pf2; GRUB no puede cargar su fuente." >&2
  exit 1
fi
test -s "$FONT_TMP" || { echo "[FAIL] La fuente GRUB extraída está vacía" >&2; exit 1; }
echo "[PASS] Fuente GRUB unicode.pf2 presente dentro de la ISO"
file "$FONT_TMP"
sha256sum "$ISO"
file "$ISO"
echo "[INFO] El catálogo confirma entradas de medio; no sustituye pruebas de arranque en QEMU ni hardware físico."
