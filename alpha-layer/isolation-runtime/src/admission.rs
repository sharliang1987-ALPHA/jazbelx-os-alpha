//! Fail-closed admission decision for native component execution.
//!
//! This module does not perform verification itself. Only trusted Runtime code
//! inside this crate may construct AdmissionEvidence after obtaining evidence
//! from the artifact verifier, manifest parser, capability manager and active
//! kernel probes. An admission result is not yet wired to ProcessSupervisor.
use crate::profile::{CompiledIsolationProfile, ComponentClass};
use crate::artifact_verifier::ArtifactVerification;
use crate::signature::{SignatureVerification, TrustedKeyStore};
use crate::{Report, State};
use std::collections::BTreeSet;

const REQUIRED_KERNEL_CHECKS: &[&str] = &[
    "kernel_os",
    "architecture",
    "user_namespace_active_probe",
    "user_namespace_probe_child_reaped",
];

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum AdmissionDenial {
    InvalidArtifactDigest,
    ArtifactSignatureNotVerified,
    ArtifactSignatureArtifactMismatch,
    PublisherKeyUnknownOrRevoked,
    ComponentIdentityMismatch,
    ComponentClassMismatch,
    ProfileExecutionNotPrepared,
    MissingCapabilityGrant(String),
    KernelEvidenceMissing(String),
    DuplicateKernelEvidence(String),
    KernelEvidenceNotAvailable(String),
    CgroupNotVerified,
    SeccompNotVerified,
    NamespaceIsolationNotVerified,
    FilesystemIsolationNotVerified,
    PrivilegeDropNotVerified,
    ProcessTreeControlNotVerified,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct AdmissionPermit {
    component_id: String,
    artifact_sha256: String,
    profile_id: String,
    profile_version: u16,
    component_class: ComponentClass,
}

impl AdmissionPermit {
    pub fn component_id(&self) -> &str { &self.component_id }
    pub fn artifact_sha256(&self) -> &str { &self.artifact_sha256 }
    pub fn profile_id(&self) -> &str { &self.profile_id }
    pub fn profile_version(&self) -> u16 { self.profile_version }
    pub fn component_class(&self) -> ComponentClass { self.component_class }
}

/// Evidence is intentionally unconstructible outside this crate. A future
/// Runtime integration must create it only from independently verified sources.
pub struct AdmissionEvidence {
    component_id: String,
    manifest_component_id: String,
    manifest_class: ComponentClass,
    manifest_component_version: String,
    artifact: ArtifactVerification,
    signature: Option<SignatureVerification>,
    requested_capabilities: BTreeSet<String>,
    granted_capabilities: BTreeSet<String>,
    kernel_report: Report,
    cgroup_scope_verified: bool,
    seccomp_installed_and_verified: bool,
    namespace_isolation_verified: bool,
    filesystem_isolation_verified: bool,
    privilege_drop_verified: bool,
    process_tree_control_verified: bool,
}

impl AdmissionEvidence {
    #[allow(clippy::too_many_arguments)]
    pub(crate) fn from_runtime(
        component_id: String,
        manifest_component_id: String,
        manifest_class: ComponentClass,
        manifest_component_version: String,
        artifact: ArtifactVerification,
        signature: Option<SignatureVerification>,
        requested_capabilities: BTreeSet<String>,
        granted_capabilities: BTreeSet<String>,
        kernel_report: Report,
        cgroup_scope_verified: bool,
        seccomp_installed_and_verified: bool,
        namespace_isolation_verified: bool,
        filesystem_isolation_verified: bool,
        privilege_drop_verified: bool,
        process_tree_control_verified: bool,
    ) -> Self {
        Self {
            component_id, manifest_component_id, manifest_class, manifest_component_version, artifact,
            signature,
            requested_capabilities, granted_capabilities, kernel_report,
            cgroup_scope_verified, seccomp_installed_and_verified,
            namespace_isolation_verified, filesystem_isolation_verified,
            privilege_drop_verified, process_tree_control_verified,
        }
    }
}

pub fn evaluate_admission(
    profile: &CompiledIsolationProfile,
    evidence: AdmissionEvidence,
    trusted_keys: &TrustedKeyStore,
) -> Result<AdmissionPermit, Vec<AdmissionDenial>> {
    let mut denials = Vec::new();
    if !is_sha256_hex(evidence.artifact.sha256()) {
        denials.push(AdmissionDenial::InvalidArtifactDigest);
    }
    match evidence.signature.as_ref() {
        None => denials.push(AdmissionDenial::ArtifactSignatureNotVerified),
        Some(signature) if signature.artifact_sha256() != evidence.artifact.sha256()
            || signature.component_id() != evidence.manifest_component_id
            || signature.component_version() != evidence.manifest_component_version =>
                denials.push(AdmissionDenial::ArtifactSignatureArtifactMismatch),
        Some(signature) if !trusted_keys.is_active(signature.key_id()) =>
            denials.push(AdmissionDenial::PublisherKeyUnknownOrRevoked),
        Some(_) => {}
    }
    if evidence.component_id != evidence.manifest_component_id
        || profile_component_id_is_invalid(&evidence.component_id)
    {
        denials.push(AdmissionDenial::ComponentIdentityMismatch);
    }
    if profile.component_class != evidence.manifest_class {
        denials.push(AdmissionDenial::ComponentClassMismatch);
    }
    if !profile.execution_permitted {
        denials.push(AdmissionDenial::ProfileExecutionNotPrepared);
    }
    for requested in evidence.requested_capabilities.difference(&evidence.granted_capabilities) {
        denials.push(AdmissionDenial::MissingCapabilityGrant(requested.clone()));
    }
    for required in REQUIRED_KERNEL_CHECKS {
        let mut matches = evidence.kernel_report.checks.iter().filter(|check| check.name == *required);
        match (matches.next(), matches.next()) {
            (None, _) => denials.push(AdmissionDenial::KernelEvidenceMissing((*required).to_owned())),
            (Some(_), Some(_)) => denials.push(AdmissionDenial::DuplicateKernelEvidence((*required).to_owned())),
            (Some(check), None) if check.state != State::Available => denials.push(
                AdmissionDenial::KernelEvidenceNotAvailable((*required).to_owned())
            ),
            (Some(_), None) => {}
        }
    }
    if !evidence.cgroup_scope_verified { denials.push(AdmissionDenial::CgroupNotVerified); }
    if !evidence.seccomp_installed_and_verified { denials.push(AdmissionDenial::SeccompNotVerified); }
    if !evidence.namespace_isolation_verified { denials.push(AdmissionDenial::NamespaceIsolationNotVerified); }
    if !evidence.filesystem_isolation_verified { denials.push(AdmissionDenial::FilesystemIsolationNotVerified); }
    if !evidence.privilege_drop_verified { denials.push(AdmissionDenial::PrivilegeDropNotVerified); }
    if !evidence.process_tree_control_verified { denials.push(AdmissionDenial::ProcessTreeControlNotVerified); }

    if !denials.is_empty() {
        return Err(denials);
    }
    Ok(AdmissionPermit {
        component_id: evidence.component_id,
        artifact_sha256: evidence.artifact.sha256().to_owned(),
        profile_id: profile.profile_id.clone(),
        profile_version: profile.version,
        component_class: profile.component_class,
    })
}

fn is_sha256_hex(value: &str) -> bool {
    value.len() == 64 && value.bytes().all(|byte| byte.is_ascii_hexdigit())
}

fn profile_component_id_is_invalid(value: &str) -> bool {
    value.is_empty() || value.len() > 64
        || !value.bytes().all(|byte| byte.is_ascii_lowercase() || byte.is_ascii_digit() || byte == b'-')
        || !value.as_bytes().first().map_or(false, |byte| byte.is_ascii_lowercase())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::{Check, Report, State};
    use crate::artifact_verifier::verify_artifact_sha256;
    use crate::signature::{SignatureVerification, TrustedKeyStore};
    use std::sync::atomic::{AtomicUsize, Ordering};
    static NEXT_FIXTURE: AtomicUsize = AtomicUsize::new(0);
    use crate::profile::{CompiledIsolationProfile, NamespacePolicy};
    use crate::resource_policy::ResourcePolicy;
    use crate::seccomp::{CompiledSeccompPolicy, BpfInstruction, AUDIT_ARCH_X86_64, SECCOMP_RET_ERRNO, EPERM};

    fn profile() -> CompiledIsolationProfile {
        CompiledIsolationProfile {
            profile_id: "worker-v1".to_owned(),
            version: 1,
            component_class: ComponentClass::Worker,
            namespaces: NamespacePolicy { user: true, mount: true, pid: true, ipc: true, uts: true, network: false },
            cgroup: ResourcePolicy {
                memory_max_bytes: 256 * 1024 * 1024, memory_high_bytes: 192 * 1024 * 1024,
                cpu_quota_us: 50_000, cpu_period_us: 100_000, pids_max: 32,
            }.cgroup_v2_plan().unwrap(),
            seccomp: CompiledSeccompPolicy {
                profile_id: "worker-v1".to_owned(), architecture: AUDIT_ARCH_X86_64,
                requires_no_new_privs: true, default_action: SECCOMP_RET_ERRNO | EPERM,
                instructions: vec![BpfInstruction { code: 0, jt: 0, jf: 0, k: 0 }],
            },
            // Unit fixture only: model the result of a future independent admission preparation.
            execution_permitted: true,
        }
    }

    fn trusted_keys() -> TrustedKeyStore {
        let mut store = TrustedKeyStore::new();
        store.register_ed25519("test-publisher", &[7; 32]).unwrap();
        store
    }

    fn evidence() -> AdmissionEvidence {
        let fixture_path = std::env::temp_dir().join(format!(
            "alpha-admission-{}-{}", std::process::id(), NEXT_FIXTURE.fetch_add(1, Ordering::Relaxed)
        ));
        std::fs::write(&fixture_path, b"alpha admission fixture").unwrap();
        let artifact = verify_artifact_sha256(
            &fixture_path,
            "3565ce9ed854e2d1d4eb8e4326cae80f104407e3a3075daf709a5928474f89e6",
        ).expect("fixture must be verified by the platform artifact verifier");
        let _ = std::fs::remove_file(&fixture_path);
        AdmissionEvidence::from_runtime(
            "alpha-worker-1".to_owned(), "alpha-worker-1".to_owned(),
            ComponentClass::Worker, "1.0.0".to_owned(), artifact,
            Some(SignatureVerification::test_only_verified(
                "test-publisher",
                "3565ce9ed854e2d1d4eb8e4326cae80f104407e3a3075daf709a5928474f89e6",
                "alpha-worker-1", "1.0.0",
            )),
            ["storage.read".to_owned()].into_iter().collect(),
            ["storage.read".to_owned(), "logging.write".to_owned()].into_iter().collect(),
            Report { checks: REQUIRED_KERNEL_CHECKS.iter().map(|name| Check {
                name: *name, state: State::Available, evidence: "verified".to_owned(),
            }).collect() },
            true, true, true, true, true, true,
        )
    }

    #[test]
    fn admits_only_when_every_independent_gate_is_verified() {
        let permit = evaluate_admission(&profile(), evidence(), &trusted_keys()).unwrap();
        assert_eq!(permit.component_id(), "alpha-worker-1");
        assert_eq!(permit.profile_id(), "worker-v1");
        assert_eq!(permit.profile_version(), 1);
    }

    #[test]
    fn compiled_profile_cannot_be_admitted_while_execution_is_disabled() {
        let mut candidate = profile();
        candidate.execution_permitted = false;
        assert!(evaluate_admission(&candidate, evidence(), &trusted_keys()).unwrap_err().contains(
            &AdmissionDenial::ProfileExecutionNotPrepared
        ));
    }

    #[test]
    fn rejects_missing_capability_grant() {
        let mut value = evidence();
        value.granted_capabilities.clear();
        assert!(evaluate_admission(&profile(), value, &trusted_keys()).unwrap_err().contains(
            &AdmissionDenial::MissingCapabilityGrant("storage.read".to_owned())
        ));
    }

    #[test]
    fn rejects_unavailable_or_missing_kernel_evidence() {
        let mut value = evidence();
        value.kernel_report.checks.retain(|check| check.name != "architecture");
        assert!(evaluate_admission(&profile(), value, &trusted_keys()).unwrap_err().contains(
            &AdmissionDenial::KernelEvidenceMissing("architecture".to_owned())
        ));
        let mut value = evidence();
        value.kernel_report.checks[0].state = State::Unknown;
        assert!(evaluate_admission(&profile(), value, &trusted_keys()).unwrap_err().contains(
            &AdmissionDenial::KernelEvidenceNotAvailable("kernel_os".to_owned())
        ));
    }

    #[test]
    fn rejects_ambiguous_duplicate_kernel_evidence() {
        let mut value = evidence();
        value.kernel_report.checks.push(Check {
            name: "kernel_os", state: State::Available, evidence: "duplicate".to_owned(),
        });
        assert!(evaluate_admission(&profile(), value, &trusted_keys()).unwrap_err().contains(
            &AdmissionDenial::DuplicateKernelEvidence("kernel_os".to_owned())
        ));
    }

    #[test]
    fn rejects_unverified_artifact_identity_and_isolation() {
        let mut value = evidence();
        value.signature = None;
        value.cgroup_scope_verified = false;
        value.seccomp_installed_and_verified = false;
        let denials = evaluate_admission(&profile(), value, &trusted_keys()).unwrap_err();
        assert!(denials.contains(&AdmissionDenial::ArtifactSignatureNotVerified));
        assert!(denials.contains(&AdmissionDenial::CgroupNotVerified));
        assert!(denials.contains(&AdmissionDenial::SeccompNotVerified));
    }

    #[test]
    fn admission_rechecks_current_publisher_revocation_state() {
        let value = evidence();
        let mut keys = trusted_keys();
        keys.revoke("test-publisher").unwrap();
        assert!(evaluate_admission(&profile(), value, &keys).unwrap_err().contains(
            &AdmissionDenial::PublisherKeyUnknownOrRevoked
        ));
    }

    #[test]
    fn rejects_manifest_identity_and_class_mismatch() {
        let mut value = evidence();
        value.manifest_component_id = "other-component".to_owned();
        value.manifest_class = ComponentClass::Network;
        let denials = evaluate_admission(&profile(), value, &trusted_keys()).unwrap_err();
        assert!(denials.contains(&AdmissionDenial::ComponentIdentityMismatch));
        assert!(denials.contains(&AdmissionDenial::ComponentClassMismatch));
    }
}
