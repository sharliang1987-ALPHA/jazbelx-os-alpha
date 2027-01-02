//! Disposable, fail-closed Linux user-namespace capability probe.
//!
//! The parent re-executes this exact helper as one private child. The child
//! arms PR_SET_PDEATHSIG before namespace or protocol work, creates only a user
//! namespace, and never spawns descendants or executes a workload.

use crate::probe_protocol::{parse_single_id_map, ProbeFrame, MAX_FRAME_BYTES};
use crate::probe_identity::{parse_namespace_identity, namespaces_are_distinct, NamespaceKind};
use crate::probe_result::{ProbeResult, ProbeState};
use std::env;
use std::fs;
use std::io::{self, Read, Write};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::time::{Duration, Instant};

const CHILD_MODE: &str = "--alpha-internal-userns-probe-child";
const STARTUP_TIMEOUT: Duration = Duration::from_secs(4);
const CLEANUP_TIMEOUT: Duration = Duration::from_secs(1);
const POLL_INTERVAL: Duration = Duration::from_millis(10);

#[cfg(target_os = "linux")]
const PR_SET_PDEATHSIG: i32 = 1;
#[cfg(target_os = "linux")]
const SIGKILL: i32 = 9;
#[cfg(target_os = "linux")]
const CLONE_NEWUSER: i32 = 0x1000_0000;
#[cfg(target_os = "linux")]
const CLONE_NEWNS: i32 = 0x0002_0000;
#[cfg(target_os = "linux")]
const CLONE_NEWIPC: i32 = 0x0800_0000;
#[cfg(target_os = "linux")]
const CLONE_NEWUTS: i32 = 0x0400_0000;
#[cfg(target_os = "linux")]
const CLONE_NEWNET: i32 = 0x4000_0000;
#[cfg(target_os = "linux")]
const CLONE_NEWPID: i32 = 0x2000_0000;
#[cfg(target_os = "linux")]
const POLLIN: i16 = 0x001;
#[cfg(target_os = "linux")]
const POLLERR: i16 = 0x008;
#[cfg(target_os = "linux")]
const POLLHUP: i16 = 0x010;

#[cfg(target_os = "linux")]
#[repr(C)]
struct Timespec { tv_sec: i64, tv_nsec: i64 }

#[cfg(target_os = "linux")]
#[repr(C)]
struct PollFd {
    fd: i32,
    events: i16,
    revents: i16,
}

#[cfg(target_os = "linux")]
extern "C" {
    fn prctl(option: i32, ...) -> i32;
    fn getppid() -> i32;
    fn getpid() -> i32;
    fn getuid() -> u32;
    fn geteuid() -> u32;
    fn getgid() -> u32;
    fn unshare(flags: i32) -> i32;
    fn fork() -> i32;
    fn waitpid(pid: i32, status: *mut i32, options: i32) -> i32;
    fn _exit(status: i32) -> !;
    fn nanosleep(request: *const Timespec, remaining: *mut Timespec) -> i32;
    fn pipe(fds: *mut i32) -> i32;
    fn read(fd: i32, buffer: *mut std::ffi::c_void, count: usize) -> isize;
    fn write(fd: i32, buffer: *const std::ffi::c_void, count: usize) -> isize;
    fn close(fd: i32) -> i32;
    fn poll(fds: *mut PollFd, nfds: usize, timeout: i32) -> i32;
}

fn result(
    state: ProbeState,
    reason: &'static str,
    evidence: impl AsRef<str>,
    uid_ok: bool,
    gid_ok: bool,
    child_reaped: bool,
) -> ProbeResult {
    ProbeResult::new(state, reason, evidence, uid_ok, gid_ok, child_reaped)
}

#[cfg(target_os = "linux")]
fn wait_readable(fd: i32, deadline: Instant) -> io::Result<()> {
    loop {
        let remaining = deadline.saturating_duration_since(Instant::now());
        if remaining.is_zero() {
            return Err(io::Error::new(io::ErrorKind::TimedOut, "probe deadline expired"));
        }
        let timeout_ms = remaining.as_millis().clamp(1, i32::MAX as u128) as i32;
        let mut descriptor = PollFd {
            fd,
            events: POLLIN | POLLHUP | POLLERR,
            revents: 0,
        };
        let status = unsafe { poll(&mut descriptor, 1, timeout_ms) };
        if status > 0 {
            if descriptor.revents & POLLERR != 0 && descriptor.revents & (POLLIN | POLLHUP) == 0 {
                return Err(io::Error::new(io::ErrorKind::BrokenPipe, "probe pipe error"));
            }
            return Ok(());
        }
        if status == 0 {
            return Err(io::Error::new(io::ErrorKind::TimedOut, "probe readiness timeout"));
        }
        let error = io::Error::last_os_error();
        if error.kind() != io::ErrorKind::Interrupted {
            return Err(error);
        }
    }
}

#[cfg(target_os = "linux")]
fn read_bounded_frame<R: Read + std::os::unix::io::AsRawFd>(
    reader: &mut R,
    deadline: Instant,
) -> io::Result<ProbeFrame> {
    let mut buffer = [0_u8; MAX_FRAME_BYTES];
    let mut used = 0;
    while used < buffer.len() {
        wait_readable(reader.as_raw_fd(), deadline)?;
        let count = reader.read(&mut buffer[used..])?;
        if count == 0 {
            return Err(io::Error::new(io::ErrorKind::UnexpectedEof, "child closed probe pipe"));
        }
        used += count;
        if buffer[..used].last() == Some(&b'\n') {
            return ProbeFrame::parse(&buffer[..used])
                .map_err(|_| io::Error::new(io::ErrorKind::InvalidData, "invalid child probe frame"));
        }
    }
    Err(io::Error::new(io::ErrorKind::InvalidData, "oversized child probe frame"))
}

fn wait_child(child: &mut Child, deadline: Instant) -> io::Result<Option<ExitStatus>> {
    loop {
        if let Some(status) = child.try_wait()? {
            return Ok(Some(status));
        }
        if Instant::now() >= deadline {
            return Ok(None);
        }
        std::thread::sleep(POLL_INTERVAL);
    }
}

fn terminate_and_reap(child: &mut Child) -> bool {
    drop(child.stdin.take());
    drop(child.stdout.take());
    if matches!(child.try_wait(), Ok(Some(_))) {
        return true;
    }
    let _ = child.kill();
    matches!(wait_child(child, Instant::now() + CLEANUP_TIMEOUT), Ok(Some(_)))
}

#[cfg(target_os = "linux")]
fn write_child_map(pid: u32, name: &str, value: &str) -> io::Result<()> {
    fs::write(format!("/proc/{pid}/{name}"), value)
}

#[cfg(target_os = "linux")]
fn verify_parent_readback(pid: u32, uid: u32, gid: u32) -> io::Result<(bool, bool)> {
    let uid_map = fs::read_to_string(format!("/proc/{pid}/uid_map"))?;
    let gid_map = fs::read_to_string(format!("/proc/{pid}/gid_map"))?;
    let setgroups = fs::read_to_string(format!("/proc/{pid}/setgroups"))?;
    let uid_ok = parse_single_id_map(&uid_map, uid).is_ok();
    let gid_ok = parse_single_id_map(&gid_map, gid).is_ok();
    if !uid_ok || !gid_ok || setgroups.trim() != "deny" {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "child UID/GID mapping readback mismatch"));
    }
    let parent_ns = fs::read_link("/proc/self/ns/user")?;
    let child_ns = fs::read_link(format!("/proc/{pid}/ns/user"))?;
    if parent_ns == child_ns {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "child did not enter a distinct user namespace"));
    }
    Ok((uid_ok, gid_ok))
}

fn classify_io_error(error: &io::Error) -> (ProbeState, &'static str) {
    match error.kind() {
        io::ErrorKind::TimedOut => (ProbeState::TimedOut, "probe_timeout"),
        io::ErrorKind::PermissionDenied => (ProbeState::Unavailable, "kernel_policy_denied"),
        io::ErrorKind::InvalidInput | io::ErrorKind::InvalidData => {
            (ProbeState::Error, "probe_protocol_or_mapping_invalid")
        }
        _ => (ProbeState::Error, "probe_io_failure"),
    }
}

fn classify_child_exit(status: &ExitStatus) -> (ProbeState, &'static str) {
    match status.code() {
        Some(80) => (ProbeState::Unavailable, "mount_namespace_denied"),
        Some(81) => (ProbeState::Unavailable, "ipc_namespace_denied"),
        Some(82) => (ProbeState::Unavailable, "uts_namespace_denied"),
        Some(83) => (ProbeState::Unavailable, "network_namespace_denied"),
        Some(84) => (ProbeState::Unavailable, "pid_namespace_denied"),
        Some(85) => (ProbeState::Error, "pid_namespace_init_verification_failed"),
        Some(86) => (ProbeState::Error, "pid_namespace_identity_failed"),
        Some(87) => (ProbeState::SupervisorFailure, "pid_namespace_child_reap_failed"),
        Some(74) => (ProbeState::Unavailable, "kernel_policy_denied"),
        Some(75) => (ProbeState::Unavailable, "user_namespace_operation_unsupported"),
        Some(72) => (ProbeState::SupervisorFailure, "parent_death_race_detected"),
        _ => (ProbeState::Error, "child_verification_failed"),
    }
}

fn failed_child(
    child: &mut Child,
    state: ProbeState,
    reason: &'static str,
    evidence: &str,
    uid_ok: bool,
    gid_ok: bool,
) -> ProbeResult {
    let reaped = terminate_and_reap(child);
    if !reaped {
        return result(
            ProbeState::SupervisorFailure,
            "child_reap_unconfirmed",
            "the exact probe child could not be confirmed reaped within the cleanup deadline",
            uid_ok,
            gid_ok,
            false,
        );
    }
    result(state, reason, evidence, uid_ok, gid_ok, true)
}

/// Probe user-namespace creation and exact one-ID UID/GID mapping in a disposable child.
///
/// This is a capability probe only. It does not create cgroups, mount filesystems,
/// install seccomp, or authorize workload execution.
pub fn probe_user_namespace() -> ProbeResult {
    #[cfg(not(target_os = "linux"))]
    {
        return result(
            ProbeState::Unavailable,
            "linux_required",
            "user namespace probing is supported only on Linux",
            false,
            false,
            false,
        );
    }

    #[cfg(target_os = "linux")]
    {
        if unsafe { geteuid() } == 0 {
            return result(
                ProbeState::Unavailable,
                "root_caller_refused",
                "the active user-namespace probe refuses to run as effective UID 0",
                false,
                false,
                false,
            );
        }

        let uid = unsafe { getuid() };
        let gid = unsafe { getgid() };
        let parent_pid = unsafe { getpid() };
        let executable = match env::current_exe() {
            Ok(path) => path,
            Err(_) => {
                return result(
                    ProbeState::Error,
                    "current_executable_unavailable",
                    "cannot resolve the current runtime executable",
                    false,
                    false,
                    false,
                );
            }
        };
        let executable = match fs::canonicalize(&executable) {
            Ok(path) if path.is_absolute() => path,
            _ => {
                return result(
                    ProbeState::Error,
                    "current_executable_invalid",
                    "runtime executable path is not canonical and absolute",
                    false,
                    false,
                    false,
                );
            }
        };
        match fs::symlink_metadata(&executable) {
            Ok(metadata) if metadata.is_file() => {}
            _ => {
                return result(
                    ProbeState::Error,
                    "current_executable_not_regular",
                    "runtime executable is not a regular file",
                    false,
                    false,
                    false,
                );
            }
        }

        let mut child = match Command::new(executable)
            .arg(CHILD_MODE)
            .arg(parent_pid.to_string())
            .arg(uid.to_string())
            .arg(gid.to_string())
            .env_clear()
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
        {
            Ok(child) => child,
            Err(error) => {
                let (state, _) = classify_io_error(&error);
                return result(state, "child_spawn_failed", &error.to_string(), false, false, false);
            }
        };

        let deadline = Instant::now() + STARTUP_TIMEOUT;
        let mut child_stdout = match child.stdout.take() {
            Some(pipe) => pipe,
            None => {
                return failed_child(
                    &mut child,
                    ProbeState::SupervisorFailure,
                    "child_stdout_missing",
                    "the child protocol pipe was not created",
                    false,
                    false,
                );
            }
        };
        let frame = match read_bounded_frame(&mut child_stdout, deadline) {
            Ok(frame) => frame,
            Err(error) => {
                if let Ok(Some(status)) = wait_child(&mut child, Instant::now() + Duration::from_millis(100)) {
                    let (state, reason) = classify_child_exit(&status);
                    return result(state, reason, format!("probe child exited with status {:?}", status.code()), false, false, true);
                }
                let (state, reason) = classify_io_error(&error);
                return failed_child(&mut child, state, reason, &error.to_string(), false, false);
            }
        };
        if frame != ProbeFrame::Ready {
            return failed_child(
                &mut child,
                ProbeState::Error,
                "unexpected_child_frame",
                "child did not send the exact READY frame",
                false,
                false,
            );
        }

        let child_pid = child.id();
        if let Err(error) = write_child_map(child_pid, "setgroups", "deny\n")
            .and_then(|_| write_child_map(child_pid, "uid_map", &format!("0 {uid} 1\n")))
            .and_then(|_| write_child_map(child_pid, "gid_map", &format!("0 {gid} 1\n")))
        {
            let (state, reason) = classify_io_error(&error);
            return failed_child(&mut child, state, reason, &error.to_string(), false, false);
        }

        let (uid_ok, gid_ok) = match verify_parent_readback(child_pid, uid, gid) {
            Ok(result) => result,
            Err(error) => {
                let (state, reason) = classify_io_error(&error);
                return failed_child(&mut child, state, reason, &error.to_string(), false, false);
            }
        };

        let mut child_stdin = match child.stdin.take() {
            Some(pipe) => pipe,
            None => {
                return failed_child(
                    &mut child,
                    ProbeState::SupervisorFailure,
                    "child_stdin_missing",
                    "the child synchronization pipe was not created",
                    uid_ok,
                    gid_ok,
                );
            }
        };
        if let Err(error) = child_stdin
            .write_all(ProbeFrame::MappingComplete.as_bytes())
            .and_then(|_| child_stdin.flush())
        {
            let (state, reason) = classify_io_error(&error);
            drop(child_stdin);
            return failed_child(&mut child, state, reason, &error.to_string(), uid_ok, gid_ok);
        }
        drop(child_stdin);
        drop(child_stdout);

        match wait_child(&mut child, deadline) {
            Ok(Some(status)) if status.success() => {
                result(
                    ProbeState::Available,
                    "user_namespace_and_maps_verified",
                    "disposable child verified distinct user, mount, IPC, UTS, network and PID namespace identities; nested PID 1 was verified; UID/GID maps and setgroups were read back; both disposable children exited and were reaped",
                    uid_ok,
                    gid_ok,
                    true,
                )
            }
            Ok(Some(status)) => {
                let (state, reason) = classify_child_exit(&status);
                result(
                    state,
                    reason,
                    format!("probe child exited with status {:?}", status.code()),
                    uid_ok,
                    gid_ok,
                    true,
                )
            }
            Ok(None) => failed_child(
                &mut child,
                ProbeState::TimedOut,
                "probe_timeout",
                "child did not finish verification before the monotonic deadline",
                uid_ok,
                gid_ok,
            ),
            Err(error) => {
                let (state, reason) = classify_io_error(&error);
                failed_child(&mut child, state, reason, &error.to_string(), uid_ok, gid_ok)
            }
        }
    }
}

/// Dispatch only the fixed internal child mode. Returns no value for normal CLI args.
pub fn run_internal_child(args: &[String]) -> Option<i32> {
    if args.first().map(String::as_str) != Some(CHILD_MODE) {
        return None;
    }
    if args.len() != 4 {
        return Some(70);
    }
    let parent_pid = match args[1].parse::<i32>() {
        Ok(value) if value > 1 => value,
        _ => return Some(70),
    };
    let uid = match args[2].parse::<u32>() {
        Ok(value) => value,
        _ => return Some(70),
    };
    let gid = match args[3].parse::<u32>() {
        Ok(value) => value,
        _ => return Some(70),
    };
    Some(run_child(parent_pid, uid, gid))
}

#[cfg(target_os = "linux")]
fn run_child(expected_parent_pid: i32, expected_uid: u32, expected_gid: u32) -> i32 {
    // This must remain the first kernel operation in child mode.
    if unsafe {
        prctl(
            PR_SET_PDEATHSIG,
            SIGKILL as std::os::raw::c_ulong,
            0 as std::os::raw::c_ulong,
            0 as std::os::raw::c_ulong,
            0 as std::os::raw::c_ulong,
        )
    } != 0
    {
        return 71;
    }
    if unsafe { getppid() } != expected_parent_pid {
        return 72;
    }
    if unsafe { unshare(CLONE_NEWUSER) } != 0 {
        let error = io::Error::last_os_error();
        return match error.raw_os_error() {
            Some(1) | Some(13) => 74, // EPERM / EACCES
            Some(22) => 75,           // EINVAL
            _ => 76,
        };
    }

    let mut stdout = io::stdout().lock();
    if stdout.write_all(ProbeFrame::Ready.as_bytes()).and_then(|_| stdout.flush()).is_err() {
        return 73;
    }

    let mut input = [0_u8; MAX_FRAME_BYTES];
    let mut stdin = io::stdin().lock();
    let mut used = 0;
    while used < input.len() {
        match stdin.read(&mut input[used..]) {
            Ok(0) => return 73,
            Ok(count) => {
                used += count;
                if input[..used].last() == Some(&b'\n') {
                    break;
                }
            }
            Err(error) if error.kind() == io::ErrorKind::Interrupted => continue,
            Err(_) => return 73,
        }
    }
    if ProbeFrame::parse(&input[..used]) != Ok(ProbeFrame::MappingComplete) {
        return 77;
    }

    let uid_map = match fs::read_to_string("/proc/self/uid_map") {
        Ok(value) => value,
        Err(_) => return 78,
    };
    let gid_map = match fs::read_to_string("/proc/self/gid_map") {
        Ok(value) => value,
        Err(_) => return 78,
    };
    let setgroups = match fs::read_to_string("/proc/self/setgroups") {
        Ok(value) => value,
        Err(_) => return 78,
    };
    if parse_single_id_map(&uid_map, expected_uid).is_err()
        || parse_single_id_map(&gid_map, expected_gid).is_err()
        || setgroups.trim() != "deny"
    {
        return 78;
    }

    let status = match fs::read_to_string("/proc/self/status") {
        Ok(value) => value,
        Err(_) => return 78,
    };
    let identity = match crate::probe_identity::parse_process_identity(&status) {
        Ok(value) => value,
        Err(_) => return 78,
    };
    if identity.effective_uid != 0 || identity.effective_gid != 0 {
        return 78;
    }

    // Validate the child's namespace link locally. Comparing it with the
    // parent from inside the child is not reliable: the child has capabilities
    // only in its new user namespace and may be denied access to the ancestor's
    // /proc/<pid>/ns entry. The parent independently verifies distinct inode
    // identities through its own proc view before sending MAPPED.
    let own_namespace = match fs::read_link("/proc/self/ns/user") {
        Ok(value) => value,
        Err(_) => return 78,
    };
    if crate::probe_identity::parse_namespace_identity(
        &own_namespace.to_string_lossy(),
        NamespaceKind::User,
    ).is_err() {
        return 78;
    }

    // Create only empty namespaces. No mounts, network devices, routes, hostnames,
    // IPC objects, or workloads are changed or created by this capability probe.
    for (flag, kind, failure_code) in [
        (CLONE_NEWNS, NamespaceKind::Mount, 80),
        (CLONE_NEWIPC, NamespaceKind::Ipc, 81),
        (CLONE_NEWUTS, NamespaceKind::Uts, 82),
        (CLONE_NEWNET, NamespaceKind::Network, 83),
    ] {
        if unsafe { unshare(flag) } != 0 {
            return failure_code;
        }
        let own = match fs::read_link(format!("/proc/self/ns/{}", kind.proc_name())) {
            Ok(value) => value.to_string_lossy().into_owned(),
            Err(_) => return failure_code,
        };
        let parent = match fs::read_link(format!("/proc/{expected_parent_pid}/ns/{}", kind.proc_name())) {
            Ok(value) => value.to_string_lossy().into_owned(),
            Err(_) => return failure_code,
        };
        let own_id = match parse_namespace_identity(&own, kind) {
            Ok(value) => value,
            Err(_) => return failure_code,
        };
        let parent_id = match parse_namespace_identity(&parent, kind) {
            Ok(value) => value,
            Err(_) => return failure_code,
        };
        if !namespaces_are_distinct(parent_id, own_id, kind) {
            return failure_code;
        }
    }
    // PID namespaces affect only subsequently created children. Keep the nested
    // PID 1 alive on a private pipe until the supervisor has inspected its /proc entry.
    if unsafe { unshare(CLONE_NEWPID) } != 0 {
        return 84;
    }
    let mut gate = [-1_i32; 2];
    if unsafe { pipe(gate.as_mut_ptr()) } != 0 {
        return 84;
    }
    let nested_pid = unsafe { fork() };
    if nested_pid < 0 {
        unsafe { close(gate[0]); close(gate[1]); }
        return 84;
    }
    if nested_pid == 0 {
        unsafe { close(gate[1]); }
        // Parent-death protection is armed before waiting for the supervisor.
        let parent = unsafe { getppid() };
        let armed = unsafe {
            prctl(
                PR_SET_PDEATHSIG,
                SIGKILL as std::os::raw::c_ulong,
                0 as std::os::raw::c_ulong,
                0 as std::os::raw::c_ulong,
                0 as std::os::raw::c_ulong,
            )
        } == 0 && unsafe { getppid() } == parent;
        let mut release = 0_u8;
        let released = unsafe {
            read(gate[0], (&mut release as *mut u8).cast(), 1)
        } == 1 && release == 1;
        unsafe { close(gate[0]); }
        let valid = armed && released && unsafe { getpid() } == 1
            && fs::read_link("/proc/self/ns/pid")
                .ok()
                .and_then(|value| parse_namespace_identity(&value.to_string_lossy(), NamespaceKind::Pid).ok())
                .is_some();
        unsafe { _exit(if valid { 0 } else { 85 }) };
    }

    unsafe { close(gate[0]); }
    let nested_ns = fs::read_link(format!("/proc/{nested_pid}/ns/pid"))
        .ok()
        .map(|value| value.to_string_lossy().into_owned());
    let parent_ns = fs::read_link("/proc/self/ns/pid")
        .ok()
        .map(|value| value.to_string_lossy().into_owned());
    let identities_valid = match (parent_ns, nested_ns) {
        (Some(parent), Some(nested)) => {
            match (
                parse_namespace_identity(&parent, NamespaceKind::Pid),
                parse_namespace_identity(&nested, NamespaceKind::Pid),
            ) {
                (Ok(parent_id), Ok(nested_id)) =>
                    namespaces_are_distinct(parent_id, nested_id, NamespaceKind::Pid),
                _ => false,
            }
        }
        _ => false,
    };

    // Release PID 1 in every parent-controlled path, then reap that exact PID.
    let release = [1_u8];
    let released = unsafe {
        write(gate[1], release.as_ptr().cast(), release.len())
    } == 1;
    unsafe { close(gate[1]); }
    let mut nested_status = 0;
    if unsafe { waitpid(nested_pid, &mut nested_status, 0) } != nested_pid {
        return 87;
    }
    if !identities_valid {
        return 86;
    }
    if !released || nested_status != 0 {
        return 85;
    }
    0
}

#[cfg(not(target_os = "linux"))]
fn run_child(_expected_parent_pid: i32, _expected_uid: u32, _expected_gid: u32) -> i32 {
    75
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn internal_child_dispatch_rejects_malformed_arguments() {
        assert_eq!(run_internal_child(&[CHILD_MODE.to_owned()]), Some(70));
        assert_eq!(
            run_internal_child(&[
                CHILD_MODE.to_owned(),
                "1".to_owned(),
                "1000".to_owned(),
                "1000".to_owned(),
            ]),
            Some(70)
        );
        assert_eq!(run_internal_child(&["ordinary".to_owned()]), None);
    }
}
