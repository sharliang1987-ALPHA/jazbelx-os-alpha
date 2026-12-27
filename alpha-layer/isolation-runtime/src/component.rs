//! Validated native component manifest model. This module does not install or execute artifacts.
use crate::resource_policy::{PolicyError, ResourcePolicy};
use std::fmt;

pub const COMPONENT_ABI_VERSION: u16 = 1;
pub const MAX_COMPONENT_ID_BYTES: usize = 64;
pub const MAX_COMPONENT_VERSION_BYTES: usize = 32;
pub const MAX_CAPABILITIES: usize = 32;

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum ComponentError {
    InvalidId,
    InvalidVersion,
    UnsupportedAbi,
    InvalidDigest,
    EmptyCapabilities,
    TooManyCapabilities,
    InvalidCapability,
    DuplicateCapability,
    InvalidResourcePolicy(PolicyError),
}

impl fmt::Display for ComponentError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result { write!(f, "{:?}", self) }
}
impl std::error::Error for ComponentError {}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ComponentManifest {
    pub component_id: String,
    pub version: String,
    pub abi_version: u16,
    pub artifact_sha256: String,
    pub capabilities: Vec<String>,
    pub resources: ResourcePolicy,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ValidatedComponent {
    pub component_id: String,
    pub version: String,
    pub abi_version: u16,
    pub artifact_sha256: String,
    pub capabilities: Vec<String>,
    pub cgroup_plan: crate::resource_policy::CgroupV2Plan,
}

fn valid_component_id(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= MAX_COMPONENT_ID_BYTES
        && value.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
        && value.as_bytes()[0].is_ascii_lowercase()
}
fn valid_version(value: &str) -> bool {
    !value.is_empty() && value.len() <= MAX_COMPONENT_VERSION_BYTES
        && value.bytes().all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-' | b'+'))
}
fn valid_digest(value: &str) -> bool {
    value.len() == 64 && value.bytes().all(|b| b.is_ascii_hexdigit())
}
fn valid_capability(value: &str) -> bool {
    !value.is_empty() && value.len() <= 64
        && value.split('.').all(|part| !part.is_empty()
            && part.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-'))
}

impl ComponentManifest {
    pub fn validate(self) -> Result<ValidatedComponent, ComponentError> {
        if !valid_component_id(&self.component_id) { return Err(ComponentError::InvalidId); }
        if !valid_version(&self.version) { return Err(ComponentError::InvalidVersion); }
        if self.abi_version != COMPONENT_ABI_VERSION { return Err(ComponentError::UnsupportedAbi); }
        if !valid_digest(&self.artifact_sha256) { return Err(ComponentError::InvalidDigest); }
        if self.capabilities.is_empty() { return Err(ComponentError::EmptyCapabilities); }
        if self.capabilities.len() > MAX_CAPABILITIES { return Err(ComponentError::TooManyCapabilities); }
        for capability in &self.capabilities {
            if !valid_capability(capability) { return Err(ComponentError::InvalidCapability); }
        }
        for (index, capability) in self.capabilities.iter().enumerate() {
            if self.capabilities[..index].iter().any(|previous| previous == capability) {
                return Err(ComponentError::DuplicateCapability);
            }
        }
        let cgroup_plan = self.resources.cgroup_v2_plan()
            .map_err(ComponentError::InvalidResourcePolicy)?;
        Ok(ValidatedComponent {
            component_id: self.component_id,
            version: self.version,
            abi_version: self.abi_version,
            artifact_sha256: self.artifact_sha256.to_ascii_lowercase(),
            capabilities: self.capabilities,
            cgroup_plan,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::resource_policy::ResourcePolicy;

    fn manifest() -> ComponentManifest {
        ComponentManifest {
            component_id: "alpha-image-tools".to_owned(),
            version: "0.1.0".to_owned(),
            abi_version: COMPONENT_ABI_VERSION,
            artifact_sha256: "a".repeat(64),
            capabilities: vec!["image.decode".to_owned(), "image.encode".to_owned()],
            resources: ResourcePolicy {
                memory_max_bytes: 512 * 1024 * 1024,
                memory_high_bytes: 384 * 1024 * 1024,
                cpu_quota_us: 50_000,
                cpu_period_us: 100_000,
                pids_max: 32,
            },
        }
    }

    #[test]
    fn validates_manifest_and_carries_resource_plan() {
        let result = manifest().validate().unwrap();
        assert_eq!(result.component_id, "alpha-image-tools");
        assert_eq!(result.abi_version, COMPONENT_ABI_VERSION);
        assert_eq!(result.artifact_sha256, "a".repeat(64));
        assert_eq!(result.cgroup_plan.pids_max, "32");
    }

    #[test]
    fn rejects_path_like_or_invalid_component_ids() {
        for id in ["../escape", "UpperCase", "a/b", "-leading", ""] {
            let mut value = manifest();
            value.component_id = id.to_owned();
            assert_eq!(value.validate().unwrap_err(), ComponentError::InvalidId);
        }
    }

    #[test]
    fn rejects_unsupported_abi_and_malformed_digest() {
        let mut value = manifest();
        value.abi_version = COMPONENT_ABI_VERSION + 1;
        assert_eq!(value.validate().unwrap_err(), ComponentError::UnsupportedAbi);
        value = manifest();
        value.artifact_sha256 = "not-a-digest".to_owned();
        assert_eq!(value.validate().unwrap_err(), ComponentError::InvalidDigest);
    }

    #[test]
    fn rejects_empty_duplicate_and_malformed_capabilities() {
        let mut value = manifest();
        value.capabilities.clear();
        assert_eq!(value.validate().unwrap_err(), ComponentError::EmptyCapabilities);
        value = manifest();
        value.capabilities.push("image.decode".to_owned());
        assert_eq!(value.validate().unwrap_err(), ComponentError::DuplicateCapability);
        value = manifest();
        value.capabilities = vec!["filesystem..write".to_owned()];
        assert_eq!(value.validate().unwrap_err(), ComponentError::InvalidCapability);
    }

    #[test]
    fn rejects_excessive_capability_count() {
        let mut value = manifest();
        value.capabilities = (0..=MAX_CAPABILITIES).map(|n| format!("cap-{n}")).collect();
        assert_eq!(value.validate().unwrap_err(), ComponentError::TooManyCapabilities);
    }

    #[test]
    fn rejects_invalid_resource_policy() {
        let mut value = manifest();
        value.resources.pids_max = 0;
        assert!(matches!(value.validate(), Err(ComponentError::InvalidResourcePolicy(_))));
    }
}
