import pathlib
import sqlite3
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
MIGRATIONS = [
    ROOT / "migrations" / f"{version:04d}_{name}.sql"
    for version, name in (
        (1, "alpha_memory"),
        (2, "alpha_memory_identity"),
        (3, "alpha_memory_project_events"),
        (4, "alpha_memory_ownership_transfers"),
        (5, "alpha_memory_local_only_legacy_claims"),
        (6, "alpha_memory_membership_grants"),
    )
]


class AlphaMemorySchemaTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.db.execute("PRAGMA foreign_keys = ON")
        for migration in MIGRATIONS:
            self.db.executescript(migration.read_text(encoding="utf-8"))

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


    def test_all_six_migrations_apply_in_order(self):
        versions = [row[0] for row in self.db.execute(
            "SELECT version FROM schema_migrations ORDER BY version"
        )]
        self.assertEqual(versions, [1, 2, 3, 4, 5, 6])
        tables = {row[0] for row in self.db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )}
        self.assertTrue({
            "principals", "project_memberships", "legacy_project_claims",
            "project_identity_events", "ownership_transfers",
            "identity_audit_events",
        }.issubset(tables))

    def test_membership_grant_audit_is_allowed_and_immutable(self):
        self.db.execute(
            """INSERT INTO identity_audit_events
               (event_type,principal_id,project_id,occurred_at,outcome)
               VALUES('membership_granted','local:1','p1','now','success')"""
        )
        event_id = self.db.execute(
            "SELECT event_id FROM identity_audit_events"
        ).fetchone()[0]
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                "UPDATE identity_audit_events SET outcome='failure' WHERE event_id=?",
                (event_id,),
            )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                "DELETE FROM identity_audit_events WHERE event_id=?", (event_id,)
            )

    def test_legacy_claim_requires_active_local_os_principal(self):
        self.db.execute(
            "INSERT INTO projects(project_id,name,created_at,updated_at) VALUES('p1','Project','now','now')"
        )
        self.db.execute(
            "INSERT INTO principals(principal_id,principal_type,created_at) VALUES('token:1','api_token_fingerprint','now')"
        )
        with self.assertRaises(sqlite3.IntegrityError):
            self.db.execute(
                """INSERT INTO legacy_project_claims
                   (project_id,principal_id,claim_method,claimed_at)
                   VALUES('p1','token:1','explicit_local_user_confirmation','now')"""
            )
        self.db.execute(
            "INSERT INTO principals(principal_id,principal_type,created_at) VALUES('user:1','local_os_user','now')"
        )
        self.db.execute(
            """INSERT INTO legacy_project_claims
               (project_id,principal_id,claim_method,claimed_at)
               VALUES('p1','user:1','explicit_local_user_confirmation','now')"""
        )
        self.assertEqual(
            self.db.execute("SELECT principal_id FROM legacy_project_claims").fetchone()[0],
            "user:1",
        )

    def test_migration_six_preserves_preexisting_identity_audit_rows(self):
        db = sqlite3.connect(":memory:")
        try:
            db.execute("PRAGMA foreign_keys = ON")
            for migration in MIGRATIONS[:5]:
                db.executescript(migration.read_text(encoding="utf-8"))
            db.execute(
                """INSERT INTO identity_audit_events
                   (event_type,principal_id,project_id,occurred_at,outcome,details_redacted)
                   VALUES('legacy_project_claimed','user:1','p1','before-v6','success','preserve')"""
            )
            db.executescript(MIGRATIONS[5].read_text(encoding="utf-8"))
            row = db.execute(
                """SELECT event_type,principal_id,project_id,occurred_at,outcome,details_redacted
                   FROM identity_audit_events"""
            ).fetchone()
            self.assertEqual(
                row,
                ("legacy_project_claimed", "user:1", "p1", "before-v6", "success", "preserve"),
            )
        finally:
            db.close()


if __name__ == "__main__":
    unittest.main()
