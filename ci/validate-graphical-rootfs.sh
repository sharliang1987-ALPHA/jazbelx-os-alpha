#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="${1:-}"
if [[ -z "$ROOT" || ! -d "$ROOT/var/lib/dpkg" ]]; then
  echo "Uso: validate-graphical-rootfs.sh <ruta-al-chroot>" >&2
  exit 2
fi
ROOT="$(realpath "$ROOT")"
ADMINDIR="$ROOT/var/lib/dpkg"

require_package() {
  local package="$1" status
  status="$(dpkg-query --admindir="$ADMINDIR" -W -f='${db:Status-Status}' "$package" 2>/dev/null || true)"
  if [[ "$status" != "installed" ]]; then
    echo "[FAIL] Paquete no instalado en la imagen: $package (estado: ${status:-ausente})" >&2
    return 1
  fi
  echo "[PASS] Paquete instalado: $package"
}

forbid_package() {
  local package="$1" status
  status="$(dpkg-query --admindir="$ADMINDIR" -W -f='${db:Status-Status}' "$package" 2>/dev/null || true)"
  if [[ "$status" == "installed" ]]; then
    echo "[FAIL] Paquete heredado no permitido en la imagen: $package" >&2
    return 1
  fi
  echo "[PASS] Paquete heredado ausente: $package"
}

require_package_file() {
  local package="$1" suffix="$2" listed candidate found=0 target
  while IFS= read -r listed; do
    [[ "$listed" == "$suffix" || "$listed" == *"$suffix" ]] || continue
    candidate="$ROOT$listed"
    if [[ -e "$candidate" || -L "$candidate" ]]; then
      if [[ -L "$candidate" ]]; then
        target="$(readlink "$candidate")"
        if [[ "$target" == /* ]]; then
          [[ -e "$ROOT$target" ]] || continue
        else
          [[ -e "$(dirname "$candidate")/$target" ]] || continue
        fi
      fi
      echo "[PASS] Archivo de $package: $listed"
      found=1
      break
    fi
  done < <(dpkg-query --admindir="$ADMINDIR" -L "$package")
  if (( found == 0 )); then
    echo "[FAIL] No existe en la imagen un archivo de $package que coincida con $suffix" >&2
    return 1
  fi
}

for package in xserver-xorg xserver-xorg-core lightdm slick-greeter openbox gnome-themes-extra-data adwaita-icon-theme; do
  require_package "$package"
done
forbid_package lightdm-gtk-greeter

require_package_file xserver-xorg-core /usr/bin/Xorg
require_package_file slick-greeter /usr/share/xgreeters/slick-greeter.desktop
require_package_file openbox /usr/share/xsessions/openbox.desktop

LIGHTDM_MAIN="$ROOT/etc/lightdm/lightdm.conf"
LIGHTDM_CONFIG="$ROOT/etc/lightdm/lightdm.conf.d/50-alpha.conf"
GREETER_CONFIG="$ROOT/etc/lightdm/slick-greeter.conf"
[[ -s "$LIGHTDM_MAIN" ]] || { echo "[FAIL] Falta el archivo principal /etc/lightdm/lightdm.conf" >&2; exit 1; }
[[ -s "$LIGHTDM_CONFIG" ]] || { echo "[FAIL] Falta la configuración Alpha de LightDM" >&2; exit 1; }
[[ -s "$GREETER_CONFIG" ]] || { echo "[FAIL] Falta la configuración Slick Greeter" >&2; exit 1; }

# LightDM reads its main config after configuration fragments. Validate the
# final effective seat settings there, not only the earlier 50-alpha fragment.
grep -Eq '^[[:space:]]*greeter-session=slick-greeter[[:space:]]*grep -Fqx "show-manual-login=true" "$GREETER_CONFIG"
grep -Fqx "draw-user-backgrounds=false" "$GREETER_CONFIG"

echo "[PASS] Configuración Alpha de LightDM y Slick Greeter presente en el root filesystem."
echo "[PASS] Root filesystem contiene Xorg, LightDM, Slick Greeter y sesión Openbox."
echo "[PASS] LightDM selecciona Slick Greeter y Openbox mediante sus entradas reales."
 "$LIGHTDM_MAIN"
grep -Eq '^[[:space:]]*user-session=openbox[[:space:]]*grep -Fqx "show-manual-login=true" "$GREETER_CONFIG"
grep -Fqx "draw-user-backgrounds=false" "$GREETER_CONFIG"

echo "[PASS] Configuración Alpha de LightDM y Slick Greeter presente en el root filesystem."
echo "[PASS] Root filesystem contiene Xorg, LightDM, Slick Greeter y sesión Openbox."
echo "[PASS] LightDM selecciona Slick Greeter y Openbox mediante sus entradas reales."
 "$LIGHTDM_MAIN"
! grep -Eq '^[[:space:]]*greeter-session=lightdm-gtk-greeter[[:space:]]*grep -Fqx "show-manual-login=true" "$GREETER_CONFIG"
grep -Fqx "draw-user-backgrounds=false" "$GREETER_CONFIG"

echo "[PASS] Configuración Alpha de LightDM y Slick Greeter presente en el root filesystem."
echo "[PASS] Root filesystem contiene Xorg, LightDM, Slick Greeter y sesión Openbox."
echo "[PASS] LightDM selecciona Slick Greeter y Openbox mediante sus entradas reales."
 "$LIGHTDM_MAIN"
grep -Eq '^[[:space:]]*greeter-session=slick-greeter[[:space:]]*grep -Fqx "show-manual-login=true" "$GREETER_CONFIG"
grep -Fqx "draw-user-backgrounds=false" "$GREETER_CONFIG"

echo "[PASS] Configuración Alpha de LightDM y Slick Greeter presente en el root filesystem."
echo "[PASS] Root filesystem contiene Xorg, LightDM, Slick Greeter y sesión Openbox."
echo "[PASS] LightDM selecciona Slick Greeter y Openbox mediante sus entradas reales."
 "$LIGHTDM_CONFIG"
grep -Eq '^[[:space:]]*user-session=openbox[[:space:]]*grep -Fqx "show-manual-login=true" "$GREETER_CONFIG"
grep -Fqx "draw-user-backgrounds=false" "$GREETER_CONFIG"

echo "[PASS] Configuración Alpha de LightDM y Slick Greeter presente en el root filesystem."
echo "[PASS] Root filesystem contiene Xorg, LightDM, Slick Greeter y sesión Openbox."
echo "[PASS] LightDM selecciona Slick Greeter y Openbox mediante sus entradas reales."
 "$LIGHTDM_CONFIG"
grep -Fqx "show-manual-login=true" "$GREETER_CONFIG"
grep -Fqx "draw-user-backgrounds=false" "$GREETER_CONFIG"

echo "[PASS] Configuración Alpha de LightDM y Slick Greeter presente en el root filesystem."
echo "[PASS] Root filesystem contiene Xorg, LightDM, Slick Greeter y sesión Openbox."
echo "[PASS] LightDM selecciona Slick Greeter y Openbox mediante sus entradas reales."
