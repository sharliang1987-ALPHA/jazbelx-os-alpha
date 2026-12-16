#!/usr/bin/env python3
"""Static safety checks for the deliberately non-deployed Calamares prototype."""
from pathlib import Path
import re
import yaml

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "installer/calamares-alpha"
settings = (BASE / "settings.conf").read_text(encoding="utf-8")
partition = (BASE / "partition.conf").read_text(encoding="utf-8")
cleanup = (BASE / "remove-live-autologin.conf").read_text(encoding="utf-8")
readme = (BASE / "README.md").read_text(encoding="utf-8")
settings_data = yaml.safe_load(settings)
partition_data = yaml.safe_load(partition)
cleanup_data = yaml.safe_load(cleanup)

def require(condition, message):
    if not condition:
        raise SystemExit(f"[FAIL] {message}")
    print(f"[PASS] {message}")

require(re.search(r"(?m)^---\s*$", settings) is not None, "settings.conf has YAML document marker after optional comments")
require(all(isinstance(x, dict) for x in (settings_data, partition_data, cleanup_data)), "all Calamares configuration files parse as YAML mappings")
require(settings_data.get("prompt-install") is True and settings_data.get("dont-chroot") is False, "parsed Calamares settings enforce confirmation and target chroot")
require(partition_data.get("initialPartitioningChoice") == "none", "parsed partition policy has no preselected destructive action")
require("modules-search: [ local ]" in settings, "module lookup uses installed Calamares paths")
require("prompt-install: true" in settings, "installation requires explicit confirmation")
require("dont-chroot: false" in settings, "normal target-system chroot mode is enabled")
require("oem-setup: false" in settings, "this is a normal installer, not OEM setup")
require("      - partition\n      - users\n      - summary" in settings, "partition and user choices are shown before final summary")
require("      - unpackfs" in settings and "      - bootloader" in settings, "copy and bootloader jobs are part of the planned execution")
require("shellprocess@remove-live-autologin" in settings, "target cleanup job is part of installer execution")
require(cleanup_data.get("dontChroot") is False, "live autologin cleanup executes inside target chroot")
require("/etc/lightdm/lightdm.conf.d/90-alpha-diagnostics.conf" in str(cleanup_data.get("script")), "cleanup removes the exact live-only LightDM override")
require(settings_data.get("instances", [{}])[0].get("module") == "shellprocess", "cleanup instance resolves to the Calamares shellprocess module")
require("initialPartitioningChoice: none" in partition, "no destructive partitioning action is preselected")
require("initialSwapChoice: none" in partition, "swap is not silently selected")
require("lvm:\n  enable: false" in partition, "unsupported LVM path is hidden")
require("not copied into the ISO" in readme, "prototype is explicitly blocked from ISO deployment")
require("Media discovery" in readme and "Virtual hardware matrix" in readme, "media and BIOS/UEFI test gates are documented")
require(not re.search(r"(?im)^\s*(autologin|password|defaultPassword)\s*:", settings + partition + cleanup), "prototype contains no autologin or password defaults")
workflow = (ROOT / ".github/workflows/build-iso.yml").read_text(encoding="utf-8")
require("installer/calamares-alpha" not in workflow, "ISO workflow does not deploy the unvalidated prototype")
package_list = (ROOT / "alpha-layer/config/package-lists/alpha-core.list.chroot").read_text(encoding="utf-8")
require(not re.search(r"(?m)^calamares(?:\s|$)", package_list), "Calamares package is not installed before integration gates pass")
print("[PASS] ALPHA Calamares prototype safety checks complete; this does not validate a real installation.")
