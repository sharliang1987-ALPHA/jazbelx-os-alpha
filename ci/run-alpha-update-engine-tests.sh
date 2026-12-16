#!/usr/bin/env bash
set -euo pipefail
python3 -m py_compile \
  alpha-layer/config/includes.chroot/usr/lib/alpha/alpha_update_engine.py \
  ci/test-alpha-update-engine.py
python3 ci/test-alpha-update-policy.py
python3 ci/test-alpha-update-engine.py
