#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
REPO="${ALPHA_REPO:-$ROOT}"
PIPELINE="$REPO/tools/blender/alpha_pelvis_pipeline_v0_6.py"
INPUT="${1:-}"
OUT="${2:-$REPO/build/alpha/pelvis}"
FACES="${3:-12000}"
[[ -n "$INPUT" ]] || { echo "Uso: $0 /ruta/pelvis.obj [directorio_salida] [caras_objetivo]" >&2; exit 2; }
[[ -f "$INPUT" ]] || { echo "ERROR: no existe la malla: $INPUT" >&2; exit 2; }
[[ -f "$PIPELINE" ]] || { echo "ERROR: falta el pipeline: $PIPELINE" >&2; exit 2; }
command -v blender >/dev/null 2>&1 || { echo "ERROR: instala Blender primero." >&2; exit 2; }
mkdir -p "$OUT"
LOG="$OUT/alpha_pipeline.log"
echo "[ALPHA] Blender: $(blender --version | head -n1)"
set +e
blender --background --factory-startup --python "$PIPELINE" -- --input "$INPUT" --output-dir "$OUT" --target-faces "$FACES" 2>&1 | tee "$LOG"
RC=${PIPESTATUS[0]}
set -e
[[ "$RC" -eq 0 ]] || { echo "[ALPHA] FALLO. Revisa $LOG" >&2; exit "$RC"; }
REPORT="$OUT/ALPHA_Pelvis_Retopology_Report_v0_6.json"
[[ -s "$REPORT" ]] || { echo "ERROR: no se produjo el informe." >&2; exit 3; }
python3 - "$REPORT" <<'PY'
import json,sys
r=json.load(open(sys.argv[1],encoding="utf-8"))
print("\\n=== VALIDACIÓN ALPHA ===")
print("Estado:",r.get("status"))
print("Blender:",r.get("blender"))
print("Malla:",r.get("retopology_mesh"))
print("Checks:",r.get("hard_checks"))
print("TODOS LOS CHECKS:",r.get("hard_checks_passed"))
PY
echo "[ALPHA] Terminado. Inspecciona anatomía y deformaciones antes de aprobar."
