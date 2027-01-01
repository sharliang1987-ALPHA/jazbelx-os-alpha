#!/usr/bin/env bash
set -Eeuo pipefail
echo "[ALPHA] Preparando Blender para Debian..."
command -v apt-get >/dev/null 2>&1 || { echo "ERROR: requiere Debian/Ubuntu con apt-get." >&2; exit 2; }
if [[ "${EUID}" -eq 0 ]]; then SUDO=""; else SUDO="sudo"; fi
$SUDO apt-get update
$SUDO apt-get install -y blender python3 python3-venv python3-pip git ca-certificates
blender --background --factory-startup --python-expr 'import bpy; print("ALPHA_BLENDER_OK", bpy.app.version_string)'
echo "[ALPHA] Blender instalado y bpy verificado."
