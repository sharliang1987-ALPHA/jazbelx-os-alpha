import hashlib
import sqlite3
import tempfile
import sys
from pathlib import Path
AGENT_ROOT = Path(__file__).resolve().parents[1] / "alpha-layer/config/includes.chroot/usr/lib/alpha/agent/alpha"
sys.path.insert(0, str(AGENT_ROOT))
import unittest
from datetime import datetime, timezone
from pathlib import Path
from memory_archive import MemoryArchive, MemoryArchiveError

class MemoryArchiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        root=Path(self.tmp.name)
        self.store=MemoryArchive(root/"memory.sqlite3",root/"archives")
        self.owner="a"*64
    def tearDown(self): self.tmp.cleanup()
    def test_auto_journal_search(self):
        self.store.record_chat_message(self.owner,"c1","user","Alpha remembers all project decisions.")
        self.assertEqual(len(self.store.search(self.owner,"project decisions")),1)
    def test_redacts_credentials(self):
        self.store.record_chat_message(self.owner,"c1","user","api_key=abcdefghijk123456 Bearer abcdefghijklmnop")
        result=self.store.search(self.owner,"REDACTED")
        self.assertEqual(len(result),1)
        self.assertNotIn("abcdefghijk123456",result[0]["payload"]["content"])
    def test_weekly_gzip_archive_roundtrip(self):
        old=datetime(2026,12,1,12,tzinfo=timezone.utc)
        self.store.record_chat_message(self.owner,"c2","assistant","Lossless compressed history.")
        with self.store._connect() as db:
            db.execute("UPDATE memory_events SET occurred_at=?",(old.isoformat(),))
        stats=self.store.compact_due(datetime(2026,12,15,tzinfo=timezone.utc))
        self.assertEqual(stats["events_archived"],1)
        result=self.store.search(self.owner,"compressed history")
        self.assertEqual(result[0]["payload"]["content"],"Lossless compressed history.")
        with self.store._connect() as db:
            row=db.execute("SELECT payload_json,archive_path,archive_sha256 FROM memory_events").fetchone()
        self.assertIsNone(row["payload_json"])
        path=Path(row["archive_path"])
        self.assertTrue(path.name.endswith(".jsonl.gz"))
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),row["archive_sha256"])
    def test_current_week_not_compacted(self):
        self.store.record_chat_message(self.owner,"c3","user","Still hot.")
        self.assertEqual(self.store.compact_due(datetime.now(timezone.utc))["events_archived"],0)
    def test_event_idempotency(self):
        event_id="f"*32
        self.store.record_event(self.owner,"chat.message",{"content":"import once"},event_id=event_id)
        self.store.record_event(self.owner,"chat.message",{"content":"import once"},event_id=event_id)
        with self.store._connect() as db:
            count=db.execute("SELECT COUNT(*) FROM memory_events WHERE event_id=?",(event_id,)).fetchone()[0]
        self.assertEqual(count,1)
    def test_owner_isolation(self):
        self.store.record_chat_message(self.owner,"c4","user","Private project context.")
        self.assertEqual(self.store.search("b"*64,"Private project"),[])
    def test_tamper_fails_closed(self):
        old=datetime(2026,12,1,12,tzinfo=timezone.utc)
        self.store.record_chat_message(self.owner,"c5","user","Tamper protected.")
        with self.store._connect() as db: db.execute("UPDATE memory_events SET occurred_at=?",(old.isoformat(),))
        self.store.compact_due(datetime(2026,12,15,tzinfo=timezone.utc))
        with self.store._connect() as db: path=Path(db.execute("SELECT archive_path FROM memory_events").fetchone()[0])
        path.write_bytes(path.read_bytes()+b"tamper")
        with self.assertRaises(MemoryArchiveError): self.store.search(self.owner,"Tamper protected")

    def test_nested_credentials_are_redacted(self):
        payload={"request":{
            "api_key":"topsecret123456789",
            "access_token":"nestedtoken123456789",
            "content":"keep useful context",
            "child":{"client_secret":"clientsecret123456789"}
        }}
        encoded=self.store._safe_payload(payload)
        for secret in ("topsecret123456789","nestedtoken123456789","clientsecret123456789"):
            self.assertNotIn(secret,encoded)
        self.assertIn("keep useful context",encoded)
        self.assertIn("[REDACTED]",encoded)

    def test_syncs_task_and_workflow_ledgers_idempotently(self):
        task_db=Path(self.tmp.name)/"tasks.sqlite3"
        with sqlite3.connect(task_db) as db:
            db.executescript("""
                CREATE TABLE tasks(task_id TEXT,owner_id TEXT,task_type TEXT,payload_json TEXT,
                    status TEXT,attempts INTEGER,result_json TEXT,error TEXT,created_at TEXT,updated_at TEXT);
                CREATE TABLE task_events(event_id INTEGER PRIMARY KEY,task_id TEXT,owner_id TEXT,
                    event TEXT,details_json TEXT,created_at TEXT);
                CREATE TABLE workflows(workflow_id TEXT,owner_id TEXT,objective TEXT,summary TEXT,
                    status TEXT,created_at TEXT,updated_at TEXT);
                CREATE TABLE workflow_steps(workflow_id TEXT,step_id INTEGER,task_type TEXT,path TEXT,
                    explanation TEXT,depends_on_json TEXT,status TEXT,decision_reason TEXT,
                    result_json TEXT,error TEXT,attempts INTEGER,updated_at TEXT);
                CREATE TABLE workflow_events(event_id INTEGER PRIMARY KEY,workflow_id TEXT,
                    owner_id TEXT,step_id INTEGER,event TEXT,details_json TEXT,created_at TEXT);
            """)
            stamp="2026-12-14T12:00:00+00:00"
            db.execute("INSERT INTO tasks VALUES(?,?,?,?,?,?,?,?,?,?)",
                ("task-1",self.owner,"workspace_read_file",'{"path":"notes.md"}',
                 "succeeded",1,'{"operation":"workspace_read_file","path":"notes.md","content":"Alpha task result","bytes_read":17}',
                 None,stamp,stamp))
            db.execute("INSERT INTO task_events VALUES(?,?,?,?,?,?)",
                (1,"task-1",self.owner,"succeeded",'{"worker_id":"worker-1"}',stamp))
            db.execute("INSERT INTO workflows VALUES(?,?,?,?,?,?,?)",
                ("flow-1",self.owner,"Review project","Read-only review","active",stamp,stamp))
            db.execute("INSERT INTO workflow_steps VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                ("flow-1",1,"workspace_read_file","notes.md","Read note","[]","succeeded",
                 None,'{"operation":"workspace_read_file","path":"notes.md","content":"Workflow output","bytes_read":15}',
                 None,1,stamp))
            db.execute("INSERT INTO workflow_events VALUES(?,?,?,?,?,?,?)",
                (1,"flow-1",self.owner,1,"step_succeeded","{}",stamp))
        first=self.store.sync_operational_events(task_db,self.owner)
        self.assertEqual(first["task_events"],1)
        self.assertEqual(first["workflow_events"],1)
        self.assertEqual(first["task_snapshots"],1)
        self.assertEqual(first["workflow_step_snapshots"],1)
        self.assertTrue(self.store.search(self.owner,"worker-1"))
        self.assertTrue(self.store.search(self.owner,"Workflow output"))
        before=self.store.search(self.owner,"Alpha task result")
        second=self.store.sync_operational_events(task_db,self.owner)
        after=self.store.search(self.owner,"Alpha task result")
        self.assertEqual(second["task_events"],0)
        self.assertEqual(len(before),len(after))


    def test_project_scoped_search_keeps_projects_separate(self):
        self.store.record_chat_message(
            self.owner, "c-project-a", "user",
            "Shar Rabbit character design and approved blue palette.",
            project_id="shar-rabbit",
        )
        self.store.record_chat_message(
            self.owner, "c-project-b", "user",
            "Alpha OS kernel architecture and memory gateway.",
            project_id="alpha-os",
        )
        rabbit = self.store.search(self.owner, "approved blue palette", project_id="shar-rabbit")
        alpha = self.store.search(self.owner, "approved blue palette", project_id="alpha-os")
        self.assertEqual(len(rabbit), 1)
        self.assertEqual(rabbit[0]["project_id"], "shar-rabbit")
        self.assertEqual(alpha, [])

    def test_global_search_returns_project_identity(self):
        self.store.record_chat_message(
            self.owner, "c-global", "user", "Cross chat project continuity marker.",
            project_id="freedom-network",
        )
        results = self.store.search(self.owner, "continuity marker")
        self.assertEqual(results[0]["project_id"], "freedom-network")

    def test_project_filter_applies_to_archived_events(self):
        old = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
        self.store.record_chat_message(
            self.owner, "c-archived-a", "user", "Archived project memory needle.",
            project_id="project-a",
        )
        self.store.record_chat_message(
            self.owner, "c-archived-b", "user", "Archived project memory needle.",
            project_id="project-b",
        )
        with self.store._connect() as db:
            db.execute("UPDATE memory_events SET occurred_at=?", (old.isoformat(),))
        self.store.compact_due(datetime(2026, 12, 15, tzinfo=timezone.utc))
        results = self.store.search(self.owner, "memory needle", project_id="project-a")
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0]["project_id"], "project-a")

    def test_repository_commit_is_searchable_and_idempotent(self):
        files=[{"path":"alpha/main.py","status":"modified","additions":12,"deletions":2}]
        first=self.store.record_repository_commit(
            self.owner,"jazbelx/alpha-os","a"*40,
            "Connect repository history to Alpha memory","Shar Liang",
            "2026-12-15T08:00:00Z",files,branch="main")
        second=self.store.record_repository_commit(
            self.owner,"jazbelx/alpha-os","a"*40,
            "Connect repository history to Alpha memory","Shar Liang",
            "2026-12-15T08:00:00Z",files,branch="main")
        self.assertEqual(first,second)
        self.assertTrue(self.store.search(self.owner,"alpha/main.py"))
        self.assertEqual(self.store.search("b"*64,"alpha/main.py"),[])
        with self.store._connect() as db:
            count=db.execute("SELECT COUNT(*) FROM memory_events WHERE event_id=?",(first,)).fetchone()[0]
        self.assertEqual(count,1)

    def test_repository_commit_rejects_unsafe_paths(self):
        with self.assertRaises(MemoryArchiveError):
            self.store.record_repository_commit(
                self.owner,"jazbelx/alpha-os","b"*40,"unsafe path","author",
                "2026-12-15T08:00:00Z",
                [{"path":"../../etc/passwd","status":"modified"}])

if __name__=="__main__": unittest.main(verbosity=2)
