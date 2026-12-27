//! Declarative resource policy validation for future delegated cgroup v2 scopes.
//! This module computes an application plan only; it never writes to cgroupfs.
use serde::{Deserialize, Serialize};

use std::fmt;

pub const MIN_MEMORY_BYTES: u64 = 16 * 1024 * 1024;
pub const MAX_MEMORY_BYTES: u64 = 64 * 1024 * 1024 * 1024;
pub const MAX_PIDS: u32 = 4096;
pub const MIN_CPU_PERIOD_US: u64 = 1_000;
pub const MAX_CPU_PERIOD_US: u64 = 1_000_000;

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
pub struct ResourcePolicy {
    pub memory_max_bytes: u64,
    pub memory_high_bytes: u64,
    pub cpu_quota_us: u64,
    pub cpu_period_us: u64,
    pub pids_max: u32,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum PolicyError {
    MemoryOutOfRange,
    MemoryHighExceedsMax,
    CpuQuotaZero,
    CpuPeriodOutOfRange,
    PidsOutOfRange,
}

impl fmt::Display for PolicyError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{:?}", self)
    }
}

impl std::error::Error for PolicyError {}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CgroupV2Plan {
    pub memory_max: String,
    pub memory_high: String,
    pub cpu_max: String,
    pub pids_max: String,
}

impl ResourcePolicy {
    pub fn validate(&self) -> Result<(), PolicyError> {
        if !(MIN_MEMORY_BYTES..=MAX_MEMORY_BYTES).contains(&self.memory_max_bytes) {
            return Err(PolicyError::MemoryOutOfRange);
        }
        if self.memory_high_bytes < MIN_MEMORY_BYTES || self.memory_high_bytes > self.memory_max_bytes {
            return Err(PolicyError::MemoryHighExceedsMax);
        }
        if self.cpu_quota_us == 0 { return Err(PolicyError::CpuQuotaZero); }
        if !(MIN_CPU_PERIOD_US..=MAX_CPU_PERIOD_US).contains(&self.cpu_period_us) {
            return Err(PolicyError::CpuPeriodOutOfRange);
        }
        if !(1..=MAX_PIDS).contains(&self.pids_max) { return Err(PolicyError::PidsOutOfRange); }
        Ok(())
    }

    pub fn cgroup_v2_plan(&self) -> Result<CgroupV2Plan, PolicyError> {
        self.validate()?;
        Ok(CgroupV2Plan {
            memory_max: self.memory_max_bytes.to_string(),
            memory_high: self.memory_high_bytes.to_string(),
            cpu_max: format!("{} {}", self.cpu_quota_us, self.cpu_period_us),
            pids_max: self.pids_max.to_string(),
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn valid_policy() -> ResourcePolicy {
        ResourcePolicy {
            memory_max_bytes: 512 * 1024 * 1024,
            memory_high_bytes: 384 * 1024 * 1024,
            cpu_quota_us: 50_000,
            cpu_period_us: 100_000,
            pids_max: 64,
        }
    }

    #[test]
    fn creates_exact_cgroup_v2_values_without_side_effects() {
        let plan = valid_policy().cgroup_v2_plan().unwrap();
        assert_eq!(plan.memory_max, "536870912");
        assert_eq!(plan.memory_high, "402653184");
        assert_eq!(plan.cpu_max, "50000 100000");
        assert_eq!(plan.pids_max, "64");
    }

    #[test]
    fn rejects_memory_below_floor_and_above_ceiling() {
        let mut policy = valid_policy();
        policy.memory_max_bytes = MIN_MEMORY_BYTES - 1;
        assert_eq!(policy.validate(), Err(PolicyError::MemoryOutOfRange));
        policy.memory_max_bytes = MAX_MEMORY_BYTES + 1;
        assert_eq!(policy.validate(), Err(PolicyError::MemoryOutOfRange));
    }

    #[test]
    fn rejects_memory_high_above_max_or_below_floor() {
        let mut policy = valid_policy();
        policy.memory_high_bytes = policy.memory_max_bytes + 1;
        assert_eq!(policy.validate(), Err(PolicyError::MemoryHighExceedsMax));
        policy.memory_high_bytes = MIN_MEMORY_BYTES - 1;
        assert_eq!(policy.validate(), Err(PolicyError::MemoryHighExceedsMax));
    }

    #[test]
    fn rejects_invalid_cpu_quota_and_period() {
        let mut policy = valid_policy();
        policy.cpu_quota_us = 0;
        assert_eq!(policy.validate(), Err(PolicyError::CpuQuotaZero));
        policy = valid_policy();
        policy.cpu_period_us = MIN_CPU_PERIOD_US - 1;
        assert_eq!(policy.validate(), Err(PolicyError::CpuPeriodOutOfRange));
        policy.cpu_period_us = MAX_CPU_PERIOD_US + 1;
        assert_eq!(policy.validate(), Err(PolicyError::CpuPeriodOutOfRange));
    }

    #[test]
    fn rejects_zero_and_excessive_pid_limits() {
        let mut policy = valid_policy();
        policy.pids_max = 0;
        assert_eq!(policy.validate(), Err(PolicyError::PidsOutOfRange));
        policy.pids_max = MAX_PIDS + 1;
        assert_eq!(policy.validate(), Err(PolicyError::PidsOutOfRange));
    }

    #[test]
    fn never_generates_a_plan_for_invalid_policy() {
        let mut policy = valid_policy();
        policy.cpu_quota_us = 0;
        assert_eq!(policy.cgroup_v2_plan(), Err(PolicyError::CpuQuotaZero));
    }
}