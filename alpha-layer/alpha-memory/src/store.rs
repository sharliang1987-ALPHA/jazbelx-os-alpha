//! Persistent, fail-closed consent storage for ALPHA MEMORY.
//!
//! Permission records survive restarts. Rehydration checks the canonical path
//! and the directory identity; a replaced/moved root is not silently trusted.

use crate::{ConsentPolicy, PolicyError};
use rusqlite::{params, Connection, OptionalExtension, Transaction};
use std::error::Error;
use std::fmt;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, Weak};
use std::collections::HashMap;

#[derive(Debug)]
pub enum StoreError {
    Sql(rusqlite::Error),
    Policy(PolicyError),
    ProjectNotFound,
    RootNotFound,
    RootChanged,
    InvalidRecord,
    CancellationRegistry,
}

impl fmt::Display for StoreError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Sql(error) => write!(f, "SQLite error: {error}"),
            Self::Policy(error) => write!(f, "consent policy error: {error}"),
            Self::ProjectNotFound => write!(f, "project does not exist"),
            Self::RootNotFound => write!(f, "approved root does not exist"),
            Self::RootChanged => write!(f, "approved folder identity changed; explicit approval is required again"),
            Self::InvalidRecord => write!(f, "invalid memory record or actor"),
            Self::CancellationRegistry => write!(f, "worker cancellation registry is unavailable; operation failed closed"),
        }
    }
}

impl Error for StoreError {}

impl From<rusqlite::Error> for StoreError {
    fn from(value: rusqlite::Error) -> Self {
        Self::Sql(value)
    }
}

impl From<PolicyError> for StoreError {
    fn from(value: PolicyError) -> Self {
        Self::Policy(value)
    }
}


/// A persisted, explicitly created ALPHA MEMORY record.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct MemoryRecord {
    pub record_id: String,
    pub project_id: Option<String>,
    pub kind: String,
    pub status: String,
    pub title: String,
    pub content: String,
    pub recorded_at: String,
}

pub struct MemoryStore {
    connection: Connection,
    cancellations: Arc<Mutex<HashMap<String, Vec<Weak<AtomicBool>>>>>,
}

impl MemoryStore {
    pub fn open(path: impl AsRef<Path>) -> Result<Self, StoreError> {
        let connection = Connection::open(path)?;
        Self::initialize(connection)
    }

    pub fn in_memory() -> Result<Self, StoreError> {
        let connection = Connection::open_in_memory()?;
        Self::initialize(connection)
    }

    fn initialize(connection: Connection) -> Result<Self, StoreError> {
        connection.execute_batch("PRAGMA foreign_keys = ON;")?;
        connection.execute_batch(include_str!("../migrations/0001_alpha_memory.sql"))?;
        Ok(Self { connection, cancellations: Arc::new(Mutex::new(HashMap::new())) })
    }

    pub fn register_project(
        &mut self,
        project_id: &str,
        name: &str,
        now: &str,
    ) -> Result<(), StoreError> {
        self.connection.execute(
            "INSERT INTO projects(project_id,name,created_at,updated_at)
             VALUES(?1,?2,?3,?3)
             ON CONFLICT(project_id) DO UPDATE SET
                name=excluded.name, updated_at=excluded.updated_at",
            params![project_id, name, now],
        )?;
        Ok(())
    }

    /// Persist an explicit user grant. This method never grants a parent folder
    /// implicitly and refuses sensitive roots or the filesystem root.
    pub fn grant_root(
        &mut self,
        project_id: &str,
        root_id: &str,
        requested_path: impl AsRef<Path>,
        approved_at: &str,
    ) -> Result<PathBuf, StoreError> {
        let mut policy = ConsentPolicy::new();
        let canonical = policy.grant_root(requested_path)?;
        let identity = directory_identity(&canonical)?;
        let tx = self.connection.transaction()?;
        let exists: Option<String> = tx.query_row(
            "SELECT project_id FROM projects WHERE project_id=?1",
            [project_id],
            |row| row.get(0),
        ).optional()?;
        if exists.is_none() {
            return Err(StoreError::ProjectNotFound);
        }
        let canonical_text = canonical.to_str().ok_or(StoreError::Policy(PolicyError::InvalidPath))?;
        tx.execute(
            "INSERT INTO approved_roots(
                root_id,project_id,canonical_path,root_identity,permission_state,approved_at
             ) VALUES(?1,?2,?3,?4,'active',?5)",
            params![root_id, project_id, canonical_text, identity, approved_at],
        )?;
        insert_audit(
            &tx, "permission_granted", project_id, root_id, approved_at,
            "success", "explicit folder approval",
        )?;
        tx.commit()?;
        Ok(canonical)
    }

    /// Register a live worker's cancellation signal for this approved root.
    /// The worker must check the signal between files and after every read.
    pub(crate) fn register_cancellation(
        &self,
        root_id: &str,
        signal: &Arc<AtomicBool>,
    ) -> Result<(), StoreError> {
        let mut registry = self.cancellations.lock().map_err(|_| StoreError::CancellationRegistry)?;
        let signals = registry.entry(root_id.to_owned()).or_default();
        signals.retain(|item| item.strong_count() > 0);
        signals.push(Arc::downgrade(signal));
        Ok(())
    }

    /// Signal active workers before changing persistent consent, then purge derived data.
    /// Revoke one root and purge all knowledge derived from it in one transaction.
    /// The redacted audit event remains; source content and FTS entries are deleted.
    pub fn revoke_root(
        &mut self,
        root_id: &str,
        revoked_at: &str,
    ) -> Result<bool, StoreError> {
        let tx = self.connection.transaction()?;
        let root: Option<(String, String)> = tx.query_row(
            "SELECT project_id, permission_state FROM approved_roots WHERE root_id=?1",
            [root_id],
            |row| Ok((row.get(0)?, row.get(1)?)),
        ).optional()?;
        let Some((project_id, state)) = root else {
            return Err(StoreError::RootNotFound);
        };
        if state == "revoked" {
            return Ok(false);
        }
        {
            let mut registry = self.cancellations.lock().map_err(|_| StoreError::CancellationRegistry)?;
            if let Some(signals) = registry.get_mut(root_id) {
                signals.retain(|weak| {
                    if let Some(signal) = weak.upgrade() {
                        signal.store(true, Ordering::Release);
                        true
                    } else {
                        false
                    }
                });
            }
        }
        tx.execute(
            "UPDATE approved_roots SET permission_state='revoked', revoked_at=?1
             WHERE root_id=?2 AND permission_state='active'",
            params![revoked_at, root_id],
        )?;
        tx.execute(
            "UPDATE index_jobs SET status='cancelled', completed_at=?1
             WHERE root_id=?2 AND status IN ('queued','running')",
            params![revoked_at, root_id],
        )?;
        tx.execute(
            "DELETE FROM knowledge_records WHERE source_root_id=?1",
            [root_id],
        )?;
        insert_audit(
            &tx, "permission_revoked", &project_id, root_id, revoked_at,
            "success", "permission revoked; derived knowledge purged",
        )?;
        tx.commit()?;
        Ok(true)
    }

    /// Return identifiers for currently active roots so live workers can be
    /// registered for cancellation before policy rehydration and traversal.
    pub(crate) fn active_root_ids(&self) -> Result<Vec<String>, StoreError> {
        let mut statement = self.connection.prepare(
            "SELECT root_id FROM approved_roots WHERE permission_state='active' ORDER BY root_id",
        )?;
        let rows = statement.query_map([], |row| row.get::<_, String>(0))?;
        let mut ids = Vec::new();
        for row in rows { ids.push(row?); }
        Ok(ids)
    }


    /// Save an explicit memory record. This method never reads the filesystem.
    pub fn create_record(
        &mut self, record_id: &str, project_id: &str, kind: &str,
        title: &str, body: &str, actor: &str, recorded_at: &str,
    ) -> Result<(), StoreError> {
        if !matches!(actor, "user" | "assistant")
            || !matches!(kind, "fact" | "confirmed_decision" | "proposal" | "pending_task"
                | "verified_event" | "user_preference" | "reference")
            || project_id.trim().is_empty() || project_id.len() > 100
            || record_id.trim().is_empty() || record_id.len() > 160
            || title.trim().is_empty() || title.chars().count() > 240
            || body.len() > 100_000 || recorded_at.trim().is_empty() {
            return Err(StoreError::InvalidRecord);
        }
        let tx = self.connection.transaction()?;
        tx.execute(
            "INSERT INTO knowledge_records(
                record_id,project_id,kind,title,content,source_type,recorded_at,updated_at
             ) VALUES(?1,?2,?3,?4,?5,'user',?6,?6)",
            params![record_id, project_id, kind, title.trim(), body, recorded_at],
        )?;
        tx.execute(
            "INSERT INTO audit_events(
                event_id,event_type,actor,project_id,record_id,occurred_at,outcome,details_redacted
             ) VALUES(lower(hex(randomblob(16))),'record_created',?1,?2,?3,?4,'success','explicit memory entry')",
            params![actor, project_id, record_id, recorded_at],
        )?;
        tx.commit()?;
        Ok(())
    }

    /// Search active records with bounded, parameterized FTS5 terms.
    pub fn search_records(
        &self, query: &str, project_id: &str, limit: usize,
    ) -> Result<Vec<MemoryRecord>, StoreError> {
        if project_id.trim().is_empty() || project_id.len() > 100 {
            return Err(StoreError::InvalidRecord);
        }
        let terms: Vec<String> = query.split_whitespace().take(12)
            .filter(|term| !term.is_empty())
            .map(|term| format!("\"{}\"", term.replace('"', "\"\"")))
            .collect();
        if terms.is_empty() { return Ok(Vec::new()); }
        let expression = terms.join(" AND ");
        let mut statement = self.connection.prepare(
            "SELECT r.record_id,r.project_id,r.kind,r.status,r.title,r.content,r.recorded_at
             FROM knowledge_fts f JOIN knowledge_records r ON r.rowid=f.rowid
             WHERE knowledge_fts MATCH ?1 AND r.status='active'
               AND r.project_id=?2
             ORDER BY bm25(knowledge_fts),r.updated_at DESC LIMIT ?3"
        )?;
        let rows = statement.query_map(
            params![expression, project_id, limit.clamp(1, 50) as i64],
            |row| Ok(MemoryRecord {
                record_id: row.get(0)?, project_id: row.get(1)?, kind: row.get(2)?,
                status: row.get(3)?, title: row.get(4)?, content: row.get(5)?,
                recorded_at: row.get(6)?,
            }),
        )?;
        let mut records = Vec::new();
        for row in rows { records.push(row?); }
        Ok(records)
    }

    /// Delete one record only within the explicitly authorized project.
    /// A record in another project is indistinguishable from a missing record.
    pub fn delete_record_in_project(
        &mut self, project_id: &str, record_id: &str, actor: &str, deleted_at: &str,
    ) -> Result<bool, StoreError> {
        if !matches!(actor, "user" | "assistant")
            || project_id.trim().is_empty() || record_id.trim().is_empty() {
            return Err(StoreError::InvalidRecord);
        }
        let tx = self.connection.transaction()?;
        let existing: Option<String> = tx.query_row(
            "SELECT project_id FROM knowledge_records WHERE record_id=?1 AND project_id=?2",
            params![record_id, project_id], |row| row.get(0)
        ).optional()?;
        let Some(scoped_project_id) = existing else { return Ok(false); };
        tx.execute(
            "DELETE FROM knowledge_records WHERE record_id=?1 AND project_id=?2",
            params![record_id, project_id],
        )?;
        tx.execute(
            "INSERT INTO audit_events(
                event_id,event_type,actor,project_id,record_id,occurred_at,outcome,details_redacted
             ) VALUES(lower(hex(randomblob(16))),'record_deleted',?1,?2,?3,?4,'success','project-scoped memory deletion')",
            params![actor, scoped_project_id, record_id, deleted_at],
        )?;
        tx.commit()?;
        Ok(true)
    }

    /// Rebuild an in-memory policy from persisted grants. Missing, symlinked,
    /// moved, or replaced folders fail closed and require fresh user approval.
    pub fn active_policy(&self) -> Result<ConsentPolicy, StoreError> {
        let mut statement = self.connection.prepare(
            "SELECT canonical_path, root_identity FROM approved_roots
             WHERE permission_state='active' ORDER BY root_id",
        )?;
        let rows = statement.query_map([], |row| {
            Ok((row.get::<_, String>(0)?, row.get::<_, String>(1)?))
        })?;
        let mut roots = Vec::new();
        for row in rows {
            roots.push(row?);
        }
        drop(statement);

        let mut policy = ConsentPolicy::new();
        for (path, expected_identity) in roots {
            let canonical = PathBuf::from(path);
            let actual = directory_identity(&canonical).map_err(|_| StoreError::RootChanged)?;
            if actual != expected_identity {
                return Err(StoreError::RootChanged);
            }
            let accepted = policy.grant_root(&canonical).map_err(|_| StoreError::RootChanged)?;
            if accepted != canonical {
                return Err(StoreError::RootChanged);
            }
        }
        Ok(policy)
    }

}

fn directory_identity(path: &Path) -> Result<String, StoreError> {
    let metadata = fs::symlink_metadata(path)
        .map_err(|_| StoreError::RootChanged)?;
    if metadata.file_type().is_symlink() || !metadata.is_dir() {
        return Err(StoreError::RootChanged);
    }
    #[cfg(unix)]
    {
        use std::os::unix::fs::MetadataExt;
        Ok(format!("{}:{}", metadata.dev(), metadata.ino()))
    }
    #[cfg(not(unix))]
    {
        Ok(format!("{}:{:?}", metadata.len(), metadata.modified().ok()))
    }
}

fn insert_audit(
    tx: &Transaction<'_>,
    event_type: &str,
    project_id: &str,
    root_id: &str,
    occurred_at: &str,
    outcome: &str,
    details_redacted: &str,
) -> Result<(), rusqlite::Error> {
    tx.execute(
        "INSERT INTO audit_events(
            event_id,event_type,actor,project_id,root_id,occurred_at,outcome,details_redacted
         ) VALUES(lower(hex(randomblob(16))),?1,'user',?2,?3,?4,?5,?6)",
        params![event_type, project_id, root_id, occurred_at, outcome, details_redacted],
    )?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;
    use std::sync::atomic::{AtomicUsize, Ordering};

    static NEXT: AtomicUsize = AtomicUsize::new(0);

    struct TempDir(PathBuf);

    impl TempDir {
        fn new() -> Self {
            let id = NEXT.fetch_add(1, Ordering::Relaxed);
            let path = std::env::temp_dir().join(format!(
                "alpha-memory-store-{}-{id}", std::process::id()
            ));
            fs::create_dir_all(&path).unwrap();
            Self(path)
        }
    }

    impl Drop for TempDir {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }

    #[test]
    fn explicit_permissions_survive_restart_and_rehydrate() {
        let temp = TempDir::new();
        let project = temp.0.join("project");
        fs::create_dir_all(&project).unwrap();
        let db = temp.0.join("alpha-memory.sqlite");

        {
            let mut store = MemoryStore::open(&db).unwrap();
            store.register_project("p1", "Proyecto Uno", "2026-12-04T00:00:00Z").unwrap();
            store.grant_root("p1", "root1", &project, "2026-12-04T00:01:00Z").unwrap();
            assert_eq!(store.active_policy().unwrap().approved_roots().len(), 1);
        }

        let reopened = MemoryStore::open(&db).unwrap();
        let policy = reopened.active_policy().unwrap();
        assert_eq!(policy.approved_roots(), &[fs::canonicalize(&project).unwrap()]);
    }

    #[test]
    fn revocation_purges_derived_records_and_search_entries() {
        let temp = TempDir::new();
        let project = temp.0.join("project");
        fs::create_dir_all(&project).unwrap();
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store.grant_root("p1", "root1", &project, "now").unwrap();

        store.connection.execute(
            "INSERT INTO knowledge_records(
                record_id,project_id,source_root_id,kind,title,content,recorded_at,updated_at
             ) VALUES('r1','p1','root1','fact','Nota privada','dato indexado','now','now')",
            [],
        ).unwrap();

        assert!(store.revoke_root("root1", "later").unwrap());
        assert!(!store.revoke_root("root1", "later").unwrap());
        assert_eq!(store.connection.query_row(
            "SELECT count(*) FROM knowledge_records WHERE record_id='r1'",
            [], |row| row.get::<_, i64>(0)
        ).unwrap(), 0);
        assert_eq!(store.connection.query_row(
            "SELECT count(*) FROM knowledge_fts WHERE knowledge_fts MATCH 'privada'",
            [], |row| row.get::<_, i64>(0)
        ).unwrap(), 0);
        assert!(store.active_policy().unwrap().approved_roots().is_empty());
    }

    #[test]
    fn revocation_signals_live_index_workers_before_returning() {
        let temp = TempDir::new();
        let project = temp.0.join("project");
        fs::create_dir_all(&project).unwrap();
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store.grant_root("p1", "root1", &project, "now").unwrap();
        let signal = std::sync::Arc::new(AtomicBool::new(false));
        store.register_cancellation("root1", &signal).unwrap();

        assert!(store.revoke_root("root1", "later").unwrap());
        assert!(signal.load(Ordering::Acquire), "active worker must be signalled on revocation");
    }

    #[test]
    fn replaced_root_identity_requires_new_consent() {
        let temp = TempDir::new();
        let project = temp.0.join("project");
        fs::create_dir_all(&project).unwrap();
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store.grant_root("p1", "root1", &project, "now").unwrap();

        let moved = temp.0.join("moved");
        fs::rename(&project, &moved).unwrap();
        fs::create_dir_all(&project).unwrap();

        assert!(matches!(store.active_policy(), Err(StoreError::RootChanged)));
    }
    #[test]
    fn explicit_memory_records_can_be_created_searched_and_deleted() {
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store.create_record(
            "memory-1", "p1", "confirmed_decision",
            "Fecha de lanzamiento", "El lanzamiento se realizará en enero.",
            "user", "2026-12-10T12:00:00Z",
        ).unwrap();

        let found = store.search_records("lanzamiento enero", "p1", 10).unwrap();
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].record_id, "memory-1");
        assert_eq!(found[0].kind, "confirmed_decision");

        assert!(store.delete_record_in_project("p1", "memory-1", "user", "2026-12-10T12:01:00Z").unwrap());
        assert!(store.search_records("lanzamiento", "p1", 10).unwrap().is_empty());
        assert!(!store.delete_record_in_project("p1", "memory-1", "user", "2026-12-10T12:02:00Z").unwrap());

        let events: i64 = store.connection.query_row(
            "SELECT count(*) FROM audit_events WHERE record_id='memory-1'",
            [], |row| row.get(0)
        ).unwrap();
        assert_eq!(events, 2);
    }

    #[test]
    fn project_scoped_delete_cannot_delete_another_projects_record() {
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store.register_project("p2", "Proyecto Dos", "now").unwrap();
        store.create_record("shared-id", "p2", "fact", "Dato privado", "solo proyecto dos", "user", "now").unwrap();

        assert!(!store.delete_record_in_project("p1", "shared-id", "user", "later").unwrap());
        assert!(store.search_records("privado", "p1", 8).unwrap().is_empty());
        assert_eq!(store.search_records("privado", "p2", 8).unwrap().len(), 1);
        assert!(store.delete_record_in_project("p2", "shared-id", "user", "later").unwrap());
        assert!(store.search_records("privado", "p2", 8).unwrap().is_empty());
    }

    #[test]
    fn memory_records_reject_invalid_actor_and_oversized_content() {
        let mut store = MemoryStore::in_memory().unwrap();
        assert!(matches!(
            store.create_record("m1", "", "fact", "Título", "contenido", "system", "now"),
            Err(StoreError::InvalidRecord)
        ));
        let too_long = "x".repeat(100_001);
        assert!(matches!(
            store.create_record("m1", "p1", "fact", "Título", &too_long, "user", "now"),
            Err(StoreError::InvalidRecord)
        ));
    }

}
