//! Typed result contract for the future active user-namespace probe.
//! This module performs no syscalls and cannot prove kernel isolation.

pub const MAX_EVIDENCE_CHARS: usize = 512;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ProbeState {
    Available,
    Unavailable,
    Error,
    TimedOut,
    SupervisorFailure,
}

impl ProbeState {
    pub fn as_str(self) -> &'static str {
        match self {
            Self::Available => "available",
            Self::Unavailable => "unavailable",
            Self::Error => "error",
            Self::TimedOut => "timed_out",
            Self::SupervisorFailure => "supervisor_failure",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct ProbeResult {
    pub state: ProbeState,
    pub reason_code: &'static str,
    pub evidence: String,
    pub uid_map_verified: bool,
    pub gid_map_verified: bool,
    pub child_reaped: bool,
}

impl ProbeResult {
    /// Build a result while enforcing the only successful terminal condition:
    /// both maps verified and the exact child confirmed reaped.
    pub fn new(
        requested_state: ProbeState,
        reason_code: &'static str,
        evidence: impl AsRef<str>,
        uid_map_verified: bool,
        gid_map_verified: bool,
        child_reaped: bool,
    ) -> Self {
        let complete_success = uid_map_verified && gid_map_verified && child_reaped;
        let (state, reason_code) = if requested_state == ProbeState::Available && !complete_success {
            (ProbeState::SupervisorFailure, "success_evidence_incomplete")
        } else {
            (requested_state, reason_code)
        };

        let evidence: String = evidence.as_ref().chars().take(MAX_EVIDENCE_CHARS).collect();
        Self {
            state,
            reason_code,
            evidence,
            uid_map_verified,
            gid_map_verified,
            child_reaped,
        }
    }

    /// Serialize bounded probe evidence for the helper CLI and IPC boundary.
    pub fn to_json(&self) -> String {
        serde_json::json!({
            "state": self.state.as_str(),
            "reason_code": self.reason_code,
            "evidence": self.evidence,
            "uid_map_verified": self.uid_map_verified,
            "gid_map_verified": self.gid_map_verified,
            "child_reaped": self.child_reaped,
            "verified": self.verified(),
        }).to_string()
    }

    /// This probe alone is only one gate; this predicate reports probe success,
    /// not authorization to run a workload.
    pub fn verified(&self) -> bool {
        self.state == ProbeState::Available
            && self.uid_map_verified
            && self.gid_map_verified
            && self.child_reaped
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn available_requires_both_maps_and_reaped_child() {
        let result = ProbeResult::new(
            ProbeState::Available, "ok", "verified", true, true, true,
        );
        assert_eq!(result.state, ProbeState::Available);
        assert!(result.verified());
    }

    #[test]
    fn incomplete_success_is_supervisor_failure() {
        for (uid, gid, reaped) in [
            (false, true, true),
            (true, false, true),
            (true, true, false),
        ] {
            let result = ProbeResult::new(
                ProbeState::Available, "ok", "incomplete", uid, gid, reaped,
            );
            assert_eq!(result.state, ProbeState::SupervisorFailure);
            assert_eq!(result.reason_code, "success_evidence_incomplete");
            assert!(!result.verified());
        }
    }

    #[test]
    fn failure_states_never_verify() {
        for state in [
            ProbeState::Unavailable,
            ProbeState::Error,
            ProbeState::TimedOut,
            ProbeState::SupervisorFailure,
        ] {
            let result = ProbeResult::new(state, "failure", "not available", true, true, true);
            assert!(!result.verified());
            assert_eq!(result.state, state);
        }
    }

    #[test]
    fn evidence_is_bounded_without_panicking_on_unicode() {
        let evidence = "é".repeat(MAX_EVIDENCE_CHARS + 10);
        let result = ProbeResult::new(
            ProbeState::Error, "diagnostic", evidence, false, false, true,
        );
        assert_eq!(result.evidence.chars().count(), MAX_EVIDENCE_CHARS);
    }

    #[test]
    fn exposes_stable_state_names() {
        assert_eq!(ProbeState::Available.as_str(), "available");
        assert_eq!(ProbeState::TimedOut.as_str(), "timed_out");
        assert_eq!(ProbeState::SupervisorFailure.as_str(), "supervisor_failure");
    }
}
