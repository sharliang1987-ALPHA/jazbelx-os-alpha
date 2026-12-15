"""Small persistent conversation store using SQLite and parameterized SQL."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from datetime import datetime, timezone
from typing import Any, Iterator


class MemoryStore:
    def __init__(self, database_path: str):
        self.database_path = database_path
        Path(database_path).parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("""
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    owner_id TEXT NOT NULL,
                    conversation_id TEXT NOT NULL,
                    role TEXT NOT NULL CHECK(role IN ('user','assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                )
            """)
            db.execute("""
                CREATE INDEX IF NOT EXISTS idx_messages_owner_conversation
                ON messages(owner_id, conversation_id, id)
            """)

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.database_path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def append(self, owner_id: str, conversation_id: str, role: str, content: str) -> None:
        if role not in {"user", "assistant"}:
            raise ValueError("Unsupported message role.")
        with self._connect() as db:
            db.execute(
                "INSERT INTO messages(owner_id, conversation_id, role, content, created_at) VALUES(?,?,?,?,?)",
                (owner_id, conversation_id, role, content, datetime.now(timezone.utc).isoformat()),
            )

    def history(self, owner_id: str, conversation_id: str, limit: int = 12) -> list[dict[str, Any]]:
        with self._connect() as db:
            rows = db.execute(
                """SELECT role, content FROM (
                       SELECT id, role, content FROM messages
                       WHERE owner_id=? AND conversation_id=?
                       ORDER BY id DESC LIMIT ?
                   ) ORDER BY id ASC""",
                (owner_id, conversation_id, limit),
            ).fetchall()
        return [{"role": row["role"], "content": row["content"]} for row in rows]
