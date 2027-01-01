"""Provision the desktop user's isolated PCM transport socket directory."""
from __future__ import annotations

from pathlib import Path

from guardian_snapshot_socket_directory import (
    GuardianSnapshotDirectoryError,
    provision_snapshot_socket_directory,
)


class GuardianPCMSocketDirectoryError(PermissionError):
    """PCM transport runtime directory is missing or unsafe."""


def provision_pcm_socket_directory(
    base_path: str | Path = "/run/alpha-pcm",
    *,
    group_name: str = "alpha-voice-transport",
    base_owner_uid: int = 0,
    base_group_gid: int = 0,
) -> Path:
    """Create the caller's UID-scoped 0710 directory for the PCM listener."""
    try:
        return provision_snapshot_socket_directory(
            base_path,
            group_name=group_name,
            base_owner_uid=base_owner_uid,
            base_group_gid=base_group_gid,
        )
    except (GuardianSnapshotDirectoryError, OSError, ValueError) as exc:
        raise GuardianPCMSocketDirectoryError(
            "cannot provision isolated PCM transport socket directory"
        ) from exc
