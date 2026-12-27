"""Durable, fail-closed SQLite storage for capability manifests and lifecycle events."""
from __future__ import annotations
import json
import hashlib
import os
from pathlib import Path
import re
import sqlite3
import stat
import threading
from dataclasses import asdict
from .capability_registry import (CapabilityManifest, CapabilityRegistry, CapabilityState, RegistryError, canonical_digest)

_MAX_DB_PATH = 4096
_LOCK = threading.RLock()

def _manifest_json(item: CapabilityManifest) -> str:
    data = asdict(item)
    data["state"] = item.state.value
    data["inputs"] = [list(pair) for pair in item.inputs]
    data["effects"] = list(item.effects)
    return json.dumps(data, sort_keys=True, separators=(",", ":"))

def _storage_digest(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _from_json(raw: str) -> CapabilityManifest:
    data = json.loads(raw)
    data["state"] = CapabilityState(data["state"])
    data["inputs"] = tuple(tuple(pair) for pair in data["inputs"])
    data["effects"] = tuple(data["effects"])
    return CapabilityManifest(**data)

class PersistentCapabilityRegistry:
    """SQLite persistence only; this class never grants or executes permissions."""
    def __init__(self, database_path: str | Path):
        path = Path(database_path).expanduser()
        if len(str(path)) > _MAX_DB_PATH:
            raise RegistryError("Capability database path is too long.")
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and (path.is_symlink() or not path.is_file()):
            raise RegistryError("Capability database must be a regular non-symlink file.")
        self.path = path
        self._initialize()

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys=ON")
        connection.execute("PRAGMA busy_timeout=10000")
        return connection

    def _initialize(self):
        with _LOCK:
            connection = self._connect()
            try:
                connection.execute("PRAGMA journal_mode=WAL")
                connection.execute("PRAGMA synchronous=FULL")
                connection.executescript("""
                    CREATE TABLE IF NOT EXISTS capabilities (
                        capability_id TEXT PRIMARY KEY,
                        manifest_json TEXT NOT NULL,
                        manifest_digest TEXT NOT NULL,
                        revision INTEGER NOT NULL CHECK(revision > 0),
                        created_at TEXT NOT NULL DEFAULT (strftime("%Y-%m-%dT%H:%M:%fZ","now")),
                        updated_at TEXT NOT NULL DEFAULT (strftime("%Y-%m-%dT%H:%M:%fZ","now"))
                    );
                    CREATE TABLE IF NOT EXISTS capability_events (
                        event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                        capability_id TEXT NOT NULL,
                        revision INTEGER NOT NULL,
                        previous_state TEXT,
                        new_state TEXT NOT NULL,
                        manifest_digest TEXT NOT NULL,
                        event_json TEXT NOT NULL,
                        created_at TEXT NOT NULL DEFAULT (strftime("%Y-%m-%dT%H:%M:%fZ","now")),
                        FOREIGN KEY(capability_id) REFERENCES capabilities(capability_id)
                    );
                    CREATE INDEX IF NOT EXISTS capability_events_lookup
                    ON capability_events(capability_id, event_id);
                    CREATE TRIGGER IF NOT EXISTS capability_events_no_update
                    BEFORE UPDATE ON capability_events
                    BEGIN SELECT RAISE(ABORT, 'capability audit events are immutable'); END;
                    CREATE TRIGGER IF NOT EXISTS capability_events_no_delete
                    BEFORE DELETE ON capability_events
                    BEGIN SELECT RAISE(ABORT, 'capability audit events are immutable'); END;
                """)
                os.chmod(self.path, stat.S_IRUSR | stat.S_IWUSR)
            finally:
                connection.close()

    def _load(self, connection, capability_id):
        row = connection.execute(
            "SELECT manifest_json,manifest_digest FROM capabilities WHERE capability_id=?",
            (capability_id,),
        ).fetchone()
        if row is None:
            return None
        item = _from_json(row["manifest_json"])
        if _storage_digest(row["manifest_json"]) != row["manifest_digest"]:
            raise RegistryError("Stored capability manifest integrity check failed.")
        return item

    def _save_transition(self, connection, old, new, event):
        revision_row = connection.execute("SELECT revision FROM capabilities WHERE capability_id=?", (new.capability_id,)).fetchone()
        revision = (revision_row["revision"] + 1) if revision_row else 1
        encoded = _manifest_json(new)
        digest = _storage_digest(encoded)
        connection.execute("""INSERT INTO capabilities(capability_id,manifest_json,manifest_digest,revision)
            VALUES(?,?,?,?) ON CONFLICT(capability_id) DO UPDATE SET
            manifest_json=excluded.manifest_json, manifest_digest=excluded.manifest_digest,
            revision=excluded.revision, updated_at=strftime("%Y-%m-%dT%H:%M:%fZ","now")"""
            , (new.capability_id, encoded, digest, revision))
        connection.execute("""INSERT INTO capability_events(
            capability_id,revision,previous_state,new_state,manifest_digest,event_json)
            VALUES(?,?,?,?,?,?)""",
            (new.capability_id, revision, old.state.value if old else None, new.state.value,
             digest, json.dumps(event, sort_keys=True, separators=(",", ":"))))
        return new

    def propose(self, raw, *, raw_size: int):
        # Reuse the canonical validator and manifest size policy.
        validator = CapabilityRegistry()
        result = validator.propose(raw, raw_size=raw_size)
        item = validator.get(result["id"])
        with _LOCK:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                if self._load(connection, item.capability_id) is not None:
                    raise RegistryError("Capability ID already exists; use a new ID for a new implementation.")
                self._save_transition(connection, None, item, {"type":"proposed","manifest_digest":result["manifest_digest"]})
                connection.commit()
                return result
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()

    def _transition(self, capability_id, transition, event):
        with _LOCK:
            connection = self._connect()
            try:
                connection.execute("BEGIN IMMEDIATE")
                old = self._load(connection, capability_id)
                if old is None:
                    raise RegistryError("Unknown capability.")
                new = transition(old)
                self._save_transition(connection, old, new, event)
                connection.commit()
                return new
            except Exception:
                connection.rollback()
                raise
            finally:
                connection.close()

    def record_validation(self, capability_id, *, source_digest, test_report_digest, sandbox_profile, sandbox_passed):
        def apply(item):
            if item.state is not CapabilityState.PROPOSED:
                raise RegistryError("Only a proposed capability can be validated.")
            if item.source_digest is None or source_digest != item.source_digest:
                raise RegistryError("Validation must match the declared source digest.")
            for digest in (source_digest, test_report_digest):
                if not isinstance(digest, str) or not re.fullmatch(r"[0-9a-f]{64}", digest):
                    raise RegistryError("Validation digests must be lowercase SHA-256.")
            if sandbox_passed is not True:
                raise RegistryError("A passing isolated test result is required.")
            profile = sandbox_profile
            if not isinstance(profile, str) or not profile or len(profile) > 100:
                raise RegistryError("Invalid sandbox profile.")
            evidence = json.dumps({"source_digest":source_digest,"test_report_digest":test_report_digest,
                "sandbox_profile":profile,"sandbox_passed":True}, sort_keys=True, separators=(",", ":")).encode()
            import hashlib
            from dataclasses import replace
            return replace(item, state=CapabilityState.VALIDATED,
                validation_digest=hashlib.sha256(evidence).hexdigest(), sandbox_profile=profile)
        return self._transition(capability_id, apply, {"type":"validated","source_digest":source_digest,
            "test_report_digest":test_report_digest,"sandbox_profile":sandbox_profile})

    def record_review(self, capability_id, *, reviewer_id, review_ref):
        def apply(item):
            if item.state is not CapabilityState.VALIDATED:
                raise RegistryError("Only a validated capability can be reviewed.")
            from dataclasses import replace
            if not isinstance(reviewer_id,str) or not reviewer_id or len(reviewer_id)>128 or not isinstance(review_ref,str) or not review_ref or len(review_ref)>256:
                raise RegistryError("Invalid review evidence.")
            return replace(item,state=CapabilityState.APPROVED,reviewer_id=reviewer_id,review_ref=review_ref)
        return self._transition(capability_id, apply, {"type":"approved","reviewer_id":reviewer_id,"review_ref":review_ref})

    def mark_available(self, capability_id, *, permission_ref, runtime_profile):
        def apply(item):
            if item.state is not CapabilityState.APPROVED:
                raise RegistryError("Only an approved capability can be marked available.")
            if not all(isinstance(v,str) and v and len(v)<=256 for v in (permission_ref,runtime_profile)):
                raise RegistryError("Invalid permission or runtime reference.")
            from dataclasses import replace
            return replace(item,state=CapabilityState.AVAILABLE,permission_ref=permission_ref,runtime_profile=runtime_profile)
        return self._transition(capability_id, apply, {"type":"available","permission_ref":permission_ref,"runtime_profile":runtime_profile})

    def disable(self, capability_id):
        def apply(item):
            from dataclasses import replace
            return replace(item,state=CapabilityState.DISABLED)
        return self._transition(capability_id, apply, {"type":"disabled"})

    def get(self, capability_id):
        connection = self._connect()
        try:
            return self._load(connection, capability_id)
        finally:
            connection.close()

    def snapshot(self):
        connection = self._connect()
        try:
            rows = connection.execute(
                "SELECT capability_id,manifest_json,manifest_digest FROM capabilities ORDER BY capability_id"
            ).fetchall()
            items = []
            for row in rows:
                item = _from_json(row["manifest_json"])
                if _storage_digest(row["manifest_json"]) != row["manifest_digest"]:
                    raise RegistryError("Stored capability manifest integrity check failed.")
                items.append(item)
            return tuple(items)
        finally:
            connection.close()

    def events(self, capability_id, *, limit=100):
        if isinstance(limit,bool) or not isinstance(limit,int) or not 1<=limit<=500:
            raise RegistryError("Event limit must be between 1 and 500.")
        connection = self._connect()
        try:
            rows = connection.execute("SELECT event_id,revision,previous_state,new_state,manifest_digest,event_json,created_at FROM capability_events WHERE capability_id=? ORDER BY event_id DESC LIMIT ?",(capability_id,limit)).fetchall()
            return [dict(row) for row in rows]
        finally:
            connection.close()
