# ALPHA OS hardware compatibility strategy

## Product target for the 0.1/0.2 amd64 line

The first compatibility target is **x86-64 (amd64), x86-64-v1 baseline**. It is intended to cover older and current 64-bit PCs that can boot a Debian amd64 live image. This is not a universal image for every processor architecture: ARM64, 32-bit x86, RISC-V and other architectures require separately built and tested images.

## Boot and hardware coverage goals

- Legacy BIOS/CSM and UEFI boot paths, tested independently.
- Broad Linux kernel driver coverage for common PCI/PCIe, USB, SATA and NVMe controllers.
- Debian non-free-firmware enabled for common Intel, AMD, NVIDIA, Wi-Fi, Bluetooth, audio and network firmware.
- Xorg driver collection plus Intel legacy, VESA and framebuffer fallbacks.
- Hardware inventory utilities available for diagnostics.
- Conservative desktop defaults so the live session does not require 3D acceleration.

## Compatibility is a matrix, not a promise

No single ISO can guarantee operation on every motherboard, GPU, firmware implementation or peripheral. Secure Boot, broken ACPI/firmware tables, unsupported CPUs, unusual storage controllers, missing device firmware and vendor-specific GPUs can still prevent boot or desktop startup.

The release process must report tested combinations rather than claiming universal compatibility. At minimum, maintain separate results for:
1. BIOS/CSM on legacy x86-64 hardware.
2. UEFI on modern x86-64 hardware.
3. Intel integrated graphics, including older generations.
4. AMD graphics using the in-kernel driver stack.
5. NVIDIA with the open Nouveau stack; proprietary drivers remain a separate optional path.
6. Ethernet and common Wi-Fi chipset families.
7. USB 2.0 and USB 3.x boot media/controllers.
8. Low-memory and standard-memory configurations.

## Nexlink incident: evidence and limits

The Nexlink reached the Debian 13 kernel and enumerated its Kingston USB device, USB hub, Logitech keyboard and mouse. The visible console stopped after USB HID enumeration at approximately 54 seconds. Normal, fail-safe and `nomodeset` attempts did not reach LightDM/Openbox.

This does **not** identify the mouse, USB subsystem or Intel graphics as the root cause. The last visible kernel line is only the last message printed; the machine may have stalled later in initramfs/live-boot, stopped printing to that console, or hit a firmware/kernel issue.

The user also reports that an earlier unmodified Debian-only ISO did not boot on this PC. That makes a host firmware/hardware compatibility issue a serious possibility, but it is not proof until the exact Debian image, boot mode, USB port and firmware settings are recorded and compared.

## Required diagnostic gates before the next ISO

- Keep the current known ISO and USB as a reference; do not overwrite them during diagnosis.
- Keep a separate verbose failsafe entry with `nomodeset` and console logging, without making normal boots noisy.
- Capture early boot logs to a persistent diagnostic location or a second console where hardware permits.
- Test a known-good official Debian live image on the same PC and USB port, recording BIOS/UEFI mode and exact failure point.
- Test the ALPHA image on at least one independent modern UEFI PC and one independent legacy BIOS/CSM PC.
- Require BIOS and UEFI QEMU tests, then physical-hardware tests, before calling the image broadly compatible.

## Legacy graphics recovery entry

The ISO build must retain two distinct boot paths:

- Normal live entry: keeps the standard kernel graphics initialization.
- Failsafe live entry: adds `nomodeset` and verbose kernel/systemd logging. This disables kernel mode setting for the diagnostic boot without imposing that limitation on every machine.

The failsafe entry is not a universal ACPI workaround. Do not add `acpi=off`, `noapic` or similar disruptive parameters to the default entry. Test those individually only when logs justify them. The release preflight verifies that the build workflow preserves the failsafe entry.

## Current implementation in this repository

The versioned hardware package profile is `alpha-layer/config/package-lists/alpha-hardware.list.chroot`. The ISO workflow copies it into live-build and enables Debian's `non-free-firmware` archive area. The preflight rejects builds that omit the profile or archive component.

This is a first coverage improvement, not a fix for the Nexlink freeze. The next engineering task is early-boot instrumentation and a controlled Debian baseline comparison.

## Physical boot diagnostic entry (Nexlink)

The normal boot entry remains unchanged. The separate failsafe entry adds:
- `ignore_loglevel` and `loglevel=7` for early kernel messages.
- `systemd.log_level=debug`, `systemd.log_target=console`, and systemd status output for init/service transitions.
- `rd.systemd.show_status=1` for initramfs systemd status where supported.
- `plymouth.enable=0` so the splash screen does not hide diagnostic output.
- `udev.log_level=info` to expose device discovery without changing normal boots.
- `nomodeset` to isolate kernel graphics modesetting from the diagnostic boot.

These parameters improve observability; they do not guarantee a fix for the Nexlink stall. Do not add `acpi=off`, `noapic`, or broad USB blacklists without evidence. The next physical test must record the selected boot entry, BIOS/UEFI mode, USB port, and final visible line.
