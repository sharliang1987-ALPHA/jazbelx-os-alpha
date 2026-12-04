import pathlib
import sqlite3
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "migrations" / "0001_alpha_memory.sql"


class AlphaMemorySchemaTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("PRAGMA foreign_keys = ON")
        self.db.executescript(SCHEMA.read_text(encoding="utf-8"))

    def tearDown(self):
        self.db.close()

    def test_schema_and_fts_are_created(self):
        tables = {row[0] for row in self.db.execute(
            "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
        )}
        self.assertTrue({"projects", "approved_roots", "knowledge_records",
                         "knowledge_versions", "audit_events", "index_jobs",
                         "knowledge_fts"}.issubset(tables))
        self.assertEqual(self.db.execute(
            "SELECT version FROM schema_migrations"
        ).fetchone()[0], 1)

    def test_fts_tracks_insert_update_and_delete(self):
        self.db.execute(
            "INSERT INTO projects(project_id,name,created_at,updated_at) VALUES(?,?,?,?)",
            ("p1", "Proyecto Uno", "now", "now"),
        )
        self.db.execute(
            """INSERT INTO knowledge_records(
                record_id,project_id,kind,title,content,recorded_at,updated_at
            ) VALUES(?,?,?,?,?,?,?)""",
            ("r1", "p1", "confirmed_decision", "Decisión logística",
             "Speed Arrow coordina entregas", "now", "now"),
        )
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM knowledge_fts WHERE knowledge_fts MATCH 'logística'"
        ).fetchone()[0], 1)
        self.db.execute(
            "UPDATE knowledge_records SET title='Decisión de reparto' WHERE record_id='r1'"
        )
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM knowledge_fts WHERE knowledge_fts MATCH 'logística'"
        ).fetchone()[0], 0)
        self.db.execute("DELETE FROM knowledge_records WHERE record_id='r1'")
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM knowledge_fts WHERE knowledge_fts MATCH 'reparto'"
        ).fetchone()[0], 0)

    def test_root_revocation_deletes_derived_knowledge_and_versions(self):
        self.db.execute(
            "INSERT INTO projects(project_id,name,created_at,updated_at) VALUES(?,?,?,?)",
            ("p1", "Proyecto Uno", "now", "now"),
        )
        self.db.execute(
            """INSERT INTO approved_roots(
                root_id,project_id,canonical_path,root_identity,approved_at
            ) VALUES(?,?,?,?,?)""",
            ("root1", "p1", "/safe/project", "1:2", "now"),
        )
        self.db.execute(
            """INSERT INTO knowledge_records(
                record_id,project_id,source_root_id,kind,title,content,recorded_at,updated_at
            ) VALUES(?,?,?,?,?,?,?,?)""",
            ("r1", "p1", "root1", "fact", "Archivo", "Contenido indexado", "now", "now"),
        )
        self.db.execute(
            """UPDATE knowledge_records SET content='Contenido actualizado'
               WHERE record_id='r1'"""
        )
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM knowledge_versions WHERE record_id='r1'"
        ).fetchone()[0], 1)
        self.db.execute("DELETE FROM approved_roots WHERE root_id='root1'")
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM knowledge_records WHERE source_root_id='root1'"
        ).fetchone()[0], 0)
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM knowledge_versions WHERE record_id='r1'"
        ).fetchone()[0], 0)
        self.assertEqual(self.db.execute(
            "SELECT count(*) FROM knowledge_fts WHERE knowledge_fts MATCH 'actualizado'"
        ).fetchone()[0], 0)

    def test_audit_is_append_only(self):
        self.db.execute(
            """INSERT INTO audit_events(
                event_id,event_type,actor,occurred_at,outcome,details_redacted
            ) VALUES('e1','permission_granted','user','now','success','folder approved')"""
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("UPDATE audit_events SET outcome='failure' WHERE event_id='e1'")
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute("DELETE FROM audit_events WHERE event_id='e1'")

    def test_constraints_reject_unconfirmed_types_and_invalid_confidence(self):
        self.db.execute(
            "INSERT INTO projects(project_id,name,created_at,updated_at) VALUES(?,?,?,?)",
            ("p1", "Proyecto Uno", "now", "now"),
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                """INSERT INTO knowledge_records(
                    record_id,project_id,kind,title,content,recorded_at,updated_at,confidence
                ) VALUES('r1','p1','unknown','x','y','now','now',1.5)"""
            )


if __name__ == "__main__":
    unittest.main()
