use serde::{Deserialize, Serialize};
//! Versioned isolation profile contract for native ALPHA components.
//!
//! Profiles are explicit declarations, not ready-made syscall allowlists.
//! This module never selects syscalls, installs seccomp, creates namespaces,
//! applies cgroups, grants capabilities, or authorizes execution.
use crate::resource_policy::{CgroupV2Plan, PolicyError, ResourcePolicy};
use crate::seccomp::{CompiledSeccompPolicy, SeccompError, SeccompProfile};
use std::fmt;

pub const ISOLATION_PROFILE_VERSION: u16 = 1;
pub const MAX_PROFILE_ID_BYTES: usize = 64;

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum ComponentClass {
    Worker,
    Storage,
    Network,
    Build,
}

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
pub struct NamespacePolicy {
    pub user: bool,
    pub mount: bool,
    pub pid: bool,
    pub ipc: bool,
    pub uts: bool,
    pub network: bool,
}

impl NamespacePolicy {
    pub fn validate(&self) -> Result<(), ProfileError> {
        if !self.user || !self.mount || !self.pid || !self.ipc || !self.uts {
            return Err(ProfileError::RequiredNamespaceMissing);
        }
        Ok(())
    }
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
pub struct IsolationProfile {
    pub profile_id: String,
    pub version: u16,
    pub component_class: ComponentClass,
    pub namespaces: NamespacePolicy,
    pub resources: ResourcePolicy,
    pub seccomp: SeccompProfile,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CompiledIsolationProfile {
    pub profile_id: String,
    pub version: u16,
    pub component_class: ComponentClass,
    pub namespaces: NamespacePolicy,
    pub cgroup: CgroupV2Plan,
    pub seccomp: CompiledSeccompPolicy,
    /// Always false: compilation is not a kernel probe or execution grant.
    pub execution_permitted: bool,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ProfileError {
    InvalidProfileId,
    UnsupportedVersion,
    RequiredNamespaceMissing,
    ResourcePolicy(PolicyError),
    Seccomp(SeccompError),
    ProfileIdMismatch,
}

impl fmt::Display for ProfileError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{:?}", self)
    }
}
impl std::error::Error for ProfileError {}

fn valid_profile_id(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= MAX_PROFILE_ID_BYTES
        && value.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
        && value.as_bytes()[0].is_ascii_lowercase()
}

impl IsolationProfile {
    /// Compile only after a caller supplies a reviewed, exact syscall inventory.
    /// No default syscall list is provided for any component class.
    pub fn compile(&self) -> Result<CompiledIsolationProfile, ProfileError> {
        if !valid_profile_id(&self.profile_id) {
            return Err(ProfileError::InvalidProfileId);
        }
        if self.version != ISOLATION_PROFILE_VERSION {
            return Err(ProfileError::UnsupportedVersion);
        }
        self.namespaces.validate()?;
        if self.seccomp.profile_id != self.profile_id {
            return Err(ProfileError::ProfileIdMismatch);
        }
        let cgroup = self.resources.cgroup_v2_plan().map_err(ProfileError::ResourcePolicy)?;
        let seccomp = self.seccomp.compile().map_err(ProfileError::Seccomp)?;
        Ok(CompiledIsolationProfile {
            profile_id: self.profile_id.clone(),
            version: self.version,
            component_class: self.component_class,
            namespaces: self.namespaces,
            cgroup,
            seccomp,
            execution_permitted: false,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn profile() -> IsolationProfile {
        IsolationProfile {
            profile_id: "worker-v1".to_owned(),
            version: ISOLATION_PROFILE_VERSION,
            component_class: ComponentClass::Worker,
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
            // Empty means deny every syscall. A real component profile must
            // replace this with a reviewed inventory before it can function.
            seccomp: SeccompProfile {
                profile_id: "worker-v1".to_owned(),
                allowed_syscalls: vec![],
            },
        }
    }

    #[test]
    fn compiles_versioned_profile_without_authorizing_execution() {
        let compiled = profile().compile().unwrap();
        assert_eq!(compiled.profile_id, "worker-v1");
        assert_eq!(compiled.version, 1);
        assert_eq!(compiled.cgroup.pids_max, "32");
        assert!(!compiled.namespaces.network);
        assert!(!compiled.execution_permitted);
        assert_eq!(compiled.seccomp.instructions.len(), 5);
    }

    #[test]
    fn rejects_missing_required_namespace() {
        let mut value = profile();
        value.namespaces.user = false;
        assert_eq!(value.compile(), Err(ProfileError::RequiredNamespaceMissing));
    }

    #[test]
    fn rejects_unknown_profile_version_and_invalid_id() {
        let mut value = profile();
        value.version = ISOLATION_PROFILE_VERSION + 1;
        assert_eq!(value.compile(), Err(ProfileError::UnsupportedVersion));
        value = profile();
        value.profile_id = "../bad".to_owned();
        assert_eq!(value.compile(), Err(ProfileError::InvalidProfileId));
    }

    #[test]
    fn rejects_seccomp_profile_id_mismatch() {
        let mut value = profile();
        value.seccomp.profile_id = "different".to_owned();
        assert_eq!(value.compile(), Err(ProfileError::ProfileIdMismatch));
    }

    #[test]
    fn rejects_invalid_resource_policy() {
        let mut value = profile();
        value.resources.pids_max = 0;
        assert!(matches!(value.compile(), Err(ProfileError::ResourcePolicy(_))));
    }

    #[test]
    fn rejects_duplicate_syscalls_before_producing_profile() {
        let mut value = profile();
        value.seccomp.allowed_syscalls = vec![0, 0];
        assert_eq!(value.compile(), Err(ProfileError::Seccomp(SeccompError::DuplicateSyscallNumber)));
    }
}
