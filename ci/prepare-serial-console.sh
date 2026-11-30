#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="${1:?Uso: prepare-serial-console.sh <directorio-del-proyecto>}"
CONFIG="$ROOT/build/auto/config"
[[ -s "$CONFIG" ]] || { echo "[FAIL] No existe build/auto/config" >&2; exit 1; }
python3 - "$CONFIG" <<'PY'
from pathlib import Path
import sys
p = Path(sys.argv[1])
text = p.read_text(encoding="utf-8")
option = '--bootappend-live "boot=live components console=tty0 console=ttyS0,115200n8"'
if option not in text:
    marker = '  --binary-image iso-hybrid \\\n'
    if text.count(marker) != 1:
        raise SystemExit("No se encontró una única ubicación segura para insertar --bootappend-live")
    text = text.replace(marker, marker + "  " + option + " \\\n", 1)
p.write_text(text, encoding="utf-8")
if text.count(option) != 1:
    raise SystemExit("La opción serial no quedó configurada exactamente una vez")
PY
JOURNAL="$ROOT/build/config/includes.chroot/etc/systemd/journald.conf.d"
mkdir -p "$JOURNAL"
cat > "$JOURNAL/20-jazbelx-serial.conf" <<'EOF'
[Journal]
ForwardToConsole=yes
TTYPath=/dev/ttyS0
MaxLevelConsole=info
EOF
grep -Fq -- '--bootappend-live "boot=live components console=tty0 console=ttyS0,115200n8"' "$CONFIG"
grep -Fq 'ForwardToConsole=yes' "$JOURNAL/20-jazbelx-serial.conf"
grep -Fq 'TTYPath=/dev/ttyS0' "$JOURNAL/20-jazbelx-serial.conf"
echo "[PASS] Consola serie habilitada para kernel y systemd-journald"
