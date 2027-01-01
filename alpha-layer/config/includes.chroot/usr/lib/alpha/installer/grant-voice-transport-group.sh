#!/bin/bash
set -euo pipefail

ROOT="${ALPHA_TARGET_ROOT:-/}"
PASSWD="${ROOT%/}/etc/passwd"
GROUP="${ROOT%/}/etc/group"
USERMOD="${ROOT%/}/usr/sbin/usermod"

if [[ ! -r "$PASSWD" || ! -r "$GROUP" || ! -x "$USERMOD" ]]; then
  echo "[alpha-voice] target account database or usermod is unavailable" >&2
  exit 1
fi

if ! awk -F: '$1 == "alpha-voice-transport" { found=1 } END { exit !found }' "$GROUP"; then
  echo "[alpha-voice] transport group was not provisioned" >&2
  exit 1
fi

mapfile -t desktop_users < <(
  awk -F: '
    $3 ~ /^[0-9]+$/ && $3 >= 1000 && $3 < 60000 &&
    $6 ~ /^\/home\// && $7 !~ /(nologin|false)$/ { print $1 }
  ' "$PASSWD"
)

if [[ "${#desktop_users[@]}" -ne 1 ]]; then
  echo "[alpha-voice] expected exactly one Calamares desktop account; found ${#desktop_users[@]}" >&2
  exit 1
fi

desktop_user="${desktop_users[0]}"
"$USERMOD" --root "$ROOT" --append --groups alpha-voice-transport "$desktop_user"

if ! awk -F: -v user="$desktop_user" '
  $1 == "alpha-voice-transport" {
    n=split($4, members, ",")
    for (i=1; i<=n; i++) if (members[i] == user) found=1
  }
  END { exit !found }
' "$GROUP"; then
  echo "[alpha-voice] failed to verify desktop transport-group membership" >&2
  exit 1
fi

echo "[alpha-voice] desktop account is a member of alpha-voice-transport"
