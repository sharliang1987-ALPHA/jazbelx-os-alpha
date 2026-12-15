#!/usr/bin/env bash
set -Eeuo pipefail

readonly INSTALL_ROOT="/opt/alpha-agent"
readonly CONFIG_DIR="/etc/alpha"
readonly SERVICE_NAME="alpha-agent"

fail() { printf 'ERROR: %s\n' "$*" >&2; exit 1; }
[[ "${EUID}" -eq 0 ]] || fail "Ejecuta este instalador con sudo."
[[ "$#" -eq 3 ]] || fail "Uso: install-agent.sh USUARIO_ESCRITORIO URL_BASE_MODELO ID_MODELO"

desktop_user="$1"
model_base_url="${2%/}"
model_id="$3"
getent passwd "$desktop_user" >/dev/null || fail "No existe el usuario: $desktop_user"
[[ "$model_id" =~ ^[A-Za-z0-9._:/-]{1,160}$ ]] || fail "ID de modelo no válido."
[[ "$model_base_url" =~ ^http://(127\.0\.0\.1|localhost|\[::1\])(:[0-9]{1,5})?/v1$ ]] || fail "El modelo debe usar HTTP loopback y terminar en /v1."

for command in python3 systemctl openssl; do
  command -v "$command" >/dev/null || fail "Falta el comando requerido: $command"
done

[[ -f "$INSTALL_ROOT/backend/alpha/main.py" ]] || fail "No se encontró el backend empaquetado con ALPHA OS."
[[ -f "$INSTALL_ROOT/backend/requirements.txt" ]] || fail "No se encontró el archivo de dependencias."
if ! id alpha-agent >/dev/null 2>&1; then
  useradd --system --home-dir /var/lib/alpha-agent --create-home --shell /usr/sbin/nologin alpha-agent
fi

install -d -o root -g root -m 0755 "$CONFIG_DIR"
python3 -m venv "$INSTALL_ROOT/venv"
"$INSTALL_ROOT/venv/bin/pip" install --disable-pip-version-check --no-cache-dir \
  "fastapi==0.115.6" "uvicorn==0.34.0" "httpx==0.28.1" \
  "pydantic-settings==2.7.1" "python-dotenv==1.0.1"

token="$(openssl rand -hex 32)"
cat > "$CONFIG_DIR/agent.env" <<EOF
ALPHA_API_TOKEN=$token
ALPHA_PROVIDER=local
ALPHA_LOCAL_BASE_URL=$model_base_url
ALPHA_LOCAL_MODEL=$model_id
ALPHA_DATABASE_PATH=/var/lib/alpha-agent/alpha.sqlite3
ALPHA_TASK_DATABASE_PATH=/var/lib/alpha-agent/tasks.sqlite3
ALPHA_APPROVAL_DATABASE_PATH=/var/lib/alpha-agent/approvals.sqlite3
ALPHA_WORKSPACE_PATH=/var/lib/alpha-agent/workspace
EOF
chown root:alpha-agent "$CONFIG_DIR/agent.env"
chmod 0640 "$CONFIG_DIR/agent.env"
install -d -o alpha-agent -g alpha-agent -m 0700 /var/lib/alpha-agent/workspace

desktop_home="$(getent passwd "$desktop_user" | cut -d: -f6)"
desktop_group="$(id -gn "$desktop_user")"
[[ -n "$desktop_home" && -d "$desktop_home" ]] || fail "No se encontró el directorio personal de $desktop_user."
install -d -o "$desktop_user" -g "$desktop_group" -m 0700 "$desktop_home/.config/alpha"
printf '%s\n' "$token" > "$desktop_home/.config/alpha/agent-token"
chown "$desktop_user:$desktop_group" "$desktop_home/.config/alpha/agent-token"
chmod 0600 "$desktop_home/.config/alpha/agent-token"

chown -R root:root "$INSTALL_ROOT"
chmod -R go-w "$INSTALL_ROOT"
systemctl daemon-reload
systemctl enable "$SERVICE_NAME"
if systemctl start "$SERVICE_NAME"; then
  printf 'ALPHA AGENT iniciado. Verificación: systemctl status %s\n' "$SERVICE_NAME"
else
  printf 'El servicio quedó instalado, pero no inició. Revisa: journalctl -u %s -n 80\n' "$SERVICE_NAME" >&2
  exit 1
fi
