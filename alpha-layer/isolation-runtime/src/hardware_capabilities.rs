//! Conservative inventory of hardware-backed runtime trust prerequisites.
//!
//! Device discovery is intentionally separated from security capability claims.
//! No field in this report grants execution or constructs a trust provider.

use crate::hardware_discovery::{discover_tpm, TpmDiscoveryReport, TpmDiscoveryState};

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct HardwareTrustCapabilityReport {
    pub tpm: TpmDiscoveryReport,
}

impl HardwareTrustCapabilityReport {
    pub fn collect() -> Self {
        Self { tpm: discover_tpm() }
    }

    /// Serialize observed inventory separately from unimplemented trust providers.
    /// Presence of a TPM never upgrades any trust capability.
    pub fn to_json(&self) -> String {
        let presence = match self.tpm.state {
            TpmDiscoveryState::Present => "present",
            TpmDiscoveryState::Absent => "absent",
            TpmDiscoveryState::Unknown => "unknown",
        };
        serde_json::json!({
            "component": "alpha-isolation-runtime",
            "operation": "hardware-trust-capabilities",
            "observed": {
                "tpm_presence": presence,
                "tpm_device_nodes": self.tpm.device_nodes,
                "tpm_sysfs_devices": self.tpm.sysfs_devices,
                "tpm_version_major": self.tpm.version_major,
                "tpm_evidence": self.tpm.evidence
            },
            "trust_capabilities": {
                "ed25519_backend": "unavailable",
                "installation_root_provisioned": false,
                "trusted_clock": "unavailable",
                "monotonic_trust_anchor": "unavailable",
                "rollback_resistance": "unproven",
                "production_composition_root": "not_implemented"
            },
            "execution_permitted": false
        }).to_string()
    }

    pub fn can_authorize_execution(&self) -> bool {
        false
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn report(state: TpmDiscoveryState) -> HardwareTrustCapabilityReport {
        HardwareTrustCapabilityReport {
            tpm: TpmDiscoveryReport {
                state,
                device_nodes: if state == TpmDiscoveryState::Present { vec!["/dev/tpmrm0".into()] } else { vec![] },
                sysfs_devices: vec![],
                version_major: if state == TpmDiscoveryState::Present { Some("2".into()) } else { None },
                evidence: vec![],
            },
        }
    }

    #[test]
    fn tpm_presence_does_not_claim_crypto_anchor_or_rollback_resistance() {
        let value = report(TpmDiscoveryState::Present).to_json();
        assert!(value.contains("\"tpm_presence\":\"present\""));
        assert!(value.contains("\"ed25519_backend\":\"unavailable\""));
        assert!(value.contains("\"monotonic_trust_anchor\":\"unavailable\""));
        assert!(value.contains("\"rollback_resistance\":\"unproven\""));
        assert!(value.contains("\"execution_permitted\":false"));
    }

    #[test]
    fn absent_and_unknown_hardware_also_remain_fail_closed() {
        for state in [TpmDiscoveryState::Absent, TpmDiscoveryState::Unknown] {
            let report = report(state);
            assert!(!report.can_authorize_execution());
            let value = report.to_json();
            assert!(value.contains("\"execution_permitted\":false"));
            assert!(value.contains("\"production_composition_root\":\"not_implemented\""));
        }
    }
}
