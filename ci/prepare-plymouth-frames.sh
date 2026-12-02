#!/usr/bin/env bash
set -Eeuo pipefail
SOURCE="${1:-}"
DEST="${2:-}"
[[ -n "$SOURCE" && -s "$SOURCE" ]] || { echo "Uso: prepare-plymouth-frames.sh <video.mp4> <directorio-destino>" >&2; exit 2; }
command -v ffmpeg >/dev/null || { echo "Falta ffmpeg" >&2; exit 2; }
mkdir -p "$DEST"
TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT
# Preserve the supplied clip's full timeline and aspect ratio; scale to 1280x720.
ffmpeg -hide_banner -loglevel error -y -i "$SOURCE" -vf "fps=30,scale=1280:720:force_original_aspect_ratio=decrease:flags=lanczos,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1,palettegen=max_colors=128:stats_mode=diff" -frames:v 1 "$TMP/palette.png"
ffmpeg -hide_banner -loglevel error -y -i "$SOURCE" -i "$TMP/palette.png" -lavfi "fps=30,scale=1280:720:force_original_aspect_ratio=decrease:flags=lanczos,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=3" -vsync 0 "$DEST/frame-%04d.png"
COUNT="$(find "$DEST" -maxdepth 1 -type f -name 'frame-*.png' | wc -l)"
[[ "$COUNT" -gt 1 ]] || { echo "No se generó una secuencia válida" >&2; exit 1; }
printf 'Frames Plymouth preparados: %s\n' "$COUNT"
