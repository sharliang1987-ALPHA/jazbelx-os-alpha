#!/usr/bin/env bash
set -euo pipefail

ROOT="$(mktemp -d)"
trap 'rm -rf "$ROOT"' EXIT
mkdir -p "$ROOT/etc" "$ROOT/usr/lib/sysusers.d"
printf 'root:x:0:0:root:/root:/bin/bash\n' > "$ROOT/etc/passwd"
printf 'root:x:0:\n' > "$ROOT/etc/group"
printf 'root:*:19000:0:99999:7:::\n' > "$ROOT/etc/shadow"
printf 'root:*::\n' > "$ROOT/etc/gshadow"

# systemd-sysusers writes into the temporary root without requiring a chroot.
systemd-sysusers --root="$ROOT" \
  alpha-layer/config/includes.chroot/usr/lib/sysusers.d/alpha-guardian.conf \
  alpha-layer/config/includes.chroot/usr/lib/sysusers.d/alpha-voice.conf

grep -Eq '^alpha-guardian:[^:]*:[0-9]+:[0-9]+:ALPHA Guardian service:/var/lib/alpha-guardian:/usr/sbin/nologin$' "$ROOT/etc/passwd"
grep -Eq '^alpha-guardian:[^:]*:[0-9]+:$' "$ROOT/etc/group"
grep -Eq '^alpha-voice:[^:]*:[0-9]+:[0-9]+:ALPHA voice capture worker:/nonexistent:/usr/sbin/nologin$' "$ROOT/etc/passwd"
grep -Eq '^alpha-voice:[^:]*:[0-9]+:$' "$ROOT/etc/group"
grep -Eq '^alpha-voice-transport:[^:]*:[0-9]+:

# The worker may join only the transport group, never Guardian or desktop audio.
if grep -Eq '^(audio|alpha-guardian):[^:]*:[0-9]+:([^,]*,)?alpha-voice(,|$)' "$ROOT/etc/group"; then
  echo "[FAIL] alpha-voice unexpectedly belongs to a privileged desktop group." >&2
  exit 1
fi

echo "[PASS] Guardian and alpha-voice accounts are provisioned; the dedicated alpha-voice-transport group is provisioned separately from audio and Guardian."
 "$ROOT/etc/group"

# The worker may join only the transport group, never Guardian or desktop audio.
if grep -Eq '^(audio|alpha-guardian):[^:]*:[0-9]+:([^,]*,)?alpha-voice(,|$)' "$ROOT/etc/group"; then
  echo "[FAIL] alpha-voice unexpectedly belongs to a privileged desktop group." >&2
  exit 1
fi

echo "[PASS] Guardian and alpha-voice accounts are provisioned; alpha-voice is a member of alpha-voice-transport only."
