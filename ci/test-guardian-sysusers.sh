#!/usr/bin/env bash
set -euo pipefail

ROOT="$(mktemp -d)"
trap 'rm -rf "$ROOT"' EXIT
mkdir -p "$ROOT/etc" "$ROOT/usr/lib/sysusers.d"
printf '%s\n' 'root:x:0:0:root:/root:/bin/bash' > "$ROOT/etc/passwd"
printf '%s\n' 'root:x:0:' > "$ROOT/etc/group"
printf '%s\n' 'root:*:19000:0:99999:7:::' > "$ROOT/etc/shadow"
printf '%s\n' 'root:*::' > "$ROOT/etc/gshadow"

systemd-sysusers --root="$ROOT" \
  alpha-layer/config/includes.chroot/usr/lib/sysusers.d/alpha-guardian.conf \
  alpha-layer/config/includes.chroot/usr/lib/sysusers.d/alpha-voice.conf

grep -Eq '^alpha-guardian:[^:]*:[0-9]+:[0-9]+:ALPHA Guardian service:/var/lib/alpha-guardian:/usr/sbin/nologin$' "$ROOT/etc/passwd"
grep -Eq '^alpha-guardian:[^:]*:[0-9]+:$' "$ROOT/etc/group"
grep -Eq '^alpha-voice:[^:]*:[0-9]+:[0-9]+:ALPHA voice capture worker:/nonexistent:/usr/sbin/nologin$' "$ROOT/etc/passwd"
grep -Eq '^alpha-voice:[^:]*:[0-9]+:$' "$ROOT/etc/group"
grep -Eq '^alpha-voice-transport:[^:]*:[0-9]+:alpha-voice
if grep -Eq '^(audio|alpha-guardian):[^:]*:[0-9]+:([^,]*,)?alpha-voice(,|$)' "$ROOT/etc/group"; then
  echo "[FAIL] alpha-voice unexpectedly belongs to a privileged desktop group." >&2
  exit 1
fi

echo "[PASS] Guardian and alpha-voice accounts are provisioned; alpha-voice receives only its dedicated transport group."
 "$ROOT/etc/group"

if grep -Eq '^(audio|alpha-guardian):[^:]*:[0-9]+:([^,]*,)?alpha-voice(,|$)' "$ROOT/etc/group"; then
  echo "[FAIL] alpha-voice unexpectedly belongs to a privileged desktop group." >&2
  exit 1
fi

echo "[PASS] Guardian and alpha-voice accounts are provisioned; the transport group is separate from audio and Guardian."
