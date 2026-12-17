//! Read-only, conservative preflight for the shared ALPHA OS isolation runtime.
//!
//! This module deliberately does not attempt privileged operations, create cgroups,
//! change sysctls, enter namespaces, or execute workloads. Capabilities that require
//! an active kernel probe remain Unknown and therefore cannot authorize execution.

use std::fs;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum State {
    Available,
    Unavailable,
    Unknown,
    Error,
}

impl State {
    fn as_str(self) -> &'static str {
        match self {
            State::Available => "available",
            State::Unavailable => "unavailable",
            State::Unknown => "unknown",
            State::Error => "error",
        }
    }

    fn permits_execution(self) -> bool {
        self == State::Available
    }
}

#[derive(Clone, Debug)]
pub struct Check {
    pub name: &'static str,
    pub state: State,
    pub evidence: String,
}

#[derive(Clone, Debug)]
pub struct Report {
    pub checks: Vec<Check>,
}

impl Report {
    pub fn can_run(&self) -> bool {
        self.checks.iter().all(|c| c.state.permits_execution())
    }

    pub fn overall_state(&self) -> &'static str {
        if self.checks.iter().any(|c| c.state == State::Error) {
            "error"
        } else if self.checks.iter().any(|c| c.state == State::Unavailable) {
            "unavailable"
        } else if self.checks.iter().any(|c| c.state == State::Unknown) {
            "unknown"
        } else {
            "available"
        }
    }

    pub fn to_json(&self) -> String {
        let mut out = String::from("{\\"protocol_version\\":1,\\"component\\":\\"alpha-isolation-runtime\\",\\"operation\\":\\"preflight\\",\\"status\\":\\"");
        out.push_str(self.overall_state());
        out.push_str("\\",\\"execution_permitted\\":");
        out.push_str(if self.can_run() { "true" } else { "false" });
        out.push_str(",\\"checks\\":[");
        for (index, check) in self.checks.iter().enumerate() {
            if index > 0 { out.push(','); }
            out.push_str("{\\"name\\":\\"");
            out.push_str(check.name);
            out.push_str("\\",\\"state\\":\\"");
            out.push_str(check.state.as_str());
            out.push_str("\\",\\"evidence\\":\\"");
            out.push_str(&json_escape(&check.evidence));
            out.push_str("\\"}");
        }
        out.push_str("]}");
        out
    }
}

fn json_escape(input: &str) -> String {
    let mut out = String::with_capacity(input.len());
    for ch in input.chars() {
        match ch {
            '"' => out.push_str("\\\""),
            '\\\\' => out.push_str("\\\\\\\\"),
            '\\n' => out.push_str("\\n"),
            '\\r' => out.push_str("\\r"),
            '\\t' => out.push_str("\\t"),
            c if c.is_control() => out.push(' '),
            c => out.push(c),
        }
    }
    out
}

fn check(name: &'static str, state: State, evidence: impl Into<String>) -> Check {
    Check { name, state, evidence: evidence.into() }
}

fn read_trimmed(path: &str) -> Option<String> {
    fs::read_to_string(path).ok().map(|s| s.trim().to_owned())
}

fn has_token(contents: &str, token: &str) -> bool {
    contents.split_whitespace().any(|part| part == token)
}

// /proc/PID/status lists real, effective, saved-set and filesystem UIDs in that order.
fn parse_effective_uid(status: &str) -> Option<String> {
    let line = status.lines().find(|line| line.starts_with("Uid:"))?;
    line.split_whitespace().nth(2).map(str::to_owned)
}

fn decode_mount_field(field: &str) -> Option<String> {
    let mut decoded = String::with_capacity(field.len());
    let mut chars = field.chars();
    while let Some(ch) = chars.next() {
        if ch != '\\\\' {
            decoded.push(ch);
            continue;
        }
        let code: String = chars.by_ref().take(3).collect();
        match code.as_str() {
            "040" => decoded.push(' '),
            "011" => decoded.push('\\t'),
            "012" => decoded.push('\\n'),
            "134" => decoded.push('\\\\'),
            _ => return None,
        }
    }
    Some(decoded)
}

fn parse_cgroup2_mountpoint(mountinfo: &str) -> Option<String> {
    for line in mountinfo.lines() {
        let (left, right) = match line.split_once(" - ") {
            Some(parts) => parts,
            None => continue,
        };
        if right.split_whitespace().next() != Some("cgroup2") {
            continue;
        }
        let fields: Vec<&str> = left.split_whitespace().collect();
        if fields.len() <= 4 {
            continue;
        }
        if let Some(path) = decode_mount_field(fields[4]) {
            return Some(path);
        }
    }
    None
}

fn cgroup2_mountpoint() -> Option<String> {
    let mountinfo = fs::read_to_string("/proc/self/mountinfo").ok()?;
    parse_cgroup2_mountpoint(&mountinfo)
}

fn current_uid() -> Option<String> {
    let status = fs::read_to_string("/proc/self/status").ok()?;
    parse_effective_uid(&status)
}

pub fn collect_preflight() -> Report {
    let mut checks = Vec::new();

    if cfg!(target_os = "linux") {
        checks.push(check("kernel_os", State::Available, "compiled for Linux"));
        match read_trimmed("/proc/sys/kernel/osrelease") {
            Some(release) if !release.is_empty() => checks.push(check("kernel_release", State::Available, release)),
            _ => checks.push(check("kernel_release", State::Error, "cannot read kernel release")),
        }
    } else {
        checks.push(check("kernel_os", State::Unavailable, "runtime requires Linux"));
        checks.push(check("kernel_release", State::Unknown, "kernel release is not available on this platform"));
    }

    if cfg!(target_arch = "x86_64") {
        checks.push(check("architecture", State::Available, "x86_64"));
    } else {
        checks.push(check("architecture", State::Unavailable, std::env::consts::ARCH));
    }

    match current_uid() {
        Some(uid) if uid == "0" => checks.push(check("unprivileged_caller", State::Unavailable, "effective UID is root; helper must not run as root")),
        Some(uid) => checks.push(check("unprivileged_caller", State::Unknown, format!("effective UID {uid}; capabilities and file privileges must still be checked"))),
        None => checks.push(check("unprivileged_caller", State::Error, "cannot read /proc/self/status")),
    }

    match read_trimmed("/proc/sys/kernel/unprivileged_userns_clone") {
        Some(value) if value == "0" => checks.push(check("user_namespace_policy", State::Unavailable, "kernel.unprivileged_userns_clone is disabled")),
        Some(value) if value == "1" => checks.push(check("user_namespace_policy", State::Unknown, "sysctl permits unprivileged user namespaces, but syscall and UID/GID mapping have not been tested")),
        Some(value) => checks.push(check("user_namespace_policy", State::Unknown, format!("unrecognized sysctl value: {value}"))),
        None => {
            let max = read_trimmed("/proc/sys/user/max_user_namespaces");
            match max {
                Some(value) if value == "0" => checks.push(check("user_namespace_policy", State::Unavailable, "user.max_user_namespaces is zero")),
                Some(value) => checks.push(check("user_namespace_policy", State::Unknown, format!("max_user_namespaces={value}; syscall and mappings remain untested"))),
                None => checks.push(check("user_namespace_policy", State::Unknown, "kernel policy files unavailable; actual user namespace support not proven")),
            }
        }
    }

    match cgroup2_mountpoint() {
        Some(mount) => {
            let controllers_path = format!("{mount}/cgroup.controllers");
            match read_trimmed(&controllers_path) {
                Some(controllers) => {
                    checks.push(check("cgroups_v2_mount", State::Available, format!("unified cgroup v2 mounted at {mount}")));
                    for required in ["cpu", "memory", "pids", "io"] {
                        let state = if has_token(&controllers, required) { State::Unknown } else { State::Unavailable };
                        let evidence = if state == State::Unknown {
                            format!("controller {required} is advertised; delegation and effective write/readback are not verified")
                        } else {
                            format!("required controller {required} is not advertised")
                        };
                        checks.push(check(match required {
                            "cpu" => "cgroup_cpu",
                            "memory" => "cgroup_memory",
                            "pids" => "cgroup_pids",
                            _ => "cgroup_io",
                        }, state, evidence));
                    }
                }
                None => {
                    checks.push(check("cgroups_v2_mount", State::Error, format!("cannot read {controllers_path}")));
                    for name in ["cgroup_cpu", "cgroup_memory", "cgroup_pids", "cgroup_io"] {
                        checks.push(check(name, State::Unknown, "controller state unavailable"));
                    }
                }
            }
        }
        None => {
            checks.push(check("cgroups_v2_mount", State::Unavailable, "no cgroup v2 mount found in /proc/self/mountinfo"));
            for name in ["cgroup_cpu", "cgroup_memory", "cgroup_pids", "cgroup_io"] {
                checks.push(check(name, State::Unavailable, "cgroup v2 mount is absent"));
            }
        }
    }

    for name in ["openat2", "pivot_root", "seccomp", "no_new_privs"] {
        checks.push(check(name, State::Unknown, "read-only inspection cannot prove syscall behavior or policy enforcement; a dedicated sacrificial-process probe is required"));
    }

    checks.push(check("uid_gid_mapping", State::Unknown, "mapping is process-scoped and has not been exercised in a disposable child"));
    checks.push(check("mount_pid_ipc_uts_network_namespaces", State::Unknown, "namespace creation and isolation have not been tested in a disposable child"));
    checks.push(check("seccomp_policy", State::Unknown, "no versioned workload profile is installed or tested"));
    checks.push(check("capability_drop", State::Unknown, "effective, permitted, inheritable and ambient capability sets have not been verified in the target execution context"));
    checks.push(check("cgroup_delegation", State::Unknown, "controller advertisement does not prove delegated writable subtree; preflight will not create test cgroups"));
    checks.push(check("storage_quota", State::Unknown, "dedicated disposable workspace and effective quota are not configured"));
    checks.push(check("helper_integrity", State::Unknown, "installed helper ownership, mode, file capabilities and digest are not yet verified by the service manager"));

    Report { checks }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn unknown_never_authorizes_execution() {
        let report = Report { checks: vec![check("probe", State::Unknown, "not tested")] };
        assert!(!report.can_run());
        assert_eq!(report.overall_state(), "unknown");
    }

    #[test]
    fn unavailable_blocks_execution() {
        let report = Report { checks: vec![check("cgroups", State::Unavailable, "missing")] };
        assert!(!report.can_run());
        assert_eq!(report.overall_state(), "unavailable");
    }

    #[test]
    fn json_escapes_untrusted_evidence() {
        let report = Report { checks: vec![check("sample", State::Error, "bad \\"value\\"\\nnext")] };
        let json = report.to_json();
        assert!(json.contains("bad \\\\"value\\\\"\\\\nnext"));
    }

    #[test]
    fn controller_parser_uses_tokens_not_substrings() {
        assert!(has_token("cpu memory pids io", "cpu"));
        assert!(!has_token("cpuset memory", "cpu"));
    }

    #[test]
    fn effective_uid_uses_second_uid_field() {
        assert_eq!(parse_effective_uid("Uid:\\t1000\\t0\\t1000\\t1000\\n"), Some("0".to_owned()));
        assert_eq!(parse_effective_uid("Uid:\\t0\\t1000\\t0\\t1000\\n"), Some("1000".to_owned()));
        assert_eq!(parse_effective_uid("Gid:\\t1000"), None);
    }

    #[test]
    fn mountinfo_decodes_all_kernel_escapes() {
        assert_eq!(decode_mount_field("/run/a\\040b\\011c\\012d\\134e").as_deref(), Some("/run/a b\\tc\\nd\\\\e"));
        assert_eq!(decode_mount_field("/run/bad\\999"), None);
    }

    #[test]
    fn malformed_mountinfo_line_does_not_hide_later_cgroup2_mount() {
        let input = concat!(
            "malformed line\\n",
            "36 25 0:32 / /sys/fs/cgroup\\040unified rw,nosuid - cgroup2 cgroup rw\\n"
        );
        assert_eq!(parse_cgroup2_mountpoint(input).as_deref(), Some("/sys/fs/cgroup unified"));
    }

    #[test]
    fn mountinfo_ignores_non_cgroup2_filesystems() {
        let input = "36 25 0:32 / /sys/fs/cgroup rw - tmpfs tmpfs rw\\n";
        assert_eq!(parse_cgroup2_mountpoint(input), None);
    }
}
