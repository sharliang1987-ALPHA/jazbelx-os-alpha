//! Persistent Project Manager repository backed by ALPHA Native Storage.
//! This adapter is intended for trusted Runtime code, never direct component access.

use crate::{
    Project, ProjectError, ProjectRepository, ProjectState, COMPONENT_ID,
    MAX_PROJECTS,
};
use alpha_storage_contract::{
    JournalStorageBackend, Mutation, StorageBackend, StorageError,
    StorageNamespace, StorageTransaction, MigrationContext, MigrationEngine, MigrationError, SchemaMigration,
};
use std::path::Path;

const NEXT_ID_KEY: &[u8] = b"meta/next_id";
const PROJECT_PREFIX: &[u8] = b"project/";
struct ProjectManagerSchemaV1;

impl SchemaMigration for ProjectManagerSchemaV1 {
    fn from_version(&self) -> u32 { 0 }
    fn to_version(&self) -> u32 { 1 }

    fn apply(&self, context: &mut dyn MigrationContext) -> Result<(), StorageError> {
        let rows = context.scan(PROJECT_PREFIX, MAX_PROJECTS)?;
        let mut maximum_id = 0u64;
        for (key, bytes) in rows {
            let project = decode_project(&bytes).map_err(|_| StorageError::CorruptData)?;
            if key != project_key(project.id) { return Err(StorageError::CorruptData); }
            maximum_id = maximum_id.max(project.id);
        }
        match context.get(NEXT_ID_KEY)? {
            Some(bytes) => {
                let next_id = decode_u64(&bytes).map_err(|_| StorageError::CorruptData)?;
                if next_id <= maximum_id { return Err(StorageError::CorruptData); }
            }
            None if maximum_id == 0 => {}
            None => return Err(StorageError::CorruptData),
        }
        Ok(())
    }
}

fn map_migration_error(error: MigrationError) -> ProjectError {
    match error {
        MigrationError::Storage(storage) => map_storage_error(storage),
        MigrationError::InvalidSchemaVersion => ProjectError::CorruptStorage,
        MigrationError::InvalidPlan | MigrationError::UnsupportedDowngrade { .. } => ProjectError::CorruptStorage,
    }
}


pub struct JournalProjectRepository {
    backend: JournalStorageBackend,
    namespace: StorageNamespace,
}

impl JournalProjectRepository {
    pub fn open(root: impl AsRef<Path>) -> Result<Self, ProjectError> {
        let mut backend = JournalStorageBackend::open(root).map_err(map_storage_error)?;
        let namespace = StorageNamespace::new(COMPONENT_ID).map_err(map_storage_error)?;
        let schema_v1 = ProjectManagerSchemaV1;
        MigrationEngine::migrate(&mut backend, namespace.clone(), 1, &[&schema_v1])
            .map_err(map_migration_error)?;
        Ok(Self { backend, namespace })
    }

    pub fn into_backend(self) -> JournalStorageBackend { self.backend }

    fn read_project_at(&self, generation: u64, id: u64) -> Result<Option<Project>, ProjectError> {
        let key = project_key(id);
        let value = self.backend.read_at(&self.namespace, generation, &key).map_err(map_storage_error)?;
        value.map(|stored| {
            let project = decode_project(&stored.bytes)?;
            if project.id != id { return Err(ProjectError::CorruptStorage); }
            Ok(project)
        }).transpose()
    }

    fn read_next_id(transaction: &StorageTransaction<'_, JournalStorageBackend>) -> Result<u64, ProjectError> {
        let bytes = transaction.get(NEXT_ID_KEY).map_err(map_storage_error)?
            .ok_or(ProjectError::StorageUnavailable)?;
        decode_u64(&bytes)
    }
}

impl ProjectRepository for JournalProjectRepository {
    fn initialize_next_id(&mut self, initial_id: u64) -> Result<u64, ProjectError> {
        if initial_id == 0 { return Err(ProjectError::InvalidId); }
        let mut tx = StorageTransaction::begin(&mut self.backend, self.namespace.clone()).map_err(map_storage_error)?;
        let rows = tx.scan(PROJECT_PREFIX, MAX_PROJECTS).map_err(map_storage_error)?;
        let mut maximum_id = 0u64;
        for (key, bytes) in &rows {
            let project = decode_project(bytes)?;
            if *key != project_key(project.id) { return Err(ProjectError::CorruptStorage); }
            maximum_id = maximum_id.max(project.id);
        }
        if rows.len() > MAX_PROJECTS { return Err(ProjectError::CorruptStorage); }
        match tx.get(NEXT_ID_KEY).map_err(map_storage_error)? {
            Some(bytes) => {
                let next_id = decode_u64(&bytes)?;
                if next_id <= maximum_id { return Err(ProjectError::CorruptStorage); }
                Ok(next_id)
            }
            None if maximum_id == 0 => {
                tx.put(NEXT_ID_KEY.to_vec(), initial_id.to_le_bytes().to_vec()).map_err(map_storage_error)?;
                tx.commit().map_err(map_storage_error)?;
                Ok(initial_id)
            }
            None => Err(ProjectError::CorruptStorage),
        }
    }

    fn insert(&mut self, project: Project) -> Result<(), ProjectError> {
        let mut tx = StorageTransaction::begin(&mut self.backend, self.namespace.clone()).map_err(map_storage_error)?;
        let next_id = Self::read_next_id(&tx)?;
        if project.id != next_id { return Err(ProjectError::StorageConflict); }
        if tx.get(&project_key(project.id)).map_err(map_storage_error)?.is_some() {
            return Err(ProjectError::InvalidId);
        }
        if tx.scan(PROJECT_PREFIX, MAX_PROJECTS).map_err(map_storage_error)?.len() >= MAX_PROJECTS {
            return Err(ProjectError::ProjectLimitReached);
        }
        let next = project.id.checked_add(1).ok_or(ProjectError::RevisionExhausted)?;
        tx.put(project_key(project.id), encode_project(&project)?).map_err(map_storage_error)?;
        tx.put(NEXT_ID_KEY.to_vec(), next.to_le_bytes().to_vec()).map_err(map_storage_error)?;
        tx.commit().map_err(map_storage_error)?;
        Ok(())
    }

    fn get(&self, id: u64) -> Result<Option<Project>, ProjectError> {
        if id == 0 { return Err(ProjectError::InvalidId); }
        let generation = self.backend.current_generation(&self.namespace).map_err(map_storage_error)?;
        self.read_project_at(generation, id)
    }

    fn list(&self) -> Result<Vec<Project>, ProjectError> {
        let generation = self.backend.current_generation(&self.namespace).map_err(map_storage_error)?;
        let rows = self.backend.scan_at(&self.namespace, generation, PROJECT_PREFIX, MAX_PROJECTS)
            .map_err(map_storage_error)?;
        rows.into_iter().map(|(key, value)| {
            let project = decode_project(&value.bytes)?;
            if key != project_key(project.id) { return Err(ProjectError::CorruptStorage); }
            Ok(project)
        }).collect()
    }

    fn replace(&mut self, project: Project, expected_revision: u64) -> Result<(), ProjectError> {
        let mut tx = StorageTransaction::begin(&mut self.backend, self.namespace.clone()).map_err(map_storage_error)?;
        let key = project_key(project.id);
        let current = tx.get(&key).map_err(map_storage_error)?.ok_or(ProjectError::NotFound)?;
        let current = decode_project(&current)?;
        if current.revision != expected_revision {
            return Err(ProjectError::RevisionConflict { expected: expected_revision, actual: current.revision });
        }
        tx.put(key, encode_project(&project)?).map_err(map_storage_error)?;
        tx.commit().map_err(map_storage_error)?;
        Ok(())
    }

    fn remove(&mut self, id: u64, expected_revision: u64) -> Result<(), ProjectError> {
        let mut tx = StorageTransaction::begin(&mut self.backend, self.namespace.clone()).map_err(map_storage_error)?;
        let key = project_key(id);
        let current = tx.get(&key).map_err(map_storage_error)?.ok_or(ProjectError::NotFound)?;
        let current = decode_project(&current)?;
        if current.revision != expected_revision {
            return Err(ProjectError::RevisionConflict { expected: expected_revision, actual: current.revision });
        }
        tx.delete(key).map_err(map_storage_error)?;
        tx.commit().map_err(map_storage_error)?;
        Ok(())
    }
}

fn project_key(id: u64) -> Vec<u8> {
    format!("project/{:020}", id).into_bytes()
}

fn encode_project(project: &Project) -> Result<Vec<u8>, ProjectError> {
    if project.id == 0 || project.revision == 0 { return Err(ProjectError::InvalidId); }
    if project.name.trim().is_empty() || project.name.trim() != project.name || project.name.contains('\0')
        || project.name.len() > crate::MAX_PROJECT_NAME_BYTES { return Err(ProjectError::InvalidName); }
    if project.description.len() > crate::MAX_PROJECT_DESCRIPTION_BYTES { return Err(ProjectError::DescriptionTooLong); }
    let name = project.name.as_bytes();
    let description = project.description.as_bytes();
    let name_len = u16::try_from(name.len()).map_err(|_| ProjectError::InvalidName)?;
    let description_len = u32::try_from(description.len()).map_err(|_| ProjectError::DescriptionTooLong)?;
    let state = match project.state {
        ProjectState::Draft => 0,
        ProjectState::Active => 1,
        ProjectState::Paused => 2,
        ProjectState::Archived => 3,
    };
    let mut bytes = Vec::with_capacity(23 + name.len() + description.len());
    bytes.extend_from_slice(&project.id.to_le_bytes());
    bytes.extend_from_slice(&project.revision.to_le_bytes());
    bytes.push(state);
    bytes.extend_from_slice(&name_len.to_le_bytes());
    bytes.extend_from_slice(&description_len.to_le_bytes());
    bytes.extend_from_slice(name);
    bytes.extend_from_slice(description);
    Ok(bytes)
}

fn decode_project(bytes: &[u8]) -> Result<Project, ProjectError> {
    if bytes.len() < 23 { return Err(ProjectError::CorruptStorage); }
    let id = u64::from_le_bytes(bytes[0..8].try_into().map_err(|_| ProjectError::CorruptStorage)?);
    let revision = u64::from_le_bytes(bytes[8..16].try_into().map_err(|_| ProjectError::CorruptStorage)?);
    let state = match bytes[16] {
        0 => ProjectState::Draft,
        1 => ProjectState::Active,
        2 => ProjectState::Paused,
        3 => ProjectState::Archived,
        _ => return Err(ProjectError::CorruptStorage),
    };
    let name_len = u16::from_le_bytes(bytes[17..19].try_into().map_err(|_| ProjectError::CorruptStorage)?) as usize;
    let description_len = u32::from_le_bytes(bytes[19..23].try_into().map_err(|_| ProjectError::CorruptStorage)?) as usize;
    let expected = 23usize.checked_add(name_len).and_then(|v| v.checked_add(description_len))
        .ok_or(ProjectError::CorruptStorage)?;
    if id == 0 || revision == 0 || name_len == 0 || name_len > crate::MAX_PROJECT_NAME_BYTES
        || description_len > crate::MAX_PROJECT_DESCRIPTION_BYTES || expected != bytes.len()
    {
        return Err(ProjectError::CorruptStorage);
    }
    let name = std::str::from_utf8(&bytes[23..23 + name_len]).map_err(|_| ProjectError::CorruptStorage)?;
    let description = std::str::from_utf8(&bytes[23 + name_len..]).map_err(|_| ProjectError::CorruptStorage)?;
    if name.trim() != name || name.trim().is_empty() || name.contains('\0') {
        return Err(ProjectError::CorruptStorage);
    }
    Ok(Project { id, name: name.to_owned(), description: description.to_owned(), state, revision })
}

fn decode_u64(bytes: &[u8]) -> Result<u64, ProjectError> {
    if bytes.len() != 8 { return Err(ProjectError::CorruptStorage); }
    let value = u64::from_le_bytes(bytes.try_into().map_err(|_| ProjectError::CorruptStorage)?);
    if value == 0 { return Err(ProjectError::CorruptStorage); }
    Ok(value)
}

fn map_storage_error(error: StorageError) -> ProjectError {
    match error {
        StorageError::Conflict { .. } => ProjectError::StorageConflict,
        StorageError::CorruptData => ProjectError::CorruptStorage,
        _ => ProjectError::StorageUnavailable,
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::fs;

    fn root(label: &str) -> std::path::PathBuf {
        let nonce = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos();
        std::env::temp_dir().join(format!("alpha-project-repository-{}-{}-{}", label, std::process::id(), nonce))
    }

    #[test]
    fn repository_open_applies_and_records_schema_v1() {
        let path = root("schema");
        let mut repository = JournalProjectRepository::open(&path).unwrap();
        assert_eq!(MigrationEngine::current_version(&mut repository.backend, repository.namespace.clone()).unwrap(), 1);
        drop(repository);
        let _ = fs::remove_dir_all(path);
    }

    #[test]
    fn project_records_and_id_allocator_survive_reopen() {
        let path = root("persist");
        {
            let repository = JournalProjectRepository::open(&path).unwrap();
            let mut manager = crate::ProjectManager::new(repository, 1).unwrap();
            let first = manager.create("ALPHA", "first record").unwrap();
            let second = manager.create("Runtime", "second record").unwrap();
            assert_eq!((first.id, second.id), (1, 2));
            drop(manager);
        }
        {
            let repository = JournalProjectRepository::open(&path).unwrap();
            let mut manager = crate::ProjectManager::new(repository, 1).unwrap();
            assert_eq!(manager.create("After restart", "").unwrap().id, 3);
            assert_eq!(manager.list().unwrap().len(), 3);
            drop(manager);
        }
        let _ = fs::remove_dir_all(path);
    }

    #[test]
    fn project_update_and_delete_are_revision_guarded() {
        let path = root("revision");
        let repository = JournalProjectRepository::open(&path).unwrap();
        let mut manager = crate::ProjectManager::new(repository, 1).unwrap();
        let project = manager.create("Record", "").unwrap();
        let updated = manager.update(project.id, 1, "Updated", "").unwrap();
        assert_eq!(updated.revision, 2);
        assert!(manager.delete(project.id, 1).is_err());
        manager.delete(project.id, 2).unwrap();
        drop(manager);
        let _ = fs::remove_dir_all(path);
    }
}
