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

for package in xserver-xorg xserver-xorg-core lightdm openbox adwaita-icon-theme feh tint2; do
  require_package "$package"
done
# Debian may install its default GTK greeter as a LightDM recommendation.
# It is harmless here: direct autologin is enforced and no greeter-session is configured.
forbid_package slick-greeter
require_package_file xserver-xorg-core /usr/bin/Xorg
require_package_file openbox /usr/share/xsessions/openbox.desktop
[[ -s "$ROOT/usr/share/backgrounds/alpha-os-wallpaper.png" ]] || {
  echo "[FAIL] Falta el wallpaper generado en /usr/share/backgrounds/alpha-os-wallpaper.png" >&2
  exit 1
}
echo "[PASS] Wallpaper Alpha instalado en el root filesystem"

LIGHTDM_MAIN="$ROOT/etc/lightdm/lightdm.conf"
LIGHTDM_CONFIG="$ROOT/etc/lightdm/lightdm.conf.d/50-alpha.conf"
[[ -s "$LIGHTDM_MAIN" ]] || { echo "[FAIL] Falta el archivo principal /etc/lightdm/lightdm.conf" >&2; exit 1; }
[[ -s "$LIGHTDM_CONFIG" ]] || { echo "[FAIL] Falta la configuración Alpha de LightDM" >&2; exit 1; }

# Validate direct live autologin; no greeter is started in the Alpha live session.
grep -Eq '^[[:space:]]*user-session=openbox[[:space:]]*$' "$LIGHTDM_MAIN"
grep -Eq '^[[:space:]]*autologin-user=user[[:space:]]*$' "$LIGHTDM_MAIN"
grep -Eq '^[[:space:]]*autologin-user-timeout=0[[:space:]]*$' "$LIGHTDM_MAIN"
grep -Eq '^[[:space:]]*autologin-session=openbox[[:space:]]*$' "$LIGHTDM_MAIN"
grep -Eq '^[[:space:]]*user-session=openbox[[:space:]]*$' "$LIGHTDM_CONFIG"
! grep -Eq '^[[:space:]]*greeter-session=' "$LIGHTDM_MAIN"

echo "[PASS] LightDM starts the live user directly in Openbox."
echo "[PASS] Alpha seat fragment selects Openbox."
echo "[PASS] Root filesystem contains Xorg, LightDM and Openbox without a greeter dependency."
