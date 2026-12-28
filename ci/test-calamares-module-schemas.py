#!/usr/bin/env python3
"""Validate ALPHA Calamares module configs against Debian Trixie schemas."""
from pathlib import Path
import jsonschema
import yaml

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "installer/calamares-alpha/modules"
MODULE_ROOT_CANDIDATES = (
    Path("/usr/lib/x86_64-linux-gnu/calamares/modules"),
    Path("/usr/lib/calamares/modules"),
    Path("/usr/lib/aarch64-linux-gnu/calamares/modules"),
)
MODULE_ROOT = next(
    (candidate for candidate in MODULE_ROOT_CANDIDATES if candidate.is_dir()),
    MODULE_ROOT_CANDIDATES[0],
)

PAIRS = {
    "unpackfs": CONFIG / "unpackfs.conf",
    "packages": CONFIG / "packages.conf",
    "grubcfg": CONFIG / "grubcfg.conf",
    "fstab": CONFIG / "fstab.conf",
    "displaymanager": CONFIG / "displaymanager.conf",
    "mount": Path("/etc/calamares/modules/mount.conf"),
    "bootloader": CONFIG / "bootloader.conf",
}

for module, config_path in PAIRS.items():
    schema_path = MODULE_ROOT / module / f"{module}.schema.yaml"
    if not schema_path.is_file():
        raise SystemExit(f"[FAIL] Debian Calamares schema missing: {schema_path}")
    schema = yaml.safe_load(schema_path.read_text(encoding="utf-8"))
    config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    try:
        jsonschema.validate(instance=config, schema=schema)
    except jsonschema.ValidationError as exc:
        raise SystemExit(f"[FAIL] {module}.conf: {exc.message}") from exc
    print(f"[PASS] {module}.conf validates against Debian Calamares schema")

partition = yaml.safe_load((CONFIG / "partition.conf").read_text(encoding="utf-8"))
required_choices = {"none", "small"}
if not required_choices.issubset(set(partition.get("userSwapChoices", []))):
    raise SystemExit("[FAIL] partition.conf must declare supported userSwapChoices")
if partition.get("initialPartitioningChoice") != "none" or partition.get("initialSwapChoice") != "none":
    raise SystemExit("[FAIL] partition.conf must not preselect destructive partition or swap actions")
if partition.get("luksGeneration") != "luks1" or partition.get("defaultFileSystemType") != "ext4":
    raise SystemExit("[FAIL] partition.conf must explicitly select supported LUKS1/ext4 defaults")
print("[PASS] partition.conf satisfies ALPHA's non-destructive ext4/LUKS policy")
