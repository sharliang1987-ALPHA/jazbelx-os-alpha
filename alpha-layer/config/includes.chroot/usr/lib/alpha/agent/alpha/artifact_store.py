"""Content-addressed local artifact storage with bounded streaming SHA-256 verification."""
from __future__ import annotations
import hashlib
import os
import secrets
import stat
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

MAX_ARTIFACT_BYTES = 256 * 1024 * 1024
CHUNK_BYTES = 1024 * 1024

class ArtifactStoreError(ValueError):
    pass

@dataclass(frozen=True)
class StoredArtifact:
    sha256: str
    size_bytes: int
    storage_name: str
    created: bool

class ArtifactStore:
    """Stores verified wheel bytes only; never extracts, imports, or installs them."""
    def __init__(self, root: str | Path):
        self.root = Path(root)
        self.root.mkdir(mode=0o700, parents=True, exist_ok=True)
        info = self.root.lstat()
        if not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode):
            raise ArtifactStoreError("Artifact root must be a real directory, not a symlink.")
        if info.st_uid != os.getuid():
            raise ArtifactStoreError("Artifact root must be owned by the service user.")
        os.chmod(self.root, 0o700)

    def _open_root(self) -> int:
        flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)
        try:
            return os.open(self.root, flags)
        except OSError as exc:
            raise ArtifactStoreError("Cannot safely open artifact root.") from exc

    @staticmethod
    def _hash_existing(dir_fd: int, name: str) -> tuple[str, int]:
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(name, flags, dir_fd=dir_fd)
        digest = hashlib.sha256()
        size = 0
        try:
            info = os.fstat(fd)
            if not stat.S_ISREG(info.st_mode):
                raise ArtifactStoreError("Stored artifact is not a regular file.")
            while True:
                chunk = os.read(fd, CHUNK_BYTES)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_ARTIFACT_BYTES:
                    raise ArtifactStoreError("Stored artifact exceeds the size limit.")
                digest.update(chunk)
        finally:
            os.close(fd)
        return digest.hexdigest(), size

    def put(self, package, stream: BinaryIO) -> StoredArtifact:
        if not hasattr(package, "sha256s") or not package.sha256s:
            raise ArtifactStoreError("A validated lockfile package is required.")
        if not hasattr(stream, "read"):
            raise ArtifactStoreError("Artifact input must be a binary stream.")
        dir_fd = self._open_root()
        temp_name = ".incoming-" + secrets.token_hex(16)
        fd = None
        try:
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
            fd = os.open(temp_name, flags, 0o600, dir_fd=dir_fd)
            digest = hashlib.sha256()
            size = 0
            while True:
                chunk = stream.read(CHUNK_BYTES)
                if chunk == b"":
                    break
                if not isinstance(chunk, bytes):
                    raise ArtifactStoreError("Artifact stream must return bytes.")
                size += len(chunk)
                if size > MAX_ARTIFACT_BYTES:
                    raise ArtifactStoreError("Artifact exceeds the 256 MiB limit.")
                digest.update(chunk)
                view = memoryview(chunk)
                while view:
                    written = os.write(fd, view)
                    if written <= 0:
                        raise ArtifactStoreError("Short write while storing artifact.")
                    view = view[written:]
            if size == 0:
                raise ArtifactStoreError("Empty artifacts are not accepted.")
            actual = digest.hexdigest()
            if actual not in package.sha256s:
                raise ArtifactStoreError("Artifact SHA-256 does not match the approved lockfile hashes.")
            os.fsync(fd)
            os.close(fd)
            fd = None
            final_name = actual + ".whl"
            try:
                os.link(temp_name, final_name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd, follow_symlinks=False)
                created = True
            except FileExistsError:
                existing_digest, existing_size = self._hash_existing(dir_fd, final_name)
                if existing_digest != actual or existing_size != size:
                    raise ArtifactStoreError("Content-addressed artifact collision or corruption detected.")
                created = False
            os.unlink(temp_name, dir_fd=dir_fd)
            os.fsync(dir_fd)
            return StoredArtifact(actual, size, final_name, created)
        except OSError as exc:
            raise ArtifactStoreError("Artifact storage operation failed.") from exc
        finally:
            if fd is not None:
                os.close(fd)
            try:
                os.unlink(temp_name, dir_fd=dir_fd)
            except FileNotFoundError:
                pass
            os.close(dir_fd)

    def verify(self, sha256: str) -> StoredArtifact:
        if not isinstance(sha256, str) or len(sha256) != 64 or any(c not in "0123456789abcdef" for c in sha256):
            raise ArtifactStoreError("Invalid SHA-256 identifier.")
        name = sha256 + ".whl"
        dir_fd = self._open_root()
        try:
            actual, size = self._hash_existing(dir_fd, name)
            if actual != sha256:
                raise ArtifactStoreError("Stored artifact integrity check failed.")
            return StoredArtifact(actual, size, name, False)
        except OSError as exc:
            raise ArtifactStoreError("Artifact is missing or cannot be read safely.") from exc
        finally:
            os.close(dir_fd)
