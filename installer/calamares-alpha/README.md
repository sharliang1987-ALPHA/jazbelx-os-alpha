# ALPHA OS — Calamares integration prototype

**Status: design/configuration prototype only. It is deliberately not copied into the ISO.**

Target platform: Debian 13 Trixie amd64, Calamares 3.3.14-1.

## Implemented in this prototype
- Explicit Calamares module sequence for a normal chroot-based installation.
- User creation is part of the visible pre-install workflow and executed in the target system.
- Installation confirmation is mandatory (prompt-install: true).
- Partitioning starts with no destructive choice selected.
- LVM is hidden until its recovery and support policy is designed.
- A target-chroot shellprocess job removes the live-only LightDM autologin drop-in after the display-manager module has configured the installed system.
- Installer cancellation remains available; cancellation during execution cannot promise rollback of disk blocks already written.

## Deliberately not enabled
The prototype is not deployable yet. Do not copy it into alpha-layer/config/includes.chroot/etc/calamares, add Calamares to the package list, or add a desktop launcher until every gate below is closed.

## Blocking integration gates
1. **Media discovery:** identify the actual live-media mount path and verify the squashfs path on BIOS and UEFI boots. No guessed path is accepted.
2. **Image extraction:** configure and test unpackfs.conf against the real filesystem.squashfs; prove the source is not the target disk and the copied root is complete.
3. **Mount/FSTAB:** validate the exact partition-to-mount mapping for GPT/UEFI and MBR/BIOS, including swap policy and UUID generation.
4. **Bootloader:** prove GRUB installation target selection in both firmware modes and ensure no host disk is selected accidentally.
5. **Live-user isolation:** the account created by live-config exists only in the running Live session; verify it is not present in the extracted SquashFS. The installed account must come only from Calamares users module.
6. **Autologin removal:** the target shellprocess removes the live-only LightDM drop-in after displaymanager configuration. Verify the final target has no autologin setting in any LightDM config source.
7. **Machine identity:** regenerate machine-id, SSH host keys (if present), initramfs and filesystem identifiers as appropriate.
8. **Package closure:** verify all Calamares modules, Qt/KDE dependencies, partition tools, GRUB variants, filesystem tools and policy integration are present in Debian Trixie.
9. **Failure behavior:** test cancellation before commit, simulated failure during copy, bootloader failure, and recovery/logging without leaking passwords.
10. **Virtual hardware matrix:** disposable QEMU disks only; test BIOS/MBR and UEFI/GPT. No physical disk test until those pass.

## Architecture decision
Calamares is the installation transaction coordinator, not ALPHA's system intelligence. ALPHA's own installer preflight/permission layer must inspect hardware, storage, firmware mode, available space, media integrity and proposed disk changes. It then presents a deterministic plan. Calamares performs supported install jobs only after the user confirms the final disk plan. The permission layer must never silently approve repartitioning or overwrite operations.

## Account lifecycle
- Live session: temporary account user, created by live-config during boot; its credentials are not copied from the running session into the target.
- Installer: collect display name, username and password through the Calamares users module.
- Installed OS: create exactly the selected account; no generic password, no known default password, no copied live account, no autologin.
- First boot: verify account and login manager; do not ask for credentials again if installation completed correctly.

## Autonomy and authorization
ALPHA may perform non-destructive inventory and prepare a proposed install plan without repeated prompts. A destructive storage operation requires one explicit, informed approval that names the physical disk, partitions and data-loss consequence. Reboot after installation is a separate explicit choice.

## Acceptance criteria
A release candidate is blocked until automated tests prove:
- YAML parses and all referenced module configs exist.
- Calamares debug mode loads every configured module on the exact Debian package version.
- Installer source media is found and unpacked correctly.
- The installed system has no live user/autologin and has the chosen admin user.
- BIOS/MBR and UEFI/GPT installations boot in QEMU.
- No host/runner disks are touched by tests.
- CI artifacts include logs and disk-image metadata, never passwords or secrets.

## Source baseline
The sequence and top-level keys follow Debian Trixie Calamares 3.3.14-1. The shellprocess configuration follows the 3.3 module contract: dontChroot=false runs commands in the target root. Module configuration must be checked against that exact version, not copied from current upstream main.
