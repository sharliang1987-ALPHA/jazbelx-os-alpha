//! Read-only, conservative preflight for the shared ALPHA OS isolation runtime.
//!
//! This module deliberately does not attempt privileged operations, create cgroups,
//! change sysctls, enter namespaces, or execute workloads. Capabilities that require
//! an active kernel probe remain Unknown and therefore cannot authorize execution.

pub mod frame;
pub mod resource_policy;
pub mod cgroup_v2;
pub mod seccomp;
pub mod profile;
pub mod profile_registry;
pub mod admission;
pub mod artifact_verifier;
pub mod signature;
pub mod hardware_discovery;
pub mod hardware_capabilities;
mod runtime_trust;
pub mod component;
pub mod probe_protocol;
pub mod probe_identity;
pub mod probe_result;
pub mod userns_probe;
pub mod request;
pub mod transport;

use std::fs;
use serde::{Deserialize, Serialize};

#[derive(Clone, Copy, Debug, Deserialize, Serialize, PartialEq, Eq)]
#[serde(rename_all = "snake_case")]
pub enum State { Available, Unavailable, Unknown, Error }

impl State {
    fn as_str(self) -> &'static str {
        match self {
            State::Available => "available",
            State::Unavailable => "unavailable",
            State::Unknown => "unknown",
            State::Error => "error",
        }
    }
    fn permits_execution(self) -> bool { self == State::Available }
}

#[derive(Clone, Debug)]
pub struct Check { pub name: &'static str, pub state: State, pub evidence: String }

#[derive(Clone, Debug)]
pub struct Report { pub checks: Vec<Check> }

impl Report {
    pub fn can_run(&self) -> bool { !self.checks.is_empty() && self.checks.iter().all(|c| c.state.permits_execution()) }
    pub fn overall_state(&self) -> &'static str {
        if self.checks.is_empty() { "unknown" }
        else if self.checks.iter().any(|c| c.state == State::Error) { "error" }
        else if self.checks.iter().any(|c| c.state == State::Unavailable) { "unavailable" }
        else if self.checks.iter().any(|c| c.state == State::Unknown) { "unknown" }
        else { "available" }
    }
    pub fn to_json(&self) -> String {
        let mut out = String::from("{\"protocol_version\":1,\"component\":\"alpha-isolation-runtime\",\"operation\":\"preflight\",\"status\":\"");
        out.push_str(self.overall_state());
        out.push_str("\",\"execution_permitted\":");
        out.push_str(if self.can_run() { "true" } else { "false" });
        out.push_str(",\"checks\":[");
        for (index, check) in self.checks.iter().enumerate() {
            if index > 0 { out.push(','); }
            out.push_str("{\"name\":\"");
            out.push_str(check.name);
            out.push_str("\",\"state\":\"");
            out.push_str(check.state.as_str());
            out.push_str("\",\"evidence\":\"");
            out.push_str(&json_escape(&check.evidence));
            out.push_str("\"}");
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
            '\\' => out.push_str("\\\\"),
            '\n' => out.push_str("\\n"),
            '\r' => out.push_str("\\r"),
            '\t' => out.push_str("\\t"),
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


fn decode_mount_field(field: &str) -> Option<String> {
    let mut decoded = String::with_capacity(field.len());
    let mut chars = field.chars();
    while let Some(ch) = chars.next() {
        if ch != '\\' { decoded.push(ch); continue; }
        let code: String = chars.by_ref().take(3).collect();
        match code.as_str() {
            "040" => decoded.push(' '),
            "011" => decoded.push('\t'),
            "012" => decoded.push('\n'),
            "134" => decoded.push('\\'),
            _ => return None,
        }
    }
    Some(decoded)
}

#[derive(Clone, Debug, PartialEq, Eq)]
struct Cgroup2Mount {
    root: String,
    mountpoint: String,
}

fn parse_cgroup2_mount(mountinfo: &str) -> Option<Cgroup2Mount> {
    for line in mountinfo.lines() {
        let (left, right) = match line.split_once(" - ") {
            Some(parts) => parts,
            None => continue,
        };
        if right.split_whitespace().next() != Some("cgroup2") { continue; }
        let fields: Vec<&str> = left.split_whitespace().collect();
        if fields.len() <= 4 { continue; }
        let root = decode_mount_field(fields[3])?;
        let mountpoint = decode_mount_field(fields[4])?;
        if !root.starts_with('/') || !mountpoint.starts_with('/') { continue; }
        return Some(Cgroup2Mount { root, mountpoint });
    }
    None
}

fn parse_unified_cgroup_path(contents: &str) -> Option<String> {
    let mut found: Option<String> = None;
    for line in contents.lines() {
        let (hierarchy, remainder) = line.split_once(':')?;
        let (controllers, path) = remainder.split_once(':')?;
        if hierarchy != "0" || !controllers.is_empty() { continue; }
        if found.is_some() || !path.starts_with('/') { return None; }
        if path.split('/').any(|part| part == "." || part == "..") { return None; }
        found = Some(path.to_owned());
    }
    found
}

fn resolve_cgroup2_process_path(mount: &Cgroup2Mount, membership: &str) -> Option<String> {
    let relative = if mount.root == "/" {
        membership.strip_prefix('/')?
    } else if membership == mount.root {
        ""
    } else {
        membership.strip_prefix(&mount.root)?.strip_prefix('/')?
    };
    if relative.split('/').any(|part| part == "." || part == "..") { return None; }
    let mut resolved = mount.mountpoint.trim_end_matches('/').to_owned();
    if !relative.is_empty() {
        resolved.push('/');
        resolved.push_str(relative);
    }
    Some(if resolved.is_empty() { "/".to_owned() } else { resolved })
}

fn cgroup2_mount() -> Option<Cgroup2Mount> {
    let mountinfo = fs::read_to_string("/proc/self/mountinfo").ok()?;
    parse_cgroup2_mount(&mountinfo)
}
#[derive(Clone, Debug, PartialEq, Eq)]
struct CgroupLimitSnapshot {
    memory_max: Option<String>,
    memory_high: Option<String>,
    memory_current: Option<u64>,
    cpu_quota: Option<String>,
    cpu_period: Option<u64>,
    pids_max: Option<String>,
    pids_current: Option<u64>,
    io_max: Option<String>,
}

fn read_cgroup_file(path: &str, name: &str) -> Option<String> {
    fs::read_to_string(format!("{path}/{name}")).ok().map(|value| value.trim().to_owned())
}

fn parse_limit_value(value: Option<String>) -> Option<String> {
    let value = value?;
    if !value.is_empty() && (value == "max" || value.bytes().all(|byte| byte.is_ascii_digit())) {
        Some(value)
    } else {
        None
    }
}

fn parse_u64_value(value: Option<String>) -> Option<u64> {
    value?.parse::<u64>().ok()
}

fn parse_cpu_max(value: Option<String>) -> (Option<String>, Option<u64>) {
    let value = match value { Some(value) => value, None => return (None, None) };
    let mut parts = value.split_whitespace();
    let quota = match parts.next() { Some(value) => value, None => return (None, None) };
    let period = match parts.next().and_then(|value| value.parse::<u64>().ok()) {
        Some(value) if value > 0 => value,
        _ => return (None, None),
    };
    if parts.next().is_some() { return (None, None); }
    if quota != "max" && quota.parse::<u64>().is_err() { return (None, None); }
    (Some(quota.to_owned()), Some(period))
}

fn cgroup_limit_snapshot(path: &str) -> CgroupLimitSnapshot {
    let (cpu_quota, cpu_period) = parse_cpu_max(read_cgroup_file(path, "cpu.max"));
    CgroupLimitSnapshot {
        memory_max: parse_limit_value(read_cgroup_file(path, "memory.max")),
        memory_high: parse_limit_value(read_cgroup_file(path, "memory.high")),
        memory_current: parse_u64_value(read_cgroup_file(path, "memory.current")),
        cpu_quota,
        cpu_period,
        pids_max: parse_limit_value(read_cgroup_file(path, "pids.max")),
        pids_current: parse_u64_value(read_cgroup_file(path, "pids.current")),
        io_max: read_cgroup_file(path, "io.max"),
    }
}

fn read_cgroup_limit_evidence(path: &str) -> String {
    let mut fields = Vec::new();
    for name in ["cgroup.type", "cgroup.events", "memory.max", "memory.high", "memory.current", "cpu.max", "cpu.weight", "pids.max", "pids.current", "io.max"] {
        let value = fs::read_to_string(format!("{path}/{name}"))
            .map(|contents| contents.trim().replace('\n', "; "))
            .unwrap_or_else(|_| "unreadable_or_unavailable".to_owned());
        fields.push(format!("{name}={value}"));
    }
    let parsed = cgroup_limit_snapshot(path);
    format!(
        "current process cgroup limits (ancestor constraints may also apply): {}; parsed_snapshot={parsed:?}",
        fields.join(", ")
    )
}

fn current_uid() -> Option<u32> {
    let status = fs::read_to_string("/proc/self/status").ok()?;
    probe_identity::parse_process_identity(&status).ok().map(|identity| identity.effective_uid)
}


/// Collect ordinary read-only preflight evidence plus a disposable active user-namespace
/// probe. A successful userns probe is one capability only and never authorizes workloads.
pub fn collect_preflight_with_userns_probe() -> Report {
    let mut report = collect_preflight();
    let probe = userns_probe::probe_user_namespace();
    let state = match probe.state {
        probe_result::ProbeState::Available if probe.verified() => State::Available,
        probe_result::ProbeState::Unavailable => State::Unavailable,
        probe_result::ProbeState::Error
        | probe_result::ProbeState::TimedOut
        | probe_result::ProbeState::SupervisorFailure => State::Error,
        probe_result::ProbeState::Available => State::Error,
    };
    report.checks.push(check(
        "user_namespace_active_probe",
        state,
        format!("{}: {}", probe.reason_code, probe.evidence),
    ));
    report.checks.push(check(
        "user_namespace_probe_child_reaped",
        if probe.child_reaped { State::Available } else { State::Error },
        format!("child_reaped={}", probe.child_reaped),
    ));
    // Namespace creation and mapping are not sufficient to authorize any workload.
    report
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
        Some(0) => checks.push(check("unprivileged_caller", State::Unavailable, "effective UID is root; helper must not run as root")),
        Some(uid) => checks.push(check("unprivileged_caller", State::Unknown, format!("effective UID {uid}; capabilities and file privileges must still be checked"))),
        None => checks.push(check("unprivileged_caller", State::Error, "cannot read or parse UID/GID fields in /proc/self/status")),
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
    match cgroup2_mount() {
        Some(mount_info) => {
            let mount = mount_info.mountpoint.clone();
            let controllers_path = format!("{mount}/cgroup.controllers");
            match read_trimmed(&controllers_path) {
                Some(controllers) => {
                    checks.push(check("cgroups_v2_mount", State::Available, format!("unified cgroup v2 mounted at {mount}")));
                    for required in ["cpu", "memory", "pids", "io"] {
                        let state = if has_token(&controllers, required) { State::Unknown } else { State::Unavailable };
                        let evidence = if state == State::Unknown {
                            format!("controller {required} is advertised; delegation and effective write/readback are not verified")
                        } else { format!("required controller {required} is not advertised") };
                        checks.push(check(match required {
                            "cpu" => "cgroup_cpu", "memory" => "cgroup_memory", "pids" => "cgroup_pids", _ => "cgroup_io",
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
    let delegation_evidence = match (
        cgroup2_mount(),
        fs::read_to_string("/proc/self/cgroup").ok().and_then(|value| parse_unified_cgroup_path(&value)),
    ) {
        (Some(mount), Some(membership)) => match resolve_cgroup2_process_path(&mount, &membership) {
            Some(path) => {
                let controllers = fs::read_to_string(format!("{path}/cgroup.controllers"))
                    .map(|value| value.split_whitespace().collect::<Vec<_>>().join(" "));
                let subtree = fs::read_to_string(format!("{path}/cgroup.subtree_control"))
                    .map(|value| value.split_whitespace().collect::<Vec<_>>().join(" "));
                let limits = read_cgroup_limit_evidence(&path);
                format!("process cgroup resolved to {path}; controllers={controllers:?}; subtree_control={subtree:?}; {limits}; this is read-only evidence, not proof of delegated write authority")
            }
            None => "cannot safely map process cgroup membership to the cgroup2 mount".to_owned(),
        },
        _ => "unified cgroup membership or cgroup2 mount information unavailable".to_owned(),
    };
    checks.push(check("cgroup_delegation", State::Unknown, delegation_evidence));
    checks.push(check("storage_quota", State::Unknown, "dedicated disposable workspace and effective quota are not configured"));
    checks.push(check("helper_integrity", State::Unknown, "installed helper ownership, mode, file capabilities and digest are not yet verified by the service manager"));
    Report { checks }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test] fn empty_report_is_unknown_and_never_authorizes_execution() {
        let report = Report { checks: vec![] };
        assert!(!report.can_run());
        assert_eq!(report.overall_state(), "unknown");
        assert!(report.to_json().contains("\"execution_permitted\":false"));
    }
    #[test] fn unknown_never_authorizes_execution() {
        let report = Report { checks: vec![check("probe", State::Unknown, "not tested")] };
        assert!(!report.can_run()); assert_eq!(report.overall_state(), "unknown");
    }
    #[test] fn unavailable_blocks_execution() {
        let report = Report { checks: vec![check("cgroups", State::Unavailable, "missing")] };
        assert!(!report.can_run()); assert_eq!(report.overall_state(), "unavailable");
    }
    #[test] fn json_escapes_untrusted_evidence() {
        let report = Report { checks: vec![check("sample", State::Error, "bad \"value\"\nnext")] };
        let json = report.to_json();
        assert!(json.contains("bad \\\"value\\\"\\nnext"));
    }

    #[test]
    fn parses_unified_cgroup_membership_without_accepting_traversal() {
        assert_eq!(
            parse_unified_cgroup_path("0::/user.slice/user-1000.slice/session-2.scope\n"),
            Some("/user.slice/user-1000.slice/session-2.scope".to_owned()),
        );
        assert_eq!(parse_unified_cgroup_path("0::/../../host"), None);
        assert_eq!(parse_unified_cgroup_path("2:cpu:/legacy"), None);
        assert_eq!(parse_unified_cgroup_path("0::relative"), None);
    }
    #[test]
    fn resolves_process_cgroup_inside_mount_root() {
        let mount = Cgroup2Mount {
            root: "/user.slice".to_owned(),
            mountpoint: "/sys/fs/cgroup".to_owned(),
        };
        assert_eq!(
            resolve_cgroup2_process_path(&mount, "/user.slice/user-1000.slice/session.scope"),
            Some("/sys/fs/cgroup/user-1000.slice/session.scope".to_owned()),
        );
        assert_eq!(resolve_cgroup2_process_path(&mount, "/system.slice"), None);
    }
    #[test]
    fn cgroup_mount_parser_retains_mount_root_and_mountpoint() {
        let input = "36 25 0:32 /user.slice /sys/fs/cgroup rw,nosuid - cgroup2 cgroup rw\n";
        assert_eq!(
            parse_cgroup2_mount(input),
            Some(Cgroup2Mount { root: "/user.slice".to_owned(), mountpoint: "/sys/fs/cgroup".to_owned() }),
        );
    }

    #[test]
    fn cpu_max_parser_rejects_malformed_and_zero_periods() {
        assert_eq!(parse_cpu_max(Some("20000 100000".to_owned())), (Some("20000".to_owned()), Some(100000)));
        assert_eq!(parse_cpu_max(Some("max 100000".to_owned())), (Some("max".to_owned()), Some(100000)));
        assert_eq!(parse_cpu_max(Some("20000 0".to_owned())), (None, None));
        assert_eq!(parse_cpu_max(Some("20000".to_owned())), (None, None));
        assert_eq!(parse_cpu_max(Some("20000 100000 extra".to_owned())), (None, None));
    }

    #[test]
    fn cgroup_limit_values_accept_only_numeric_or_max() {
        assert_eq!(parse_limit_value(Some("max".to_owned())), Some("max".to_owned()));
        assert_eq!(parse_limit_value(Some("4096".to_owned())), Some("4096".to_owned()));
        assert_eq!(parse_limit_value(Some("-1".to_owned())), None);
        assert_eq!(parse_limit_value(Some("4096garbage".to_owned())), None);
        assert_eq!(parse_limit_value(Some("".to_owned())), None);
    }

    #[test]
    fn cgroup_counters_reject_overflow_and_non_numeric_values() {
        assert_eq!(parse_u64_value(Some("42".to_owned())), Some(42));
        assert_eq!(parse_u64_value(Some("18446744073709551616".to_owned())), None);
        assert_eq!(parse_u64_value(Some("max".to_owned())), None);
    }
    #[test] fn controller_parser_uses_tokens_not_substrings() {
        assert!(has_token("cpu memory pids io", "cpu"));
        assert!(!has_token("cpuset memory", "cpu"));
    }
    #[test] fn mountinfo_decodes_kernel_escapes() {
        assert_eq!(decode_mount_field("/run/a\\040b\\011c\\012d\\134e").as_deref(), Some("/run/a b\tc\nd\\e"));
        assert_eq!(decode_mount_field("/run/bad\\999"), None);
    }
    #[test] fn malformed_mountinfo_line_does_not_hide_later_cgroup2_mount() {
        let input = concat!(
            "malformed line\n",
            "36 25 0:32 / /sys/fs/cgroup\\040unified rw,nosuid - cgroup2 cgroup rw\n"
        );
        assert_eq!(parse_cgroup2_mount(input).map(|mount| mount.mountpoint), Some("/sys/fs/cgroup unified".to_owned()));
    }
    #[test] fn mountinfo_ignores_non_cgroup2_filesystems() {
        let input = "36 25 0:32 / /sys/fs/cgroup rw - tmpfs tmpfs rw\n";
        assert_eq!(parse_cgroup2_mount(input), None);
    }
}
