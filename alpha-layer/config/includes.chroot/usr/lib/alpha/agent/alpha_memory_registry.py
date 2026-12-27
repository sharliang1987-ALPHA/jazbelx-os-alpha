"""SQLite-backed project ACL registry consumed by AlphaMemoryGateway.

This local prototype enforces project-scoped search authorization and lease
revalidation. It is separate from the Rust MemoryStore identity tables; do not
assume membership in one database grants access in the other.
"""
from contextlib import contextmanager
import os
import sqlite3
import stat
from pathlib import Path

ROLES = frozenset({"owner", "editor", "reader"})
STATUSES = frozenset({"active", "revoked"})
PROJECT_STATUSES = frozenset({"active", "disabled"})


class RegistryError(RuntimeError):
    pass


class AuthorizationRegistry:
    def __init__(self, database_path):
        raw_path = Path(database_path).expanduser()
        if str(raw_path) == ":memory:":
            raise ValueError("Use a file-backed database for registry tests")
        raw_parent = raw_path.parent
        raw_parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        parent = raw_parent.resolve(strict=True)
        if raw_parent.absolute() != parent:
            raise RegistryError("Registry directory must not contain symlink components")
        parent_stat = parent.stat()
        if not stat.S_ISDIR(parent_stat.st_mode) or parent_stat.st_uid != os.geteuid():
            raise RegistryError("Registry directory must be owned by the current user")
        if stat.S_IMODE(parent_stat.st_mode) & 0o077:
            raise RegistryError("Registry directory permissions must be 0700 or stricter")
        candidate = parent / raw_path.name
        if candidate.name in ("", ".", ".."):
            raise RegistryError("Invalid registry database filename")
        try:
            fd = os.open(candidate, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
        except FileExistsError:
            fd = None
        if fd is not None:
            os.close(fd)
        self.database_path = str(candidate)
        self._validate_database_file()
        self.initialize()

    def _validate_database_file(self):
        try:
            info = os.lstat(self.database_path)
        except FileNotFoundError as exc:
            raise RegistryError("Registry database disappeared") from exc
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid():
            raise RegistryError("Registry database must be a regular file owned by the current user")
        if info.st_nlink != 1:
            raise RegistryError("Registry database hard links are not allowed")
        if stat.S_IMODE(info.st_mode) & 0o077:
            raise RegistryError("Registry database permissions must be 0600 or stricter")

    def _connect(self):
        self._validate_database_file()
        db = sqlite3.connect(self.database_path, timeout=2.0, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("PRAGMA busy_timeout = 2000")
        return db

    @contextmanager
    def _connection(self):
        db = self._connect()
        try:
            yield db
        finally:
            db.close()

    def initialize(self):
        with self._connection() as db:
            db.execute("PRAGMA journal_mode = WAL")
            db.executescript("""
                CREATE TABLE IF NOT EXISTS projects (
                    project_id TEXT PRIMARY KEY,
                    project_ref TEXT NOT NULL UNIQUE,
                    status TEXT NOT NULL CHECK(status IN ('active','disabled')),
                    authz_version INTEGER NOT NULL DEFAULT 1 CHECK(authz_version > 0),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS memberships (
                    project_id TEXT NOT NULL REFERENCES projects(project_id) ON DELETE RESTRICT,
                    principal_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('owner','editor','reader')),
                    status TEXT NOT NULL CHECK(status IN ('active','revoked')),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY(project_id, principal_id),
                    CHECK(length(trim(principal_id)) > 0)
                );
                CREATE TABLE IF NOT EXISTS authorization_audit (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    project_id TEXT,
                    principal_id TEXT NOT NULL,
                    action TEXT NOT NULL,
                    outcome TEXT NOT NULL,
                    authz_version INTEGER,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE INDEX IF NOT EXISTS memberships_principal_idx
                    ON memberships(principal_id, status);
                CREATE TRIGGER IF NOT EXISTS authorization_audit_no_update
                    BEFORE UPDATE ON authorization_audit
                    BEGIN SELECT RAISE(ABORT, 'authorization audit is immutable'); END;
                CREATE TRIGGER IF NOT EXISTS authorization_audit_no_delete
                    BEFORE DELETE ON authorization_audit
                    BEGIN SELECT RAISE(ABORT, 'authorization audit is immutable'); END;
            """)

    def create_project(self, *, project_id, project_ref, owner_principal_id):
        if not all(isinstance(v, str) and v.strip() for v in
                   (project_id, project_ref, owner_principal_id)):
            raise ValueError("Project and owner identifiers must be nonblank strings")
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("INSERT INTO projects(project_id, project_ref, status) VALUES(?,?,'active')",
                       (project_id, project_ref))
            db.execute("""INSERT INTO memberships(project_id, principal_id, role, status)
                          VALUES(?,?,'owner','active')""", (project_id, owner_principal_id))
            db.execute("""INSERT INTO authorization_audit
                          (project_id, principal_id, action, outcome, authz_version)
                          VALUES(?,?,'create_project','success',1)""",
                       (project_id, owner_principal_id))
            db.commit()

    def grant_member(self, *, project_id, principal_id, role):
        if not isinstance(role, str) or role not in ROLES:
            raise ValueError("Unknown role")
        if not isinstance(principal_id, str) or not principal_id.strip():
            raise ValueError("Principal identifier must be nonblank")
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute("""INSERT INTO memberships(project_id, principal_id, role, status)
                                VALUES(?,?,?,'active')""", (project_id, principal_id, role))
            db.execute("UPDATE projects SET authz_version=authz_version+1 WHERE project_id=?",
                       (project_id,))
            db.execute("""INSERT INTO authorization_audit
                          (project_id, principal_id, action, outcome, authz_version)
                          SELECT ?,?,'grant_member','success',authz_version
                          FROM projects WHERE project_id=?""",
                       (project_id, principal_id, project_id))
            db.commit()

    def change_member(self, *, project_id, principal_id, role=None, status=None):
        if role is not None and (not isinstance(role, str) or role not in ROLES):
            raise ValueError("Unknown role")
        if status is not None and (not isinstance(status, str) or status not in STATUSES):
            raise ValueError("Unknown membership status")
        if role is None and status is None:
            raise ValueError("At least one membership field is required")
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT 1 FROM memberships
                                WHERE project_id=? AND principal_id=?""",
                             (project_id, principal_id)).fetchone()
            if row is None:
                db.rollback()
                raise RegistryError("Membership not found")
            if role is not None:
                db.execute("""UPDATE memberships SET role=?, updated_at=CURRENT_TIMESTAMP
                              WHERE project_id=? AND principal_id=?""",
                           (role, project_id, principal_id))
            if status is not None:
                db.execute("""UPDATE memberships SET status=?, updated_at=CURRENT_TIMESTAMP
                              WHERE project_id=? AND principal_id=?""",
                           (status, project_id, principal_id))
            db.execute("UPDATE projects SET authz_version=authz_version+1 WHERE project_id=?",
                       (project_id,))
            db.execute("""INSERT INTO authorization_audit
                          (project_id, principal_id, action, outcome, authz_version)
                          SELECT ?,?,'change_member','success',authz_version
                          FROM projects WHERE project_id=?""",
                       (project_id, principal_id, project_id))
            db.commit()

    def set_project_status(self, *, project_id, status):
        if not isinstance(status, str) or status not in PROJECT_STATUSES:
            raise ValueError("Unknown project status")
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute("""UPDATE projects SET status=?, authz_version=authz_version+1
                                WHERE project_id=?""", (status, project_id))
            if cur.rowcount != 1:
                db.rollback()
                raise RegistryError("Project not found")
            db.execute("""INSERT INTO authorization_audit
                          (project_id, principal_id, action, outcome, authz_version)
                          SELECT ?, 'system', 'set_project_status', ?, authz_version
                          FROM projects WHERE project_id=?""",
                       (project_id, status, project_id))
            db.commit()

    def authorize_search_lease(self, *, principal_id, project_ref):
        """Return an authorization snapshot without holding a DB transaction.

        The returned lease is only a snapshot. Call validate_search_lease after
        the protected operation and discard results if the epoch has changed.
        """
        from alpha_memory_authorization import authorize_search
        valid_principal = isinstance(principal_id, str) and bool(principal_id.strip())
        valid_project_ref = isinstance(project_ref, str) and bool(project_ref.strip())
        with self._connection() as db:
            project = None
            membership = None
            if valid_project_ref:
                project = db.execute(
                    """SELECT project_id, project_ref, status, authz_version
                       FROM projects WHERE project_ref=?""", (project_ref,)
                ).fetchone()
            if project is not None and valid_principal:
                membership = db.execute(
                    """SELECT project_id, principal_id, role, status
                       FROM memberships WHERE project_id=? AND principal_id=?""",
                    (project["project_id"], principal_id)
                ).fetchone()
            decision = authorize_search(
                principal_id=principal_id, project_ref=project_ref,
                project=dict(project) if project else None,
                membership=dict(membership) if membership else None,
                registry_available=True)
            project_id = project["project_id"] if project else None
            version = project["authz_version"] if project else None
        self._audit_search(project_id, principal_id, decision.reason, version)
        if not decision.allowed:
            return decision, None
        lease = {
            "principal_id": principal_id,
            "project_id": decision.canonical_project_id,
            "project_ref": project_ref,
            "authz_version": version,
        }
        return decision, lease

    def validate_search_lease(self, lease):
        """Re-check membership, project state and epoch after external dispatch."""
        if not isinstance(lease, dict):
            return False
        principal_id = lease.get("principal_id")
        project_id = lease.get("project_id")
        project_ref = lease.get("project_ref")
        epoch = lease.get("authz_version")
        if (not isinstance(principal_id, str) or not principal_id.strip()
                or not isinstance(project_id, str) or not project_id
                or not isinstance(project_ref, str) or not project_ref
                or isinstance(epoch, bool) or not isinstance(epoch, int)):
            return False
        with self._connection() as db:
            row = db.execute(
                """SELECT p.project_id, p.project_ref, p.status, p.authz_version,
                          m.principal_id, m.role, m.status AS membership_status
                   FROM projects p
                   JOIN memberships m ON m.project_id=p.project_id
                   WHERE p.project_id=? AND p.project_ref=? AND m.principal_id=?""",
                (project_id, project_ref, principal_id)
            ).fetchone()
        valid = row is not None and (
            row["status"] == "active"
            and row["membership_status"] == "active"
            and row["role"] in {"owner", "editor", "reader"}
            and row["authz_version"] == epoch
        )
        if not valid:
            self._audit_search(project_id, principal_id, "AUTHORIZATION_REVOKED", epoch)
        return valid

    def _audit_search(self, project_id, principal_id, outcome, version):
        safe_principal = principal_id if isinstance(principal_id, str) else ""
        with self._connection() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO authorization_audit
                   (project_id, principal_id, action, outcome, authz_version)
                   VALUES(?,?,'search',?,?)""",
                (project_id, safe_principal, outcome, version))
            db.commit()

    @contextmanager
    def authorized_search(self, *, principal_id, project_ref):
        """Compatibility wrapper; does not hold a transaction across caller work."""
        decision, _lease = self.authorize_search_lease(
            principal_id=principal_id, project_ref=project_ref)
        yield decision
