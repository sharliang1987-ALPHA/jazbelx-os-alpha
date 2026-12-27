//! Explicit cgroup-v2 scope provisioning for an administrator-delegated subtree.
//!
//! A scope is configured and read back before a child is spawned. The returned
//! pre_exec hook attaches the child to cgroup.procs before exec, using only
//! async-signal-safe syscalls. This module never mounts cgroupfs or changes
//! controller delegation on the host.

use crate::resource_policy::{CgroupV2Plan, ResourcePolicy};
use std::ffi::CString;
use std::fs;
use std::io::{self, Write};
use std::os::raw::{c_char, c_void};
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicU64, Ordering};

static NEXT_SCOPE_ID: AtomicU64 = AtomicU64::new(1);

#[derive(Debug)]
pub enum CgroupError {
    Io(io::Error),
    InvalidDelegatedRoot,
    MissingController(String),
    InvalidComponentId,
    InvalidPolicy,
    ScopeCollision,
    ReadbackMismatch(&'static str),
    ScopeNotEmpty,
}

impl From<io::Error> for CgroupError {
    fn from(value: io::Error) -> Self { Self::Io(value) }
}

pub struct CgroupV2Manager {
    delegated_root: PathBuf,
}

pub struct PreparedCgroup {
    path: PathBuf,
    plan: CgroupV2Plan,
}

impl CgroupV2Manager {
    /// Accepts only an already-mounted, administrator-delegated cgroup v2
    /// subtree. It does not enable controllers or alter the host hierarchy.
    pub fn new(delegated_root: impl AsRef<Path>) -> Result<Self, CgroupError> {
        let root = fs::canonicalize(delegated_root)?;
        if !root.is_dir()
            || !root.join("cgroup.controllers").is_file()
            || !root.join("cgroup.subtree_control").is_file()
            || !root.join("cgroup.procs").is_file()
        {
            return Err(CgroupError::InvalidDelegatedRoot);
        }
        let available = fs::read_to_string(root.join("cgroup.controllers"))?;
        let enabled = fs::read_to_string(root.join("cgroup.subtree_control"))?;
        for controller in ["cpu", "memory", "pids"] {
            if !available.split_whitespace().any(|item| item == controller)
                || !enabled.split_whitespace().any(|item| item == controller)
            {
                return Err(CgroupError::MissingController(controller.to_owned()));
            }
        }
        Ok(Self { delegated_root: root })
    }

    /// Creates and configures an isolated leaf scope. The process is not
    /// attached until the caller installs pre_exec_hook on its Command.
    pub fn prepare_scope(
        &self,
        component_id: &str,
        policy: &ResourcePolicy,
    ) -> Result<PreparedCgroup, CgroupError> {
        if !valid_component_id(component_id) {
            return Err(CgroupError::InvalidComponentId);
        }
        let plan = policy.cgroup_v2_plan()
            .map_err(|_| CgroupError::InvalidPolicy)?;
        let sequence = NEXT_SCOPE_ID.fetch_add(1, Ordering::Relaxed);
        let name = format!("alpha-{}-{}-{}", component_id, std::process::id(), sequence);
        let path = self.delegated_root.join(name);
        fs::create_dir(&path).map_err(|error| {
            if error.kind() == io::ErrorKind::AlreadyExists { CgroupError::ScopeCollision }
            else { CgroupError::Io(error) }
        })?;

        let configured = (|| -> Result<(), CgroupError> {
            write_and_verify(&path, "memory.max", &plan.memory_max)?;
            write_and_verify(&path, "memory.high", &plan.memory_high)?;
            write_and_verify(&path, "cpu.max", &plan.cpu_max)?;
            write_and_verify(&path, "pids.max", &plan.pids_max)?;
            Ok(())
        })();
        if let Err(error) = configured {
            let _ = fs::remove_dir(&path);
            return Err(error);
        }
        Ok(PreparedCgroup { path, plan })
    }
}

impl PreparedCgroup {
    pub fn path(&self) -> &Path { &self.path }
    pub fn plan(&self) -> &CgroupV2Plan { &self.plan }

    /// Install this closure with std::os::unix::process::CommandExt::pre_exec.
    /// It joins the already-configured cgroup before the executable is loaded.
    /// The closure uses open/write/close only; do not call it in the parent.
    pub fn pre_exec_hook(&self) -> impl FnMut() -> io::Result<()> + Send + Sync + 'static {
        let path = CString::new(self.path.join("cgroup.procs").as_os_str().as_encoded_bytes())
            .expect("canonical cgroup path cannot contain NUL");
        move || attach_current_process(&path)
    }

    /// Ask the kernel to kill every process in this cgroup, including descendants
    /// that escaped their original process group. Requires cgroup.kill support.
    pub fn kill_all(&self) -> Result<(), CgroupError> {
        let target = self.path.join("cgroup.kill");
        let mut handle = fs::OpenOptions::new().write(true).open(target)?;
        handle.write_all(b"1")?;
        handle.flush()?;
        Ok(())
    }

    /// Remove a scope only after the kernel reports that it is empty.
    pub fn remove_if_empty(&self) -> Result<(), CgroupError> {
        let events = fs::read_to_string(self.path.join("cgroup.events"))?;
        let populated = events.lines().find_map(|line| {
            let mut parts = line.split_whitespace();
            if parts.next() == Some("populated") { parts.next() } else { None }
        });
        if populated != Some("0") { return Err(CgroupError::ScopeNotEmpty); }
        fs::remove_dir(&self.path)?;
        Ok(())
    }
}

impl Drop for PreparedCgroup {
    fn drop(&mut self) {
        let events = match fs::read_to_string(self.path.join("cgroup.events")) {
            Ok(events) => events,
            Err(_) => return,
        };
        let empty = events.lines().any(|line| line.split_whitespace().collect::<Vec<_>>() == ["populated", "0"]);
        if empty { let _ = fs::remove_dir(&self.path); }
    }
}

fn write_and_verify(path: &Path, file: &'static str, expected: &str) -> Result<(), CgroupError> {
    let target = path.join(file);
    let mut handle = fs::OpenOptions::new().write(true).open(&target)?;
    handle.write_all(expected.as_bytes())?;
    handle.flush()?;
    drop(handle);
    let actual = fs::read_to_string(target)?;
    if actual.trim() != expected { return Err(CgroupError::ReadbackMismatch(file)); }
    Ok(())
}

fn valid_component_id(value: &str) -> bool {
    !value.is_empty() && value.len() <= 64
        && value.bytes().all(|byte| byte.is_ascii_lowercase()
            || byte.is_ascii_digit() || matches!(byte, b'.' | b'-'))
        && !value.starts_with('.') && !value.ends_with('.')
        && !value.contains("..")
}

fn attach_current_process(path: &CString) -> io::Result<()> {
    const O_WRONLY: i32 = 1;
    const O_CLOEXEC: i32 = 0o2000000;
    unsafe extern "C" {
        fn open(path: *const c_char, flags: i32, ...) -> i32;
        fn write(fd: i32, buffer: *const c_void, count: usize) -> isize;
        fn close(fd: i32) -> i32;
    }
    // SAFETY: path is a valid NUL-terminated CString prepared in the parent.
    let fd = unsafe { open(path.as_ptr(), O_WRONLY | O_CLOEXEC, 0) };
    if fd < 0 { return Err(io::Error::last_os_error()); }
    // Writing "0" to cgroup.procs moves the calling child process itself.
    let value = b"0";
    // SAFETY: value is a valid one-byte buffer and fd was opened above.
    let written = unsafe { write(fd, value.as_ptr().cast(), value.len()) };
    let write_error = if written != 1 { Some(io::Error::last_os_error()) } else { None };
    // SAFETY: fd is owned by this function and is closed exactly once.
    let close_result = unsafe { close(fd) };
    if let Some(error) = write_error { return Err(error); }
    if close_result != 0 { return Err(io::Error::last_os_error()); }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn validates_component_scope_names() {
        assert!(valid_component_id("org.jazbelx.worker"));
        assert!(!valid_component_id("../escape"));
        assert!(!valid_component_id("UpperCase"));
        assert!(!valid_component_id("bad/name"));
        assert!(!valid_component_id("a..b"));
    }

    #[test]
    fn rejects_non_delegated_directory() {
        let root = std::env::temp_dir().join(format!("alpha-cgroup-invalid-{}", std::process::id()));
        fs::create_dir_all(&root).unwrap();
        assert!(matches!(CgroupV2Manager::new(&root), Err(CgroupError::InvalidDelegatedRoot)));
        fs::remove_dir_all(root).unwrap();
    }

    #[test]
    fn rejects_invalid_policy_before_creating_scope() {
        let root = std::env::temp_dir().join(format!("alpha-cgroup-policy-{}", std::process::id()));
        fs::create_dir_all(&root).unwrap();
        let mut policy = ResourcePolicy {
            memory_max_bytes: 512 * 1024 * 1024,
            memory_high_bytes: 384 * 1024 * 1024,
            cpu_quota_us: 50_000,
            cpu_period_us: 100_000,
            pids_max: 32,
        };
        policy.pids_max = 0;
        // The manager cannot be constructed from an ordinary directory; this
        // test independently confirms invalid policy planning is rejected.
        assert!(policy.cgroup_v2_plan().is_err());
        fs::remove_dir_all(root).unwrap();
    }
}
