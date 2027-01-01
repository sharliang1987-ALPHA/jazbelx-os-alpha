#!/usr/bin/env python3
"""Static safety checks for ALPHA's Calamares integration prototype."""
from pathlib import Path
import importlib.util
import re
import xml.etree.ElementTree as ET
import yaml

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "installer/calamares-alpha"
overlay = ROOT / "alpha-layer/config/includes.chroot"
MODULES = BASE / "modules"
settings = (BASE / "settings.conf").read_text(encoding="utf-8")
partition = (MODULES / "partition.conf").read_text(encoding="utf-8")
readme = (BASE / "README.md").read_text(encoding="utf-8")
configs = {name: yaml.safe_load((MODULES / name).read_text(encoding="utf-8"))
           for name in ("users.conf", "displaymanager.conf", "unpackfs.conf",
                        "remove-live-autologin.conf", "remove-installer-from-target.conf", "bootloader.conf", "packages.conf", "grubcfg.conf", "fstab.conf", "create-guardian-access-group.conf", "create-voice-transport-group.conf", "enable-guardian-service.conf")}
settings_data = yaml.safe_load(settings)
partition_data = yaml.safe_load(partition)
instances = {item["id"]: item for item in settings_data.get("instances", [])}

def require(condition, message):
    if not condition:
        raise SystemExit(f"[FAIL] {message}")
    print(f"[PASS] {message}")

require(re.search(r"(?m)^---\s*$", settings) is not None, "settings.conf has YAML document marker after optional comments")
require(isinstance(settings_data, dict) and isinstance(partition_data, dict), "main and partition configurations parse as YAML mappings")
require(all(isinstance(config, dict) for config in configs.values()), "all module configurations parse as YAML mappings")
require(settings_data.get("prompt-install") is True and settings_data.get("dont-chroot") is False, "installation confirmation and target chroot are enforced")
require(settings_data.get("branding") == "alpha", "installer uses ALPHA product branding")
bootloader = configs["bootloader.conf"]
require(bootloader.get("efiBootLoader") == "grub" and bootloader.get("efiBootloaderId") == "debian", "UEFI GRUB uses Debian-compatible EFI directory identifier")
require(bootloader.get("installEFIFallback") is True, "UEFI fallback loader installation is enabled")
brand_dir = BASE / "branding/alpha"
brand = yaml.safe_load((brand_dir / "branding.desc").read_text(encoding="utf-8"))
require(brand.get("componentName") == "alpha", "Calamares branding component id matches settings")
require(brand.get("windowSize") == "800px,520px", "Calamares branding defines a valid window size")
require(brand.get("strings", {}).get("productName") == "ALPHA OS", "Calamares branding identifies ALPHA OS")
require((brand_dir / brand.get("images", {}).get("productLogo", "")).is_file(), "ALPHA branding logo asset exists")
require(all((brand_dir / item).is_file() for item in brand.get("slideshow", [])), "all ALPHA branding slideshow assets exist")
launcher = (BASE / "desktop/alpha-installer.desktop").read_text(encoding="utf-8")
require("Exec=pkexec calamares" in launcher and "Name=Install ALPHA OS" in launcher, "staged installer launcher uses ALPHA branding and PolicyKit")
require(partition_data.get("initialPartitioningChoice") == "none", "no destructive partitioning option is preselected")
require(partition_data.get("initialSwapChoice") == "none", "no swap creation is preselected")
require(set(partition_data.get("userSwapChoices", [])) == {"none", "small"}, "swap choices are restricted to no swap or small swap")
require(partition_data.get("defaultFileSystemType") == "ext4" and partition_data.get("luksGeneration") == "luks1", "partition defaults use ext4 and compatible LUKS1")
require(partition_data.get("enableLuksAutomatedPartitioning") is True, "automated encrypted partitioning is explicitly enabled")
require(partition_data.get("lvm", {}).get("enable") is False, "LVM remains disabled until separately validated")
require("      - partition\n      - users\n      - summary" in settings, "disk and account choices are reviewed before summary")

require("      - shellprocess@create-guardian-access-group\n      - shellprocess@create-voice-transport-group\n      - users" in settings, "Guardian and PCM transport groups are created before Calamares creates the selected desktop user")
guardian_group = configs["create-guardian-access-group.conf"]
require(guardian_group.get("dontChroot") is False, "Guardian access group provisioning runs inside the installed target")
require(guardian_group.get("script") == ["/usr/sbin/groupadd --system --force alpha-guardian"], "Guardian access group provisioning is idempotent and uses Debian system-group allocation")
voice_transport_group = configs["create-voice-transport-group.conf"]
require(voice_transport_group.get("dontChroot") is False and voice_transport_group.get("script") == ["/usr/sbin/groupadd --system --force alpha-voice-transport"], "PCM transport group is provisioned separately and idempotently inside the installed target")
require("alpha-guardian" in configs["users.conf"].get("defaultGroups", []), "Calamares adds the selected desktop user to the dedicated Guardian access group")
require("alpha-voice-transport" in configs["users.conf"].get("defaultGroups", []), "Calamares adds the selected desktop user only to the separate PCM transport group")

guardian_enable = configs["enable-guardian-service.conf"]
require(guardian_enable.get("dontChroot") is False, "Guardian enablement runs inside the installed target")
require(guardian_enable.get("script") == ["/usr/bin/systemctl --root=/ enable alpha-guardian.service"], "Calamares enables Guardian offline in the installed target")
require(instances.get("enable-guardian-service", {}).get("config") == "enable-guardian-service.conf", "Guardian service enablement instance is registered")
require(settings_data.get("sequence", [{}])[1].get("exec", []).index("shellprocess@create-guardian-access-group") < settings_data.get("sequence", [{}])[1].get("exec", []).index("users"), "Guardian group is provisioned before user creation")
require(settings_data.get("sequence", [{}])[1].get("exec", []).index("shellprocess@create-voice-transport-group") < settings_data.get("sequence", [{}])[1].get("exec", []).index("users"), "PCM transport group is provisioned before user creation")
require(settings_data.get("sequence", [{}])[1].get("exec", []).index("packages") < settings_data.get("sequence", [{}])[1].get("exec", []).index("shellprocess@enable-guardian-service"), "Guardian is enabled after target package cleanup")
sysusers = (overlay / "usr/lib/sysusers.d/alpha-guardian.conf").read_text(encoding="utf-8")
require('g alpha-guardian -' in sysusers and 'u alpha-guardian - "ALPHA Guardian service" /var/lib/alpha-guardian /usr/sbin/nologin' in sysusers, "systemd-sysusers provisions a dedicated unprivileged Guardian service account")
guardian_unit = (overlay / "etc/systemd/system/alpha-guardian.service").read_text(encoding="utf-8")
require("User=alpha-guardian" in guardian_unit and "Group=alpha-guardian" in guardian_unit, "Guardian runs under its dedicated service identity")
require("RuntimeDirectoryMode=0750" in guardian_unit and "StateDirectoryMode=0700" in guardian_unit, "Guardian runtime and persistent state directories use restrictive modes")
require("NoNewPrivileges=true" in guardian_unit and "ProtectSystem=strict" in guardian_unit and "ProtectHome=true" in guardian_unit and "CapabilityBoundingSet=" in guardian_unit, "Guardian systemd unit applies privilege and filesystem hardening")
require("RestrictAddressFamilies=AF_UNIX" in guardian_unit and "Restart=on-failure" in guardian_unit, "Guardian is supervised with a Unix-socket-only network surface")
voice_sysusers = (overlay / "usr/lib/sysusers.d/alpha-voice.conf").read_text(encoding="utf-8")
require("g alpha-voice-transport -" in voice_sysusers and "\nm alpha-voice-transport " not in voice_sysusers, "systemd-sysusers creates a dedicated PCM group without broadening worker identity")
voice_tmpfiles = (overlay / "etc/tmpfiles.d/alpha-voice.conf").read_text(encoding="utf-8")
require("d /run/alpha-pcm 1777 root root -" in voice_tmpfiles, "PCM sockets use a separate root-owned sticky runtime root")


require("      - unpackfs" in settings and "      - bootloader" in settings, "copy and bootloader jobs are in the execution sequence")
require("      - luksbootkeyfile" in settings and "      - luksopenswaphookcfg" not in settings, "Debian LUKS path uses keyfile/initramfs-tools hooks, not mkinitcpio swap hook")
require("      - packages" in settings and settings.index("      - packages\n") < settings.index("      - initramfscfg\n") < settings.index("      - initramfs\n"), "live packages are removed before initramfs regeneration")
require("      - grubcfg" in settings and settings.index("      - grubcfg") < settings.index("      - bootloader"), "GRUB cryptodisk settings are applied before bootloader installation")
require("      - initramfscfg" in settings and "      - initramfs" in settings and "      - initcpio" not in settings, "Debian initramfs-tools modules are used instead of Arch mkinitcpio")
require("shellprocess@remove-live-autologin" in settings, "target cleanup job is in installer sequence")
require("shellprocess@remove-installer-from-target" in settings, "installer artifact cleanup job is in installer sequence")
instances = {item["id"]: item for item in settings_data.get("instances", [])}
require(instances.get("remove-installer-from-target", {}).get("config") == "remove-installer-from-target.conf", "post-install cleanup instance selects its module config")
installer_cleanup = configs["remove-installer-from-target.conf"]
require(installer_cleanup.get("dontChroot") is False, "installer artifact cleanup runs inside installed target")
cleanup_script = (ROOT / "installer/calamares-alpha/scripts/remove_installer_from_target.py").read_text(encoding="utf-8")
compile(cleanup_script, "remove_installer_from_target.py", "exec")
require("calamares-install-debian.desktop" in cleanup_script and "CALAMARES_CONFIG" in cleanup_script and "Instalar ALPHA OS" in cleanup_script, "target cleanup removes installer launchers, configs and Openbox installer menu item")
cleanup_spec = importlib.util.spec_from_file_location("alpha_target_cleanup", ROOT / "installer/calamares-alpha/scripts/remove_installer_from_target.py")
cleanup_module = importlib.util.module_from_spec(cleanup_spec)
cleanup_spec.loader.exec_module(cleanup_module)
sample_menu = '<openbox_menu><item label="Instalar ALPHA OS"><action name="Execute"/></item><item label="Keep"><action name="Execute"/></item></openbox_menu>'
cleaned_menu = cleanup_module.remove_installer_menu_item(sample_menu)
ET.fromstring(cleaned_menu)
require('Instalar ALPHA OS' not in cleaned_menu and 'Keep' in cleaned_menu, "post-install cleanup removes only the installer menu item and preserves valid XML")

require(instances.get("remove-live-autologin", {}).get("config") == "remove-live-autologin.conf", "cleanup instance selects its module config")
require(configs["remove-live-autologin.conf"].get("dontChroot") is False, "cleanup runs inside target chroot")
require("/etc/lightdm/lightdm.conf.d/90-alpha-diagnostics.conf" in str(configs["remove-live-autologin.conf"].get("script")), "cleanup removes the exact Live-only LightDM override")
users = configs["users.conf"]
require(users.get("setRootPassword") is False, "root password remains disabled; selected user receives sudo")
require(users.get("sudoersGroup") == "sudo" and "sudo" in users.get("defaultGroups", []), "selected user receives the Debian sudo group")
require(users.get("displayAutologin") is False and users.get("doAutologin") is False, "installed user cannot enable automatic login")
require(users.get("passwordRequirements", {}).get("minLength") == 8, "new account requires a non-empty password of at least eight characters")
require(users.get("user", {}).get("home_permissions") == "o700", "new home directory is private")
dm = configs["displaymanager.conf"]
require(dm.get("displaymanagers") == ["lightdm"], "installed system uses LightDM only")
require(dm.get("defaultDesktopEnvironment", {}).get("desktopFile") == "openbox", "installed system defaults to Openbox")
unpack = configs["unpackfs.conf"].get("unpack", [])
require(len(unpack) == 1 and unpack[0].get("source") == "/run/live/medium/live/filesystem.squashfs", "unpackfs source matches Debian live-boot media mount path")
require(unpack[0].get("sourcefs") == "squashfs" and unpack[0].get("destination") == "", "unpackfs installs the live SquashFS into target root")
package_cleanup = configs["packages.conf"]
removed = {item for op in package_cleanup.get("operations", []) for key, values in op.items() if key in ("remove", "try_remove") for item in values}
require({"live-boot", "live-config", "live-config-systemd", "live-tools", "calamares", "calamares-settings-debian"}.issubset(removed), "installed target removes live-only and installer packages")
require(package_cleanup.get("backend") == "apt" and package_cleanup.get("update_db") is False, "target cleanup uses offline APT removal without refreshing package indexes")
require(configs["grubcfg.conf"].get("defaults", {}).get("GRUB_TIMEOUT") == 5 and configs["grubcfg.conf"].get("defaults", {}).get("GRUB_DEFAULT") == "0", "GRUB defaults satisfy Calamares schema")
require(configs["fstab.conf"].get("crypttabOptions") == "luks,keyscript=/bin/cat", "crypttab uses initramfs-tools compatible keyscript")
require("integrated into the ISO build overlay" in readme, "installer is staged in the build overlay pending real installation tests")
require("Live runtime discovery" in readme and "Virtual hardware matrix" in readme, "media and BIOS/UEFI gates remain documented")
workflow = (ROOT / ".github/workflows/build-iso.yml").read_text(encoding="utf-8")
require("alpha-installer.list.chroot" in workflow, "ISO workflow includes the Calamares package list")
require("workflow_dispatch:" in workflow and "paths:" in workflow and "ci/iso-build-trigger" in workflow, "ISO build supports manual dispatch and a narrowly scoped marker-only push trigger")
require((ROOT / "ci/iso-build-trigger").is_file(), "controlled ISO build trigger marker exists")
for rel in ("etc/calamares/settings.conf", "etc/calamares/modules/partition.conf", "etc/calamares/modules/users.conf", "etc/calamares/modules/displaymanager.conf", "etc/calamares/modules/unpackfs.conf", "etc/calamares/modules/bootloader.conf", "etc/calamares/modules/remove-live-autologin.conf", "etc/calamares/branding/alpha/branding.desc"):
    require((ROOT / "alpha-layer/config/includes.chroot" / rel).is_file(), "ISO overlay contains " + rel)
launcher = (ROOT / "alpha-layer/config/includes.chroot/usr/share/applications/calamares-install-debian.desktop").read_text(encoding="utf-8")
require("Name=Install ALPHA OS" in launcher and "Exec=pkexec calamares" in launcher, "ISO overlay replaces Debian installer launcher with ALPHA branding")
hidden_launcher = (ROOT / "alpha-layer/config/includes.chroot/usr/share/applications/calamares.desktop").read_text(encoding="utf-8")
require("NoDisplay=true" in hidden_launcher, "generic duplicate Calamares launcher is hidden")
menu_path = ROOT / "alpha-layer/config/includes.chroot/etc/xdg/openbox/menu.xml"
menu_tree = ET.parse(menu_path)
menu_text = menu_path.read_text(encoding="utf-8")
require("xmlns=\"http://openbox.org/3.4/menu\"" in menu_text, "Openbox menu uses the supported XML namespace")
require("pkexec calamares" in menu_text and "rofi -show drun" in menu_text, "Openbox menu exposes installer and full application launcher")
require(all(name in menu_text for name in ("assistant_app.py", "command_center.py", "system_manager_ui.py", "system_monitor.py")), "Openbox menu exposes ALPHA core desktop tools")
autostart = (overlay / "etc/xdg/openbox/autostart").read_text(encoding="utf-8")
qemu_test = (ROOT / "ci/test-iso-qemu.sh").read_text(encoding="utf-8")
require("/run/live/medium/live/filesystem.squashfs" in autostart and "ALPHA_LIVE_MEDIA_SQUASHFS_READY" in autostart, "live desktop records evidence of the live-media SquashFS path")
require("ALPHA_LIVE_MEDIA_SQUASHFS_READY" in qemu_test and "ALPHA_LIVE_MEDIA_SQUASHFS_MISSING" in qemu_test, "BIOS/UEFI QEMU test enforces live-media mount-path evidence")
package_list = (ROOT / "alpha-layer/config/package-lists/alpha-core.list.chroot").read_text(encoding="utf-8")
require(not re.search(r"(?m)^calamares(?:\s|$)", package_list), "Calamares is isolated in the live installer package list, not the installed system core list")
package_list = (BASE / "alpha-installer.list.chroot").read_text(encoding="utf-8").splitlines()
packages = {line.strip() for line in package_list if line.strip() and not line.lstrip().startswith("#")}
required_packages = {"calamares", "calamares-settings-debian", "squashfs-tools", "rsync", "sudo", "parted", "dosfstools", "efibootmgr", "grub-pc-bin", "grub-efi-amd64-bin"}
require(required_packages.issubset(packages), "staged package list includes Calamares, extraction, sudo, partition and BIOS/UEFI tools")
require("sudo" in packages, "live session includes sudo for the live-config privilege bootstrap")
require("alpha-installer.list.chroot" in workflow, "installer package list is consumed by ISO build")
target_packages = set(line.strip() for line in (ROOT / "alpha-layer/config/package-lists/alpha-core.list.chroot").read_text(encoding="utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#"))
required_target = {"sudo", "cryptsetup", "cryptsetup-initramfs", "keyutils", "grub-pc-bin", "grub-efi-amd64-bin", "efibootmgr"}
require(required_target.issubset(target_packages), "installed target includes sudo, GRUB BIOS/UEFI and LUKS initramfs support")
require({"pkexec", "polkitd", "lxpolkit"}.issubset(target_packages), "live and installed desktop include PolicyKit authentication components")
require((overlay / "etc/calamares/settings.conf").read_text(encoding="utf-8") == settings, "ISO overlay settings exactly match validated Calamares settings")
require((BASE / "partition.conf").read_text(encoding="utf-8") == partition, "legacy partition prototype and active module config remain synchronized")
require((overlay / "etc/calamares/branding/alpha/branding.desc").read_text(encoding="utf-8") == (BASE / "branding/alpha/branding.desc").read_text(encoding="utf-8"), "ISO overlay branding descriptor matches validated ALPHA branding")
require((overlay / "etc/calamares/branding/alpha/alpha-mark.svg").read_bytes() == (BASE / "branding/alpha/alpha-mark.svg").read_bytes(), "ISO overlay includes the exact ALPHA branding logo")
for name in ("partition.conf", "users.conf", "displaymanager.conf", "unpackfs.conf", "bootloader.conf", "remove-live-autologin.conf", "remove-installer-from-target.conf", "packages.conf", "grubcfg.conf", "fstab.conf", "create-guardian-access-group.conf", "create-voice-transport-group.conf", "enable-guardian-service.conf"):
    require((overlay / "etc/calamares/modules" / name).read_text(encoding="utf-8") == (MODULES / name).read_text(encoding="utf-8"), "ISO overlay module matches validated " + name)
overlay_packages = {line.strip() for line in (ROOT / "alpha-layer/config/package-lists/alpha-installer.list.chroot").read_text(encoding="utf-8").splitlines() if line.strip() and not line.lstrip().startswith("#")}
require(overlay_packages == packages, "ISO installer package list exactly matches validated dependency list")
require((overlay / "usr/lib/alpha/remove_installer_from_target.py").read_text(encoding="utf-8") == cleanup_script, "ISO overlay contains the exact target installer cleanup helper")

guardian_modules = ("guardian_authority_daemon.py", "guardian_authority_service.py", "guardian_authority_lifecycle.py", "guardian_snapshot_sequence_store.py", "guardian_logind_session_resolver.py", "guardian_session_binding_coordinator.py", "guardian_session_liveness_monitor.py", "guardian_session_request_ipc_server.py")
for name in guardian_modules:
    require((overlay / "usr/lib/alpha/guardian" / name).read_text(encoding="utf-8") == (ROOT / "tools/alpha-agent" / name).read_text(encoding="utf-8"), "ISO overlay stages the exact Guardian runtime module " + name)
require((overlay / "etc/calamares/modules/enable-guardian-service.conf").read_text(encoding="utf-8") == (MODULES / "enable-guardian-service.conf").read_text(encoding="utf-8"), "ISO overlay contains the exact Guardian enablement job")
require((overlay / "usr/lib/alpha/guardian_session_request_client.py").read_text(encoding="utf-8") == (ROOT / "tools/alpha-agent/guardian_session_request_client.py").read_text(encoding="utf-8"), "ISO overlay stages the exact desktop Guardian session request client")
require((overlay / "etc/calamares/modules/create-guardian-access-group.conf").read_text(encoding="utf-8") == (MODULES / "create-guardian-access-group.conf").read_text(encoding="utf-8"), "ISO overlay contains the exact Guardian group provisioning job")
require("enable alpha-guardian.service" in (overlay / "etc/systemd/system-preset/90-alpha.preset").read_text(encoding="utf-8"), "systemd preset enables the Guardian authority service")

print("[PASS] ALPHA Calamares configuration checks complete; this is not yet a real installation test.")
