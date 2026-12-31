#!/usr/bin/env bash
set -Eeuo pipefail
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
VALIDATOR="$REPO_ROOT/ci/validate-project-runtime.sh"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
ROOT="$TMP/project"
mkdir -p "$ROOT/alpha-layer/config/includes.chroot/usr/lib/alpha" "$ROOT/alpha-layer/config/includes.chroot/usr/bin" "$ROOT/build/config/includes.chroot/etc/lightdm" "$ROOT/build/config/includes.chroot/usr/bin" "$ROOT/build/config/includes.chroot/usr/lib/alpha/agent/alpha" "$ROOT/build/config/includes.chroot/usr/share/applications" "$ROOT/build/config/includes.chroot/usr/lib/systemd/user" "$ROOT/build/config/includes.chroot/etc/systemd/user/default.target.wants" "$ROOT/build/config/package-lists" "$ROOT/desktop/sources/openbox" "$ROOT/desktop/sources/tint2" "$ROOT/desktop/sources/rofi" "$ROOT/scripts" "$ROOT/tests"
cat > "$ROOT/build/config/includes.chroot/etc/lightdm/lightdm.conf" <<'EOF'
[Seat:*]
greeter-session=lightdm-gtk-greeter
user-session=openbox
EOF
cat > "$ROOT/build/config/includes.chroot/usr/share/applications/alpha-assistant.desktop" <<'EOF'
[Desktop Entry]
Type=Application
Name=ALPHA ASSISTANT
Exec=alpha-assistant
EOF
cat > "$ROOT/build/config/includes.chroot/usr/bin/alpha-assistant" <<'EOF'
#!/bin/sh
set -eu
exec /usr/bin/python3 /usr/lib/alpha/assistant_app.py "$@"
EOF
chmod 755 "$ROOT/build/config/includes.chroot/usr/bin/alpha-assistant"
cat > "$ROOT/alpha-layer/config/includes.chroot/usr/bin/alpha-assistant" <<'EOF'
#!/bin/sh
set -eu
exec /usr/bin/python3 /usr/lib/alpha/alpha_native_assistant.py "$@"
EOF
chmod 755 "$ROOT/alpha-layer/config/includes.chroot/usr/bin/alpha-assistant"
printf '# native assistant fixture\n' > "$ROOT/alpha-layer/config/includes.chroot/usr/lib/alpha/alpha_native_assistant.py"
for file in "$ROOT/build/config/includes.chroot/usr/lib/alpha/assistant_app.py" "$ROOT/build/config/includes.chroot/usr/lib/alpha/agent_runtime.py" "$ROOT/build/config/includes.chroot/usr/lib/alpha/agent/alpha/main.py" "$ROOT/build/config/includes.chroot/usr/lib/alpha/agent/alpha/github_repository.py" "$ROOT/build/config/includes.chroot/usr/lib/alpha/agent/alpha/repository_analyzer.py" "$ROOT/build/config/includes.chroot/usr/lib/alpha/agent/alpha/memory_archive.py" "$ROOT/build/config/includes.chroot/usr/lib/systemd/user/alpha-memory-compact.service" "$ROOT/build/config/includes.chroot/usr/lib/systemd/user/alpha-memory-compact.timer" "$ROOT/build/config/includes.chroot/etc/systemd/user/default.target.wants/alpha-memory-compact.timer" "$ROOT/build/config/package-lists/base.list.chroot" "$ROOT/build/config/package-lists/desktop.list.chroot" "$ROOT/desktop/sources/openbox/autostart" "$ROOT/desktop/sources/openbox/rc.xml" "$ROOT/desktop/sources/tint2/tint2rc" "$ROOT/desktop/sources/rofi/config.rasi" "$ROOT/scripts/build-iso.sh" "$ROOT/scripts/sync-desktop.sh" "$ROOT/tests/validate-project.sh"; do
  printf '# fixture\n' > "$file"
done
printf '%s\n' '<openbox_config/>' > "$ROOT/desktop/sources/openbox/rc.xml"
cat > "$ROOT/build/config/package-lists/alpha.list.chroot" <<'EOF'
lightdm
lightdm-gtk-greeter
openbox
dbus
xserver-xorg
live-boot
live-config-systemd
systemd-sysv
linux-image-amd64
python3
python3-tk
python3-fastapi
python3-uvicorn
python3-httpx
python3-pydantic-settings
python3-dotenv
bubblewrap
EOF
bash -n "$VALIDATOR"
bash "$VALIDATOR" "$ROOT" > "$TMP/pass.log"
grep -Fq '[PASS] Validación estática de runtime completada' "$TMP/pass.log"
echo "[PASS] Fixture válido aceptado"
sed -i 's/^Exec=alpha-assistant$/Exec=missing-alpha-command/' "$ROOT/build/config/includes.chroot/usr/share/applications/alpha-assistant.desktop"
if bash "$VALIDATOR" "$ROOT" > "$TMP/invalid-launcher.log" 2>&1; then
  echo "[FAIL] El validador aceptó un lanzador de escritorio incorrecto" >&2; exit 1
fi
grep -Fq 'La entrada de escritorio no invoca alpha-assistant' "$TMP/invalid-launcher.log"
echo "[PASS] Fixture con lanzador incorrecto rechazado"
sed -i 's/^Exec=missing-alpha-command$/Exec=alpha-assistant/' "$ROOT/build/config/includes.chroot/usr/share/applications/alpha-assistant.desktop"
printf 'sysvinit-core\n' >> "$ROOT/build/config/package-lists/alpha.list.chroot"
if bash "$VALIDATOR" "$ROOT" > "$TMP/legacy-init.log" 2>&1; then
  echo "[FAIL] El validador aceptó paquetes SysV incompatibles" >&2; exit 1
fi
grep -Fq 'paquete SysV incompatible' "$TMP/legacy-init.log"
echo "[PASS] Fixture con paquete SysV rechazado"
