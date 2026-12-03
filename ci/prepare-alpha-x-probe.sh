#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="${1:?Uso: prepare-alpha-x-probe.sh <includes.chroot>}"
install -d "$ROOT/usr/local/sbin" "$ROOT/etc/systemd/system" "$ROOT/etc/systemd/system/multi-user.target.wants"
install -m 0755 "$(dirname "$0")/alpha-x-probe.sh" "$ROOT/usr/local/sbin/alpha-x-probe"
install -m 0644 "$(dirname "$0")/alpha-x-probe.service" "$ROOT/etc/systemd/system/alpha-x-probe.service"
ln -sfn ../alpha-x-probe.service "$ROOT/etc/systemd/system/multi-user.target.wants/alpha-x-probe.service"
test -x "$ROOT/usr/local/sbin/alpha-x-probe"
echo "[PASS] CI-only X11 probe installed"
