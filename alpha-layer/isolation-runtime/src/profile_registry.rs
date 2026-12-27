//! In-memory, fail-closed registry for versioned component isolation profiles.
//!
//! This registry is a deterministic policy lookup layer only. It does not persist
//! profiles, verify artifact signatures, grant capabilities, probe the kernel,
//! install filters, or authorize process execution.
use crate::profile::{
    CompiledIsolationProfile, ComponentClass, IsolationProfile, ProfileError,
};
use std::fmt;

pub const MAX_REGISTERED_PROFILES: usize = 1024;
pub const MAX_COMPONENT_BINDINGS: usize = 4096;
pub const MAX_COMPONENT_ID_BYTES: usize = 64;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ComponentProfileBinding {
    pub component_id: String,
    pub profile_id: String,
    pub profile_version: u16,
    pub component_class: ComponentClass,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum RegistryError {
    InvalidComponentId,
    InvalidProfile(ProfileError),
    ProfileCapacityExceeded,
    BindingCapacityExceeded,
    DuplicateProfileVersion,
    ProfileNotFound,
    DuplicateComponentBinding,
    ComponentAlreadyBound,
    BindingNotFound,
    ComponentClassMismatch,
    BindingProfileMismatch,
}

impl fmt::Display for RegistryError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{:?}", self)
    }
}
impl std::error::Error for RegistryError {}

#[derive(Clone, Debug, Default)]
pub struct ProfileRegistry {
    profiles: Vec<IsolationProfile>,
    bindings: Vec<ComponentProfileBinding>,
}

fn valid_component_id(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= MAX_COMPONENT_ID_BYTES
        && value.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
        && value.as_bytes()[0].is_ascii_lowercase()
}

impl ProfileRegistry {
    pub fn new() -> Self {
        Self::default()
    }

    /// Register an immutable profile version. Replacing an existing version is
    /// deliberately unsupported; publish a new version instead.
    pub fn register_profile(&mut self, profile: IsolationProfile) -> Result<(), RegistryError> {
        profile.compile().map_err(RegistryError::InvalidProfile)?;
        if self.profiles.len() >= MAX_REGISTERED_PROFILES {
            return Err(RegistryError::ProfileCapacityExceeded);
        }
        if self.profiles.iter().any(|existing| {
            existing.profile_id == profile.profile_id && existing.version == profile.version
        }) {
            return Err(RegistryError::DuplicateProfileVersion);
        }
        self.profiles.push(profile);
        Ok(())
    }

    pub fn bind_component(
        &mut self,
        component_id: &str,
        profile_id: &str,
        profile_version: u16,
        component_class: ComponentClass,
    ) -> Result<(), RegistryError> {
        if !valid_component_id(component_id) {
            return Err(RegistryError::InvalidComponentId);
        }
        if self.bindings.len() >= MAX_COMPONENT_BINDINGS {
            return Err(RegistryError::BindingCapacityExceeded);
        }
        if self.bindings.iter().any(|binding| binding.component_id == component_id) {
            return Err(RegistryError::ComponentAlreadyBound);
        }
        let profile = self.profiles.iter().find(|candidate| {
            candidate.profile_id == profile_id && candidate.version == profile_version
        }).ok_or(RegistryError::ProfileNotFound)?;
        if profile.component_class != component_class {
            return Err(RegistryError::ComponentClassMismatch);
        }
        self.bindings.push(ComponentProfileBinding {
            component_id: component_id.to_owned(),
            profile_id: profile_id.to_owned(),
            profile_version,
            component_class,
        });
        Ok(())
    }

    /// Remove a binding explicitly. Profile definitions remain immutable and
    /// registered, so an accidental unbind cannot silently delete policy history.
    pub fn unbind_component(&mut self, component_id: &str) -> Result<(), RegistryError> {
        let index = self.bindings.iter().position(|binding| binding.component_id == component_id)
            .ok_or(RegistryError::BindingNotFound)?;
        self.bindings.remove(index);
        Ok(())
    }

    pub fn resolve(
        &self,
        component_id: &str,
        expected_class: ComponentClass,
    ) -> Result<CompiledIsolationProfile, RegistryError> {
        if !valid_component_id(component_id) {
            return Err(RegistryError::InvalidComponentId);
        }
        let binding = self.bindings.iter().find(|binding| binding.component_id == component_id)
            .ok_or(RegistryError::BindingNotFound)?;
        if binding.component_class != expected_class {
            return Err(RegistryError::ComponentClassMismatch);
        }
        let profile = self.profiles.iter().find(|profile| {
            profile.profile_id == binding.profile_id && profile.version == binding.profile_version
        }).ok_or(RegistryError::ProfileNotFound)?;
        if profile.component_class != binding.component_class {
            return Err(RegistryError::BindingProfileMismatch);
        }
        profile.compile().map_err(RegistryError::InvalidProfile)
    }

    pub fn profile_count(&self) -> usize {
        self.profiles.len()
    }

    pub fn binding_count(&self) -> usize {
        self.bindings.len()
    }

    pub fn binding_for(&self, component_id: &str) -> Option<&ComponentProfileBinding> {
        self.bindings.iter().find(|binding| binding.component_id == component_id)
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::profile::{NamespacePolicy, ISOLATION_PROFILE_VERSION};
    use crate::resource_policy::ResourcePolicy;
    use crate::seccomp::SeccompProfile;

    fn profile(id: &str, version: u16, class: ComponentClass) -> IsolationProfile {
        IsolationProfile {
            profile_id: id.to_owned(),
            version,
            component_class: class,
            namespaces: NamespacePolicy {
                user: true, mount: true, pid: true, ipc: true, uts: true, network: false,
            },
            resources: ResourcePolicy {
                memory_max_bytes: 256 * 1024 * 1024,
                memory_high_bytes: 192 * 1024 * 1024,
                cpu_quota_us: 50_000,
                cpu_period_us: 100_000,
                pids_max: 32,
            },
            seccomp: SeccompProfile {
                profile_id: id.to_owned(),
                allowed_syscalls: vec![],
            },
        }
    }

    fn registry_with_worker() -> ProfileRegistry {
        let mut registry = ProfileRegistry::new();
        registry.register_profile(profile("worker", ISOLATION_PROFILE_VERSION, ComponentClass::Worker)).unwrap();
        registry
    }

    #[test]
    fn registers_and_resolves_exact_component_profile() {
        let mut registry = registry_with_worker();
        registry.bind_component("alpha-worker-1", "worker", 1, ComponentClass::Worker).unwrap();
        let resolved = registry.resolve("alpha-worker-1", ComponentClass::Worker).unwrap();
        assert_eq!(resolved.profile_id, "worker");
        assert_eq!(resolved.version, 1);
        assert!(!resolved.execution_permitted);
        assert_eq!(registry.profile_count(), 1);
        assert_eq!(registry.binding_count(), 1);
    }

    #[test]
    fn rejects_duplicate_profile_version_without_overwriting() {
        let mut registry = registry_with_worker();
        assert_eq!(
            registry.register_profile(profile("worker", 1, ComponentClass::Worker)),
            Err(RegistryError::DuplicateProfileVersion)
        );
        assert_eq!(registry.profile_count(), 1);
    }

    #[test]
    fn permits_new_version_but_existing_binding_stays_pinned() {
        let mut registry = registry_with_worker();
        registry.bind_component("alpha-worker-1", "worker", 1, ComponentClass::Worker).unwrap();
        registry.register_profile(profile("worker", 2, ComponentClass::Worker)).unwrap();
        let resolved = registry.resolve("alpha-worker-1", ComponentClass::Worker).unwrap();
        assert_eq!(resolved.version, 1);
        assert_eq!(registry.profile_count(), 2);
    }

    #[test]
    fn rejects_binding_to_missing_profile_or_wrong_class() {
        let mut registry = registry_with_worker();
        assert_eq!(
            registry.bind_component("alpha-store", "missing", 1, ComponentClass::Storage),
            Err(RegistryError::ProfileNotFound)
        );
        assert_eq!(
            registry.bind_component("alpha-store", "worker", 1, ComponentClass::Storage),
            Err(RegistryError::ComponentClassMismatch)
        );
    }

    #[test]
    fn rejects_duplicate_component_binding_and_invalid_ids() {
        let mut registry = registry_with_worker();
        registry.bind_component("alpha-worker-1", "worker", 1, ComponentClass::Worker).unwrap();
        assert_eq!(
            registry.bind_component("alpha-worker-1", "worker", 1, ComponentClass::Worker),
            Err(RegistryError::ComponentAlreadyBound)
        );
        assert_eq!(
            registry.bind_component("../escape", "worker", 1, ComponentClass::Worker),
            Err(RegistryError::InvalidComponentId)
        );
    }

    #[test]
    fn resolution_requires_expected_component_class() {
        let mut registry = registry_with_worker();
        registry.bind_component("alpha-worker-1", "worker", 1, ComponentClass::Worker).unwrap();
        assert_eq!(
            registry.resolve("alpha-worker-1", ComponentClass::Network),
            Err(RegistryError::ComponentClassMismatch)
        );
    }

    #[test]
    fn unbind_is_explicit_and_keeps_profile_definition() {
        let mut registry = registry_with_worker();
        registry.bind_component("alpha-worker-1", "worker", 1, ComponentClass::Worker).unwrap();
        registry.unbind_component("alpha-worker-1").unwrap();
        assert_eq!(registry.binding_count(), 0);
        assert_eq!(registry.profile_count(), 1);
        assert_eq!(
            registry.resolve("alpha-worker-1", ComponentClass::Worker),
            Err(RegistryError::BindingNotFound)
        );
    }

    #[test]
    fn rejects_unsupported_profile_version_at_registration() {
        let mut registry = ProfileRegistry::new();
        assert!(matches!(
            registry.register_profile(profile("future", ISOLATION_PROFILE_VERSION + 1, ComponentClass::Worker)),
            Err(RegistryError::InvalidProfile(ProfileError::UnsupportedVersion))
        ));
    }
}
