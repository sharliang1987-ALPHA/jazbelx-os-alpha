# ALPHA HARDWARE inventory collector

The first implementation is a read-only, standard-library Python collector.

## Runtime

The live-build package list already includes `python3`. The collector is installed by live-build through the existing `alpha-layer/config/includes.chroot` tree at:

`/usr/local/lib/alpha-os/alpha-hardware-inventory.py`

Run it with:

```sh
python3 /usr/local/lib/alpha-os/alpha-hardware-inventory.py
```

It emits JSON with schema version 1. The report includes architecture/kernel, CPU model and flags, memory totals, firmware boot mode, PCI devices (including display/network class and bound driver), block storage, and network interfaces.

## Safety and limits

- Read-only; no root privileges are required for the fields normally exposed by sysfs and procfs.
- Does not load/unload modules, install drivers, change firmware settings, mount disks, or probe raw devices.
- Secure Boot is deliberately reported as `unknown`; the presence of EFI variables alone is not proof that Secure Boot is enabled.
- PCI IDs are reported as IDs, not translated into marketing names. GPU capability/acceleration is not inferred from a detected PCI device.
- Some devices expose incomplete information or hide details behind firmware/permissions. Missing fields are expected and represented as null/empty.
- This collector is an inventory foundation, not a compatibility certification engine.

## Tests

Run from the repository root:

```sh
python3 -m unittest ci/test_alpha_hardware_inventory.py
```

The tests use temporary mock procfs/sysfs trees and do not inspect or modify the host hardware.
