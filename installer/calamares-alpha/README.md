# ALPHA OS — Calamares integration prototype

**Status: integrated into the ISO build overlay; Debian Trixie package/schema checks are automated. Release 0.2 has not yet been built or installation-tested.**

Target platform: Debian 13 Trixie amd64, Calamares 3.3.14-1.

## Configured components
- Explicit Calamares sequence for a normal chroot-based installation.
- A target-chroot shellprocess creates the dedicated system group `alpha-guardian` before the users module runs. users.conf adds the selected desktop user to that group as well as Debian's sudo group; root-password setup and autologin remain disabled.
- Password policy requires at least eight characters; home directory permissions are private (0700).
- displaymanager.conf selects LightDM and Openbox.
- bootloader.conf selects GRUB for BIOS/UEFI, keeps Debian's EFI directory ID (required by Debian's GRUB EFI binary), and enables the EFI fallback loader.
- packages.conf removes live-only packages, Calamares and Debian installer settings from the installed target before initramfs regeneration.
- A second target-chroot cleanup removes installer-only launchers, Calamares configuration and the installer entry from the installed Openbox menu; the live ISO keeps its installer.
- fstab.conf configures the initramfs-tools-compatible crypttab keyscript; grubcfg.conf enables GRUB cryptodisk for encrypted roots.
- The sequence uses luksbootkeyfile, packages, initramfscfg and grubcfg for encrypted root volumes. Encrypted-swap hibernation/resume is not supported in this first release.
- unpackfs.conf reads /run/live/medium/live/filesystem.squashfs and expands it into the target root.
- remove-live-autologin.conf runs inside the target root and removes the live-only LightDM diagnostic/autologin drop-in after display-manager configuration.
- Installation confirmation is mandatory; partitioning has no preselected destructive action; ext4/LUKS1 are the supported defaults, swap choices are none/small, and LVM remains disabled.

## Live-media source evidence
The ISO boots with boot=live and stores the root image at /live/filesystem.squashfs. Debian Trixie live-boot defines /run/live/medium as its mount point and live as the media subdirectory. Therefore the staged unpackfs path resolves to /run/live/medium/live/filesystem.squashfs. This is supported by the Trixie live-boot source baseline, but still requires runtime confirmation in ALPHA's own QEMU boot before enabling installation.

## Package closure draft
alpha-installer.list.chroot stages Calamares plus Debian's matching settings package (module defaults and Qt dependencies), SquashFS extraction, rsync, sudo, partitioning, filesystem and BIOS/UEFI boot tools. ALPHA overrides the Debian settings and launcher; it does not use Debian's product identity or installer sequence. The build workflow now consumes this list when a manually approved 0.2 build is started. The staged dependency closure installs successfully on Debian Trixie amd64 CI. The module schemas for unpackfs, packages, grubcfg, fstab, displaymanager and bootloader are validated against the installed Debian package. The debug UI is smoke-tested; Python job modules are separately checked for installed descriptors/scripts because Calamares loads some jobs lazily.

## Guardian service deployment staging
- The ISO overlay now stages the eight Python runtime modules under `/usr/lib/alpha/guardian`; CI checks each staged file against its authoritative source under `tools/alpha-agent`.
- `/usr/lib/sysusers.d/alpha-guardian.conf` creates an unprivileged `alpha-guardian` service account and its system group. Calamares creates the access group before creating the selected desktop account; the selected account is added to that group.
- `alpha-guardian.service` runs under the dedicated account, owns a private state directory and a group-readable runtime socket directory, and is enabled offline by a Calamares shellprocess after target package cleanup.
- The daemon discovers the desktop UID and access GID from the actual `alpha-guardian` group membership. It fails closed unless exactly one non-service account belongs to that group; no UID/GID is hard-coded.
- This is deployment wiring and static/CI validation only. A disposable-disk Calamares installation and first-boot QEMU test are still required to prove systemd-sysusers ordering, group membership, service startup, socket ownership, logind peer binding and clean shutdown. Audio consent and PipeWire enforcement remain separate gates.

## Guardian account-group provisioning\n- `create-guardian-access-group.conf` runs in the target chroot after filesystem extraction and before the Calamares `users` module.\n- `/usr/sbin/groupadd --system --force alpha-guardian` lets Debian allocate the system GID and is safe to repeat if the group already exists.\n- The selected account receives membership through `users.conf`; no UID or GID is hard-coded.\n- This provisions only the group and account membership. It does not install the Guardian daemon modules, create its runtime/state directories, configure a systemd unit, or prove socket authorization on a booted installation. Those remain separate deployment and runtime gates.\n\n## Release boundary
The installer package list, configuration, branding and launchers are staged in the ISO build overlay and consumed by the manual ISO build workflow. They are not present in the already released ALPHA OS 0.1 image. The next ISO build must remain gated until live-media discovery and disposable-disk installation tests pass.

## Blocking integration gates
1. **Live runtime discovery:** boot ALPHA's own ISO in QEMU and record /run/live/medium, the exact filesystem.squashfs path, and its mount source in the guest. Test BIOS and UEFI.
2. **Image extraction:** run unpackfs against a disposable QEMU target disk; verify the extracted root contains the expected ALPHA system and that the source is not the target disk.
3. **Mount/FSTAB:** validate GPT/UEFI and MBR/BIOS partition mappings, swap policy, UUID generation and ESP mount.
4. **Bootloader:** prove GRUB installation target selection in both firmware modes; verify the host/runner disk is never selected.
5. **Live-user isolation:** the user account is created at boot by live-config and was absent from the base SquashFS inspection. Verify again against the final target after unpackfs; only the Calamares-selected account may exist as a normal user.
6. **Autologin removal:** verify the final target has no autologin setting in any LightDM config source after the cleanup job.
7. **Machine identity:** regenerate machine-id, SSH host keys (if present), initramfs and filesystem identifiers as appropriate.
8. **Package closure:** resolve all packages on Debian Trixie amd64 and verify Calamares modules, Qt dependencies, partition tools, GRUB variants, filesystem tools and policy integration.
9. **Failure behavior:** test cancellation before commit, simulated failure during copy, bootloader failure, and recovery/logging without leaking passwords.
10. **Virtual hardware matrix:** disposable QEMU disks only; test BIOS/MBR and UEFI/GPT. No physical disk test until those pass.

## Architecture decision
Calamares is the installation transaction coordinator, not ALPHA's system intelligence. ALPHA's installer preflight/permission layer must inspect hardware, storage, firmware mode, available space, media integrity and proposed disk changes. It then presents a deterministic plan. Calamares performs supported install jobs only after the user confirms the final disk plan. The permission layer must never silently approve repartitioning or overwrite operations.

## Account lifecycle
- Live session: temporary user, created by live-config during boot; the base SquashFS inspection found no such account.
- Installer: create `alpha-guardian` idempotently in the target, then collect display name, username and password through Calamares users module and add only that selected user to the Guardian access group.
- Installed OS: exactly the selected account; no generic password, no known default password, no copied live account, no autologin.
- First boot: verify the selected account can log in and elevate through sudo.

## Autonomy and authorization
ALPHA may perform non-destructive inventory and prepare a proposed install plan without repeated prompts. A destructive storage operation requires one explicit, informed approval that names the physical disk, partitions and data-loss consequence. Reboot after installation is a separate explicit choice.

## Acceptance criteria
A release candidate is blocked until automated tests prove:
- YAML parses and all referenced module configs exist.
- Calamares debug mode loads every configured module on exact Debian package version.
- The live-media source is found and unpacked correctly.
- The installed system has no live user/autologin and has the chosen admin user.
- BIOS/MBR and UEFI/GPT installations boot in QEMU.
- No host/runner disks are touched by tests.
- CI artifacts include logs and disk-image metadata, never passwords or secrets.

## Source baselines
- Calamares settings and modules: Debian Trixie Calamares 3.3.14-1.
- Live media mount path: Debian Trixie live-boot 1:20250815~deb13u1.
- Module options are checked against Calamares 3.3 source contracts, not guessed from current upstream main.
