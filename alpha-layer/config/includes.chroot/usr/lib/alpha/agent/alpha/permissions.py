"""Policy broker for ALPHA AGENT workspace file capabilities."""
from __future__ import annotations
import hashlib, json, os, secrets, sqlite3
import stat
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from enum import Enum
from pathlib import Path


class Operation(str, Enum):
    READ = "read"
    WRITE = "write"
    DELETE = "delete"


class Decision(str, Enum):
    ALLOW = "allow"
    APPROVAL_REQUIRED = "approval_required"
    DENY = "deny"


@dataclass(frozen=True)
class Action:
    owner_id: str
    operation: Operation
    path: str
    content_sha256: str | None = None
    expected_original_sha256: str | None = None
    source_path: str | None = None
    capability_id: str | None = None


class BackupPublicationUncertain(OSError):
    """A verified backup is visible, but directory durability/cleanup is uncertain."""

    def __init__(self, path: str, sha256: str, reason: str, *, verified: bool):
        super().__init__(reason)
        self.path = path
        self.sha256 = sha256
        self.published = True
        self.verified = verified


@dataclass(frozen=True)
class Authorization:
    decision: Decision
    reason: str
    approval_id: str | None = None


class PermissionBroker:
    """Authorize exact file actions under one workspace; never executes them."""
    def __init__(self, workspace: str | Path, approval_db: str | Path):
        self.workspace = Path(workspace).resolve()
        self.workspace.mkdir(parents=True, exist_ok=True)
        self.approval_db = Path(approval_db)
        self.approval_db.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(self.approval_db) as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS approvals (
                approval_id TEXT PRIMARY KEY, owner_id TEXT NOT NULL,
                action_digest TEXT NOT NULL, created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                status TEXT NOT NULL CHECK(status IN ('pending','approved','consumed','rejected','expired'))
            )""")
            db.execute("""CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT, owner_id TEXT NOT NULL,
                operation TEXT NOT NULL, path TEXT NOT NULL, decision TEXT NOT NULL,
                reason TEXT NOT NULL, created_at TEXT NOT NULL
            )""")

    def resolve_workspace_path(self, requested_path: str) -> Path:
        if not requested_path or "\x00" in requested_path:
            raise ValueError("A valid relative workspace path is required.")
        candidate = Path(requested_path)
        if candidate.is_absolute():
            raise PermissionError("Absolute paths are not permitted.")
        if ".." in candidate.parts:
            raise PermissionError("Parent-directory traversal is not permitted.")
        unresolved = self.workspace / candidate
        current = self.workspace
        for part in candidate.parts:
            current = current / part
            if current.is_symlink():
                raise PermissionError("Symbolic links are not permitted.")
        resolved = unresolved.resolve(strict=False)
        try:
            resolved.relative_to(self.workspace)
        except ValueError as exc:
            raise PermissionError("Path escapes the configured workspace.") from exc
        return resolved

    def open_workspace_file(self, requested_path: str) -> int:
        """Open an existing regular file beneath the workspace without following symlinks.

        Returns an OS file descriptor owned by the caller. The caller MUST close
        it with os.close(). This is a descriptor-relative primitive; callers
        must operate on the returned descriptor, not re-resolve the path.
        """
        if not requested_path or "\x00" in requested_path:
            raise ValueError("A valid relative file path is required.")
        candidate = Path(requested_path)
        if candidate.is_absolute():
            raise PermissionError("Absolute paths are not permitted.")
        if ".." in candidate.parts:
            raise PermissionError("Parent-directory traversal is not permitted.")
        parts = [part for part in candidate.parts if part not in {"", "."}]
        if not parts:
            raise ValueError("A file path, not the workspace root, is required.")
        required = ("O_NOFOLLOW", "O_DIRECTORY", "O_CLOEXEC")
        if any(not hasattr(os, flag) for flag in required) or os.open not in os.supports_dir_fd:
            raise OSError("Descriptor-relative no-follow access is unavailable.")
        directory_flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        file_flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
        current_fd = os.open(self.workspace, directory_flags)
        try:
            for part in parts[:-1]:
                next_fd = os.open(part, directory_flags, dir_fd=current_fd)
                os.close(current_fd)
                current_fd = next_fd
            file_fd = os.open(parts[-1], file_flags, dir_fd=current_fd)
            try:
                if not stat.S_ISREG(os.fstat(file_fd).st_mode):
                    raise PermissionError("Only regular files can be opened by this capability.")
                return file_fd
            except Exception:
                os.close(file_fd)
                raise
        finally:
            os.close(current_fd)

    def inspect_workspace_file(self, requested_path: str, *, max_bytes: int = 256 * 1024) -> dict:
        """Return a bounded, stable snapshot of an existing regular UTF-8 file.

        The file is opened once through descriptor-relative no-follow traversal.
        Metadata is compared before and after reading to reject concurrent edits.
        """
        if not 1 <= max_bytes <= 256 * 1024:
            raise ValueError("The inspection limit must be between 1 byte and 256 KiB.")
        fd = self.open_workspace_file(requested_path)
        try:
            before = os.fstat(fd)
            if before.st_size > max_bytes:
                raise ValueError("Existing file exceeds the 256 KiB inspection limit.")
            chunks = []
            total = 0
            while True:
                chunk = os.read(fd, min(65536, max_bytes + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("Existing file exceeds the 256 KiB inspection limit.")
            after = os.fstat(fd)
            stable_before = (
                before.st_dev, before.st_ino, before.st_size,
                before.st_mtime_ns, before.st_ctime_ns,
            )
            stable_after = (
                after.st_dev, after.st_ino, after.st_size,
                after.st_mtime_ns, after.st_ctime_ns,
            )
            if stable_before != stable_after or total != after.st_size:
                raise OSError("File changed while its snapshot was being inspected.")
            content = b"".join(chunks)
            try:
                content.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError("Only UTF-8 text files can be prepared for repair.") from exc
            return {
                "sha256": hashlib.sha256(content).hexdigest(),
                "size_bytes": total,
                "device": after.st_dev,
                "inode": after.st_ino,
                "mtime_ns": after.st_mtime_ns,
                "ctime_ns": after.st_ctime_ns,
            }
        finally:
            os.close(fd)

    @staticmethod
    def _digest(action: Action) -> str:
        payload = {"owner_id": action.owner_id, "operation": action.operation.value,
                   "path": action.path, "content_sha256": action.content_sha256}
        # Preserve the digest format for legacy tickets that do not bind an
        # original snapshot; repair tickets explicitly add that extra binding.
        if action.expected_original_sha256 is not None:
            payload["expected_original_sha256"] = action.expected_original_sha256
        if action.source_path is not None:
            payload["source_path"] = action.source_path
        if action.capability_id is not None:
            payload["capability_id"] = action.capability_id
        return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()).hexdigest()

    def authorize(self, action: Action, approval_ttl_seconds: int = 300) -> Authorization:
        if not action.owner_id.strip():
            reason = "An authenticated owner is required."
            self._audit(action, Decision.DENY, reason)
            return Authorization(Decision.DENY, reason)
        try:
            self.resolve_workspace_path(action.path)
        except (ValueError, PermissionError) as exc:
            self._audit(action, Decision.DENY, str(exc))
            return Authorization(Decision.DENY, str(exc))
        if action.operation is Operation.READ:
            self._audit(action, Decision.ALLOW, "Workspace read is permitted.")
            return Authorization(Decision.ALLOW, "Workspace read is permitted.")
        if action.operation is Operation.WRITE:
            digest = action.content_sha256 or ""
            if len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest.lower()):
                reason = "Writes require a valid SHA-256 content digest."
                self._audit(action, Decision.DENY, reason)
                return Authorization(Decision.DENY, reason)
            if not 1 <= approval_ttl_seconds <= 900:
                reason = "Approval lifetime must be between 1 and 900 seconds."
                self._audit(action, Decision.DENY, reason)
                return Authorization(Decision.DENY, reason)
            ticket = secrets.token_urlsafe(24)
            now = datetime.now(timezone.utc)
            with sqlite3.connect(self.approval_db) as db:
                db.execute("INSERT INTO approvals VALUES(?,?,?,?,?,'pending')",
                           (ticket, action.owner_id, self._digest(action), now.isoformat(),
                            (now + timedelta(seconds=approval_ttl_seconds)).isoformat()))
            self._audit(action, Decision.APPROVAL_REQUIRED,
                        "Write requires approval for this exact path and content digest.")
            return Authorization(
                Decision.APPROVAL_REQUIRED,
                "Write requires approval for this exact path and content digest.",
                ticket,
            )
        if action.operation is Operation.DELETE:
            if not 1 <= approval_ttl_seconds <= 900:
                reason = "Approval lifetime must be between 1 and 900 seconds."
                self._audit(action, Decision.DENY, reason)
                return Authorization(Decision.DENY, reason)
            ticket = secrets.token_urlsafe(24)
            now = datetime.now(timezone.utc)
            with sqlite3.connect(self.approval_db) as db:
                db.execute("INSERT INTO approvals VALUES(?,?,?,?,?,'pending')",
                           (ticket, action.owner_id, self._digest(action), now.isoformat(),
                            (now + timedelta(seconds=approval_ttl_seconds)).isoformat()))
            self._audit(action, Decision.APPROVAL_REQUIRED, "Delete requires approval for this exact action.")
            return Authorization(Decision.APPROVAL_REQUIRED, "Delete requires approval for this exact action.", ticket)
        reason = "Unsupported operation."
        self._audit(action, Decision.DENY, reason)
        return Authorization(Decision.DENY, reason)

    def approve(self, approval_id: str, owner_id: str, action: Action) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.approval_db) as db:
            row = db.execute("SELECT action_digest,expires_at,status FROM approvals WHERE approval_id=? AND owner_id=?",
                             (approval_id, owner_id)).fetchone()
            if row is None or row[2] != "pending" or row[1] <= now:
                if row is not None and row[2] == "pending" and row[1] <= now:
                    db.execute("UPDATE approvals SET status='expired' WHERE approval_id=?", (approval_id,))
                return False
            if action.owner_id != owner_id or row[0] != self._digest(action):
                return False
            cur = db.execute("UPDATE approvals SET status='approved' WHERE approval_id=? AND owner_id=? AND status='pending'",
                             (approval_id, owner_id))
            return cur.rowcount == 1

    def consume_approval(self, approval_id: str, owner_id: str, action: Action) -> bool:
        now = datetime.now(timezone.utc).isoformat()
        with sqlite3.connect(self.approval_db) as db:
            row = db.execute("SELECT action_digest,expires_at,status FROM approvals WHERE approval_id=? AND owner_id=?",
                             (approval_id, owner_id)).fetchone()
            if row is None or row[2] != "approved" or row[1] <= now:
                return False
            if action.owner_id != owner_id or row[0] != self._digest(action):
                return False
            cur = db.execute("UPDATE approvals SET status='consumed' WHERE approval_id=? AND owner_id=? AND status='approved'",
                             (approval_id, owner_id))
            return cur.rowcount == 1


    def create_verified_backup(
        self,
        approval_id: str,
        owner_id: str,
        source_path: str,
        backup_action: Action,
        *,
        expected_original_sha256: str,
        max_bytes: int = 256 * 1024,
    ) -> dict:
        """Create and verify a no-replace backup after a separate approval.

        The backup destination is an explicit WRITE action bound to the
        original bytes' digest. Source and destination must be siblings.
        The original file is never modified by this operation.
        """
        if backup_action.operation is not Operation.WRITE or backup_action.owner_id != owner_id:
            raise PermissionError("A matching owner-bound WRITE backup action is required.")
        if not 1 <= max_bytes <= 256 * 1024:
            raise ValueError("The backup limit must be between 1 and 256 KiB.")
        if (len(expected_original_sha256) != 64 or
                any(c not in "0123456789abcdef" for c in expected_original_sha256.lower())):
            raise ValueError("A valid original SHA-256 digest is required.")
        if backup_action.content_sha256 != expected_original_sha256:
            raise PermissionError("Backup approval must bind the original content digest.")
        if backup_action.expected_original_sha256 != expected_original_sha256:
            raise PermissionError("Backup approval must bind the expected original snapshot.")
        if backup_action.source_path != source_path:
            raise PermissionError("Backup approval must bind the exact original source path.")
        source_parts = [p for p in Path(source_path).parts if p not in {"", "."}]
        backup_parts = [p for p in Path(backup_action.path).parts if p not in {"", "."}]
        if len(source_parts) < 1 or len(backup_parts) < 1 or source_parts[:-1] != backup_parts[:-1]:
            raise ValueError("Backup must be created beside the original file.")
        if source_parts[-1] == backup_parts[-1]:
            raise ValueError("Backup destination must differ from the original file.")

        source_fd = self.open_workspace_file(source_path)
        parent_fd = -1
        temporary_fd = -1
        published = False
        temporary_name = f".alpha-backup-{secrets.token_hex(16)}.tmp"
        try:
            before = os.fstat(source_fd)
            if before.st_size > max_bytes:
                raise ValueError("Original file exceeds the backup size limit.")
            chunks = []
            total = 0
            while True:
                chunk = os.read(source_fd, min(65536, max_bytes + 1 - total))
                if not chunk:
                    break
                chunks.append(chunk)
                total += len(chunk)
                if total > max_bytes:
                    raise ValueError("Original file exceeds the backup size limit.")
            original = b"".join(chunks)
            after = os.fstat(source_fd)
            stable_before = (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns, before.st_ctime_ns)
            stable_after = (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns, after.st_ctime_ns)
            digest = hashlib.sha256(original).hexdigest()
            if stable_before != stable_after or total != after.st_size:
                raise OSError("Original changed while the backup source was being read.")
            if digest != expected_original_sha256:
                raise PermissionError("Original no longer matches the approved snapshot.")
            try:
                original.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError("Only UTF-8 text backups are supported.") from exc

            parent_fd, target_name = self._open_workspace_parent(backup_action.path)
            try:
                os.stat(target_name, dir_fd=parent_fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise FileExistsError("Backup destination already exists; overwrite is prohibited.")

            if not self.consume_approval(approval_id, owner_id, backup_action):
                raise PermissionError("Backup approval is invalid, expired, or already consumed.")

            flags = os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
            temporary_fd = os.open(temporary_name, flags, 0o600, dir_fd=parent_fd)
            view = memoryview(original)
            while view:
                written = os.write(temporary_fd, view)
                if written <= 0:
                    raise OSError("Unable to complete backup write.")
                view = view[written:]
            os.fsync(temporary_fd)
            verified = hashlib.sha256()
            offset = 0
            while offset < total:
                block = os.pread(temporary_fd, min(65536, total - offset), offset)
                if not block:
                    raise OSError("Backup verification read was incomplete.")
                verified.update(block)
                offset += len(block)
            if verified.hexdigest() != expected_original_sha256:
                raise OSError("Backup verification digest does not match the original.")
            os.link(temporary_name, target_name, src_dir_fd=parent_fd,
                    dst_dir_fd=parent_fd, follow_symlinks=False)
            published = True
            os.unlink(temporary_name, dir_fd=parent_fd)
            temporary_name = ""
            os.fsync(parent_fd)
            self._audit(backup_action, Decision.ALLOW, "Approved backup created and SHA-256 verified.")
            return {"created": True, "path": backup_action.path, "source_path": source_path,
                    "bytes_written": total, "sha256": verified.hexdigest(),
                    "verified": True, "overwritten": False}
        except Exception as exc:
            if published and parent_fd >= 0:
                # A failure after link() must not be reported as if no backup
                # exists. Re-open the published name without following links
                # and verify the exact bytes before reporting the ambiguous state.
                try:
                    verify_fd = os.open(
                        target_name, os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC,
                        dir_fd=parent_fd,
                    )
                    try:
                        info = os.fstat(verify_fd)
                        if not stat.S_ISREG(info.st_mode) or info.st_size != total:
                            raise OSError("Published backup identity/size verification failed.")
                        check = hashlib.sha256()
                        offset = 0
                        while offset < total:
                            block = os.pread(verify_fd, min(65536, total - offset), offset)
                            if not block:
                                raise OSError("Published backup verification read was incomplete.")
                            check.update(block)
                            offset += len(block)
                        if check.hexdigest() != expected_original_sha256:
                            raise OSError("Published backup digest verification failed.")
                    finally:
                        os.close(verify_fd)
                except Exception as verify_exc:
                    self._audit(backup_action, Decision.DENY,
                                f"Backup publication state requires manual inspection: {type(verify_exc).__name__}.")
                    raise BackupPublicationUncertain(
                        backup_action.path, expected_original_sha256,
                        "Backup may be published, but its final identity could not be verified.",
                        verified=False,
                    ) from exc
                self._audit(backup_action, Decision.ALLOW,
                            "Backup is published and content-verified; directory durability or temp cleanup is uncertain.")
                raise BackupPublicationUncertain(
                    backup_action.path, expected_original_sha256,
                    "Backup is published and verified, but cleanup or directory durability is uncertain.",
                    verified=True,
                ) from exc
            self._audit(backup_action, Decision.DENY, f"Verified backup failed: {type(exc).__name__}.")
            raise
        finally:
            if temporary_fd >= 0:
                os.close(temporary_fd)
            if parent_fd >= 0:
                if temporary_name:
                    try:
                        os.unlink(temporary_name, dir_fd=parent_fd)
                    except FileNotFoundError:
                        pass
                os.close(parent_fd)
            os.close(source_fd)


    def _audit(self, action: Action, decision: Decision, reason: str) -> None:
        with sqlite3.connect(self.approval_db) as db:
            db.execute("INSERT INTO audit(owner_id,operation,path,decision,reason,created_at) VALUES(?,?,?,?,?,?)",
                       (action.owner_id, action.operation.value, action.path, decision.value, reason,
                        datetime.now(timezone.utc).isoformat()))


    def _open_workspace_parent(self, requested_path: str) -> tuple[int, str]:
        """Open a target's parent directory by descriptor without following links."""
        if not requested_path or "\x00" in requested_path:
            raise ValueError("A valid relative file path is required.")
        candidate = Path(requested_path)
        if candidate.is_absolute():
            raise PermissionError("Absolute paths are not permitted.")
        if ".." in candidate.parts:
            raise PermissionError("Parent-directory traversal is not permitted.")
        parts = [part for part in candidate.parts if part not in {"", "."}]
        if not parts:
            raise ValueError("A file path, not the workspace root, is required.")
        required = ("O_NOFOLLOW", "O_DIRECTORY", "O_CLOEXEC")
        if any(not hasattr(os, flag) for flag in required):
            raise OSError("Descriptor-relative no-follow access is unavailable.")
        if os.open not in os.supports_dir_fd or os.link not in os.supports_dir_fd:
            raise OSError("Descriptor-relative file creation is unavailable.")
        flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
        current_fd = os.open(self.workspace, flags)
        try:
            for part in parts[:-1]:
                next_fd = os.open(part, flags, dir_fd=current_fd)
                os.close(current_fd)
                current_fd = next_fd
            return current_fd, parts[-1]
        except Exception:
            os.close(current_fd)
            raise

    def validate_new_file_target(self, requested_path: str) -> None:
        """Preflight a new-file destination without following links or mutating it.

        The commit path repeats the no-replace check atomically; this preflight
        only prevents issuing tickets for missing parents or existing entries.
        """
        parent_fd, target_name = self._open_workspace_parent(requested_path)
        try:
            try:
                os.stat(target_name, dir_fd=parent_fd, follow_symlinks=False)
            except FileNotFoundError:
                return
            raise FileExistsError("Target already exists; replacement is disabled.")
        finally:
            os.close(parent_fd)

    def create_workspace_file(
        self,
        approval_id: str,
        owner_id: str,
        action: Action,
        content: bytes,
        *,
        max_bytes: int = 256 * 1024,
    ) -> dict:
        """Atomically create a new file after consuming exact, single-use approval.

        Existing targets are never overwritten. A same-directory temporary file
        is fsynced and linked into place with no-replace semantics. Parent and
        final symlinks are not followed. This deliberately does not implement
        replacement, deletion, backups, or rollback.
        """
        if action.operation is not Operation.WRITE or action.owner_id != owner_id:
            raise PermissionError("A matching owner-bound WRITE action is required.")
        if not isinstance(content, bytes):
            raise TypeError("File content must be bytes.")
        if not 1 <= max_bytes <= 256 * 1024:
            raise ValueError("The write limit must be between 1 and 256 KiB.")
        if len(content) > max_bytes:
            raise ValueError("File content exceeds the configured write limit.")
        try:
            content.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise ValueError("Only UTF-8 text files are supported.") from exc
        digest = hashlib.sha256(content).hexdigest()
        if action.content_sha256 != digest:
            raise PermissionError("Content does not match the approved SHA-256 digest.")

        parent_fd = -1
        temporary_name = f".alpha-{secrets.token_hex(16)}.tmp"
        temporary_fd = -1
        created = False
        try:
            parent_fd, target_name = self._open_workspace_parent(action.path)
            # Fail early for an existing target; link() below is the atomic
            # no-replace guard against a concurrent creator.
            try:
                os.stat(target_name, dir_fd=parent_fd, follow_symlinks=False)
            except FileNotFoundError:
                pass
            else:
                raise FileExistsError("Target already exists; replacement is disabled.")

            if not self.consume_approval(approval_id, owner_id, action):
                raise PermissionError("Approval is invalid, expired, or already consumed.")

            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC
            temporary_fd = os.open(temporary_name, flags, 0o600, dir_fd=parent_fd)
            view = memoryview(content)
            while view:
                written = os.write(temporary_fd, view)
                if written <= 0:
                    raise OSError("Unable to complete the file write.")
                view = view[written:]
            os.fsync(temporary_fd)
            os.close(temporary_fd)
            temporary_fd = -1

            # Hard-link creation is atomic and fails if target_name exists.
            os.link(
                temporary_name, target_name,
                src_dir_fd=parent_fd, dst_dir_fd=parent_fd,
                follow_symlinks=False,
            )
            created = True
            os.unlink(temporary_name, dir_fd=parent_fd)
            temporary_name = ""
            os.fsync(parent_fd)
            self._audit(action, Decision.ALLOW, "Approved new file created atomically.")
            return {
                "created": True,
                "path": action.path,
                "bytes_written": len(content),
                "sha256": digest,
                "overwritten": False,
            }
        except Exception as exc:
            self._audit(action, Decision.DENY, f"Atomic file creation failed: {type(exc).__name__}.")
            raise
        finally:
            if temporary_fd >= 0:
                os.close(temporary_fd)
            if parent_fd >= 0:
                if temporary_name:
                    try:
                        os.unlink(temporary_name, dir_fd=parent_fd)
                    except FileNotFoundError:
                        pass
                os.close(parent_fd)
