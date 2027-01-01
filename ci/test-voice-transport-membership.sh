#!/usr/bin/env bash
set -euo pipefail

SCRIPT="alpha-layer/config/includes.chroot/usr/lib/alpha/installer/grant-voice-transport-group.sh"
ROOT="$(mktemp -d)"
trap 'rm -rf "$ROOT"' EXIT
mkdir -p "$ROOT/etc" "$ROOT/usr/sbin"
cat > "$ROOT/usr/sbin/usermod" <<'MOCK'
#!/usr/bin/env bash
set -euo pipefail
[[ "$1" == "--root" && "$3" == "--append" && "$4" == "--groups" ]]
root="$2"
group="$5"
user="$6"
[[ "$group" == "alpha-voice-transport" ]]
awk -F: -v user="$user" 'BEGIN{OFS=":"} $1=="alpha-voice-transport" { if ($4=="") $4=user; else $4=$4 "," user } { print }' "$root/etc/group" > "$root/etc/group.tmp"
mv "$root/etc/group.tmp" "$root/etc/group"
MOCK
chmod +x "$ROOT/usr/sbin/usermod"

cat > "$ROOT/etc/passwd" <<'PASSWD'
root:x:0:0:root:/root:/bin/bash
alpha:x:1000:1000:ALPHA:/home/alpha:/bin/bash
nobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin
PASSWD
printf '%s\n' 'root:x:0:' 'alpha-voice-transport:x:991:' > "$ROOT/etc/group"
ALPHA_TARGET_ROOT="$ROOT" bash "$SCRIPT"
grep -Eq '^alpha-voice-transport:[^:]*:991:alpha$' "$ROOT/etc/group"

# Ambiguous desktop-account discovery must fail closed without modifying membership.
printf '%s\n' 'beta:x:1001:1001:Beta:/home/beta:/bin/bash' >> "$ROOT/etc/passwd"
if ALPHA_TARGET_ROOT="$ROOT" bash "$SCRIPT" >/dev/null 2>&1; then
  echo "[FAIL] ambiguous desktop accounts were accepted" >&2
  exit 1
fi
grep -Eq '^alpha-voice-transport:[^:]*:991:alpha$' "$ROOT/etc/group"

# Missing transport group must fail closed.
sed -i '/^alpha-voice-transport:/d' "$ROOT/etc/group"
if ALPHA_TARGET_ROOT="$ROOT" bash "$SCRIPT" >/dev/null 2>&1; then
  echo "[FAIL] missing transport group was accepted" >&2
  exit 1
fi

echo "[PASS] desktop transport membership is provisioned and ambiguous installs fail closed."
