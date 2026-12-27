use serde::{Deserialize, Serialize};
//! Declarative classic-BPF seccomp policy compiler.
//!
//! This module only compiles and validates a filter program. It never calls
//! prctl/seccomp, changes process state, or claims that a workload is confined.
//! The initial backend is intentionally pinned to Linux x86_64.
use std::fmt;

pub const AUDIT_ARCH_X86_64: u32 = 0xC000_003E;
pub const SECCOMP_RET_KILL_PROCESS: u32 = 0x8000_0000;
pub const SECCOMP_RET_ERRNO: u32 = 0x0005_0000;
pub const SECCOMP_RET_ALLOW: u32 = 0x7FFF_0000;
pub const EPERM: u32 = 1;
pub const MAX_ALLOWED_SYSCALLS: usize = 256;
pub const MAX_BPF_INSTRUCTIONS: usize = 4096;

const BPF_LD_W_ABS: u16 = 0x20;
const BPF_JMP_JEQ_K: u16 = 0x15;
const BPF_RET_K: u16 = 0x06;
const SECCOMP_DATA_NR_OFFSET: u32 = 0;
const SECCOMP_DATA_ARCH_OFFSET: u32 = 4;

#[repr(C)]
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct BpfInstruction {
    pub code: u16,
    pub jt: u8,
    pub jf: u8,
    pub k: u32,
}

#[derive(Clone, Debug, Deserialize, Serialize, PartialEq, Eq)]
pub struct SeccompProfile {
    /// Stable, human-readable profile identifier (for example "worker-minimal-v1").
    pub profile_id: String,
    /// Linux x86_64 syscall numbers explicitly allowed by this profile.
    /// An empty list is valid and denies every syscall with EPERM.
    pub allowed_syscalls: Vec<u32>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct CompiledSeccompPolicy {
    pub profile_id: String,
    pub architecture: u32,
    pub requires_no_new_privs: bool,
    pub default_action: u32,
    pub instructions: Vec<BpfInstruction>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub enum SeccompError {
    InvalidProfileId,
    TooManySyscalls,
    InvalidSyscallNumber,
    DuplicateSyscallNumber,
    ProgramTooLarge,
    InvalidProgram,
}

impl fmt::Display for SeccompError {
    fn fmt(&self, f: &mut fmt::Formatter<'_>) -> fmt::Result {
        write!(f, "{:?}", self)
    }
}
impl std::error::Error for SeccompError {}

fn valid_profile_id(value: &str) -> bool {
    !value.is_empty()
        && value.len() <= 64
        && value.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b == b'-')
        && value.as_bytes()[0].is_ascii_lowercase()
}

impl SeccompProfile {
    pub fn compile(&self) -> Result<CompiledSeccompPolicy, SeccompError> {
        if !valid_profile_id(&self.profile_id) {
            return Err(SeccompError::InvalidProfileId);
        }
        if self.allowed_syscalls.len() > MAX_ALLOWED_SYSCALLS {
            return Err(SeccompError::TooManySyscalls);
        }
        for (index, syscall) in self.allowed_syscalls.iter().enumerate() {
            // seccomp_data.nr is a signed 32-bit syscall number.
            if *syscall > i32::MAX as u32 {
                return Err(SeccompError::InvalidSyscallNumber);
            }
            if self.allowed_syscalls[..index].contains(syscall) {
                return Err(SeccompError::DuplicateSyscallNumber);
            }
        }

        let mut instructions = Vec::with_capacity(5 + self.allowed_syscalls.len() * 2);
        // Load audit architecture. A mismatch kills the process; it cannot
        // fall through to a syscall-number comparison from another ABI.
        instructions.push(BpfInstruction { code: BPF_LD_W_ABS, jt: 0, jf: 0, k: SECCOMP_DATA_ARCH_OFFSET });
        instructions.push(BpfInstruction { code: BPF_JMP_JEQ_K, jt: 1, jf: 0, k: AUDIT_ARCH_X86_64 });
        instructions.push(BpfInstruction { code: BPF_RET_K, jt: 0, jf: 0, k: SECCOMP_RET_KILL_PROCESS });
        // Load syscall number and allow only exact matches.
        instructions.push(BpfInstruction { code: BPF_LD_W_ABS, jt: 0, jf: 0, k: SECCOMP_DATA_NR_OFFSET });
        for syscall in &self.allowed_syscalls {
            instructions.push(BpfInstruction { code: BPF_JMP_JEQ_K, jt: 0, jf: 1, k: *syscall });
            instructions.push(BpfInstruction { code: BPF_RET_K, jt: 0, jf: 0, k: SECCOMP_RET_ALLOW });
        }
        instructions.push(BpfInstruction { code: BPF_RET_K, jt: 0, jf: 0, k: SECCOMP_RET_ERRNO | EPERM });

        if instructions.len() > MAX_BPF_INSTRUCTIONS {
            return Err(SeccompError::ProgramTooLarge);
        }
        validate_compiled_program(&instructions)?;

        Ok(CompiledSeccompPolicy {
            profile_id: self.profile_id.clone(),
            architecture: AUDIT_ARCH_X86_64,
            requires_no_new_privs: true,
            default_action: SECCOMP_RET_ERRNO | EPERM,
            instructions,
        })
    }
}

/// Structural validation for the exact compiler output contract. This is not
/// a verifier for arbitrary untrusted BPF and does not load the program.
pub fn validate_compiled_program(program: &[BpfInstruction]) -> Result<(), SeccompError> {
    if program.len() < 5 || program.len() > MAX_BPF_INSTRUCTIONS {
        return Err(SeccompError::InvalidProgram);
    }
    if program[0] != (BpfInstruction { code: BPF_LD_W_ABS, jt: 0, jf: 0, k: SECCOMP_DATA_ARCH_OFFSET })
        || program[1] != (BpfInstruction { code: BPF_JMP_JEQ_K, jt: 1, jf: 0, k: AUDIT_ARCH_X86_64 })
        || program[2] != (BpfInstruction { code: BPF_RET_K, jt: 0, jf: 0, k: SECCOMP_RET_KILL_PROCESS })
        || program[3] != (BpfInstruction { code: BPF_LD_W_ABS, jt: 0, jf: 0, k: SECCOMP_DATA_NR_OFFSET })
    {
        return Err(SeccompError::InvalidProgram);
    }
    if program.last() != Some(&BpfInstruction {
        code: BPF_RET_K, jt: 0, jf: 0, k: SECCOMP_RET_ERRNO | EPERM,
    }) {
        return Err(SeccompError::InvalidProgram);
    }
    let body = &program[4..program.len() - 1];
    if body.len() % 2 != 0 {
        return Err(SeccompError::InvalidProgram);
    }
    for pair in body.chunks_exact(2) {
        if pair[0].code != BPF_JMP_JEQ_K || pair[0].jt != 0 || pair[0].jf != 1
            || pair[1] != (BpfInstruction { code: BPF_RET_K, jt: 0, jf: 0, k: SECCOMP_RET_ALLOW })
            || pair[0].k > i32::MAX as u32
        {
            return Err(SeccompError::InvalidProgram);
        }
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn compiles_arch_guard_allowlist_and_default_deny() {
        let profile = SeccompProfile {
            profile_id: "worker-minimal-v1".to_owned(),
            allowed_syscalls: vec![0, 1, 60],
        };
        let policy = profile.compile().unwrap();
        assert_eq!(policy.architecture, AUDIT_ARCH_X86_64);
        assert!(policy.requires_no_new_privs);
        assert_eq!(policy.default_action, SECCOMP_RET_ERRNO | EPERM);
        assert_eq!(policy.instructions.len(), 11);
        assert_eq!(policy.instructions[1].k, AUDIT_ARCH_X86_64);
        assert_eq!(policy.instructions[2].k, SECCOMP_RET_KILL_PROCESS);
        assert_eq!(policy.instructions.last().unwrap().k, SECCOMP_RET_ERRNO | EPERM);
    }

    #[test]
    fn empty_allowlist_denies_all_syscalls() {
        let policy = SeccompProfile { profile_id: "deny-all".to_owned(), allowed_syscalls: vec![] }.compile().unwrap();
        assert_eq!(policy.instructions.len(), 5);
        assert_eq!(policy.instructions.last().unwrap().k, SECCOMP_RET_ERRNO | EPERM);
    }

    #[test]
    fn rejects_invalid_profile_ids() {
        for id in ["", "../escape", "Upper", "has space"] {
            let profile = SeccompProfile { profile_id: id.to_owned(), allowed_syscalls: vec![] };
            assert_eq!(profile.compile(), Err(SeccompError::InvalidProfileId));
        }
    }

    #[test]
    fn rejects_duplicate_and_out_of_range_syscalls() {
        let duplicate = SeccompProfile { profile_id: "test".to_owned(), allowed_syscalls: vec![1, 1] };
        assert_eq!(duplicate.compile(), Err(SeccompError::DuplicateSyscallNumber));
        let invalid = SeccompProfile { profile_id: "test".to_owned(), allowed_syscalls: vec![i32::MAX as u32 + 1] };
        assert_eq!(invalid.compile(), Err(SeccompError::InvalidSyscallNumber));
    }

    #[test]
    fn rejects_excessive_allowlist() {
        let profile = SeccompProfile {
            profile_id: "test".to_owned(),
            allowed_syscalls: (0..=MAX_ALLOWED_SYSCALLS as u32).collect(),
        };
        assert_eq!(profile.compile(), Err(SeccompError::TooManySyscalls));
    }

    #[test]
    fn validator_rejects_tampered_jump_or_architecture_guard() {
        let profile = SeccompProfile { profile_id: "test".to_owned(), allowed_syscalls: vec![1] };
        let mut policy = profile.compile().unwrap().instructions;
        policy[1].k = 0;
        assert_eq!(validate_compiled_program(&policy), Err(SeccompError::InvalidProgram));
        let mut policy = profile.compile().unwrap().instructions;
        policy[4].jf = 0;
        assert_eq!(validate_compiled_program(&policy), Err(SeccompError::InvalidProgram));
    }
}
