"""Provision a private per-desktop-user directory for Guardian snapshot IPC.

The shared root is root-owned and sticky (01777). Each desktop account creates
only its own UID-named child, changes its group to the configured Guardian
access group, and restricts traversal to that group (0710). The snapshot server
then creates its socket in that child with mode 0660.
"""
from __future__ import annotations

import grp
import os
import stat
from pathlib import Path


class GuardianSnapshotDirectoryError(RuntimeError):
    """The desktop snapshot socket directory could not be secured."""


def provision_snapshot_socket_directory(
    base_path: str | Path = "/run/alpha-voice",
    *,
    uid: int | None = None,
    group_name: str = "alpha-guardian",
    base_owner_uid: int = 0,
    base_group_gid: int = 0,
) -> Path:
    """Create or validate the calling desktop user's private socket directory."""
    actual_uid = os.getuid()
    target_uid = actual_uid if uid is None else uid
    if type(target_uid) is not int or target_uid != actual_uid:
        raise GuardianSnapshotDirectoryError("directory UID must match the calling desktop user")
    if type(base_owner_uid) is not int or base_owner_uid < 0:
        raise ValueError("base_owner_uid must be a non-negative integer")
    if type(base_group_gid) is not int or base_group_gid < 0:
        raise ValueError("base_group_gid must be a non-negative integer")
    if not isinstance(group_name, str) or not group_name or "/" in group_name or any(c.isspace() for c in group_name):
        raise ValueError("group_name is malformed")
    try:
        guardian_gid = grp.getgrnam(group_name).gr_gid
    except KeyError as exc:
        raise GuardianSnapshotDirectoryError("Guardian access group does not exist") from exc

    base = Path(base_path)
    if not base.is_absolute():
        raise ValueError("base_path must be absolute")
    try:
        info = base.lstat()
    except OSError as exc:
        raise GuardianSnapshotDirectoryError("shared runtime directory is unavailable") from exc
    mode = stat.S_IMODE(info.st_mode)
    if (not stat.S_ISDIR(info.st_mode) or info.st_uid != base_owner_uid
            or info.st_gid != base_group_gid or mode != 0o1777):
        raise GuardianSnapshotDirectoryError("shared runtime directory must be root-owned, sticky, and mode 01777")

    child = base / str(target_uid)
    try:
        child.mkdir(mode=0o700)
        os.chown(child, target_uid, guardian_gid)
        os.chmod(child, 0o710)
    except FileExistsError:
        pass
    except OSError as exc:
        raise GuardianSnapshotDirectoryError("could not create private Guardian socket directory") from exc

    try:
        child_info = child.lstat()
    except OSError as exc:
        raise GuardianSnapshotDirectoryError("private Guardian socket directory is unavailable") from exc
    if (not stat.S_ISDIR(child_info.st_mode) or child_info.st_uid != target_uid
            or child_info.st_gid != guardian_gid or stat.S_IMODE(child_info.st_mode) != 0o710):
        raise GuardianSnapshotDirectoryError("private Guardian socket directory ownership or mode is invalid")
    return child
