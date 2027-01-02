//! Read-only discovery of Linux TPM device exposure.
//!
//! This module reports device/sysfs presence only. It does not open a TPM device,
//! issue TPM commands, establish ownership, prove anti-rollback semantics, or
//! implement MonotonicTrustAnchor. Discovery must never authorize execution.

use std::fs;
use std::path::Path;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum TpmDiscoveryState { Present, Absent, Unknown }

impl TpmDiscoveryState {
    pub fn as_str(self) -> &'static str {
        match self { Self::Present => "present", Self::Absent => "absent", Self::Unknown => "unknown" }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct TpmDiscoveryReport {
    pub state: TpmDiscoveryState,
    pub device_nodes: Vec<String>,
    pub sysfs_devices: Vec<String>,
    pub version_major: Option<String>,
    pub evidence: Vec<String>,
}

impl TpmDiscoveryReport {
    /// Presence is inventory evidence only, never hardware trust evidence.
    pub fn can_authorize_trust(&self) -> bool { false }

    pub fn to_json(&self) -> String {
        serde_json::json!({
            "component": "alpha-isolation-runtime",
            "operation": "tpm_discovery",
            "state": self.state.as_str(),
            "device_nodes": self.device_nodes,
            "sysfs_devices": self.sysfs_devices,
            "version_major": self.version_major,
            "evidence": self.evidence,
            "trust_anchor_available": false,
            "execution_permitted": false,
        }).to_string()
    }
}

/// Inspect an alternate Linux filesystem root. Intended for deterministic tests
/// and read-only inventory; paths are fixed beneath the supplied root.
pub fn discover_tpm_at(root: &Path) -> TpmDiscoveryReport {
    let dev = root.join("dev");
    let sys_class = root.join("sys/class/tpm");
    let mut device_nodes = Vec::new();
    let mut sysfs_devices = Vec::new();
    let mut evidence = Vec::new();
    let mut version_major = None;
    let mut inspected_any = false;

    for name in ["tpm0", "tpmrm0"] {
        let path = dev.join(name);
        match fs::metadata(&path) {
            Ok(metadata) => {
                inspected_any = true;
                #[cfg(unix)]
                {
                    use std::os::unix::fs::FileTypeExt;
                    if metadata.file_type().is_char_device() {
                        device_nodes.push(format!("/dev/{name}"));
                    } else {
                        evidence.push(format!("/dev/{name}:not_character_device"));
                    }
                }
                #[cfg(not(unix))]
                evidence.push(format!("/dev/{name}:type_unverified"));
            }
            Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
            Err(_) => evidence.push(format!("/dev/{name}:metadata_error")),
        }
    }

    match fs::read_dir(&sys_class) {
        Ok(entries) => {
            inspected_any = true;
            for entry in entries {
                let Ok(entry) = entry else {
                    evidence.push("sysfs_entry_error".to_owned());
                    continue;
                };
                let name = entry.file_name().to_string_lossy().into_owned();
                if !is_tpm_name(&name) { continue; }
                let path = entry.path();
                sysfs_devices.push(name);
                if version_major.is_none() {
                    version_major = fs::read_to_string(path.join("tpm_version_major"))
                        .ok().map(|value| value.trim().to_owned())
                        .filter(|value| !value.is_empty());
                }
            }
        }
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => {}
        Err(_) => evidence.push("sysfs_tpm_directory_unreadable".to_owned()),
    }

    device_nodes.sort();
    sysfs_devices.sort();
    let state = if !device_nodes.is_empty() || !sysfs_devices.is_empty() {
        TpmDiscoveryState::Present
    } else if inspected_any { TpmDiscoveryState::Absent } else { TpmDiscoveryState::Unknown };
    if state == TpmDiscoveryState::Present {
        evidence.push("presence_detected_not_security_validation".to_owned());
    }
    TpmDiscoveryReport { state, device_nodes, sysfs_devices, version_major, evidence }
}

/// Discover TPM device exposure on the running Linux system.
pub fn discover_tpm() -> TpmDiscoveryReport { discover_tpm_at(Path::new("/")) }

fn is_tpm_name(name: &str) -> bool {
    let suffix = name.strip_prefix("tpm").unwrap_or("");
    !suffix.is_empty() && suffix.bytes().all(|byte| byte.is_ascii_digit())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::path::PathBuf;
    use std::time::{SystemTime, UNIX_EPOCH};

    fn test_root(label: &str) -> PathBuf {
        let nonce = SystemTime::now().duration_since(UNIX_EPOCH).unwrap().as_nanos();
        std::env::temp_dir().join(format!("alpha-tpm-discovery-{label}-{}-{nonce}", std::process::id()))
    }

    #[test]
    fn reports_absent_when_dev_and_sysfs_are_inspectable_but_empty() {
        let root = test_root("absent");
        fs::create_dir_all(root.join("dev")).unwrap();
        fs::create_dir_all(root.join("sys/class/tpm")).unwrap();
        let report = discover_tpm_at(&root);
        assert_eq!(report.state, TpmDiscoveryState::Absent);
        assert!(!report.can_authorize_trust());
        assert!(report.device_nodes.is_empty());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn reports_unknown_when_discovery_surfaces_are_missing() {
        let root = test_root("unknown");
        fs::create_dir_all(&root).unwrap();
        let report = discover_tpm_at(&root);
        assert_eq!(report.state, TpmDiscoveryState::Unknown);
        assert!(!report.can_authorize_trust());
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn detects_sysfs_tpm_and_reads_major_version_without_claiming_trust() {
        let root = test_root("sysfs");
        let tpm = root.join("sys/class/tpm/tpm0");
        fs::create_dir_all(&tpm).unwrap();
        fs::write(tpm.join("tpm_version_major"), "2\n").unwrap();
        let report = discover_tpm_at(&root);
        assert_eq!(report.state, TpmDiscoveryState::Present);
        assert_eq!(report.sysfs_devices, vec!["tpm0"]);
        assert_eq!(report.version_major.as_deref(), Some("2"));
        assert!(!report.can_authorize_trust());
        assert!(report.to_json().contains("\"execution_permitted\":false"));
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn ignores_non_tpm_sysfs_entries() {
        let root = test_root("ignore");
        fs::create_dir_all(root.join("dev")).unwrap();
        fs::create_dir_all(root.join("sys/class/tpm/not-tpm")).unwrap();
        let report = discover_tpm_at(&root);
        assert_eq!(report.state, TpmDiscoveryState::Absent);
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn accepts_only_numeric_tpm_sysfs_names() {
        assert!(is_tpm_name("tpm0"));
        assert!(is_tpm_name("tpm12"));
        assert!(!is_tpm_name("tpm"));
        assert!(!is_tpm_name("tpmrm0"));
        assert!(!is_tpm_name("tpm0evil"));
    }
}
