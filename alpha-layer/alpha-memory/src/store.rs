//! Persistent, fail-closed consent storage for ALPHA MEMORY.
//!
//! Permission records survive restarts. Rehydration checks the canonical path
//! and the directory identity; a replaced/moved root is not silently trusted.

use crate::{ConsentPolicy, PolicyError};
use rusqlite::{params, Connection, OptionalExtension, Transaction};
use std::collections::HashMap;
use std::error::Error;
use std::fmt;
use std::fs;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Arc, Mutex, Weak};

#[derive(Debug)]
pub enum StoreError {
    Sql(rusqlite::Error),
    Policy(PolicyError),
    ProjectNotFound,
    RootNotFound,
    RootChanged,
    InvalidRecord,
    InvalidPrincipal,
    ProjectAlreadyClaimed,
    LastActiveOwner,
    MembershipDenied,
    CancellationRegistry,
}

impl fmt::Display for StoreError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        match self {
            Self::Sql(error) => write!(f, "SQLite error: {error}"),
            Self::Policy(error) => write!(f, "consent policy error: {error}"),
            Self::ProjectNotFound => write!(f, "project does not exist"),
            Self::RootNotFound => write!(f, "approved root does not exist"),
            Self::RootChanged => write!(
                f,
                "approved folder identity changed; explicit approval is required again"
            ),
            Self::InvalidRecord => write!(f, "invalid memory record or actor"),
            Self::InvalidPrincipal => write!(f, "invalid or inactive principal"),
            Self::ProjectAlreadyClaimed => write!(f, "legacy project has already been claimed"),
            Self::LastActiveOwner => write!(f, "the last active project owner cannot be revoked"),
            Self::MembershipDenied => {
                write!(f, "project membership does not authorize this operation")
            }
            Self::CancellationRegistry => write!(
                f,
                "worker cancellation registry is unavailable; operation failed closed"
            ),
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

/// Metadata-only project inventory for the trusted local administration surface.
/// Deliberately excludes memory titles, bodies, paths, and credentials.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProjectSummary {
    pub project_id: String,
    pub name: String,
    pub status: String,
    pub created_at: String,
    pub updated_at: String,
    pub active_owner_count: i64,
    pub claimed_as_legacy: bool,
}

/// Metadata-only view of a legacy project that has not been explicitly claimed.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct UnclaimedProjectSummary {
    pub project_id: String,
    pub name: String,
    pub status: String,
    pub created_at: String,
    pub updated_at: String,
    pub memory_record_count: i64,
}

/// Metadata-only membership row for trusted local administration.
/// Never includes memory content, filesystem paths, or credentials.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct ProjectMembershipSummary {
    pub project_id: String,
    pub principal_id: String,
    pub principal_type: String,
    pub principal_status: String,
    pub role: String,
    pub membership_status: String,
    pub created_at: String,
    pub revoked_at: Option<String>,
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
        connection.execute_batch(include_str!("../migrations/0002_alpha_memory_identity.sql"))?;
        connection.execute_batch(include_str!(
            "../migrations/0003_alpha_memory_project_events.sql"
        ))?;
        connection.execute_batch(include_str!(
            "../migrations/0004_alpha_memory_ownership_transfers.sql"
        ))?;
        connection.execute_batch(include_str!(
            "../migrations/0005_alpha_memory_local_only_legacy_claims.sql"
        ))?;
        connection.execute_batch(include_str!(
            "../migrations/0006_alpha_memory_membership_grants.sql"
        ))?;
        Ok(Self {
            connection,
            cancellations: Arc::new(Mutex::new(HashMap::new())),
        })
    }

    /// List project metadata for a trusted local administration surface.
    /// No memory contents, record titles, filesystem paths, or secrets are returned.
    pub fn list_project_summaries(&self) -> Result<Vec<ProjectSummary>, StoreError> {
        let mut statement = self.connection.prepare(
            "SELECT pr.project_id,pr.name,pr.status,pr.created_at,pr.updated_at,
                    (SELECT count(*) FROM project_memberships m
                     JOIN principals p ON p.principal_id=m.principal_id
                     WHERE m.project_id=pr.project_id AND m.role='owner'
                       AND m.status='active' AND p.status='active'),
                    EXISTS(SELECT 1 FROM legacy_project_claims c
                           WHERE c.project_id=pr.project_id)
             FROM projects pr ORDER BY pr.created_at,pr.project_id",
        )?;
        let rows = statement.query_map([], |row| {
            Ok(ProjectSummary {
                project_id: row.get(0)?,
                name: row.get(1)?,
                status: row.get(2)?,
                created_at: row.get(3)?,
                updated_at: row.get(4)?,
                active_owner_count: row.get(5)?,
                claimed_as_legacy: row.get(6)?,
            })
        })?;
        let mut projects = Vec::new();
        for row in rows {
            projects.push(row?);
        }
        Ok(projects)
    }

    /// List legacy projects without an explicit claim. Only aggregate record
    /// counts are exposed; knowledge content and titles never leave SQLite.
    pub fn list_unclaimed_legacy_projects(
        &self,
        limit: usize,
    ) -> Result<Vec<UnclaimedProjectSummary>, StoreError> {
        let mut statement = self.connection.prepare(
            "SELECT pr.project_id,pr.name,pr.status,pr.created_at,pr.updated_at,
                    (SELECT count(*) FROM knowledge_records kr
                     WHERE kr.project_id=pr.project_id)
             FROM projects pr
             WHERE NOT EXISTS (
                 SELECT 1 FROM legacy_project_claims c
                 WHERE c.project_id=pr.project_id
             )
               AND NOT EXISTS (
                 SELECT 1 FROM project_memberships m
                 JOIN principals p ON p.principal_id=m.principal_id
                 WHERE m.project_id=pr.project_id
                   AND m.role='owner' AND m.status='active' AND p.status='active'
             )
               AND NOT EXISTS (
                 SELECT 1 FROM project_identity_events e
                 WHERE e.project_id=pr.project_id AND e.event_type='project_created'
             )
               AND NOT EXISTS (
                 SELECT 1 FROM project_memberships history
                 WHERE history.project_id=pr.project_id
             )
             ORDER BY pr.created_at,pr.project_id LIMIT ?1",
        )?;
        let rows = statement.query_map([limit.clamp(1, 200) as i64], |row| {
            Ok(UnclaimedProjectSummary {
                project_id: row.get(0)?,
                name: row.get(1)?,
                status: row.get(2)?,
                created_at: row.get(3)?,
                updated_at: row.get(4)?,
                memory_record_count: row.get(5)?,
            })
        })?;
        let mut projects = Vec::new();
        for row in rows {
            projects.push(row?);
        }
        Ok(projects)
    }

    /// List membership and principal lifecycle metadata for one project.
    /// The result is intended only for the trusted local terminal administration surface.
    pub fn list_project_memberships(
        &self,
        project_id: &str,
    ) -> Result<Vec<ProjectMembershipSummary>, StoreError> {
        if project_id.trim().is_empty() || project_id.len() > 100 {
            return Err(StoreError::InvalidRecord);
        }
        let exists: bool = self.connection.query_row(
            "SELECT EXISTS(SELECT 1 FROM projects WHERE project_id=?1)",
            [project_id],
            |row| row.get(0),
        )?;
        if !exists {
            return Err(StoreError::ProjectNotFound);
        }
        let mut statement = self.connection.prepare(
            "SELECT m.project_id,m.principal_id,p.principal_type,p.status,
                    m.role,m.status,m.created_at,m.revoked_at
             FROM project_memberships m
             JOIN principals p ON p.principal_id=m.principal_id
             WHERE m.project_id=?1
             ORDER BY CASE m.role WHEN 'owner' THEN 0 ELSE 1 END,
                      m.created_at,m.principal_id",
        )?;
        let rows = statement.query_map([project_id], |row| {
            Ok(ProjectMembershipSummary {
                project_id: row.get(0)?,
                principal_id: row.get(1)?,
                principal_type: row.get(2)?,
                principal_status: row.get(3)?,
                role: row.get(4)?,
                membership_status: row.get(5)?,
                created_at: row.get(6)?,
                revoked_at: row.get(7)?,
            })
        })?;
        let mut memberships = Vec::new();
        for row in rows {
            memberships.push(row?);
        }
        Ok(memberships)
    }

    /// Register a principal without reactivating or changing an existing identity.
    pub fn register_principal(
        &mut self,
        principal_id: &str,
        principal_type: &str,
        created_at: &str,
    ) -> Result<(), StoreError> {
        if principal_id.trim().is_empty()
            || principal_id.len() > 128
            || !matches!(principal_type, "local_os_user" | "api_token_fingerprint")
            || created_at.trim().is_empty()
        {
            return Err(StoreError::InvalidPrincipal);
        }
        let tx = self.connection.transaction()?;
        tx.execute(
            "INSERT OR IGNORE INTO principals(principal_id,principal_type,created_at)
             VALUES(?1,?2,?3)",
            params![principal_id, principal_type, created_at],
        )?;
        let state: Option<(String, String)> = tx
            .query_row(
                "SELECT principal_type,status FROM principals WHERE principal_id=?1",
                [principal_id],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )
            .optional()?;
        match state {
            Some((stored_type, status)) if stored_type == principal_type && status == "active" => {}
            _ => return Err(StoreError::InvalidPrincipal),
        }
        tx.commit()?;
        Ok(())
    }

    /// Create a new project and its first owner in one transaction.
    /// The principal must be derived by the trusted local runtime, never request JSON.
    pub fn create_project_for_principal(
        &mut self,
        project_id: &str,
        name: &str,
        principal_id: &str,
        created_at: &str,
    ) -> Result<(), StoreError> {
        if project_id.trim().is_empty()
            || project_id.len() > 100
            || name.trim().is_empty()
            || name.chars().count() > 160
            || principal_id.trim().is_empty()
            || principal_id.len() > 128
            || created_at.trim().is_empty()
        {
            return Err(StoreError::InvalidRecord);
        }
        let tx = self.connection.transaction()?;
        tx.execute(
            "INSERT OR IGNORE INTO principals(principal_id,principal_type,created_at)
             VALUES(?1,'local_os_user',?2)",
            params![principal_id, created_at],
        )?;
        let active: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM principals
             WHERE principal_id=?1 AND principal_type='local_os_user' AND status='active')",
            [principal_id],
            |row| row.get(0),
        )?;
        if !active {
            return Err(StoreError::InvalidPrincipal);
        }
        tx.execute(
            "INSERT INTO projects(project_id,name,created_at,updated_at)
             VALUES(?1,?2,?3,?3)",
            params![project_id, name.trim(), created_at],
        )?;
        tx.execute(
            "INSERT INTO project_memberships(project_id,principal_id,role,created_at)
             VALUES(?1,?2,'owner',?3)",
            params![project_id, principal_id, created_at],
        )?;
        tx.execute(
            "INSERT INTO project_identity_events(event_type,principal_id,project_id,occurred_at,details_redacted)
             VALUES('project_created',?1,?2,?3,'project and initial owner created atomically')",
            params![principal_id, project_id, created_at],
        )?;
        tx.commit()?;
        Ok(())
    }

    /// Claim a legacy project exactly once. Claim and initial owner membership
    /// are committed atomically; callers must invoke this only after explicit
    /// confirmation from the trusted local UI/session boundary.
    pub fn claim_legacy_project(
        &mut self,
        project_id: &str,
        principal_id: &str,
        claimed_at: &str,
    ) -> Result<(), StoreError> {
        if project_id.trim().is_empty()
            || principal_id.trim().is_empty()
            || claimed_at.trim().is_empty()
        {
            return Err(StoreError::InvalidPrincipal);
        }
        let tx = self.connection.transaction()?;
        let project_exists: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM projects WHERE project_id=?1)",
            [project_id],
            |row| row.get(0),
        )?;
        if !project_exists {
            return Err(StoreError::ProjectNotFound);
        }
        let principal_active: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM principals
             WHERE principal_id=?1 AND principal_type='local_os_user' AND status='active')",
            [principal_id],
            |row| row.get(0),
        )?;
        if !principal_active {
            return Err(StoreError::InvalidPrincipal);
        }
        let already_claimed: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM legacy_project_claims WHERE project_id=?1)",
            [project_id],
            |row| row.get(0),
        )?;
        if already_claimed {
            return Err(StoreError::ProjectAlreadyClaimed);
        }
        // Only projects predating the identity lifecycle may be claimed.
        // Any membership history or project_created event makes this ineligible,
        // even when all owners were later revoked or disabled.
        let has_identity_history: bool = tx.query_row(
            "SELECT EXISTS(
                 SELECT 1 FROM project_identity_events
                 WHERE project_id=?1 AND event_type='project_created'
             ) OR EXISTS(
                 SELECT 1 FROM project_memberships WHERE project_id=?1
             )",
            [project_id],
            |row| row.get(0),
        )?;
        if has_identity_history {
            return Err(StoreError::ProjectAlreadyClaimed);
        }
        tx.execute(
            "INSERT INTO legacy_project_claims(project_id,principal_id,claim_method,claimed_at)
             VALUES(?1,?2,'explicit_local_user_confirmation',?3)",
            params![project_id, principal_id, claimed_at],
        )?;
        tx.execute(
            "INSERT INTO project_memberships(project_id,principal_id,role,created_at)
             VALUES(?1,?2,'owner',?3)",
            params![project_id, principal_id, claimed_at],
        )?;
        tx.execute(
            "INSERT INTO identity_audit_events(
                event_type,principal_id,project_id,occurred_at,outcome,details_redacted
             ) VALUES('legacy_project_claimed',?1,?2,?3,'success','explicit local confirmation')",
            params![principal_id, project_id, claimed_at],
        )?;
        tx.commit()?;
        Ok(())
    }

    /// Transfer project ownership atomically. The previous owner remains an
    /// editor; the new owner receives owner privileges and the transfer is audited.
    pub fn transfer_project_ownership(
        &mut self,
        project_id: &str,
        current_owner_id: &str,
        new_owner_id: &str,
        transferred_at: &str,
    ) -> Result<(), StoreError> {
        if project_id.trim().is_empty()
            || current_owner_id.trim().is_empty()
            || new_owner_id.trim().is_empty()
            || current_owner_id == new_owner_id
            || transferred_at.trim().is_empty()
        {
            return Err(StoreError::InvalidPrincipal);
        }
        let tx = self.connection.transaction()?;
        let project_active: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM projects WHERE project_id=?1 AND status='active')",
            [project_id],
            |row| row.get(0),
        )?;
        if !project_active {
            return Err(StoreError::ProjectNotFound);
        }
        let current_is_owner: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM project_memberships m
             JOIN principals p ON p.principal_id=m.principal_id
             WHERE m.project_id=?1 AND m.principal_id=?2
               AND m.role='owner' AND m.status='active' AND p.status='active')",
            params![project_id, current_owner_id],
            |row| row.get(0),
        )?;
        if !current_is_owner {
            return Err(StoreError::MembershipDenied);
        }
        let new_principal_active: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM principals
             WHERE principal_id=?1 AND principal_type='local_os_user' AND status='active')",
            [new_owner_id],
            |row| row.get(0),
        )?;
        if !new_principal_active {
            return Err(StoreError::InvalidPrincipal);
        }

        let existing_status: Option<String> = tx
            .query_row(
                "SELECT status FROM project_memberships
             WHERE project_id=?1 AND principal_id=?2",
                params![project_id, new_owner_id],
                |row| row.get(0),
            )
            .optional()?;
        match existing_status.as_deref() {
            Some("active") => {
                tx.execute(
                    "UPDATE project_memberships SET role='owner'
                     WHERE project_id=?1 AND principal_id=?2 AND status='active'",
                    params![project_id, new_owner_id],
                )?;
            }
            Some("revoked") => {
                tx.execute(
                    "UPDATE project_memberships
                     SET role='owner',status='active',revoked_at=NULL,created_at=?1
                     WHERE project_id=?2 AND principal_id=?3",
                    params![transferred_at, project_id, new_owner_id],
                )?;
            }
            None => {
                tx.execute(
                    "INSERT INTO project_memberships(project_id,principal_id,role,created_at)
                     VALUES(?1,?2,'owner',?3)",
                    params![project_id, new_owner_id, transferred_at],
                )?;
            }
            _ => return Err(StoreError::MembershipDenied),
        }
        tx.execute(
            "UPDATE project_memberships SET role='editor'
             WHERE project_id=?1 AND principal_id=?2 AND role='owner' AND status='active'",
            params![project_id, current_owner_id],
        )?;
        tx.execute(
            "INSERT INTO ownership_transfers(
                project_id,previous_owner_id,new_owner_id,transferred_at
             ) VALUES(?1,?2,?3,?4)",
            params![project_id, current_owner_id, new_owner_id, transferred_at],
        )?;
        tx.commit()?;
        Ok(())
    }

    /// Disable a principal only when doing so cannot strand any active project
    /// without another active owner. The status change and audit event are atomic.
    pub fn disable_principal(
        &mut self,
        principal_id: &str,
        disabled_at: &str,
    ) -> Result<bool, StoreError> {
        if principal_id.trim().is_empty() || disabled_at.trim().is_empty() {
            return Err(StoreError::InvalidPrincipal);
        }
        let tx = self.connection.transaction()?;
        let active: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM principals
             WHERE principal_id=?1 AND status='active')",
            [principal_id],
            |row| row.get(0),
        )?;
        if !active {
            tx.commit()?;
            return Ok(false);
        }
        let ownerless_projects: i64 = tx.query_row(
            "SELECT count(*) FROM project_memberships mine
             JOIN projects pr ON pr.project_id=mine.project_id
             WHERE mine.principal_id=?1 AND mine.role='owner' AND mine.status='active'
               AND pr.status='active'
               AND NOT EXISTS (
                   SELECT 1 FROM project_memberships other
                   JOIN principals op ON op.principal_id=other.principal_id
                   WHERE other.project_id=mine.project_id
                     AND other.role='owner' AND other.status='active'
                     AND op.status='active' AND other.principal_id<>mine.principal_id
               )",
            [principal_id],
            |row| row.get(0),
        )?;
        if ownerless_projects > 0 {
            return Err(StoreError::LastActiveOwner);
        }
        tx.execute(
            "UPDATE principals SET status='disabled',disabled_at=?1
             WHERE principal_id=?2 AND status='active'",
            params![disabled_at, principal_id],
        )?;
        tx.execute(
            "INSERT INTO identity_audit_events(
                event_type,principal_id,project_id,occurred_at,outcome,details_redacted
             ) VALUES('principal_disabled',?1,NULL,?2,'success','principal disabled')",
            params![principal_id, disabled_at],
        )?;
        tx.commit()?;
        Ok(true)
    }

    /// Check current membership on every operation; no cached authorization.
    pub fn authorize_project_operation(
        &self,
        principal_id: &str,
        project_id: &str,
        operation: &str,
    ) -> Result<bool, StoreError> {
        if principal_id.trim().is_empty() || project_id.trim().is_empty() {
            return Ok(false);
        }
        let role: Option<String> = self
            .connection
            .query_row(
                "SELECT m.role FROM project_memberships m
             JOIN principals p ON p.principal_id=m.principal_id
             JOIN projects pr ON pr.project_id=m.project_id
             WHERE m.principal_id=?1 AND m.project_id=?2
               AND m.status='active' AND p.status='active' AND pr.status='active'",
                params![principal_id, project_id],
                |row| row.get(0),
            )
            .optional()?;
        Ok(match role.as_deref() {
            Some("owner") => matches!(
                operation,
                "init_project"
                    | "save"
                    | "search"
                    | "delete"
                    | "membership_change"
                    | "archive"
                    | "export"
                    | "sync_approval"
            ),
            Some("editor") => matches!(operation, "save" | "search" | "delete"),
            _ => false,
        })
    }

    /// Grant editor access only when the acting principal is an active project owner.
    /// The authorization check, membership mutation, and audit append are atomic.
    pub fn grant_editor_by_owner(
        &mut self,
        project_id: &str,
        actor_id: &str,
        target_id: &str,
        granted_at: &str,
    ) -> Result<bool, StoreError> {
        if project_id.trim().is_empty()
            || actor_id.trim().is_empty()
            || target_id.trim().is_empty()
            || actor_id == target_id
            || granted_at.trim().is_empty()
            || target_id.len() > 128
        {
            return Err(StoreError::InvalidPrincipal);
        }
        let tx = self.connection.transaction()?;
        let actor_is_owner: bool = tx.query_row(
            "SELECT EXISTS(
                SELECT 1 FROM project_memberships m
                JOIN principals p ON p.principal_id=m.principal_id
                JOIN projects pr ON pr.project_id=m.project_id
                WHERE m.project_id=?1 AND m.principal_id=?2
                  AND m.role='owner' AND m.status='active'
                  AND p.status='active' AND p.principal_type='local_os_user'
                  AND pr.status='active'
             )",
            params![project_id, actor_id],
            |row| row.get(0),
        )?;
        if !actor_is_owner {
            return Err(StoreError::MembershipDenied);
        }
        let target_is_local_active: bool = tx.query_row(
            "SELECT EXISTS(SELECT 1 FROM principals
             WHERE principal_id=?1 AND principal_type='local_os_user' AND status='active')",
            [target_id],
            |row| row.get(0),
        )?;
        if !target_is_local_active {
            return Err(StoreError::InvalidPrincipal);
        }
        let existing: Option<(String, String)> = tx
            .query_row(
                "SELECT role,status FROM project_memberships
             WHERE project_id=?1 AND principal_id=?2",
                params![project_id, target_id],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )
            .optional()?;
        let changed = match existing {
            Some((_, status)) if status == "active" => false,
            Some((_, status)) if status == "revoked" => {
                tx.execute(
                    "UPDATE project_memberships
                     SET role='editor',status='active',created_at=?1,revoked_at=NULL
                     WHERE project_id=?2 AND principal_id=?3",
                    params![granted_at, project_id, target_id],
                )?;
                true
            }
            Some(_) => return Err(StoreError::MembershipDenied),
            None => {
                tx.execute(
                    "INSERT INTO project_memberships(project_id,principal_id,role,created_at)
                     VALUES(?1,?2,'editor',?3)",
                    params![project_id, target_id, granted_at],
                )?;
                true
            }
        };
        if changed {
            let details = format!("editor access granted by owner {actor_id}");
            tx.execute(
                "INSERT INTO identity_audit_events(
                    event_type,principal_id,project_id,occurred_at,outcome,details_redacted
                 ) VALUES('membership_granted',?1,?2,?3,'success',?4)",
                params![target_id, project_id, granted_at, details],
            )?;
        }
        tx.commit()?;
        Ok(changed)
    }

    /// Revoke a membership only when the acting principal is an active owner.
    /// Last-active-owner protection and audit append are enforced in one transaction.
    pub fn revoke_membership_by_owner(
        &mut self,
        project_id: &str,
        actor_id: &str,
        target_id: &str,
        revoked_at: &str,
    ) -> Result<bool, StoreError> {
        if project_id.trim().is_empty()
            || actor_id.trim().is_empty()
            || target_id.trim().is_empty()
            || revoked_at.trim().is_empty()
        {
            return Err(StoreError::InvalidPrincipal);
        }
        let tx = self.connection.transaction()?;
        let actor_is_owner: bool = tx.query_row(
            "SELECT EXISTS(
                SELECT 1 FROM project_memberships m
                JOIN principals p ON p.principal_id=m.principal_id
                JOIN projects pr ON pr.project_id=m.project_id
                WHERE m.project_id=?1 AND m.principal_id=?2
                  AND m.role='owner' AND m.status='active'
                  AND p.status='active' AND p.principal_type='local_os_user'
                  AND pr.status='active'
             )",
            params![project_id, actor_id],
            |row| row.get(0),
        )?;
        if !actor_is_owner {
            return Err(StoreError::MembershipDenied);
        }
        let current_role: Option<String> = tx
            .query_row(
                "SELECT role FROM project_memberships
             WHERE project_id=?1 AND principal_id=?2 AND status='active'",
                params![project_id, target_id],
                |row| row.get(0),
            )
            .optional()?;
        if current_role.as_deref() == Some("owner") {
            let other_owners: i64 = tx.query_row(
                "SELECT count(*) FROM project_memberships other
                 JOIN principals p ON p.principal_id=other.principal_id
                 WHERE other.project_id=?1 AND other.role='owner'
                   AND other.status='active' AND p.status='active'
                   AND other.principal_id<>?2",
                params![project_id, target_id],
                |row| row.get(0),
            )?;
            if other_owners == 0 {
                return Err(StoreError::LastActiveOwner);
            }
        }
        let changed = tx.execute(
            "UPDATE project_memberships SET status='revoked',revoked_at=?1
             WHERE project_id=?2 AND principal_id=?3 AND status='active'",
            params![revoked_at, project_id, target_id],
        )? > 0;
        if changed {
            let details = format!("membership revoked by owner {actor_id}");
            tx.execute(
                "INSERT INTO identity_audit_events(
                    event_type,principal_id,project_id,occurred_at,outcome,details_redacted
                 ) VALUES('membership_revoked',?1,?2,?3,'success',?4)",
                params![target_id, project_id, revoked_at, details],
            )?;
        }
        tx.commit()?;
        Ok(changed)
    }

    /// Test-only primitive retained for low-level lifecycle regression tests.
    #[cfg(test)]
    fn revoke_membership(
        &mut self,
        project_id: &str,
        principal_id: &str,
        revoked_at: &str,
    ) -> Result<bool, StoreError> {
        let tx = self.connection.transaction()?;
        let current_role: Option<String> = tx
            .query_row(
                "SELECT role FROM project_memberships
             WHERE project_id=?1 AND principal_id=?2 AND status='active'",
                params![project_id, principal_id],
                |row| row.get(0),
            )
            .optional()?;
        if current_role.as_deref() == Some("owner") {
            let other_owners: i64 = tx.query_row(
                "SELECT count(*) FROM project_memberships other
                 JOIN principals active_principal
                   ON active_principal.principal_id=other.principal_id
                 WHERE other.project_id=?1 AND other.role='owner'
                   AND other.status='active' AND active_principal.status='active'
                   AND other.principal_id<>?2",
                params![project_id, principal_id],
                |row| row.get(0),
            )?;
            if other_owners == 0 {
                return Err(StoreError::LastActiveOwner);
            }
        }
        let changed = tx.execute(
            "UPDATE project_memberships SET status='revoked',revoked_at=?1
             WHERE project_id=?2 AND principal_id=?3 AND status='active'",
            params![revoked_at, project_id, principal_id],
        )?;
        if changed > 0 {
            tx.execute(
                "INSERT INTO identity_audit_events(
                    event_type,principal_id,project_id,occurred_at,outcome,details_redacted
                 ) VALUES('membership_revoked',?1,?2,?3,'success','project access revoked')",
                params![principal_id, project_id, revoked_at],
            )?;
        }
        tx.commit()?;
        Ok(changed > 0)
    }

    #[cfg(test)]
    fn register_project(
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
        let exists: Option<String> = tx
            .query_row(
                "SELECT project_id FROM projects WHERE project_id=?1",
                [project_id],
                |row| row.get(0),
            )
            .optional()?;
        if exists.is_none() {
            return Err(StoreError::ProjectNotFound);
        }
        let canonical_text = canonical
            .to_str()
            .ok_or(StoreError::Policy(PolicyError::InvalidPath))?;
        tx.execute(
            "INSERT INTO approved_roots(
                root_id,project_id,canonical_path,root_identity,permission_state,approved_at
             ) VALUES(?1,?2,?3,?4,'active',?5)",
            params![root_id, project_id, canonical_text, identity, approved_at],
        )?;
        insert_audit(
            &tx,
            "permission_granted",
            project_id,
            root_id,
            approved_at,
            "success",
            "explicit folder approval",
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
        let mut registry = self
            .cancellations
            .lock()
            .map_err(|_| StoreError::CancellationRegistry)?;
        let signals = registry.entry(root_id.to_owned()).or_default();
        signals.retain(|item| item.strong_count() > 0);
        signals.push(Arc::downgrade(signal));
        Ok(())
    }

    /// Signal active workers before changing persistent consent, then purge derived data.
    /// Revoke one root and purge all knowledge derived from it in one transaction.
    /// The redacted audit event remains; source content and FTS entries are deleted.
    pub fn revoke_root(&mut self, root_id: &str, revoked_at: &str) -> Result<bool, StoreError> {
        let tx = self.connection.transaction()?;
        let root: Option<(String, String)> = tx
            .query_row(
                "SELECT project_id, permission_state FROM approved_roots WHERE root_id=?1",
                [root_id],
                |row| Ok((row.get(0)?, row.get(1)?)),
            )
            .optional()?;
        let Some((project_id, state)) = root else {
            return Err(StoreError::RootNotFound);
        };
        if state == "revoked" {
            return Ok(false);
        }
        {
            let mut registry = self
                .cancellations
                .lock()
                .map_err(|_| StoreError::CancellationRegistry)?;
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
            &tx,
            "permission_revoked",
            &project_id,
            root_id,
            revoked_at,
            "success",
            "permission revoked; derived knowledge purged",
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
        for row in rows {
            ids.push(row?);
        }
        Ok(ids)
    }

    /// Save an explicit memory record. This method never reads the filesystem.
    pub fn create_record(
        &mut self,
        record_id: &str,
        project_id: &str,
        kind: &str,
        title: &str,
        body: &str,
        actor: &str,
        recorded_at: &str,
    ) -> Result<(), StoreError> {
        if !matches!(actor, "user" | "assistant")
            || !matches!(
                kind,
                "fact"
                    | "confirmed_decision"
                    | "proposal"
                    | "pending_task"
                    | "verified_event"
                    | "user_preference"
                    | "reference"
            )
            || project_id.trim().is_empty()
            || project_id.len() > 100
            || record_id.trim().is_empty()
            || record_id.len() > 160
            || title.trim().is_empty()
            || title.chars().count() > 240
            || body.len() > 100_000
            || recorded_at.trim().is_empty()
        {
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
        &self,
        query: &str,
        project_id: &str,
        limit: usize,
    ) -> Result<Vec<MemoryRecord>, StoreError> {
        if project_id.trim().is_empty() || project_id.len() > 100 {
            return Err(StoreError::InvalidRecord);
        }
        let terms: Vec<String> = query
            .split_whitespace()
            .take(12)
            .filter(|term| !term.is_empty())
            .map(|term| format!("\"{}\"", term.replace('"', "\"\"")))
            .collect();
        if terms.is_empty() {
            return Ok(Vec::new());
        }
        let expression = terms.join(" AND ");
        let mut statement = self.connection.prepare(
            "SELECT r.record_id,r.project_id,r.kind,r.status,r.title,r.content,r.recorded_at
             FROM knowledge_fts f JOIN knowledge_records r ON r.rowid=f.rowid
             WHERE knowledge_fts MATCH ?1 AND r.status='active'
               AND r.project_id=?2
             ORDER BY bm25(knowledge_fts),r.updated_at DESC LIMIT ?3",
        )?;
        let rows = statement.query_map(
            params![expression, project_id, limit.clamp(1, 50) as i64],
            |row| {
                Ok(MemoryRecord {
                    record_id: row.get(0)?,
                    project_id: row.get(1)?,
                    kind: row.get(2)?,
                    status: row.get(3)?,
                    title: row.get(4)?,
                    content: row.get(5)?,
                    recorded_at: row.get(6)?,
                })
            },
        )?;
        let mut records = Vec::new();
        for row in rows {
            records.push(row?);
        }
        Ok(records)
    }

    /// Delete one record only within the explicitly authorized project.
    /// A record in another project is indistinguishable from a missing record.
    pub fn delete_record_in_project(
        &mut self,
        project_id: &str,
        record_id: &str,
        actor: &str,
        deleted_at: &str,
    ) -> Result<bool, StoreError> {
        if !matches!(actor, "user" | "assistant")
            || project_id.trim().is_empty()
            || record_id.trim().is_empty()
        {
            return Err(StoreError::InvalidRecord);
        }
        let tx = self.connection.transaction()?;
        let existing: Option<String> = tx
            .query_row(
                "SELECT project_id FROM knowledge_records WHERE record_id=?1 AND project_id=?2",
                params![record_id, project_id],
                |row| row.get(0),
            )
            .optional()?;
        let Some(scoped_project_id) = existing else {
            return Ok(false);
        };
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
            let accepted = policy
                .grant_root(&canonical)
                .map_err(|_| StoreError::RootChanged)?;
            if accepted != canonical {
                return Err(StoreError::RootChanged);
            }
        }
        Ok(policy)
    }
}

fn directory_identity(path: &Path) -> Result<String, StoreError> {
    let metadata = fs::symlink_metadata(path).map_err(|_| StoreError::RootChanged)?;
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
        params![
            event_type,
            project_id,
            root_id,
            occurred_at,
            outcome,
            details_redacted
        ],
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
            let path = std::env::temp_dir()
                .join(format!("alpha-memory-store-{}-{id}", std::process::id()));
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
            store
                .register_project("p1", "Proyecto Uno", "2026-12-04T00:00:00Z")
                .unwrap();
            store
                .grant_root("p1", "root1", &project, "2026-12-04T00:01:00Z")
                .unwrap();
            assert_eq!(store.active_policy().unwrap().approved_roots().len(), 1);
        }

        let reopened = MemoryStore::open(&db).unwrap();
        let policy = reopened.active_policy().unwrap();
        assert_eq!(
            policy.approved_roots(),
            &[fs::canonicalize(&project).unwrap()]
        );
    }

    #[test]
    fn revocation_purges_derived_records_and_search_entries() {
        let temp = TempDir::new();
        let project = temp.0.join("project");
        fs::create_dir_all(&project).unwrap();
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store.grant_root("p1", "root1", &project, "now").unwrap();

        store
            .connection
            .execute(
                "INSERT INTO knowledge_records(
                record_id,project_id,source_root_id,kind,title,content,recorded_at,updated_at
             ) VALUES('r1','p1','root1','fact','Nota privada','dato indexado','now','now')",
                [],
            )
            .unwrap();

        assert!(store.revoke_root("root1", "later").unwrap());
        assert!(!store.revoke_root("root1", "later").unwrap());
        assert_eq!(
            store
                .connection
                .query_row(
                    "SELECT count(*) FROM knowledge_records WHERE record_id='r1'",
                    [],
                    |row| row.get::<_, i64>(0)
                )
                .unwrap(),
            0
        );
        assert_eq!(
            store
                .connection
                .query_row(
                    "SELECT count(*) FROM knowledge_fts WHERE knowledge_fts MATCH 'privada'",
                    [],
                    |row| row.get::<_, i64>(0)
                )
                .unwrap(),
            0
        );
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
        assert!(
            signal.load(Ordering::Acquire),
            "active worker must be signalled on revocation"
        );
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

        assert!(matches!(
            store.active_policy(),
            Err(StoreError::RootChanged)
        ));
    }
    #[test]
    fn explicit_memory_records_can_be_created_searched_and_deleted() {
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store
            .create_record(
                "memory-1",
                "p1",
                "confirmed_decision",
                "Fecha de lanzamiento",
                "El lanzamiento se realizará en enero.",
                "user",
                "2026-12-10T12:00:00Z",
            )
            .unwrap();

        let found = store.search_records("lanzamiento enero", "p1", 10).unwrap();
        assert_eq!(found.len(), 1);
        assert_eq!(found[0].record_id, "memory-1");
        assert_eq!(found[0].kind, "confirmed_decision");

        assert!(store
            .delete_record_in_project("p1", "memory-1", "user", "2026-12-10T12:01:00Z")
            .unwrap());
        assert!(store
            .search_records("lanzamiento", "p1", 10)
            .unwrap()
            .is_empty());
        assert!(!store
            .delete_record_in_project("p1", "memory-1", "user", "2026-12-10T12:02:00Z")
            .unwrap());

        let events: i64 = store
            .connection
            .query_row(
                "SELECT count(*) FROM audit_events WHERE record_id='memory-1'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(events, 2);
    }

    #[test]
    fn project_scoped_delete_cannot_delete_another_projects_record() {
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store.register_project("p2", "Proyecto Dos", "now").unwrap();
        store
            .create_record(
                "shared-id",
                "p2",
                "fact",
                "Dato privado",
                "solo proyecto dos",
                "user",
                "now",
            )
            .unwrap();

        assert!(!store
            .delete_record_in_project("p1", "shared-id", "user", "later")
            .unwrap());
        assert!(store.search_records("privado", "p1", 8).unwrap().is_empty());
        assert_eq!(store.search_records("privado", "p2", 8).unwrap().len(), 1);
        assert!(store
            .delete_record_in_project("p2", "shared-id", "user", "later")
            .unwrap());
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
    #[test]
    fn schema_v6_is_applied_and_legacy_projects_remain_unclaimed() {
        let mut store = MemoryStore::in_memory().unwrap();
        store
            .register_project("legacy", "Proyecto heredado", "now")
            .unwrap();
        let version: i64 = store
            .connection
            .query_row("SELECT max(version) FROM schema_migrations", [], |row| {
                row.get(0)
            })
            .unwrap();
        let memberships: i64 = store
            .connection
            .query_row("SELECT count(*) FROM project_memberships", [], |row| {
                row.get(0)
            })
            .unwrap();
        assert_eq!(version, 6);
        assert_eq!(memberships, 0);
    }

    #[test]
    fn admin_inventory_exposes_metadata_only_and_detects_unclaimed_projects() {
        let mut store = MemoryStore::in_memory().unwrap();
        store
            .register_project("legacy-a", "Proyecto heredado", "2026-12-01")
            .unwrap();
        store
            .create_record(
                "private-memory",
                "legacy-a",
                "fact",
                "Título privado",
                "contenido privado que nunca debe salir en el inventario",
                "user",
                "2026-12-02",
            )
            .unwrap();
        store
            .create_project_for_principal(
                "owned-b",
                "Proyecto propio",
                "local-user-b",
                "2026-12-03",
            )
            .unwrap();

        let unclaimed = store.list_unclaimed_legacy_projects(20).unwrap();
        assert_eq!(unclaimed.len(), 1);
        assert_eq!(unclaimed[0].project_id, "legacy-a");
        assert_eq!(unclaimed[0].memory_record_count, 1);
        let serialized = format!("{:?}", unclaimed);
        assert!(!serialized.contains("Título privado"));
        assert!(!serialized.contains("contenido privado"));

        let all = store.list_project_summaries().unwrap();
        assert_eq!(all.len(), 2);
        let owned = all.iter().find(|p| p.project_id == "owned-b").unwrap();
        assert_eq!(owned.active_owner_count, 1);
        assert!(!owned.claimed_as_legacy);
    }

    #[test]
    fn membership_history_excludes_project_from_legacy_inventory() {
        let mut store = MemoryStore::in_memory().unwrap();
        store
            .register_project("old-but-owned", "Historial de membresía", "now")
            .unwrap();
        store
            .register_principal("current-owner", "local_os_user", "now")
            .unwrap();
        store
            .register_principal("former-editor", "local_os_user", "now")
            .unwrap();
        store
            .claim_legacy_project("old-but-owned", "current-owner", "now")
            .unwrap();
        store
            .connection
            .execute(
                "INSERT INTO project_memberships(project_id,principal_id,role,created_at)
             VALUES('old-but-owned','former-editor','editor','now')",
                [],
            )
            .unwrap();
        store
            .revoke_membership("old-but-owned", "former-editor", "later")
            .unwrap();
        assert!(store.list_unclaimed_legacy_projects(20).unwrap().is_empty());
    }

    #[test]
    fn membership_inventory_returns_only_identity_metadata() {
        let mut store = MemoryStore::in_memory().unwrap();
        store
            .register_project("p-members", "Proyecto", "now")
            .unwrap();
        store
            .register_principal("owner-id", "local_os_user", "now")
            .unwrap();
        store
            .claim_legacy_project("p-members", "owner-id", "now")
            .unwrap();
        store
            .register_principal("editor-id", "local_os_user", "now")
            .unwrap();
        store
            .connection
            .execute(
                "INSERT INTO project_memberships(project_id,principal_id,role,created_at)
             VALUES('p-members','editor-id','editor','later')",
                [],
            )
            .unwrap();
        let rows = store.list_project_memberships("p-members").unwrap();
        assert_eq!(rows.len(), 2);
        assert_eq!(rows[0].role, "owner");
        assert_eq!(rows[0].membership_status, "active");
        assert_eq!(rows[1].role, "editor");
        assert_eq!(rows[1].principal_status, "active");
        let serialized = format!("{:?}", rows);
        assert!(!serialized.contains("private-memory-content"));
    }

    #[test]
    fn membership_changes_require_active_owner_and_write_audit() {
        let mut store = MemoryStore::in_memory().unwrap();
        store
            .create_project_for_principal("p1", "Proyecto", "owner", "now")
            .unwrap();
        store
            .register_principal("editor", "local_os_user", "now")
            .unwrap();
        store
            .register_principal("outsider", "local_os_user", "now")
            .unwrap();
        assert!(matches!(
            store.grant_editor_by_owner("p1", "outsider", "editor", "later"),
            Err(StoreError::MembershipDenied)
        ));
        assert!(store
            .grant_editor_by_owner("p1", "owner", "editor", "later")
            .unwrap());
        assert!(!store
            .grant_editor_by_owner("p1", "owner", "editor", "again")
            .unwrap());
        assert!(store
            .authorize_project_operation("editor", "p1", "save")
            .unwrap());
        assert!(matches!(
            store.revoke_membership_by_owner("p1", "outsider", "editor", "later"),
            Err(StoreError::MembershipDenied)
        ));
        assert!(store
            .revoke_membership_by_owner("p1", "owner", "editor", "later")
            .unwrap());
        assert!(!store
            .authorize_project_operation("editor", "p1", "save")
            .unwrap());
        let grants: i64 = store
            .connection
            .query_row(
                "SELECT count(*) FROM identity_audit_events
             WHERE event_type='membership_granted' AND principal_id='editor'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        let revokes: i64 = store
            .connection
            .query_row(
                "SELECT count(*) FROM identity_audit_events
             WHERE event_type='membership_revoked' AND principal_id='editor'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(grants, 1);
        assert_eq!(revokes, 1);
    }

    #[test]
    fn membership_changes_reject_api_token_targets_and_protect_last_owner() {
        let mut store = MemoryStore::in_memory().unwrap();
        store
            .create_project_for_principal("p1", "Proyecto", "owner", "now")
            .unwrap();
        store
            .register_principal("api-target", "api_token_fingerprint", "now")
            .unwrap();
        assert!(matches!(
            store.grant_editor_by_owner("p1", "owner", "api-target", "later"),
            Err(StoreError::InvalidPrincipal)
        ));
        assert!(matches!(
            store.revoke_membership_by_owner("p1", "owner", "owner", "later"),
            Err(StoreError::LastActiveOwner)
        ));
        assert!(store
            .authorize_project_operation("owner", "p1", "export")
            .unwrap());
    }

    #[test]
    fn newly_created_project_cannot_be_reclassified_as_legacy() {
        let mut store = MemoryStore::in_memory().unwrap();
        store
            .create_project_for_principal("new-project", "Nuevo", "local-user", "now")
            .unwrap();
        assert!(matches!(
            store.claim_legacy_project("new-project", "local-user", "later"),
            Err(StoreError::ProjectAlreadyClaimed)
        ));
        assert!(store
            .authorize_project_operation("local-user", "new-project", "save")
            .unwrap());
    }

    #[test]
    fn project_creation_atomically_grants_owner_and_audits() {
        let mut store = MemoryStore::in_memory().unwrap();
        store
            .create_project_for_principal("new-project", "Nuevo proyecto", "local-user-a", "now")
            .unwrap();
        assert!(store
            .authorize_project_operation("local-user-a", "new-project", "save")
            .unwrap());
        let event_count: i64 = store
            .connection
            .query_row(
                "SELECT count(*) FROM project_identity_events
             WHERE event_type='project_created' AND project_id='new-project'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(event_count, 1);
        assert!(matches!(
            store.create_project_for_principal("new-project", "Duplicado", "local-user-a", "later"),
            Err(StoreError::Sql(_))
        ));
        let project_count: i64 = store
            .connection
            .query_row(
                "SELECT count(*) FROM projects WHERE project_id='new-project'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(project_count, 1);
    }

    #[test]
    fn new_project_creation_rejects_disabled_principal_without_partial_project() {
        let mut store = MemoryStore::in_memory().unwrap();
        store
            .register_principal("local-user-a", "local_os_user", "now")
            .unwrap();
        store
            .connection
            .execute(
                "UPDATE principals SET status='disabled',disabled_at='later'
             WHERE principal_id='local-user-a'",
                [],
            )
            .unwrap();
        assert!(matches!(
            store.create_project_for_principal(
                "blocked-project",
                "Bloqueado",
                "local-user-a",
                "later"
            ),
            Err(StoreError::InvalidPrincipal)
        ));
        let project_count: i64 = store
            .connection
            .query_row(
                "SELECT count(*) FROM projects WHERE project_id='blocked-project'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(project_count, 0);
    }

    #[test]
    fn legacy_claim_is_atomic_unique_and_grants_owner_access() {
        let mut store = MemoryStore::in_memory().unwrap();
        store
            .register_project("legacy", "Proyecto heredado", "now")
            .unwrap();
        store
            .register_principal("principal-a", "local_os_user", "now")
            .unwrap();
        store
            .claim_legacy_project("legacy", "principal-a", "confirmed")
            .unwrap();
        assert!(store
            .authorize_project_operation("principal-a", "legacy", "export")
            .unwrap());
        assert!(matches!(
            store.claim_legacy_project("legacy", "principal-a", "again"),
            Err(StoreError::ProjectAlreadyClaimed)
        ));
        let claims: i64 = store
            .connection
            .query_row(
                "SELECT count(*) FROM legacy_project_claims WHERE project_id='legacy'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        let owners: i64 = store
            .connection
            .query_row(
                "SELECT count(*) FROM project_memberships
             WHERE project_id='legacy' AND role='owner' AND status='active'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(claims, 1);
        assert_eq!(owners, 1);
    }

    #[test]
    fn legacy_project_claim_rejects_api_token_principal() {
        let mut store = MemoryStore::in_memory().unwrap();
        store
            .register_project("legacy", "Proyecto heredado", "now")
            .unwrap();
        store
            .register_principal("api-principal", "api_token_fingerprint", "now")
            .unwrap();
        assert!(matches!(
            store.claim_legacy_project("legacy", "api-principal", "confirmed"),
            Err(StoreError::InvalidPrincipal)
        ));
        let claims: i64 = store
            .connection
            .query_row(
                "SELECT count(*) FROM legacy_project_claims WHERE project_id='legacy'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(claims, 0);
    }

    #[test]
    fn membership_role_limits_editor_and_revocation_takes_effect_immediately() {
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store
            .register_principal("owner", "local_os_user", "now")
            .unwrap();
        store
            .register_principal("editor", "local_os_user", "now")
            .unwrap();
        store.claim_legacy_project("p1", "owner", "now").unwrap();
        store
            .connection
            .execute(
                "INSERT INTO project_memberships(project_id,principal_id,role,created_at)
             VALUES('p1','editor','editor','now')",
                [],
            )
            .unwrap();

        assert!(store
            .authorize_project_operation("editor", "p1", "search")
            .unwrap());
        assert!(!store
            .authorize_project_operation("editor", "p1", "export")
            .unwrap());
        assert!(store.revoke_membership("p1", "editor", "later").unwrap());
        assert!(!store
            .authorize_project_operation("editor", "p1", "search")
            .unwrap());
        assert!(!store.revoke_membership("p1", "editor", "later").unwrap());
    }

    #[test]
    fn last_active_owner_cannot_be_revoked() {
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store
            .register_principal("owner", "local_os_user", "now")
            .unwrap();
        store.claim_legacy_project("p1", "owner", "now").unwrap();
        assert!(matches!(
            store.revoke_membership("p1", "owner", "later"),
            Err(StoreError::LastActiveOwner)
        ));
        assert!(store
            .authorize_project_operation("owner", "p1", "search")
            .unwrap());
    }

    #[test]
    fn ownership_transfer_promotes_new_owner_and_preserves_audit() {
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store
            .register_principal("owner-a", "local_os_user", "now")
            .unwrap();
        store
            .register_principal("owner-b", "local_os_user", "now")
            .unwrap();
        store.claim_legacy_project("p1", "owner-a", "now").unwrap();
        store
            .transfer_project_ownership("p1", "owner-a", "owner-b", "later")
            .unwrap();
        assert!(!store
            .authorize_project_operation("owner-a", "p1", "export")
            .unwrap());
        assert!(store
            .authorize_project_operation("owner-a", "p1", "save")
            .unwrap());
        assert!(store
            .authorize_project_operation("owner-b", "p1", "export")
            .unwrap());
        let count: i64 = store
            .connection
            .query_row(
                "SELECT count(*) FROM ownership_transfers
             WHERE project_id='p1' AND previous_owner_id='owner-a' AND new_owner_id='owner-b'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(count, 1);
        assert!(matches!(
            store.transfer_project_ownership("p1", "owner-a", "owner-b", "again"),
            Err(StoreError::MembershipDenied)
        ));
    }

    #[test]
    fn disabling_last_active_owner_is_rejected() {
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store
            .register_principal("owner-a", "local_os_user", "now")
            .unwrap();
        store.claim_legacy_project("p1", "owner-a", "now").unwrap();
        assert!(matches!(
            store.disable_principal("owner-a", "later"),
            Err(StoreError::LastActiveOwner)
        ));
        assert!(store
            .authorize_project_operation("owner-a", "p1", "search")
            .unwrap());
    }

    #[test]
    fn principal_can_be_disabled_when_every_owned_project_has_another_owner() {
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store
            .register_principal("owner-a", "local_os_user", "now")
            .unwrap();
        store
            .register_principal("owner-b", "local_os_user", "now")
            .unwrap();
        store.claim_legacy_project("p1", "owner-a", "now").unwrap();
        store
            .connection
            .execute(
                "INSERT INTO project_memberships(project_id,principal_id,role,created_at)
             VALUES('p1','owner-b','owner','now')",
                [],
            )
            .unwrap();
        assert!(store.disable_principal("owner-a", "later").unwrap());
        assert!(!store
            .authorize_project_operation("owner-a", "p1", "search")
            .unwrap());
        assert!(store
            .authorize_project_operation("owner-b", "p1", "search")
            .unwrap());
        let audit_count: i64 = store
            .connection
            .query_row(
                "SELECT count(*) FROM identity_audit_events
             WHERE event_type='principal_disabled' AND principal_id='owner-a'",
                [],
                |row| row.get(0),
            )
            .unwrap();
        assert_eq!(audit_count, 1);
    }

    #[test]
    fn disabled_principal_is_denied_even_with_active_membership() {
        let mut store = MemoryStore::in_memory().unwrap();
        store.register_project("p1", "Proyecto Uno", "now").unwrap();
        store
            .register_principal("principal-a", "local_os_user", "now")
            .unwrap();
        store
            .claim_legacy_project("p1", "principal-a", "now")
            .unwrap();
        store
            .connection
            .execute(
                "UPDATE principals SET status='disabled',disabled_at='later'
             WHERE principal_id='principal-a'",
                [],
            )
            .unwrap();
        assert!(!store
            .authorize_project_operation("principal-a", "p1", "search")
            .unwrap());
    }
}
