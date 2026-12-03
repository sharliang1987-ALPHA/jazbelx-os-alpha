# Debian 13 graphical baseline

This workflow is deliberately manual-only. It downloads the official Debian 13.8.0 Live Xfce amd64 image, verifies its SHA-256 against Debian's published SHA256SUMS, and boots it under QEMU TCG + SDL/Xvfb in BIOS and UEFI.

It uploads no ISO and creates no GitHub Actions artifacts. The ISO and screenshots stay only on the ephemeral runner.

## What a passing result proves

The test waits 90 seconds after QEMU starts, captures the QEMU display, and verifies that the PPM image contains non-black pixels. The current passing run (#1, 2026-12-03) produced non-black captures at 640x480 in BIOS and 800x600 in UEFI.

This is only a weak display-path sanity check. It does **not** prove that LightDM, Xorg, the GTK greeter, or the Xfce desktop session has started or rendered. The serial log is empty in BIOS and contains only UEFI firmware output in UEFI; therefore the capture may represent firmware, bootloader, or another pre-desktop screen.

A passing result rules out only the broadest possibility that QEMU/Xvfb is incapable of producing any visible pixels. It is not a conclusive graphical baseline for ALPHA OS. Do not use it alone to attribute ALPHA's black greeter to its own configuration.

## Next diagnostic boundary

The next ALPHA test must capture a guest-side X client that is independent of LightDM's GTK greeter, on the same X server. It must report successful X connection/window mapping over the serial console, and the host test must capture the display during that probe. Only then can we distinguish a general Xorg/display failure from a greeter-specific rendering failure.

The probe must be CI-only or explicitly opt-in; it must not appear during ordinary ALPHA OS boots. Do not upload the diagnostic ISO as a production ISO.

Run manually from GitHub Actions: **Debian 13 official graphical baseline** → **Run workflow**.

Official source: https://cloudfront.debian.net/debian-cd/current-live/amd64/iso-hybrid/
