import hashlib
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

if __name__=="__main__": unittest.main(verbosity=2)


    def test_nested_credentials_are_redacted(self):
        payload={"request":{"api_key":"topsecret123456789","content":"keep useful context"}}
        encoded=self.store._safe_payload(payload)
        self.assertNotIn("topsecret123456789",encoded)
        self.assertIn("keep useful context",encoded)
