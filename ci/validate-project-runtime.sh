#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="${1:?Uso: validate-project-runtime.sh <directorio-del-proyecto>}"
fail() { echo "[FAIL] $*" >&2; exit 1; }
pass() { echo "[PASS] $*"; }
need_file() { [[ -s "$ROOT/$1" ]] || fail "Falta archivo: $1"; pass "Archivo presente: $1"; }
need_package() {
  local list="$ROOT/build/config/package-lists"
  grep -R -Eq "^[[:space:]]*$1([[:space:]]|$)" "$list"/*.list.chroot || fail "Paquete no declarado: $1"
  pass "Paquete declarado: $1"
}
for f in \
  build/config/includes.chroot/etc/lightdm/lightdm.conf \
  build/config/includes.chroot/etc/lightdm/lightdm.conf.d/50-alpha.conf \
  build/config/package-lists/base.list.chroot \
  build/config/package-lists/desktop.list.chroot \
  desktop/sources/openbox/autostart \
  desktop/sources/openbox/rc.xml \
  desktop/sources/tint2/tint2rc \
  desktop/sources/rofi/config.rasi \
  scripts/sync-desktop.sh; do
  need_file "$f"
done
LIGHTDM_DROPIN="$ROOT/build/config/includes.chroot/etc/lightdm/lightdm.conf.d/50-alpha.conf"
grep -Eq '^[[:space:]]*user-session=openbox[[:space:]]*
for pkg in lightdm slick-greeter openbox dbus xserver-xorg live-boot live-config-systemd systemd-sysv linux-image-amd64; do
  need_package "$pkg"
done
if grep -R -Eq '^[[:space:]]*lightdm-gtk-greeter([[:space:]]|$)' "$ROOT/build/config/package-lists"/*.list.chroot; then
  fail "El greeter GTK heredado sigue declarado"
fi
pass "Sin paquete heredado lightdm-gtk-greeter"
if grep -R -Eq '^[[:space:]]*(initscripts|sysvinit-core|live-config-sysvinit)[[:space:]]*$' "$ROOT/build/config/package-lists"/*.list.chroot; then
  fail "Se detectó un paquete SysV incompatible con el perfil systemd"
fi
pass "Sin paquetes SysV heredados en listas chroot"
bash -n "$ROOT/scripts/build-iso.sh" "$ROOT/scripts/sync-desktop.sh" "$ROOT/tests/validate-project.sh"
pass "Sintaxis Bash de scripts del proyecto"
if command -v xmllint >/dev/null 2>&1; then
  xmllint --noout "$ROOT/desktop/sources/openbox/rc.xml"
  pass "XML Openbox válido"
else
  echo "[INFO] xmllint no está instalado; XML se valida en el paso de CI si está disponible."
fi
echo "[INFO] Estas comprobaciones validan configuración y dependencias; no demuestran una sesión gráfica arrancada."
 "$LIGHTDM_DROPIN" || fail "LightDM no selecciona la sesión Openbox en 50-alpha.conf"
pass "LightDM selecciona Openbox mediante 50-alpha.conf"
grep -Eq '^[[:space:]]*greeter-session=slick-greeter[[:space:]]*
for pkg in lightdm slick-greeter openbox dbus xserver-xorg live-boot live-config-systemd systemd-sysv linux-image-amd64; do
  need_package "$pkg"
done
if grep -R -Eq '^[[:space:]]*lightdm-gtk-greeter([[:space:]]|$)' "$ROOT/build/config/package-lists"/*.list.chroot; then
  fail "El greeter GTK heredado sigue declarado"
fi
pass "Sin paquete heredado lightdm-gtk-greeter"
if grep -R -Eq '^[[:space:]]*(initscripts|sysvinit-core|live-config-sysvinit)[[:space:]]*$' "$ROOT/build/config/package-lists"/*.list.chroot; then
  fail "Se detectó un paquete SysV incompatible con el perfil systemd"
fi
pass "Sin paquetes SysV heredados en listas chroot"
bash -n "$ROOT/scripts/build-iso.sh" "$ROOT/scripts/sync-desktop.sh" "$ROOT/tests/validate-project.sh"
pass "Sintaxis Bash de scripts del proyecto"
if command -v xmllint >/dev/null 2>&1; then
  xmllint --noout "$ROOT/desktop/sources/openbox/rc.xml"
  pass "XML Openbox válido"
else
  echo "[INFO] xmllint no está instalado; XML se valida en el paso de CI si está disponible."
fi
echo "[INFO] Estas comprobaciones validan configuración y dependencias; no demuestran una sesión gráfica arrancada."
 "$LIGHTDM_DROPIN" || fail "LightDM no selecciona Slick Greeter en 50-alpha.conf"
pass "Slick Greeter seleccionado mediante 50-alpha.conf"
for pkg in lightdm slick-greeter openbox dbus xserver-xorg live-boot live-config-systemd systemd-sysv linux-image-amd64; do
  need_package "$pkg"
done
if grep -R -Eq '^[[:space:]]*lightdm-gtk-greeter([[:space:]]|$)' "$ROOT/build/config/package-lists"/*.list.chroot; then
  fail "El greeter GTK heredado sigue declarado"
fi
pass "Sin paquete heredado lightdm-gtk-greeter"
if grep -R -Eq '^[[:space:]]*(initscripts|sysvinit-core|live-config-sysvinit)[[:space:]]*$' "$ROOT/build/config/package-lists"/*.list.chroot; then
  fail "Se detectó un paquete SysV incompatible con el perfil systemd"
fi
pass "Sin paquetes SysV heredados en listas chroot"
bash -n "$ROOT/scripts/build-iso.sh" "$ROOT/scripts/sync-desktop.sh" "$ROOT/tests/validate-project.sh"
pass "Sintaxis Bash de scripts del proyecto"
if command -v xmllint >/dev/null 2>&1; then
  xmllint --noout "$ROOT/desktop/sources/openbox/rc.xml"
  pass "XML Openbox válido"
else
  echo "[INFO] xmllint no está instalado; XML se valida en el paso de CI si está disponible."
fi
echo "[INFO] Estas comprobaciones validan configuración y dependencias; no demuestran una sesión gráfica arrancada."
