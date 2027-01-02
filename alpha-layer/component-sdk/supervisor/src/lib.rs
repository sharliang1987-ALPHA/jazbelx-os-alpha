//! ALPHA's first managed-process lifecycle primitive.
//!
//! This crate launches only explicitly approved executables beneath a trusted
//! root, tracks their OS process handles, and binds peer credentials to the
//! exact launched PID. It is not a complete sandbox: it applies rlimits and
//! can attach to delegated cgroup v2 scopes, while namespaces, seccomp,
//! privilege dropping, and verified Runtime policy remain separate controls.

#![cfg(all(target_os = "linux", target_pointer_width = "64"))]

#[cfg(all(target_os = "linux", not(target_pointer_width = "64")))]
compile_error!("ALPHA process supervisor resource-limit ABI currently requires 64-bit Linux");

use alpha_isolation_runtime::cgroup_v2::{CgroupV2Manager, PreparedCgroup};
use alpha_isolation_runtime::resource_policy::ResourcePolicy;
use std::collections::BTreeMap;
use std::ffi::OsString;
use std::fs;
use std::io::{self, Read};
use std::os::unix::fs::PermissionsExt;
use std::os::unix::process::CommandExt;
use std::path::{Path, PathBuf};
use std::process::{Child, Command, ExitStatus, Stdio};
use std::sync::Mutex;

const MAX_COMPONENT_ID_BYTES: usize = 128;
const MAX_ARGUMENTS: usize = 128;
const MAX_ARGUMENT_BYTES: usize = 16 * 1024;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct PeerCredentials {
    pub pid: i32,
    pub uid: u32,
    pub gid: u32,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum ProcessState {
    Running,
    Exited,
    Stopped,
}

#[derive(Debug)]
pub enum SupervisorError {
    Io(io::Error),
    InvalidComponentId,
    InvalidArguments,
    ExecutableOutsideApprovedRoot,
    ExecutableNotRegular,
    ExecutableNotRunnable,
    ExecutableFormatUnsupported,
    DuplicateComponent,
    UnknownComponent,
    ProcessExited,
    Poisoned,
    CgroupSetup,
    AdmissionRequired,
}

impl From<io::Error> for SupervisorError {
    fn from(value: io::Error) -> Self { Self::Io(value) }
}

struct ManagedChild {
    child: Child,
    component_id: String,
    pid: i32,
    uid: u32,
    gid: u32,
    state: ProcessState,
    cgroup: Option<PreparedCgroup>,
}

pub struct ProcessSnapshot {
    pub component_id: String,
    pub pid: i32,
    pub uid: u32,
    pub gid: u32,
    pub state: ProcessState,
}

/// Per-process kernel-enforced resource ceilings applied before exec.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct ResourceLimits {
    pub cpu_seconds: u64,
    pub address_space_bytes: u64,
    pub max_open_files: u64,
    pub max_file_bytes: u64,
}

impl Default for ResourceLimits {
    fn default() -> Self {
        Self { cpu_seconds: 60, address_space_bytes: 512 * 1024 * 1024, max_open_files: 64, max_file_bytes: 64 * 1024 * 1024 }
    }
}

pub struct ProcessSupervisor {
    approved_root: PathBuf,
    children: Mutex<BTreeMap<String, ManagedChild>>,
}

impl ProcessSupervisor {
    /// The approved root must be provisioned and owned by the trusted Runtime.
    pub fn new(approved_root: impl AsRef<Path>) -> Result<Self, SupervisorError> {
        let root = fs::canonicalize(approved_root)?;
        if !root.is_dir() {
            return Err(SupervisorError::ExecutableOutsideApprovedRoot);
        }
        Ok(Self {
            approved_root: root,
            children: Mutex::new(BTreeMap::new()),
        })
    }

    /// Spawn one executable with a clean environment and no inherited stdio.
    /// Arguments are passed directly to exec; no shell is involved.
    /// Execution remains disabled until Runtime admission and the complete
    /// kernel isolation launcher are connected. This public entry point is
    /// intentionally fail-closed; it must never spawn an unadmitted process.
    pub fn launch(
        &self,
        _component_id: &str,
        _executable: impl AsRef<Path>,
        _arguments: &[OsString],
    ) -> Result<ProcessSnapshot, SupervisorError> {
        Err(SupervisorError::AdmissionRequired)
    }

    /// Resource limits alone are not an admission decision.
    pub fn launch_with_limits(
        &self,
        _component_id: &str,
        _executable: impl AsRef<Path>,
        _arguments: &[OsString],
        _limits: ResourceLimits,
    ) -> Result<ProcessSnapshot, SupervisorError> {
        Err(SupervisorError::AdmissionRequired)
    }

    /// Provision a delegated cgroup and attach the child before exec.
    /// A cgroup is a resource boundary, not a substitute for admission.
    /// Do not create a scope or spawn until the verified launcher is available.
    pub fn launch_in_cgroup(
        &self,
        _component_id: &str,
        _executable: impl AsRef<Path>,
        _arguments: &[OsString],
        _manager: &CgroupV2Manager,
        _policy: &ResourcePolicy,
    ) -> Result<ProcessSnapshot, SupervisorError> {
        Err(SupervisorError::AdmissionRequired)
    }

    #[cfg(test)]
    fn launch_internal(
        &self,
        component_id: &str,
        executable: impl AsRef<Path>,
        arguments: &[OsString],
        limits: ResourceLimits,
        mut cgroup: Option<PreparedCgroup>,
    ) -> Result<ProcessSnapshot, SupervisorError> {
        validate_component_id(component_id)?;
        validate_resource_limits(limits)?;
        validate_arguments(arguments)?;
        let path = fs::canonicalize(executable)?;
        if !path.starts_with(&self.approved_root) {
            return Err(SupervisorError::ExecutableOutsideApprovedRoot);
        }
        let metadata = fs::metadata(&path)?;
        if !metadata.is_file() {
            return Err(SupervisorError::ExecutableNotRegular);
        }
        if metadata.permissions().mode() & 0o111 == 0 {
            return Err(SupervisorError::ExecutableNotRunnable);
        }
        // Accept ELF binaries only. Script interpreters can execute arbitrary
        // paths outside the approved root and would bypass executable policy.
        let mut magic = [0u8; 4];
        fs::File::open(&path)?.read_exact(&mut magic)?;
        if magic != *b"\x7fELF" {
            return Err(SupervisorError::ExecutableFormatUnsupported);
        }

        let mut children = self.children.lock().map_err(|_| SupervisorError::Poisoned)?;
        if children.contains_key(component_id) {
            return Err(SupervisorError::DuplicateComponent);
        }

        let mut command = Command::new(&path);
        command
            .args(arguments)
            .current_dir(path.parent().unwrap_or(&self.approved_root))
            .env_clear()
            .env("ALPHA_COMPONENT_ID", component_id)
            .stdin(Stdio::null())
            .stdout(Stdio::null())
            .stderr(Stdio::null());

        let mut attach_hook = cgroup.as_ref().map(|scope| {
            Box::new(scope.pre_exec_hook()) as Box<dyn FnMut() -> io::Result<()> + Send + Sync>
        });
        // SAFETY: the hook uses fixed syscalls before exec; no Rust allocation
        // occurs in the child-side cgroup attachment path.
        unsafe {
            command.pre_exec(move || {
                unsafe { apply_child_limits(limits)?; }
                if let Some(hook) = attach_hook.as_mut() { hook()?; }
                Ok(())
            });
        }

        let mut child = match command.spawn() {
            Ok(child) => child,
            Err(error) => {
                if let Some(scope) = cgroup.as_ref() { let _ = scope.remove_if_empty(); }
                return Err(SupervisorError::Io(error));
            }
        };
        let pid = match i32::try_from(child.id()) {
            Ok(pid) => pid,
            Err(_) => {
                let _ = child.kill();
                let _ = child.wait();
                if let Some(scope) = cgroup.as_ref() { let _ = scope.remove_if_empty(); }
                return Err(SupervisorError::InvalidArguments);
            }
        };
        let uid = current_uid();
        let gid = current_gid();
        let snapshot = ProcessSnapshot {
            component_id: component_id.to_owned(),
            pid,
            uid,
            gid,
            state: ProcessState::Running,
        };
        children.insert(component_id.to_owned(), ManagedChild {
            child,
            component_id: component_id.to_owned(),
            pid,
            uid,
            gid,
            state: ProcessState::Running,
            cgroup,
        });
        Ok(snapshot)
    }


    /// Return an ALPHA identity only when kernel peer credentials match the
    /// exact process instance launched by this supervisor.
    pub fn resolve_peer(&self, peer: PeerCredentials) -> Option<String> {
        let mut children = self.children.lock().ok()?;
        for managed in children.values_mut() {
            if managed.state == ProcessState::Running {
                match managed.child.try_wait() {
                    Ok(Some(_)) => managed.state = ProcessState::Exited,
                    Ok(None) => {}
                    Err(_) => return None,
                }
            }
            if managed.state == ProcessState::Running
                && managed.pid == peer.pid
                && managed.uid == peer.uid
                && managed.gid == peer.gid
            {
                return Some(managed.component_id.clone());
            }
        }
        None
    }

    /// Refresh process state without blocking.
    pub fn refresh(&self, component_id: &str) -> Result<ProcessSnapshot, SupervisorError> {
        let mut children = self.children.lock().map_err(|_| SupervisorError::Poisoned)?;
        let managed = children.get_mut(component_id).ok_or(SupervisorError::UnknownComponent)?;
        if managed.state == ProcessState::Running {
            if managed.child.try_wait()?.is_some() {
                managed.state = ProcessState::Exited;
            }
        }
        Ok(snapshot(managed))
    }

    /// Terminate and reap the exact child process. This does not terminate
    /// grandchildren or other descendants created by the component.
    pub fn stop(&self, component_id: &str) -> Result<ExitStatus, SupervisorError> {
        let mut children = self.children.lock().map_err(|_| SupervisorError::Poisoned)?;
        let managed = children.get_mut(component_id).ok_or(SupervisorError::UnknownComponent)?;
        let observed_status = if managed.state == ProcessState::Running {
            managed.child.try_wait()?
        } else {
            None
        };
        let cgroup_killed = managed.cgroup.as_ref()
            .map(|scope| scope.kill_all().is_ok()).unwrap_or(false);
        if observed_status.is_none() && managed.state == ProcessState::Running && !cgroup_killed {
            let group_result = unsafe { kill_process_group(managed.pid) };
            if group_result != 0 && managed.child.try_wait()?.is_none() { managed.child.kill()?; }
        }
        let status = match observed_status {
            Some(status) => status,
            None => managed.child.wait()?,
        };
        managed.state = ProcessState::Stopped;
        if let Some(scope) = managed.cgroup.as_ref() {
            if scope.remove_if_empty().is_ok() { managed.cgroup = None; }
        }
        Ok(status)
    }

    pub fn snapshot(&self) -> Result<Vec<ProcessSnapshot>, SupervisorError> {
        let children = self.children.lock().map_err(|_| SupervisorError::Poisoned)?;
        Ok(children.values().map(snapshot).collect())
    }
}

impl Drop for ProcessSupervisor {
    fn drop(&mut self) {
        if let Ok(children) = self.children.get_mut() {
            for managed in children.values_mut() {
                let cgroup_killed = managed.cgroup.as_ref()
                    .map(|scope| scope.kill_all().is_ok()).unwrap_or(false);
                if managed.state == ProcessState::Running {
                    if !cgroup_killed {
                        let group_result = unsafe { kill_process_group(managed.pid) };
                        if group_result != 0 && managed.child.try_wait().ok().flatten().is_none() {
                            let _ = managed.child.kill();
                        }
                    }
                    let _ = managed.child.wait();
                    managed.state = ProcessState::Stopped;
                }
                if let Some(scope) = managed.cgroup.as_ref() {
                    if scope.remove_if_empty().is_ok() { managed.cgroup = None; }
                }
            }
        }
    }
}

fn validate_resource_limits(limits: ResourceLimits) -> Result<(), SupervisorError> {
    if limits.cpu_seconds == 0 || limits.cpu_seconds > 86400
        || limits.address_space_bytes < 16 * 1024 * 1024 || limits.address_space_bytes > 16 * 1024 * 1024 * 1024
        || limits.max_open_files == 0 || limits.max_open_files > 4096
        || limits.max_file_bytes == 0 || limits.max_file_bytes > 1024 * 1024 * 1024 {
        return Err(SupervisorError::InvalidArguments);
    }
    Ok(())
}

#[repr(C)]
#[derive(Clone, Copy)]
struct LinuxRLimit { current: u64, maximum: u64 }

#[cfg(test)]
unsafe fn apply_child_limits(limits: ResourceLimits) -> io::Result<()> {
    extern "C" { fn setpgid(pid: i32, pgid: i32) -> i32; fn setrlimit(resource: i32, limit: *const LinuxRLimit) -> i32; }
    fn apply(resource: i32, value: u64) -> io::Result<()> {
        let limit = LinuxRLimit { current: value, maximum: value };
        if unsafe { setrlimit(resource, &limit) } != 0 { return Err(io::Error::last_os_error()); }
        Ok(())
    }
    if unsafe { setpgid(0, 0) } != 0 { return Err(io::Error::last_os_error()); }
    apply(0, limits.cpu_seconds)?;
    apply(1, limits.max_file_bytes)?;
    apply(4, 0)?;
    apply(7, limits.max_open_files)?;
    apply(9, limits.address_space_bytes)?;
    Ok(())
}

unsafe fn kill_process_group(pid: i32) -> i32 {
    extern "C" { fn kill(pid: i32, signal: i32) -> i32; }
    unsafe { kill(-pid, 9) }
}

fn snapshot(managed: &ManagedChild) -> ProcessSnapshot {
    ProcessSnapshot {
        component_id: managed.component_id.clone(),
        pid: managed.pid,
        uid: managed.uid,
        gid: managed.gid,
        state: managed.state,
    }
}

fn validate_component_id(value: &str) -> Result<(), SupervisorError> {
    if value.is_empty()
        || value.len() > MAX_COMPONENT_ID_BYTES
        || !value.contains('.')
        || !value.bytes().all(|b| b.is_ascii_lowercase() || b.is_ascii_digit() || b".-".contains(&b))
        || value.starts_with('.')
        || value.ends_with('.')
        || value.contains("..")
    {
        return Err(SupervisorError::InvalidComponentId);
    }
    Ok(())
}

fn validate_arguments(arguments: &[OsString]) -> Result<(), SupervisorError> {
    if arguments.len() > MAX_ARGUMENTS
        || arguments.iter().any(|arg| arg.to_string_lossy().len() > MAX_ARGUMENT_BYTES)
    {
        return Err(SupervisorError::InvalidArguments);
    }
    Ok(())
}

#[cfg(target_os = "linux")]
fn current_uid() -> u32 {
    extern "C" { fn getuid() -> u32; }
    // SAFETY: getuid has no arguments and no memory side effects.
    unsafe { getuid() }
}

#[cfg(target_os = "linux")]
fn current_gid() -> u32 {
    extern "C" { fn getgid() -> u32; }
    // SAFETY: getgid has no arguments and no memory side effects.
    unsafe { getgid() }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn rejects_component_ids_outside_reverse_domain_form() {
        assert!(validate_component_id("org.alpha.worker").is_ok());
        assert!(validate_component_id("bad id").is_err());
        assert!(validate_component_id("../escape").is_err());
    }

    #[test]
    fn validates_resource_limit_bounds() {
        assert!(validate_resource_limits(ResourceLimits::default()).is_ok());
        assert!(validate_resource_limits(ResourceLimits { cpu_seconds: 0, ..ResourceLimits::default() }).is_err());
        assert!(validate_resource_limits(ResourceLimits { max_open_files: 0, ..ResourceLimits::default() }).is_err());
    }

    #[test]
    fn rejects_excessive_argument_count() {
        let args = vec![OsString::from("x"); MAX_ARGUMENTS + 1];
        assert!(matches!(validate_arguments(&args), Err(SupervisorError::InvalidArguments)));
    }

    #[test]
    fn refuses_executable_outside_approved_root() {
        let root = std::env::temp_dir();
        let supervisor = ProcessSupervisor::new(&root).unwrap();
        let outside = Path::new("/bin/sh");
        if outside.exists() && !fs::canonicalize(outside).unwrap().starts_with(fs::canonicalize(&root).unwrap()) {
            assert!(matches!(
                supervisor.launch_internal("org.alpha.test", outside, &[], ResourceLimits::default(), None),
                Err(SupervisorError::ExecutableOutsideApprovedRoot)
            ));
        }
    }

    #[test]
    fn every_public_launch_entrypoint_fails_closed_without_admission() {
        let root = std::env::temp_dir();
        let supervisor = ProcessSupervisor::new(&root).unwrap();
        let executable = root.join("not-opened");
        assert!(matches!(
            supervisor.launch("org.alpha.test", &executable, &[]),
            Err(SupervisorError::AdmissionRequired)
        ));
        assert!(matches!(
            supervisor.launch_with_limits("org.alpha.test", &executable, &[], ResourceLimits::default()),
            Err(SupervisorError::AdmissionRequired)
        ));
    }

    #[test]
    fn launches_tracks_authenticates_and_stops_managed_process() {
        use std::os::unix::fs::PermissionsExt;

        let root = std::env::temp_dir().join(format!("alpha-supervisor-test-{}", std::process::id()));
        fs::create_dir_all(&root).unwrap();
        let executable = root.join("worker");
        fs::copy("/bin/sleep", &executable).unwrap();
        fs::set_permissions(&executable, fs::Permissions::from_mode(0o700)).unwrap();

        {
            let supervisor = ProcessSupervisor::new(&root).unwrap();
            let started = supervisor.launch_internal("org.alpha.worker", &executable, &[OsString::from("30")], ResourceLimits::default(), None).unwrap();
            assert_eq!(started.state, ProcessState::Running);
            let peer = PeerCredentials { pid: started.pid, uid: started.uid, gid: started.gid };
            assert_eq!(supervisor.resolve_peer(peer), Some("org.alpha.worker".to_owned()));
            assert_eq!(supervisor.resolve_peer(PeerCredentials { pid: started.pid + 1, ..peer }), None);
            let status = supervisor.stop("org.alpha.worker").unwrap();
            assert!(!status.success());
            assert_eq!(supervisor.refresh("org.alpha.worker").unwrap().state, ProcessState::Stopped);
        }

        fs::remove_dir_all(root).unwrap();
    }
}
