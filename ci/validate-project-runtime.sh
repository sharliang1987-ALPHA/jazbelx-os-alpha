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
  build/config/package-lists/base.list.chroot \
  build/config/package-lists/desktop.list.chroot \
  desktop/sources/openbox/autostart \
  desktop/sources/openbox/rc.xml \
  desktop/sources/tint2/tint2rc \
  desktop/sources/rofi/config.rasi \
  scripts/sync-desktop.sh \
  build/config/includes.chroot/usr/bin/alpha-assistant \
  build/config/includes.chroot/usr/lib/alpha/assistant_app.py \
  build/config/includes.chroot/usr/lib/alpha/agent_runtime.py \
  build/config/includes.chroot/usr/lib/alpha/agent/alpha/main.py \
  build/config/includes.chroot/usr/lib/alpha/agent/alpha/github_repository.py \
  build/config/includes.chroot/usr/lib/alpha/agent/alpha/repository_analyzer.py \
  build/config/includes.chroot/usr/lib/alpha/agent/alpha/memory_archive.py \
  build/config/includes.chroot/usr/share/applications/alpha-assistant.desktop \
  build/config/includes.chroot/usr/lib/systemd/user/alpha-memory-compact.service \
  build/config/includes.chroot/usr/lib/systemd/user/alpha-memory-compact.timer \
  build/config/includes.chroot/etc/systemd/user/default.target.wants/alpha-memory-compact.timer; do
  need_file "$f"
done
LIGHTDM="$ROOT/build/config/includes.chroot/etc/lightdm/lightdm.conf"
grep -Eq '^[[:space:]]*user-session=openbox[[:space:]]*$' "$LIGHTDM" || fail "LightDM no selecciona la sesión Openbox"
pass "LightDM selecciona Openbox"
grep -Eq '^[[:space:]]*greeter-session=lightdm-gtk-greeter[[:space:]]*$' "$LIGHTDM" || fail "LightDM no tiene greeter configurado"
pass "Greeter de LightDM configurado"
for pkg in lightdm lightdm-gtk-greeter openbox dbus xserver-xorg live-boot live-config-systemd systemd-sysv linux-image-amd64 \
  python3 python3-tk python3-fastapi python3-uvicorn python3-httpx \
  python3-pydantic-settings python3-dotenv bubblewrap; do
  need_package "$pkg"
done
ALPHA_LAUNCHER="$ROOT/build/config/includes.chroot/usr/share/applications/alpha-assistant.desktop"
grep -Eq '^Exec=alpha-assistant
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
 "$ALPHA_LAUNCHER" || fail "El lanzador ALPHA ASSISTANT no invoca alpha-assistant"
pass "Lanzador de ALPHA ASSISTANT conectado al ejecutable del sistema"
ALPHA_RUNTIME="$ROOT/build/config/includes.chroot/usr/bin/alpha-assistant"
grep -Fq '/usr/lib/alpha/assistant_app.py' "$ALPHA_RUNTIME" || fail "El ejecutable alpha-assistant no apunta a la interfaz instalada"
[[ -x "$ALPHA_RUNTIME" ]] || fail "El ejecutable alpha-assistant no conserva permiso de ejecución"
pass "Ejecutable ALPHA conectado a la interfaz de escritorio y marcado ejecutable"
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
