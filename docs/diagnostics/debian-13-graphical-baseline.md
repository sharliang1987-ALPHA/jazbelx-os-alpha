# Debian 13 graphical baseline

This workflow is deliberately manual-only. It downloads the official Debian 13.8.0 Live Xfce amd64 image, verifies its SHA-256 against Debian's published SHA256SUMS, and boots it under the same QEMU TCG + SDL/Xvfb approach in BIOS and UEFI.

It uploads no ISO and creates no GitHub Actions artifacts. The ISO and screenshots stay only on the ephemeral runner. A passing result proves the CI/QEMU display path can show an official Debian graphical live desktop; it does not by itself prove ALPHA OS is correct. A failure means the test environment or test harness must be investigated before changing ALPHA OS.

Run manually from GitHub Actions: **Debian 13 official graphical baseline** → **Run workflow**.

Official source: https://cloudfront.debian.net/debian-cd/current-live/amd64/iso-hybrid/
