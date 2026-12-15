#!/usr/bin/env python3
"""Private, local SQLite conversation history for ALPHA ASSISTANT."""
from __future__ import annotations

import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


class ConversationMemory:
    """Persist desktop chat history on this device; no network sync."""

    def __init__(self, database: Path | None = None):
        self.database = database or (Path.home() / ".local/share/alpha/assistant.sqlite3")
        self.database.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            self.database.parent.chmod(0o700)
        except OSError:
            pass
        with self._connect() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS conversations (
                    conversation_id TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS messages (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id),
                    role TEXT NOT NULL CHECK(role IN ('user','assistant')),
                    content TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_alpha_messages
                    ON messages(conversation_id, id);
                CREATE INDEX IF NOT EXISTS idx_alpha_conversations
                    ON conversations(updated_at DESC);
            """)
        try:
            self.database.chmod(0o600)
        except OSError:
            pass

    @contextmanager
    def _connect(self):
        db = sqlite3.connect(self.database, timeout=10)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA foreign_keys=ON")
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    @staticmethod
    def _now():
        return datetime.now(timezone.utc).isoformat()

    def latest_or_create(self) -> tuple[str, list[dict[str, str]]]:
        with self._connect() as db:
            row = db.execute(
                "SELECT conversation_id FROM conversations ORDER BY updated_at DESC LIMIT 1"
            ).fetchone()
            if row:
                conversation_id = row[0]
            else:
                conversation_id = str(uuid.uuid4())
                now = self._now()
                db.execute(
                    "INSERT INTO conversations VALUES(?,?,?,?)",
                    (conversation_id, "Nueva conversación", now, now),
                )
            rows = db.execute(
                "SELECT role, content FROM (SELECT id, role, content FROM messages "
                "WHERE conversation_id=? ORDER BY id DESC LIMIT 40) ORDER BY id ASC",
                (conversation_id,),
            ).fetchall()
        return conversation_id, [{"role": role, "content": body} for role, body in rows]

    def new_conversation(self) -> str:
        conversation_id = str(uuid.uuid4())
        now = self._now()
        with self._connect() as db:
            db.execute(
                "INSERT INTO conversations VALUES(?,?,?,?)",
                (conversation_id, "Nueva conversación", now, now),
            )
        return conversation_id

    def append(self, conversation_id: str, role: str, content: str) -> None:
        if role not in {"user", "assistant"}:
            raise ValueError("Unsupported message role.")
        if not isinstance(content, str) or not content.strip() or len(content) > 100000:
            raise ValueError("Message is empty or exceeds the local history limit.")
        now = self._now()
        with self._connect() as db:
            db.execute(
                "INSERT INTO messages(conversation_id,role,content,created_at) VALUES(?,?,?,?)",
                (conversation_id, role, content, now),
            )
            db.execute(
                "UPDATE conversations SET updated_at=?, title=CASE "
                "WHEN title='Nueva conversación' AND ?='user' THEN ? ELSE title END "
                "WHERE conversation_id=?",
                (now, role, content[:72], conversation_id),
            )
