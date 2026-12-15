"""Persistent approval-gated workflow records for ALPHA AGENT.

This store records plans and explicit authorization decisions only. It does not
create executable queue tasks, dispatch workers, or mark steps as completed.
"""
from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import timedelta
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class WorkflowStore:
    def __init__(self, database: str | Path):
        self.database = str(database)
        Path(self.database).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS workflows (
                    workflow_id TEXT PRIMARY KEY,
                    owner_id TEXT NOT NULL,
                    objective TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN ('active','rejected','cancelled')),
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_workflows_owner
                    ON workflows(owner_id, created_at);
                CREATE TABLE IF NOT EXISTS workflow_steps (
                    workflow_id TEXT NOT NULL,
                    step_id INTEGER NOT NULL,
                    task_type TEXT NOT NULL,
                    path TEXT NOT NULL,
                    explanation TEXT NOT NULL,
                    depends_on_json TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN
                        ('awaiting_approval','blocked','approved','running','succeeded','failed','rejected','cancelled')),
                    decision_reason TEXT,
                    result_json TEXT,
                    error TEXT,
                    worker_id TEXT,
                    lease_until TEXT,
                    attempts INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(workflow_id, step_id),
                    FOREIGN KEY(workflow_id) REFERENCES workflows(workflow_id)
                );
                CREATE TABLE IF NOT EXISTS workflow_events (
                    event_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    workflow_id TEXT NOT NULL,
                    owner_id TEXT NOT NULL,
                    step_id INTEGER,
                    event TEXT NOT NULL,
                    details_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_workflow_events
                    ON workflow_events(workflow_id, event_id);
            """)
            # Forward-compatible additive migration for databases created by 0.19.
            existing = {row["name"] for row in db.execute("PRAGMA table_info(workflow_steps)")}
            migrations = {
                "result_json": "TEXT",
                "error": "TEXT",
                "worker_id": "TEXT",
                "lease_until": "TEXT",
                "attempts": "INTEGER NOT NULL DEFAULT 0",
            }
            for column, declaration in migrations.items():
                if column not in existing:
                    db.execute(f"ALTER TABLE workflow_steps ADD COLUMN {column} {declaration}")

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.database, timeout=10, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=10000")
        try:
            yield db
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _event(db, workflow_id, owner_id, event, step_id=None, details=None):
        db.execute(
            """INSERT INTO workflow_events
               (workflow_id,owner_id,step_id,event,details_json,created_at)
               VALUES(?,?,?,?,?,?)""",
            (workflow_id, owner_id, step_id, event,
             json.dumps(details or {}, sort_keys=True), _now()),
        )

    @staticmethod
    def _serialize(db, workflow_row):
        steps = db.execute(
            "SELECT * FROM workflow_steps WHERE workflow_id=? ORDER BY step_id",
            (workflow_row["workflow_id"],),
        ).fetchall()
        return {
            "workflow_id": workflow_row["workflow_id"],
            "objective": workflow_row["objective"],
            "summary": workflow_row["summary"],
            "status": workflow_row["status"],
            "created_at": workflow_row["created_at"],
            "updated_at": workflow_row["updated_at"],
            "steps": [{
                "step_id": row["step_id"],
                "task_type": row["task_type"],
                "path": row["path"],
                "explanation": row["explanation"],
                "depends_on": json.loads(row["depends_on_json"]),
                "status": row["status"],
                "decision_reason": row["decision_reason"],
                "result": json.loads(row["result_json"]) if row["result_json"] else None,
                "error": row["error"],
                "attempts": row["attempts"],
            } for row in steps],
        }

    def create(self, owner_id: str, proposal: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(owner_id, str) or not owner_id.strip():
            raise ValueError("Authenticated owner is required.")
        if not isinstance(proposal, dict):
            raise ValueError("Workflow proposal must be an object.")
        objective, summary, steps = proposal.get("objective"), proposal.get("summary"), proposal.get("steps")
        if not isinstance(objective, str) or not objective.strip() or len(objective) > 1000:
            raise ValueError("Invalid workflow objective.")
        if not isinstance(summary, str) or not summary.strip() or len(summary) > 1000:
            raise ValueError("Invalid workflow summary.")
        if not isinstance(steps, list) or not 1 <= len(steps) <= 8:
            raise ValueError("A workflow must contain 1 to 8 steps.")
        allowed = {"workspace_list", "workspace_read_file", "workspace_analyze_text"}
        for index, step in enumerate(steps, 1):
            if not isinstance(step, dict) or set(step) != {
                "step_id", "task_type", "path", "explanation", "depends_on"
            }:
                raise ValueError("Invalid workflow step structure.")
            if step["step_id"] != index or step["task_type"] not in allowed:
                raise ValueError("Invalid step order or unregistered capability.")
            if not isinstance(step["path"], str) or not 1 <= len(step["path"]) <= 1024:
                raise ValueError("Invalid workflow path.")
            if not isinstance(step["explanation"], str) or not 1 <= len(step["explanation"]) <= 500:
                raise ValueError("Invalid step explanation.")
            deps = step["depends_on"]
            if not isinstance(deps, list) or len(set(deps)) != len(deps):
                raise ValueError("Invalid step dependencies.")
            if any(type(dep) is not int or dep < 1 or dep >= index for dep in deps):
                raise ValueError("Dependencies must reference unique earlier steps.")

        workflow_id, now = str(uuid.uuid4()), _now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(
                """INSERT INTO workflows
                   (workflow_id,owner_id,objective,summary,status,created_at,updated_at)
                   VALUES(?,?,?,?,?,?,?)""",
                (workflow_id, owner_id, objective.strip(), summary.strip(), "active", now, now),
            )
            for step in steps:
                state = "awaiting_approval" if not step["depends_on"] else "blocked"
                db.execute(
                    """INSERT INTO workflow_steps
                       (workflow_id,step_id,task_type,path,explanation,depends_on_json,
                        status,created_at,updated_at)
                       VALUES(?,?,?,?,?,?,?,?,?)""",
                    (workflow_id, step["step_id"], step["task_type"], step["path"],
                     step["explanation"], json.dumps(step["depends_on"]), state, now, now),
                )
            self._event(db, workflow_id, owner_id, "created", details={"step_count": len(steps)})
            row = db.execute("SELECT * FROM workflows WHERE workflow_id=?", (workflow_id,)).fetchone()
            result = self._serialize(db, row)
            db.commit()
            return result

    def get(self, workflow_id: str, owner_id: str) -> dict[str, Any] | None:
        with self._connect() as db:
            row = db.execute(
                "SELECT * FROM workflows WHERE workflow_id=? AND owner_id=?",
                (workflow_id, owner_id),
            ).fetchone()
            return self._serialize(db, row) if row else None

    def list_for_owner(self, owner_id: str, limit: int = 50) -> list[dict[str, Any]]:
        if not isinstance(owner_id, str) or not owner_id.strip() or not 1 <= limit <= 100:
            raise ValueError("Invalid owner or limit.")
        with self._connect() as db:
            rows = db.execute(
                "SELECT * FROM workflows WHERE owner_id=? ORDER BY created_at DESC LIMIT ?",
                (owner_id, limit),
            ).fetchall()
            return [self._serialize(db, row) for row in rows]

    def approve_step(self, workflow_id: str, step_id: int, owner_id: str) -> dict[str, Any]:
        now = _now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            workflow = db.execute(
                "SELECT * FROM workflows WHERE workflow_id=? AND owner_id=? AND status='active'",
                (workflow_id, owner_id),
            ).fetchone()
            step = db.execute(
                "SELECT * FROM workflow_steps WHERE workflow_id=? AND step_id=?",
                (workflow_id, step_id),
            ).fetchone()
            if workflow is None or step is None or step["status"] != "awaiting_approval":
                db.rollback()
                raise ValueError("Workflow step is not ready for approval.")
            deps = json.loads(step["depends_on_json"])
            for dep in deps:
                dependency = db.execute(
                    "SELECT status FROM workflow_steps WHERE workflow_id=? AND step_id=?",
                    (workflow_id, dep),
                ).fetchone()
                if dependency is None or dependency["status"] != "succeeded":
                    db.rollback()
                    raise ValueError("Workflow dependencies are not completed.")
            db.execute(
                "UPDATE workflow_steps SET status='approved',updated_at=? WHERE workflow_id=? AND step_id=?",
                (now, workflow_id, step_id),
            )
            db.execute("UPDATE workflows SET updated_at=? WHERE workflow_id=?", (now, workflow_id))
            self._event(db, workflow_id, owner_id, "step_approved", step_id)
            row = db.execute("SELECT * FROM workflows WHERE workflow_id=?", (workflow_id,)).fetchone()
            result = self._serialize(db, row)
            db.commit()
            return result

    def reject_step(self, workflow_id: str, step_id: int, owner_id: str, reason: str = "") -> dict[str, Any]:
        if not isinstance(reason, str) or len(reason) > 500:
            raise ValueError("Rejection reason must be at most 500 characters.")
        now = _now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            workflow = db.execute(
                "SELECT * FROM workflows WHERE workflow_id=? AND owner_id=? AND status='active'",
                (workflow_id, owner_id),
            ).fetchone()
            step = db.execute(
                "SELECT * FROM workflow_steps WHERE workflow_id=? AND step_id=?",
                (workflow_id, step_id),
            ).fetchone()
            if workflow is None or step is None or step["status"] != "awaiting_approval":
                db.rollback()
                raise ValueError("Workflow step cannot be rejected.")
            db.execute(
                "UPDATE workflow_steps SET status='rejected',decision_reason=?,updated_at=? WHERE workflow_id=? AND step_id=?",
                (reason or "Rejected by owner.", now, workflow_id, step_id),
            )
            db.execute(
                "UPDATE workflow_steps SET status='cancelled',worker_id=NULL,lease_until=NULL,updated_at=? WHERE workflow_id=? AND status IN ('blocked','awaiting_approval','approved','running')",
                (now, workflow_id),
            )
            db.execute("UPDATE workflows SET status='rejected',updated_at=? WHERE workflow_id=?", (now, workflow_id))
            self._event(db, workflow_id, owner_id, "step_rejected", step_id, {"reason": reason})
            row = db.execute("SELECT * FROM workflows WHERE workflow_id=?", (workflow_id,)).fetchone()
            result = self._serialize(db, row)
            db.commit()
            return result

    def cancel(self, workflow_id: str, owner_id: str) -> dict[str, Any]:
        now = _now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute(
                "UPDATE workflows SET status='cancelled',updated_at=? WHERE workflow_id=? AND owner_id=? AND status='active'",
                (now, workflow_id, owner_id),
            )
            if cur.rowcount != 1:
                db.rollback()
                raise ValueError("Workflow cannot be cancelled.")
            db.execute(
                "UPDATE workflow_steps SET status='cancelled',worker_id=NULL,lease_until=NULL,updated_at=? WHERE workflow_id=? AND status IN ('blocked','awaiting_approval','approved','running')",
                (now, workflow_id),
            )
            self._event(db, workflow_id, owner_id, "cancelled")
            row = db.execute("SELECT * FROM workflows WHERE workflow_id=?", (workflow_id,)).fetchone()
            result = self._serialize(db, row)
            db.commit()
            return result

    def claim_step(self, workflow_id: str, step_id: int, owner_id: str,
                   worker_id: str, lease_seconds: int = 120) -> dict[str, Any]:
        if not worker_id or len(worker_id) > 128 or not 10 <= lease_seconds <= 900:
            raise ValueError("Invalid worker identity or lease duration.")
        now_dt = datetime.now(timezone.utc)
        now = now_dt.isoformat()
        lease_until = (now_dt + timedelta(seconds=lease_seconds)).isoformat()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            workflow = db.execute(
                "SELECT status FROM workflows WHERE workflow_id=? AND owner_id=?",
                (workflow_id, owner_id),
            ).fetchone()
            step = db.execute(
                "SELECT * FROM workflow_steps WHERE workflow_id=? AND step_id=?",
                (workflow_id, step_id),
            ).fetchone()
            if workflow is None or workflow["status"] != "active" or step is None:
                db.rollback()
                raise ValueError("Workflow step not found or workflow is inactive.")
            if step["status"] == "running" and step["lease_until"] and step["lease_until"] <= now:
                if step["attempts"] >= 3:
                    db.execute(
                        "UPDATE workflow_steps SET status='failed',error=?,worker_id=NULL,lease_until=NULL,updated_at=? WHERE workflow_id=? AND step_id=?",
                        ("Execution lease expired after maximum attempts.", now, workflow_id, step_id),
                    )
                    self._event(db, workflow_id, owner_id, "step_failed", step_id, {"reason": "lease_expired"})
                    db.commit()
                    raise ValueError("Step exhausted its execution attempts.")
                db.execute(
                    "UPDATE workflow_steps SET status='approved',worker_id=NULL,lease_until=NULL,updated_at=? WHERE workflow_id=? AND step_id=?",
                    (now, workflow_id, step_id),
                )
                self._event(db, workflow_id, owner_id, "step_lease_expired", step_id)
                step = db.execute(
                    "SELECT * FROM workflow_steps WHERE workflow_id=? AND step_id=?",
                    (workflow_id, step_id),
                ).fetchone()
            if step["status"] != "approved" or step["attempts"] >= 3:
                db.rollback()
                raise ValueError("Step must be approved and have attempts remaining.")
            deps = json.loads(step["depends_on_json"])
            for dep in deps:
                dependency = db.execute(
                    "SELECT status FROM workflow_steps WHERE workflow_id=? AND step_id=?",
                    (workflow_id, dep),
                ).fetchone()
                if dependency is None or dependency["status"] != "succeeded":
                    db.rollback()
                    raise ValueError("Dependencies have not succeeded.")
            cur = db.execute(
                "UPDATE workflow_steps SET status='running',worker_id=?,lease_until=?,attempts=attempts+1,updated_at=? WHERE workflow_id=? AND step_id=? AND status='approved'",
                (worker_id, lease_until, now, workflow_id, step_id),
            )
            if cur.rowcount != 1:
                db.rollback()
                raise ValueError("Step was claimed by another worker.")
            self._event(db, workflow_id, owner_id, "step_started", step_id, {"worker_id": worker_id})
            db.execute("UPDATE workflows SET updated_at=? WHERE workflow_id=?", (now, workflow_id))
            db.commit()
            return {
                "workflow_id": workflow_id, "step_id": step_id,
                "task_type": step["task_type"], "path": step["path"],
                "attempts": step["attempts"] + 1,
            }

    def complete_step(self, workflow_id: str, step_id: int, owner_id: str,
                      worker_id: str, result: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(result, dict):
            raise ValueError("Execution result must be an object.")
        result_json = json.dumps(result, sort_keys=True, separators=(",", ":"), allow_nan=False)
        if len(result_json.encode("utf-8")) > 65536:
            raise ValueError("Execution result exceeds size limit.")
        now = _now()
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute(
                """UPDATE workflow_steps SET status='succeeded',result_json=?,error=NULL,
                   worker_id=NULL,lease_until=NULL,updated_at=?
                   WHERE workflow_id=? AND step_id=? AND status='running'
                   AND worker_id=? AND lease_until>?
                   AND EXISTS (SELECT 1 FROM workflows
                               WHERE workflows.workflow_id=workflow_steps.workflow_id
                               AND owner_id=? AND status='active')""",
                (result_json, now, workflow_id, step_id, worker_id, now, owner_id),
            )
            if cur.rowcount != 1:
                db.rollback()
                raise ValueError("Execution lease expired or is not owned by this worker.")
            self._event(db, workflow_id, owner_id, "step_succeeded", step_id)
            candidates = db.execute(
                "SELECT step_id,depends_on_json FROM workflow_steps WHERE workflow_id=? AND status='blocked'",
                (workflow_id,),
            ).fetchall()
            for candidate in candidates:
                deps = json.loads(candidate["depends_on_json"])
                statuses = [db.execute(
                    "SELECT status FROM workflow_steps WHERE workflow_id=? AND step_id=?",
                    (workflow_id, dep),
                ).fetchone() for dep in deps]
                if deps and all(item is not None and item["status"] == "succeeded" for item in statuses):
                    db.execute(
                        "UPDATE workflow_steps SET status='awaiting_approval',updated_at=? WHERE workflow_id=? AND step_id=? AND status='blocked'",
                        (now, workflow_id, candidate["step_id"]),
                    )
                    self._event(db, workflow_id, owner_id, "step_ready_for_approval", candidate["step_id"])
            db.execute("UPDATE workflows SET updated_at=? WHERE workflow_id=?", (now, workflow_id))
            row = db.execute("SELECT * FROM workflows WHERE workflow_id=? AND owner_id=?", (workflow_id, owner_id)).fetchone()
            result_workflow = self._serialize(db, row)
            db.commit()
            return result_workflow

    def fail_step(self, workflow_id: str, step_id: int, owner_id: str,
                  worker_id: str, error: str) -> dict[str, Any]:
        now = _now()
        safe_error = (error or "Execution failed.")[:1000]
        with self._connect() as db:
            db.execute("BEGIN IMMEDIATE")
            cur = db.execute(
                """UPDATE workflow_steps SET status='failed',error=?,worker_id=NULL,
                   lease_until=NULL,updated_at=?
                   WHERE workflow_id=? AND step_id=? AND status='running'
                   AND worker_id=? AND lease_until>?
                   AND EXISTS (SELECT 1 FROM workflows
                               WHERE workflows.workflow_id=workflow_steps.workflow_id
                               AND owner_id=? AND status='active')""",
                (safe_error, now, workflow_id, step_id, worker_id, now, owner_id),
            )
            if cur.rowcount != 1:
                db.rollback()
                raise ValueError("Execution lease expired or is not owned by this worker.")
            db.execute(
                "UPDATE workflow_steps SET status='cancelled',worker_id=NULL,lease_until=NULL,updated_at=? WHERE workflow_id=? AND status IN ('blocked','awaiting_approval','approved','running')",
                (now, workflow_id),
            )
            db.execute("UPDATE workflows SET updated_at=? WHERE workflow_id=?", (now, workflow_id))
            self._event(db, workflow_id, owner_id, "step_failed", step_id, {"error": safe_error})
            row = db.execute("SELECT * FROM workflows WHERE workflow_id=? AND owner_id=?", (workflow_id, owner_id)).fetchone()
            result = self._serialize(db, row)
            db.commit()
            return result

    def events(self, workflow_id: str, owner_id: str, limit: int = 100) -> list[dict[str, Any]]:
        if not 1 <= limit <= 200:
            raise ValueError("limit must be between 1 and 200.")
        with self._connect() as db:
            owned = db.execute(
                "SELECT 1 FROM workflows WHERE workflow_id=? AND owner_id=?",
                (workflow_id, owner_id),
            ).fetchone()
            if owned is None:
                return []
            rows = db.execute(
                "SELECT event_id,step_id,event,details_json,created_at FROM workflow_events WHERE workflow_id=? AND owner_id=? ORDER BY event_id LIMIT ?",
                (workflow_id, owner_id, limit),
            ).fetchall()
            return [{
                "event_id": row["event_id"], "step_id": row["step_id"],
                "event": row["event"], "details": json.loads(row["details_json"]),
                "created_at": row["created_at"],
            } for row in rows]
