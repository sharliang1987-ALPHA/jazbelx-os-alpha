# ALPHA HARDWARE inventory collector

The installer hardware inventory is a best-effort, read-only collector implemented with Python's standard library.

## Runtime

The live-build package list already includes `python3`. The collector is installed through `alpha-layer/config/includes.chroot` at:

`/usr/local/lib/alpha-os/alpha-hardware-inventory.py`

Run:

```sh
python3 /usr/local/lib/alpha-os/alpha-hardware-inventory.py
```

It emits JSON schema version 2.

## Inventory domains

- **CPU:** architecture, model/vendor when exposed, logical CPUs, physical core estimate, instruction flags, 64-bit and virtualization flags.
- **Memory:** total/available RAM and swap.
- **Firmware and board:** BIOS/UEFI boot mode, EFI variable availability, DMI board/system/BIOS fields when exposed. Secure Boot remains unknown until positively verified.
- **PCI:** display, network, multimedia/audio, storage controllers, serial buses and other devices; vendor/device IDs and bound driver status.
- **Storage:** block device, model/vendor, capacity, removable/read-only state and transport hint (not a definitive protocol certification).
- **Network:** interfaces, operational state, wireless indicator and device path. MAC addresses are deliberately omitted.
- **Peripherals:** DRM connectors, sound, input, USB and Bluetooth class devices when exposed.
- **Thermal and power:** thermal zones and power supplies/battery status when exposed.

## Missing data semantics

Fields can be absent or null because a kernel, firmware, bus, permission or virtualized environment does not expose them. Missing data means **not available / requires verification**, never "hardware absent" and never "compatible". A detected device with no bound driver is not treated as working.

The collector reports identifiers and kernel-visible state; it does not promise human-readable marketing names, GPU acceleration, full Wi-Fi capability, audio functionality or peripheral compatibility. Those require driver/firmware matching and functional tests.

## Safety and privacy

- Read-only; no root privileges required for normal procfs/sysfs fields.
- No network calls and no telemetry.
- Does not load/unload modules, install firmware, mount disks, run SMART tests, change firmware, or probe raw devices.
- MAC addresses are omitted from the inventory.
- Secure Boot is deliberately reported as unknown; EFI directory presence is not proof of Secure Boot state.
- PCI identifiers are preserved as IDs and not guessed into model names.

## Tests

From repository root:

```sh
python3 -m unittest ci/test_alpha_hardware_inventory.py
```

Tests use temporary mock procfs/sysfs trees. They have been added but have not yet been executed in a build or hardware environment.
