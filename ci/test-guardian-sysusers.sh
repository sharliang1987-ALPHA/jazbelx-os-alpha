#!/usr/bin/env bash
set -euo pipefail

ROOT="$(mktemp -d)"
trap 'rm -rf "$ROOT"' EXIT
mkdir -p "$ROOT/etc" "$ROOT/usr/lib/sysusers.d"
printf 'root:x:0:0:root:/root:/bin/bash\n' > "$ROOT/etc/passwd"
printf 'root:x:0:\n' > "$ROOT/etc/group"
printf 'root:*:19000:0:99999:7:::\n' > "$ROOT/etc/shadow"
printf 'root:*::\n' > "$ROOT/etc/gshadow"

# Mirror the Calamares pre-user-creation group job.
groupadd --root "$ROOT" --system --force alpha-guardian

# Mirror first-boot systemd-sysusers provisioning.
systemd-sysusers --root="$ROOT" \
  alpha-layer/config/includes.chroot/usr/lib/sysusers.d/alpha-guardian.conf

grep -Eq '^alpha-guardian:[^:]*:[0-9]+:[0-9]+:ALPHA Guardian service:/var/lib/alpha-guardian:/usr/sbin/nologin$' "$ROOT/etc/passwd"
grep -Eq '^alpha-guardian:[^:]*:[0-9]+:$' "$ROOT/etc/group"

# Mirror Calamares adding the selected desktop account to the access group.
useradd --root "$ROOT" --no-create-home --user-group \
  --groups alpha-guardian --shell /bin/bash alpha-desktop

grep -Eq '^alpha-guardian:[^:]*:[0-9]+:alpha-desktop$' "$ROOT/etc/group"
grep -Eq '^alpha-desktop:[^:]*:[0-9]+:[0-9]+:' "$ROOT/etc/passwd"

echo "[PASS] Guardian service identity, pre-created group, and desktop supplementary membership are provisioned consistently."

# Provision the dedicated audio worker as a separate non-login system identity.
systemd-sysusers --root="$ROOT" \
  alpha-layer/config/includes.chroot/usr/lib/sysusers.d/alpha-voice.conf

grep -Eq '^alpha-voice:[^:]*:[0-9]+:[0-9]+:ALPHA voice capture worker:/nonexistent:/usr/sbin/nologin "$ROOT/etc/passwd"
grep -Eq '^alpha-voice:[^:]*:[0-9]+: "$ROOT/etc/group"

# The capture identity must not inherit desktop audio or Guardian authority.
if grep -Eq '^(audio|alpha-guardian):[^:]*:[0-9]+:([^,]*,)?alpha-voice(,|$)' "$ROOT/etc/group"; then
  echo "[FAIL] alpha-voice unexpectedly belongs to a privileged desktop group." >&2
  exit 1
fi

echo "[PASS] alpha-voice is isolated as a non-login system account without audio or Guardian group membership."
