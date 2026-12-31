#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd -- "${1:?Uso: validate-project-runtime.sh <directorio-del-proyecto>}" && pwd)"
fail() { echo "[FAIL] $*" >&2; exit 1; }
pass() { echo "[PASS] $*"; }
need_file() { [[ -s "$ROOT/$1" ]] || fail "Falta archivo: $1"; pass "Archivo presente: $1"; }
PACKAGE_LIST_DIR="$ROOT/build/config/package-lists"
[[ -d "$PACKAGE_LIST_DIR" ]] || fail "No existe el directorio de listas de paquetes"
shopt -s nullglob
PACKAGE_LISTS=("$PACKAGE_LIST_DIR"/*.list.chroot)
if ((${#PACKAGE_LISTS[@]} == 0)); then fail "No existen listas *.list.chroot"; fi
need_package() {
  local package="$1"
  grep -R -Eq "^[[:space:]]*${package}([[:space:]]|$)" "${PACKAGE_LISTS[@]}" ||
    fail "Paquete no declarado: $package"
  pass "Paquete declarado: $package"
}
for file in \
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
  need_file "$file"
done
LIGHTDM="$ROOT/build/config/includes.chroot/etc/lightdm/lightdm.conf"
grep -Eq '^[[:space:]]*user-session=openbox[[:space:]]*$' "$LIGHTDM" || fail "LightDM no selecciona la sesión Openbox"
pass "LightDM selecciona Openbox"
grep -Eq '^[[:space:]]*greeter-session=lightdm-gtk-greeter[[:space:]]*$' "$LIGHTDM" || fail "LightDM no tiene lightdm-gtk-greeter configurado"
pass "Greeter GTK de LightDM configurado"
for package in lightdm lightdm-gtk-greeter openbox dbus xserver-xorg live-boot live-config-systemd systemd-sysv linux-image-amd64 python3 python3-tk python3-fastapi python3-uvicorn python3-httpx python3-pydantic-settings python3-dotenv bubblewrap; do
  need_package "$package"
done
ALPHA_OVERLAY=""
for candidate in "$ROOT/alpha-layer/config/includes.chroot" "${ROOT%/*}/alpha-layer/config/includes.chroot"; do
  if [[ -s "$candidate/usr/lib/alpha/alpha_native_assistant.py" ]]; then
    ALPHA_OVERLAY="$candidate"
    break
  fi
done
[[ -n "$ALPHA_OVERLAY" ]] || fail "Falta el asistente nativo en el overlay alpha-layer (se revisaron ambas ubicaciones del workspace)"
ALPHA_NATIVE_ASSISTANT="$ALPHA_OVERLAY/usr/lib/alpha/alpha_native_assistant.py"
pass "Asistente nativo presente en alpha-layer: $ALPHA_NATIVE_ASSISTANT"
pass "Asistente nativo presente en alpha-layer"
ALPHA_LAUNCHER="$ROOT/build/config/includes.chroot/usr/share/applications/alpha-assistant.desktop"
grep -Eq '^Exec=alpha-assistant([[:space:]]|$)' "$ALPHA_LAUNCHER" || fail "La entrada de escritorio no invoca alpha-assistant"
pass "Entrada de escritorio conectada a alpha-assistant"
ALPHA_RUNTIME="$ALPHA_OVERLAY/usr/bin/alpha-assistant"
grep -Eq '^exec /usr/bin/python3 /usr/lib/alpha/alpha_native_assistant\.py([[:space:]]|$)' "$ALPHA_RUNTIME" || fail "El lanzador alpha-assistant no inicia el núcleo nativo de ALPHA mediante Python"
[[ -x "$ALPHA_RUNTIME" ]] || fail "El lanzador alpha-assistant no conserva permiso de ejecución"
bash -n "$ALPHA_RUNTIME" || fail "El lanzador alpha-assistant contiene sintaxis inválida"
pass "Lanzador ejecutable y conectado a ALPHA ASSISTANT"
if grep -R -Eq '^[[:space:]]*(initscripts|sysvinit-core|live-config-sysvinit)[[:space:]]*$' "${PACKAGE_LISTS[@]}"; then
  fail "Se detectó un paquete SysV incompatible con el perfil systemd"
fi
pass "Sin paquetes SysV heredados en listas chroot"
for script in "$ROOT/scripts/build-iso.sh" "$ROOT/scripts/sync-desktop.sh" "$ROOT/tests/validate-project.sh"; do
  bash -n "$script" || fail "Sintaxis Bash inválida: $script"
done
pass "Sintaxis Bash de scripts del proyecto"
if command -v xmllint >/dev/null 2>&1; then
  xmllint --noout "$ROOT/desktop/sources/openbox/rc.xml"
  pass "XML Openbox válido"
else
  echo "[INFO] xmllint no está instalado; XML se validará cuando esté disponible."
fi
echo "[PASS] Validación estática de runtime completada; no sustituye el arranque QEMU/hardware."
