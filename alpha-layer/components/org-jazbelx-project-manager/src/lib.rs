//! ALPHA Project Manager native component, v0.1.0.
//!
//! This first implementation is an in-memory domain component. It performs no
//! filesystem, network, process, database, or host operations. Persistence is
//! deliberately abstracted behind ProjectRepository and is not implemented.

use std::collections::BTreeMap;

pub const COMPONENT_ID: &str = "org.jazbelx.project-manager";
pub const COMPONENT_VERSION: &str = "0.1.0";
pub const MAX_PROJECT_NAME_BYTES: usize = 160;
pub const MAX_PROJECT_DESCRIPTION_BYTES: usize = 4096;
pub const MAX_PROJECTS: usize = 10_000;

pub mod storage;
pub use storage::JournalProjectRepository;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ProjectState {
    Draft,
    Active,
    Paused,
    Archived,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Project {
    pub id: u64,
    pub name: String,
    pub description: String,
    pub state: ProjectState,
    pub revision: u64,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ProjectError {
    InvalidId,
    InvalidName,
    DescriptionTooLong,
    ProjectLimitReached,
    NotFound,
    RevisionConflict { expected: u64, actual: u64 },
    RevisionExhausted,
    StorageUnavailable,
    StorageConflict,
    CorruptStorage,
}

pub trait ProjectRepository {
    /// Initialize or recover the durable ID allocator. In-memory repositories use the supplied seed.
    fn initialize_next_id(&mut self, initial_id: u64) -> Result<u64, ProjectError> { Ok(initial_id) }
    fn insert(&mut self, project: Project) -> Result<(), ProjectError>;
    fn get(&self, id: u64) -> Result<Option<Project>, ProjectError>;
    fn list(&self) -> Result<Vec<Project>, ProjectError>;
    fn replace(&mut self, project: Project, expected_revision: u64) -> Result<(), ProjectError>;
    fn remove(&mut self, id: u64, expected_revision: u64) -> Result<(), ProjectError>;
}

#[derive(Default)]
pub struct MemoryProjectRepository {
    records: BTreeMap<u64, Project>,
}

impl ProjectRepository for MemoryProjectRepository {
    fn insert(&mut self, project: Project) -> Result<(), ProjectError> {
        if self.records.len() >= MAX_PROJECTS {
            return Err(ProjectError::ProjectLimitReached);
        }
        if self.records.contains_key(&project.id) {
            return Err(ProjectError::InvalidId);
        }
        self.records.insert(project.id, project);
        Ok(())
    }

    fn get(&self, id: u64) -> Result<Option<Project>, ProjectError> {
        Ok(self.records.get(&id).cloned())
    }

    fn list(&self) -> Result<Vec<Project>, ProjectError> {
        Ok(self.records.values().cloned().collect())
    }

    fn replace(&mut self, project: Project, expected_revision: u64) -> Result<(), ProjectError> {
        let current = self.records.get(&project.id).ok_or(ProjectError::NotFound)?;
        if current.revision != expected_revision {
            return Err(ProjectError::RevisionConflict {
                expected: expected_revision,
                actual: current.revision,
            });
        }
        self.records.insert(project.id, project);
        Ok(())
    }

    fn remove(&mut self, id: u64, expected_revision: u64) -> Result<(), ProjectError> {
        let current = self.records.get(&id).ok_or(ProjectError::NotFound)?;
        if current.revision != expected_revision {
            return Err(ProjectError::RevisionConflict {
                expected: expected_revision,
                actual: current.revision,
            });
        }
        self.records.remove(&id);
        Ok(())
    }
}

pub struct ProjectManager<R: ProjectRepository> {
    repository: R,
    next_id: u64,
}

impl<R: ProjectRepository> ProjectManager<R> {
    pub fn new(mut repository: R, first_id: u64) -> Result<Self, ProjectError> {
        if first_id == 0 {
            return Err(ProjectError::InvalidId);
        }
        let next_id = repository.initialize_next_id(first_id)?;
        if next_id == 0 { return Err(ProjectError::InvalidId); }
        Ok(Self { repository, next_id })
    }

    pub fn create(&mut self, name: &str, description: &str) -> Result<Project, ProjectError> {
        validate_name(name)?;
        if description.len() > MAX_PROJECT_DESCRIPTION_BYTES {
            return Err(ProjectError::DescriptionTooLong);
        }
        if self.next_id == 0 {
            return Err(ProjectError::RevisionExhausted);
        }
        let id = self.next_id;
        let next = id.checked_add(1).ok_or(ProjectError::RevisionExhausted)?;
        let project = Project {
            id,
            name: name.trim().to_owned(),
            description: description.to_owned(),
            state: ProjectState::Draft,
            revision: 1,
        };
        self.repository.insert(project.clone())?;
        self.next_id = next;
        Ok(project)
    }

    pub fn get(&self, id: u64) -> Result<Option<Project>, ProjectError> {
        if id == 0 {
            return Err(ProjectError::InvalidId);
        }
        self.repository.get(id)
    }

    pub fn list(&self) -> Result<Vec<Project>, ProjectError> {
        self.repository.list()
    }

    pub fn update(
        &mut self,
        id: u64,
        expected_revision: u64,
        name: &str,
        description: &str,
    ) -> Result<Project, ProjectError> {
        validate_name(name)?;
        if description.len() > MAX_PROJECT_DESCRIPTION_BYTES {
            return Err(ProjectError::DescriptionTooLong);
        }
        let mut project = self.repository.get(id)?.ok_or(ProjectError::NotFound)?;
        if project.revision != expected_revision {
            return Err(ProjectError::RevisionConflict {
                expected: expected_revision,
                actual: project.revision,
            });
        }
        project.revision = project.revision.checked_add(1).ok_or(ProjectError::RevisionExhausted)?;
        project.name = name.trim().to_owned();
        project.description = description.to_owned();
        self.repository.replace(project.clone(), expected_revision)?;
        Ok(project)
    }

    pub fn set_state(
        &mut self,
        id: u64,
        expected_revision: u64,
        state: ProjectState,
    ) -> Result<Project, ProjectError> {
        let mut project = self.repository.get(id)?.ok_or(ProjectError::NotFound)?;
        if project.revision != expected_revision {
            return Err(ProjectError::RevisionConflict {
                expected: expected_revision,
                actual: project.revision,
            });
        }
        project.revision = project.revision.checked_add(1).ok_or(ProjectError::RevisionExhausted)?;
        project.state = state;
        self.repository.replace(project.clone(), expected_revision)?;
        Ok(project)
    }

    pub fn delete(&mut self, id: u64, expected_revision: u64) -> Result<(), ProjectError> {
        self.repository.remove(id, expected_revision)
    }

    pub fn into_repository(self) -> R {
        self.repository
    }
}

fn validate_name(name: &str) -> Result<(), ProjectError> {
    let trimmed = name.trim();
    if trimmed.is_empty() || trimmed.len() > MAX_PROJECT_NAME_BYTES || trimmed.contains('\0') {
        return Err(ProjectError::InvalidName);
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn manager() -> ProjectManager<MemoryProjectRepository> {
        ProjectManager::new(MemoryProjectRepository::default(), 1).unwrap()
    }

    #[test]
    fn creates_and_reads_project() {
        let mut manager = manager();
        let created = manager.create("ALPHA OS", "Native project record").unwrap();
        assert_eq!(created.id, 1);
        assert_eq!(created.revision, 1);
        assert_eq!(manager.get(created.id).unwrap(), Some(created));
    }

    #[test]
    fn lists_projects_in_stable_id_order() {
        let mut manager = manager();
        manager.create("One", "").unwrap();
        manager.create("Two", "").unwrap();
        let ids: Vec<u64> = manager.list().unwrap().into_iter().map(|p| p.id).collect();
        assert_eq!(ids, vec![1, 2]);
    }

    #[test]
    fn updates_with_optimistic_revision() {
        let mut manager = manager();
        let created = manager.create("Before", "").unwrap();
        let updated = manager.update(created.id, 1, "After", "Changed").unwrap();
        assert_eq!(updated.revision, 2);
        assert_eq!(updated.name, "After");
    }

    #[test]
    fn rejects_stale_update() {
        let mut manager = manager();
        let created = manager.create("Before", "").unwrap();
        let error = manager.update(created.id, 9, "After", "").unwrap_err();
        assert_eq!(error, ProjectError::RevisionConflict { expected: 9, actual: 1 });
    }

    #[test]
    fn changes_project_state() {
        let mut manager = manager();
        let created = manager.create("Project", "").unwrap();
        let updated = manager.set_state(created.id, 1, ProjectState::Active).unwrap();
        assert_eq!(updated.state, ProjectState::Active);
        assert_eq!(updated.revision, 2);
    }

    #[test]
    fn deletes_only_at_expected_revision() {
        let mut manager = manager();
        let created = manager.create("Project", "").unwrap();
        assert_eq!(manager.delete(created.id, 2), Err(ProjectError::RevisionConflict { expected: 2, actual: 1 }));
        manager.delete(created.id, 1).unwrap();
        assert_eq!(manager.get(created.id).unwrap(), None);
    }

    #[test]
    fn rejects_empty_and_oversized_names() {
        let mut manager = manager();
        assert_eq!(manager.create("   ", ""), Err(ProjectError::InvalidName));
        assert_eq!(manager.create(&"x".repeat(MAX_PROJECT_NAME_BYTES + 1), ""), Err(ProjectError::InvalidName));
    }

    #[test]
    fn rejects_oversized_descriptions() {
        let mut manager = manager();
        assert_eq!(manager.create("Valid", &"x".repeat(MAX_PROJECT_DESCRIPTION_BYTES + 1)), Err(ProjectError::DescriptionTooLong));
    }

    #[test]
    fn enforces_project_limit() {
        let mut repository = MemoryProjectRepository::default();
        for id in 1..=MAX_PROJECTS {
            repository.insert(Project {
                id: id as u64,
                name: format!("Project {id}"),
                description: String::new(),
                state: ProjectState::Draft,
                revision: 1,
            }).unwrap();
        }
        assert_eq!(repository.insert(Project {
            id: (MAX_PROJECTS + 1) as u64,
            name: "Overflow".to_owned(),
            description: String::new(),
            state: ProjectState::Draft,
            revision: 1,
        }), Err(ProjectError::ProjectLimitReached));
    }
}
